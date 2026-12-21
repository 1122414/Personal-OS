"""Summarize local outcomes without calling models, inspecting prompts, or assuming a billing rate."""
from __future__ import annotations

from datetime import date, datetime
from statistics import median

from .mission_files import fingerprint

WEEKLY_TRIAL_LIMIT = 6


def elapsed(start, finish):
    try:
        delta = (datetime.fromisoformat(finish) - datetime.fromisoformat(start)).total_seconds()
        return round(delta, 2) if delta >= 0 else None
    except (TypeError, ValueError):
        return None


def within_week(when, today):
    try:
        return 0 <= (date.fromisoformat(today) - date.fromisoformat(when[:10])).days < 7
    except (TypeError, ValueError):
        return False


def used_trials(missions, today):
    return sum(max(1, m.get("calls", 0)) for m in missions if m.get("trial") and within_week(m.get("created_at"), today))


def trial_integrity(m):
    evidence = m.get("evidence") or {}
    return bool(m.get("checks") and evidence.get("verdict") == "pass" and evidence.get("digest")
                and evidence.get("checks") and len(evidence["checks"]) == len(m["checks"])
                and all(c.get("passed") is True for c in evidence["checks"])
                and evidence.get("revision") == m.get("revision")
                and evidence.get("criteria_digest") == fingerprint(m["checks"])
                and (evidence.get("review") or {}).get("verdict", "pass") == "pass"
                and (not evidence.get("result_digest") or evidence["result_digest"] == fingerprint(m.get("result", ""))))


def model_candidate(m):
    return (m.get("status") == "Accepted" and not m.get("trial") and m.get("revision") == 1
            and m.get("mode") == "single" and m.get("calls") == 1 and not m.get("repairs")
            and not m.get("attachments") and not m.get("references") and not m.get("handoffs")
            and m.get("base_digest") and m.get("routes", {}).get("writer", {}).get("model")
            and trial_integrity(m))


def compare_trials(missions):
    """Offline evidence review only. No claims about new inference or statistical significance."""
    index = {m["id"]: m for m in missions}
    report = {"total": 0, "accepted": 0, "rejected": 0, "unknown": 0, "mismatch": 0,
              "calls_before": 0, "calls_after": 0, "duration_pairs": 0}
    times = []
    for item in missions:
        trial = item.get("trial")
        if not trial:
            continue
        report["total"] += 1
        parent = index.get(trial["parent"])
        if item["status"] in ("Blocked", "Canceled", "WaitingQuota") or (item.get("evidence") or {}).get("verdict") == "fail":
            report["rejected"] += 1
        elif item["status"] != "Accepted":
            report["unknown"] += 1
        elif (not parent or parent["status"] != "Accepted" or not trial_integrity(parent) or not trial_integrity(item)
              or parent["evidence"]["digest"] != trial.get("parent_digest") or item.get("calls") != 1
              or any(parent.get(k) != item.get(k) for k in ("project_id", "base_sha", "base_digest", "checks", "goal", "constraints", "decisions"))):
            report["mismatch"] += 1
        else:
            report["accepted"] += 1
            report["calls_before"] += parent["calls"]
            report["calls_after"] += item["calls"]
            durations = [elapsed(m.get("created_at"), m["evidence"].get("at")) for m in (parent, item)]
            if None not in durations:
                times.append(durations)
    if times:
        report.update(duration_pairs=len(times), median_before=median(t[0] for t in times), median_after=median(t[1] for t in times))
    return report


def outcomes(missions, runs):
    work = [m for m in missions if not m.get("trial")]
    owners = {m["id"] for m in work}
    groups = {}
    for run in runs:
        if run.get("mission_id") not in owners or not run.get("process_started_at"):
            continue
        key = run["runtime"], run.get("model") or "", run.get("effort") or ""
        stats = groups.setdefault(key, {"runtime": key[0], "model": key[1], "effort": key[2], "started": 0,
                                        "replied": 0, "failed": 0, "unknown": 0, "seconds": []})
        stats["started"] += 1
        if run["status"] == "Finished" and run.get("result"):
            stats["replied"] += 1
            duration = elapsed(run["process_started_at"], run.get("finished_at"))
            if duration is not None:
                stats["seconds"].append(duration)
        elif run["status"] == "Failed":
            stats["failed"] += 1
        else:
            stats["unknown"] += 1
    for stats in groups.values():
        seconds = stats.pop("seconds")
        stats["median_seconds"] = median(seconds) if seconds else None
    accepted = [m for m in work if m["status"] == "Accepted"]
    return {"channels": sorted(groups.values(), key=lambda x: -x["started"])[:16],
            "verified": sum(trial_integrity(m) for m in accepted),
            "interventions": sum(len(m.get("messages", [])) for m in work),
            "handoffs": sum(len(m.get("handoffs", [])) for m in work),
            "login_failures": sum(r.get("mission_id") in owners and r.get("failure_reason") == "login" for r in runs),
            "repairs": sum(len(m.get("failed_checks", [])) for m in work),
            "manual_only": sum(not m.get("checks") for m in accepted),
            "trials": compare_trials(missions)}


def recommendation(metrics, suggestions, changes):
    """Prefer missing evidence or correctness over a cheaper route."""
    trials = metrics["trials"]
    if trials["mismatch"]:
        return "已有试验与原目标或检查记录不一致。先核对版本和证据，保留原分工。"
    if trials["rejected"] and not trials["accepted"]:
        return "精简试验尚无已接受的结果。保留原分工，先检查失败或中止原因。"
    if suggestions:
        return "可以尝试" + suggestions[0]["reason"] + "。只变动一项，比较同一基线上的交付与检查。"
    if metrics["manual_only"]:
        return f"有 {metrics['manual_only']} 项已验收任务没有独立检查。下次可指定文件与预期文字，给后续对照留下依据。"
    if metrics["repairs"]:
        return "返修曾发现实际问题。保留检查与返修步骤，先处理重复出现的反例。"
    if metrics["login_failures"]:
        return "有客户端登录失败的记录。先核对执行通道里的最新状态，避免把账号问题算成模型质量。"
    if changes:
        return "发现本机通道变化。还没有能做对照的已验收样本，暂时保持现有分工。"
    return "目前没有证据支持删减步骤。继续保留现有分工。"
