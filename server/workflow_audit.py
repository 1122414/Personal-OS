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
            and not m.get("takeover") and not m.get("bridge_id")
            and m.get("mode") == "single" and m.get("calls") == 1 and not m.get("repairs")
            and not m.get("attachments") and not m.get("references") and not m.get("handoffs")
            and m.get("base_digest") and m.get("routes", {}).get("writer", {}).get("model")
            and trial_integrity(m))


def same_experiment(parent, item):
    trial = item["trial"]
    if (not parent or parent["status"] != "Accepted" or not trial_integrity(parent) or not trial_integrity(item)
            or item.get("calls") != 1 or parent["evidence"]["digest"] != trial.get("parent_digest")
            or any(parent.get(k) != item.get(k) for k in (
                "project_id", "base_sha", "base_digest", "checks", "goal", "constraints", "decisions"))):
        return False
    original = parent.get("routes", {}).get("writer")
    chosen = item.get("routes", {}).get("writer")
    if not original or not chosen:
        return False
    expected = {**original, "model": chosen.get("model")} if trial.get("kind") == "model" else original
    return (chosen == expected and trial.get("original", fingerprint(original)) == fingerprint(original)
            and trial.get("candidate", fingerprint(chosen)) == fingerprint(chosen))


def supervision_outcomes(work, runs):
    """Count only bound, completed receipts. A return marked pass is not a verified saving."""
    by_id = {run.get("id"): run for run in runs if run.get("id") and run.get("status") == "Finished"
             and run.get("process_started_at") and run.get("result")}
    stats = dict(goals=0, completed_steps=0, reviews=0, findings=0, corrected=0, unknown=0, review_cases=[])
    for mission in work:
        if mission.get("mode") != "supervised" or mission.get("bridge_intent") == "consult":
            continue
        stats["goals"] += 1
        seen, pending = set(), {}
        for row in mission.get("journal", []):
            run = by_id.get(row.get("run_id"))
            if (not run or run["id"] in seen or run.get("mission_id") != mission["id"]
                    or run.get("revision") != row.get("revision") or run.get("runtime") != row.get("channel")):
                continue
            seen.add(run["id"])
            stats["completed_steps"] += 1
            if row.get("action") != "review" or not row.get("digest"):
                continue
            stats["reviews"] += 1
            rid = row["channel"]
            if row.get("verdict") == "fail":
                stats["findings"] += 1
                pending[rid] = row["digest"]
            elif row.get("verdict") == "pass":
                if rid in pending and pending.pop(rid) != row["digest"]:
                    stats["corrected"] += 1
                    if mission["id"] not in stats["review_cases"] and len(stats["review_cases"]) < 3:
                        stats["review_cases"].append(mission["id"])
            else:
                stats["unknown"] += 1
    return stats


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
        elif not same_experiment(parent, item):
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
            "supervision": supervision_outcomes(work, runs),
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
    checked = metrics.get("supervision", {})
    if checked.get("corrected"):
        return f"有 {checked['corrected']} 次复核先发现问题，修改文件后由原复核者确认通过。保留这些任务的复核。"
    if metrics["manual_only"]:
        return f"有 {metrics['manual_only']} 项已验收任务没有独立检查。下次可指定文件与预期文字，给后续对照留下依据。"
    if metrics["repairs"]:
        return "返修曾发现实际问题。保留检查与返修步骤，先处理重复出现的反例。"
    if metrics["login_failures"]:
        return "有客户端登录失败的记录。先核对执行通道里的最新状态，避免把账号问题算成模型质量。"
    if changes:
        return "发现本机通道变化。还没有能做对照的已验收样本，暂时保持现有分工。"
    return "目前没有证据支持删减步骤。继续保留现有分工。"
