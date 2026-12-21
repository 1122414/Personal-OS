"""Delivery evidence for a local workflow review. Listing models is not a benchmark."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import os

from .common import identifier, local_day, stamp
from .mission_files import fingerprint
from .partners import request_key
from .runtime import command_stamp, model_name

REVIEW_ACTIONS = ("acknowledge_work_review", "inspect_model_list", "try_simple_route", "adopt_trial", "undo_trial")


def trial_reason(m):
    if (m.get("trial") or m.get("status") != "Accepted" or m.get("revision") != 1 or m.get("repairs") or
            m.get("references") or m.get("attachments") or m.get("handoffs") or not m.get("checks") or not m.get("base_digest")
            or (m.get("evidence") or {}).get("verdict") != "pass" or m.get("calls", 0) <= 1):
        return ""
    if m["mode"] == "auto" and m["strategy"] == "single":
        return "省去单独的分工判断"
    if m["strategy"] == "pair" and (m["mode"] == "auto" or not m.get("peer_assignment")):
        return "试着省去并行建议和二次整合"
    return ""


def indicators(agents, settings):
    # File metadata only. Loading a model list is a separate user action.
    paths = {"codex": Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "models_cache.json",
             "kimi": Path(os.environ.get("KIMI_CODE_HOME") or Path.home() / ".kimi-code") / "config.toml"}
    result = {}
    for agent in agents:
        key = agent["id"]
        if agent["remote"] or not agent.get("stamp"):
            continue
        saved = settings.get("review_catalogs", {}).get(key, {})
        result[key] = {"binary": agent["stamp"], "cache": command_stamp(paths[key]) if key in paths else "",
                       "models": saved.get("models", []) if saved.get("stamp") == agent["stamp"] else []}
    return result


def review_report(missions, agents, settings, today):
    last = settings.get("work_review") or {}
    current = indicators(agents, settings)
    previous = last.get("signals", current)
    changes = []
    for runtime in sorted(previous.keys() | current.keys()):
        old, new = previous.get(runtime, {}), current.get(runtime, {})
        if old == new:
            continue
        added = sorted(set(new.get("models", [])) - set(old.get("models", []))) if old.get("models") else []
        kind = ("通道不再可见" if not new else "新发现命令" if not old else
                "执行命令有更新" if new["binary"] != old["binary"] else
                "模型清单有变化" if new["models"] != old["models"] else "本机模型缓存或配置有变化")
        changes.append({"runtime": runtime, "reason": kind, "added": added[:10]})
    work = [m for m in missions if not m.get("trial")]
    trials = [m for m in missions if m.get("trial")]
    tried = {m["trial"]["parent"] for m in trials}
    suggestions = [m for m in work if m["id"] not in tried and trial_reason(m)]
    suggestions.sort(key=lambda m: m["calls"], reverse=True)
    try:
        due = (date.fromisoformat(today) - date.fromisoformat(last["date"])).days >= 7
    except (KeyError, TypeError, ValueError):
        due = True
    return {"last": last.get("date"), "due": due or bool(changes), "changes": changes,
            "signature": fingerprint(current), "total": len(work),
            "accepted": sum(m["status"] == "Accepted" for m in work),
            "blocked": sum(m["status"] in ("Blocked", "WaitingQuota") for m in work),
            "repaired": sum(bool(m.get("failed_checks")) for m in work),
            "uncertain": sum((m.get("evidence") or {}).get("verdict") == "unknown" for m in work),
            "trials": [m["id"] for m in trials[:20]],
            "suggestions": [{"id": m["id"], "reason": trial_reason(m)} for m in suggestions[:5]]}


class ReviewMixin:
    def acknowledge_work_review(self, p):
        settings = self._settings()
        signals = indicators(self.runtime_status(settings)["agents"], settings)
        if p.get("signature") != fingerprint(signals):
            raise ValueError("通道清单刚刚发生变化，请重新查看")
        settings["work_review"] = {"date": local_day(), "signals": signals}
        self.put("settings", settings)
        return {"date": settings["work_review"]["date"]}

    def inspect_model_list(self, p):
        key = p.get("runtime")
        if not isinstance(key, str):
            raise ValueError("通道无效")

        def find():
            agents = self.runtime_status(self._settings())["agents"]
            agent = next((a for a in agents if a["id"] == key and not a["remote"] and a["stamp"]), None)
            if not agent:
                raise ValueError("通道不可用")
            return agent["stamp"]

        before = find()
        listing = self.agent_models(key)
        models = []
        for row in listing.get("models", [])[:100]:
            if not isinstance(row, dict) or not isinstance(row.get("id"), str):
                continue
            try:
                name = model_name(row["id"])
            except ValueError:
                continue
            if name and name not in models:
                models.append(name)
        if not models:
            raise ValueError("未取得有效的模型名，保留原有记录")
        with self.lock:
            if self._stopping or before != find():
                raise ValueError("通道已变更，本次清单未采用")
            settings = self._settings()
            record = {"stamp": before, "models": models, "at": stamp()}
            settings["review_catalogs"] = {**settings.get("review_catalogs", {}), key: record}
            self.put("settings", settings)
            return record

    def _unchanged_delivery(self, item):
        evidence = item.get("evidence") or {}
        try:
            valid = (item["status"] == "Accepted" and evidence.get("verdict") == "pass"
                     and evidence.get("criteria_digest") == fingerprint(item["checks"])
                     and self._delivery_intact(item))
        except (ValueError, RuntimeError, OSError):
            valid = False
        if not valid:
            raise ValueError("原交付或证据已变化，不能作比较")

    def try_simple_route(self, p):
        from .missions import route_fields

        parent = self._existing_mission(p)
        reason = trial_reason(parent)
        if not reason or p.get("confirmed") is not True:
            raise ValueError("仅可对本人已接受且有独立检查的适用任务确认试验")
        request = "single." + parent["id"]
        exists = self.get("mission", request_key("mission", request))
        if exists:
            if (exists.get("trial") or {}).get("parent") != parent["id"]:
                raise ValueError("试验编号已使用")
            return exists
        self._unchanged_delivery(parent)
        writer = parent["routes"]["writer"]
        project = self.get("project", parent["project_id"]) if parent["project_id"] else None
        profile = (project or {}).get("dispatch_profile")
        comparison = {"parent": parent["id"], "base_sha": parent["base_sha"], "base_digest": parent["base_digest"],
                      "reason": reason, "calls": parent["calls"], "profile": (profile or {}).get("version"),
                      "parent_digest": parent["evidence"]["digest"]}
        return self.create_mission({"project_id": parent["project_id"], "request_id": request, "lead": parent["lead"],
                                    "standalone": parent.get("standalone", False),
                                    "goal": parent["goal"], "constraints": parent["constraints"], "checks": parent["checks"],
                                    "mode": "single", **route_fields(writer)},
                                   trial=(parent, comparison))

    def adopt_trial(self, p):
        from .missions import local_route, route_fields
        candidate = self._existing_mission(p)
        trial = candidate.get("trial")
        if not trial or p.get("confirmed") is not True or candidate["calls"] != 1:
            raise ValueError("需要已验收的独立试验和明确选择")
        parent = self._existing("mission", {"id": trial["parent"]})
        project = self._existing("project", {"id": parent["project_id"]})
        old = project.get("dispatch_profile")
        if (old or {}).get("selection", {}).get("mode") == "review":
            raise ValueError("独立复核分工不能在精简试验中替换")
        if (candidate["status"] != "Accepted" or not trial_reason(parent) or parent["evidence"]["digest"] != trial["parent_digest"]
                or self._project_source(project) != parent["source"]
                or (old or {}).get("version") != trial["profile"] or (old or {}).get("trial_id")
                or any(candidate[field] != parent[field] for field in
                       ("project_id", "source", "base_sha", "base_digest", "goal", "constraints", "decisions", "checks"))):
            raise ValueError("项目、分工或试验条件已变更，不能沿用")
        self._unchanged_delivery(parent)
        self._unchanged_delivery(candidate)
        writer = parent["routes"]["writer"]
        if (writer != candidate["routes"]["writer"] or
                local_route(writer["runtime"], writer["model"], self._settings(), writer.get("effort")) != writer):
            raise ValueError("主通道已变更，不能沿用")
        choice = {"mode": "single", **route_fields(writer)}
        profile = {"version": identifier(), "source": parent["source"], "trial_id": candidate["id"], "previous": old,
                   "signature": fingerprint({"routes": {"writer": writer}, "planner": ""}), "selection": choice}
        self.put("project", {**project, "dispatch_profile": profile})
        self.event("WorkTrialAdopted", "mission", candidate["id"], project["id"])
        return {"profile": profile["version"]}

    def undo_trial(self, p):
        project = self._existing("project", p)
        current = project.get("dispatch_profile") or {}
        if not current.get("trial_id") or p.get("version") != current["version"]:
            raise ValueError("项目分工已变更，请刷新")
        prior = current.get("previous")
        if prior:
            project["dispatch_profile"] = prior
        else:
            project.pop("dispatch_profile")
        self.put("project", project)
        self.event("WorkTrialUndone", "mission", current["trial_id"], project["id"])
        return {"reverted": True}
