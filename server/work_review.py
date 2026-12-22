"""Delivery evidence for a local workflow review. Listing models is not a benchmark."""

from __future__ import annotations

from datetime import date
from pathlib import Path
import os

from .common import identifier, local_day, stamp
from .mission_files import fingerprint
from .partners import request_key
from .runtime import RUNTIMES, command_stamp, discover_models, model_name
from .workflow_audit import WEEKLY_TRIAL_LIMIT, model_candidate, outcomes, recommendation, trial_integrity, used_trials

REVIEW_ACTIONS = ("acknowledge_work_review", "inspect_model_list", "try_simple_route", "try_alternate_model", "adopt_trial", "undo_trial", "review_locally")


def trial_reason(m):
    if (m.get("trial") or m.get("status") != "Accepted" or m.get("revision") != 1 or m.get("repairs") or
            m.get("references") or m.get("attachments") or m.get("handoffs") or not m.get("checks") or not m.get("base_digest")
            or (m.get("evidence") or {}).get("verdict") != "pass" or m.get("calls", 0) <= 1):
        return ""
    if (not trial_integrity(m) or m.get("review_role") or m.get("takeover") or m.get("bridge_id")
            or m.get("failed_checks") or m.get("require_review") or m.get("evidence", {}).get("review")):
        return ""
    if m["mode"] == "supervised":
        journal = m.get("journal", [])
        if (m.get("authority") == "D" and not m.get("first") and m.get("team_version")
                and m.get("calls") == 3 and [j["action"] for j in journal] == ["write", "deliver"]
                and journal[0].get("verdict") == "pass" and journal[0].get("run_id") == m["evidence"].get("run_id")
                and journal[0]["channel"] == m["routes"]["writer"]["runtime"]
                and all(row.get("digest") == m["evidence"]["digest"] for row in journal)):
            return "让唯一作者直接交付，省去两轮统筹判断"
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
        observed = settings.get("work_watch", {}).get("catalogs", {}).get(key, {})
        if observed.get("at", "") > saved.get("at", ""):
            saved = observed
        result[key] = {"binary": agent["stamp"], "cache": command_stamp(paths[key]) if key in paths else "",
                       "models": saved.get("models", []) if saved.get("stamp") == agent["stamp"] else []}
    return result


def review_report(missions, agents, settings, today, runs=()):
    last = settings.get("work_review") or {}
    current = indicators(agents, settings)
    watch = settings.get("work_watch", {})
    previous = last.get("signals", watch.get("first", current))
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
    seen = {(m["trial"]["parent"], m["routes"]["writer"].get("model")) for m in trials}
    variants = []
    for m in work:
        if not model_candidate(m):
            continue
        route = m["routes"]["writer"]
        catalog = current.get(route["runtime"], {})
        if catalog.get("binary") != route.get("stamp"):
            continue
        options = [k for k in catalog["models"] if k != route["model"] and (m["id"], k) not in seen]
        if options:
            added = next((c["added"] for c in changes if c["runtime"] == route["runtime"]), [])
            variants.append({"id": m["id"], "models": sorted(options, key=lambda name: name not in added)})
    metrics = outcomes(missions, runs)
    choices = [{"id": m["id"], "reason": trial_reason(m)} for m in suggestions[:5]]
    priority = choices or ([{"reason": "只替换一次主模型"}] if variants else [])
    return {"last": last.get("date"), "due": due or bool(changes), "changes": changes,
            "metrics": metrics, "variants": variants[:5], "scans": watch.get("history", []),
            "recommendation": recommendation(metrics, priority, changes),
            "trial_remaining": max(0, WEEKLY_TRIAL_LIMIT - used_trials(missions, today)),
            "signature": fingerprint(current), "total": len(work),
            "accepted": sum(m["status"] == "Accepted" for m in work),
            "blocked": sum(m["status"] in ("Blocked", "WaitingQuota") for m in work),
            "repaired": sum(bool(m.get("failed_checks")) for m in work),
            "uncertain": sum((m.get("evidence") or {}).get("verdict") == "unknown" for m in work),
            "trials": [m["id"] for m in trials[:20]],
            "suggestions": choices}


class ReviewMixin:
    def review_locally(self, p):
        """File-backed catalogs only. No CLI invocation or account probe on a clock tick."""
        settings = self._settings()
        snapshot = self.runtime_status(settings)["agents"]
        watch = dict(settings.get("work_watch", {}))
        today = local_day()
        signals = indicators(snapshot, settings)
        signature = fingerprint(signals)
        if not p.get("refresh") and watch.get("date") == today and watch.get("signature") == signature:
            return {"updated": False}
        catalogs = dict(watch.get("catalogs", {}))
        for key in ("codex", "kimi"):
            current = signals.get(key)
            if not current or not current["cache"] or not RUNTIMES[key].local_catalog:
                continue
            listing = discover_models(RUNTIMES[key], "")
            if listing["models"]:
                catalogs[key] = {"at": stamp(), "stamp": current["binary"],
                                 "models": sorted({m["id"] for m in listing["models"]})[:150]}
            else:
                catalogs.pop(key, None)
        watch.update(date=today, catalogs=catalogs)
        settings["work_watch"] = watch
        signals = indicators(snapshot, settings)
        watch.setdefault("first", signals)
        watch["signature"] = fingerprint(signals)
        history = watch.get("history", [])
        if (not history or history[0]["signature"] != watch["signature"] or p.get("refresh") is True
                or (date.fromisoformat(today) - date.fromisoformat(history[0]["date"])).days >= 7):
            findings = review_report(self.all("mission"), snapshot, settings, today, self.all("agent_run"))
            sample = {"date": today, "signature": watch["signature"], "total": findings["total"],
                      "accepted": findings["accepted"], "recommendation": findings["recommendation"],
                      "changes": [c["runtime"] for c in findings["changes"]]}
            if history and history[0]["date"] == today and history[0]["signature"] == watch["signature"]:
                history = history[1:]
            watch["history"] = [sample, *history][:12]
        self.put("settings", settings)
        return {"updated": True, "date": today}

    def current_work_review(self):
        settings = self._settings()
        return review_report(self.all("mission"), self.runtime_status(settings)["agents"], settings,
                             local_day(), self.all("agent_run"))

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
        if listing.get("issue") == "login":
            raise ValueError("客户端无法认证，请先在原客户端刷新登录。保留原模型清单。")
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
        return self._try_variant(p, alternate=False)

    def try_alternate_model(self, p):
        return self._try_variant(p, alternate=True)

    def _try_variant(self, p, alternate):
        from .missions import local_route, route_fields

        parent = self._existing_mission(p)
        reason = ("只替换主模型" if model_candidate(parent) else "") if alternate else trial_reason(parent)
        if not reason or p.get("confirmed") is not True:
            raise ValueError("仅可对本人已接受且有独立检查的适用任务确认试验")
        writer = parent["routes"]["writer"]
        settings = self._settings()
        candidate = writer
        if alternate:
            model = model_name(p.get("model"))
            signal = indicators(self.runtime_status(settings)["agents"], settings).get(writer["runtime"], {})
            if not model or model == writer.get("model") or model not in signal.get("models", []):
                raise ValueError("请选择清单里另一款模型")
            candidate = local_route(writer["runtime"], model, settings, writer.get("effort"))
            if {k: v for k, v in candidate.items() if k != "model"} != {k: v for k, v in writer.items() if k != "model"}:
                raise ValueError("试验只能更换模型，请核对通道版本与思考强度")
        request = ("model." + fingerprint([parent["id"], candidate])) if alternate else ("single." + parent["id"])
        exists = self.get("mission", request_key("mission", request))
        if exists:
            if (exists.get("trial") or {}).get("parent") != parent["id"]:
                raise ValueError("试验编号已使用")
            return exists
        self._unchanged_delivery(parent)
        if parent.get("mode") == "supervised":
            self._check_team(parent)
        if used_trials(self.all("mission"), local_day()) >= WEEKLY_TRIAL_LIMIT:
            raise ValueError("近七天的试验已达六次上限，不再派发")
        if self._active_jobs or any(r["status"] == "Running" for r in self.all("agent_run")):
            raise ValueError("当前有任务在运行，先让日常委派完成")
        project = self.get("project", parent["project_id"]) if parent["project_id"] else None
        profile = (project or {}).get("dispatch_profile")
        comparison = {"parent": parent["id"], "base_sha": parent["base_sha"], "base_digest": parent["base_digest"],
                      "reason": reason, "calls": parent["calls"], "profile": (profile or {}).get("version"),
                      "parent_digest": parent["evidence"]["digest"], "kind": "model" if alternate else "simplify",
                      "candidate": fingerprint(candidate), "original": fingerprint(writer)}
        return self.create_mission({"project_id": parent["project_id"], "request_id": request, "lead": parent["lead"],
                                    "standalone": parent.get("standalone", False),
                                    "goal": parent["goal"], "constraints": parent["constraints"], "checks": parent["checks"],
                                    "mode": "single", **route_fields(candidate)},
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
        if parent.get("mode") == "supervised":
            self._check_team(parent)
        if (old or {}).get("selection", {}).get("mode") in ("review", "team"):
            raise ValueError("独立复核分工不能在精简试验中替换")
        eligible = model_candidate(parent) if trial.get("kind") == "model" else trial_reason(parent)
        if (candidate["status"] != "Accepted" or not eligible or parent["evidence"]["digest"] != trial["parent_digest"]
                or self._project_source(project) != parent["source"]
                or (old or {}).get("version") != trial["profile"] or (old or {}).get("trial_id")
                or any(candidate[field] != parent[field] for field in
                       ("project_id", "source", "base_sha", "base_digest", "goal", "constraints", "decisions", "checks"))):
            raise ValueError("项目、分工或试验条件已变更，不能沿用")
        self._unchanged_delivery(parent)
        self._unchanged_delivery(candidate)
        original = parent["routes"]["writer"]
        writer = candidate["routes"]["writer"]
        expected = {**original, "model": writer["model"]} if trial.get("kind") == "model" else original
        if (writer != expected or trial.get("candidate", fingerprint(writer)) != fingerprint(writer)
                or trial.get("original", fingerprint(original)) != fingerprint(original)
                or local_route(writer["runtime"], writer["model"], self._settings(), writer.get("effort")) != writer):
            raise ValueError("主通道已变更，不能沿用")
        choice = {"mode": "single", **route_fields(writer)}
        profile = {"version": identifier(), "source": parent["source"], "trial_id": candidate["id"], "previous": old,
                   "revert_on_failure": p.get("revert_on_failure") is True,
                   "signature": fingerprint({"routes": {"writer": writer}, "planner": ""}), "selection": choice}
        self.put("project", {**project, "dispatch_profile": profile})
        self.event("WorkTrialAdopted", "mission", candidate["id"], project["id"])
        return {"profile": profile["version"]}

    def guard_adopted_route(self, item):
        if not item.get("profile_version") or not item.get("project_id") or item.get("trial"):
            return
        project = self.get("project", item["project_id"])
        profile = (project or {}).get("dispatch_profile", {})
        if (profile.get("version") == item["profile_version"] and profile.get("trial_id")
                and profile.get("revert_on_failure") and (item.get("failed_checks") or
                (item.get("evidence") or {}).get("verdict") == "fail")):
            self.undo_trial({"id": project["id"], "version": profile["version"]})
            self.event("WorkTrialRolledBack", "mission", item["id"], project["id"],
                       {"trial": profile["trial_id"], "reason": "check_failed"})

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
