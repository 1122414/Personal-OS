"""A saved workflow describes roles. Each reuse must earn access again through mission creation."""
from __future__ import annotations

import re
import unicodedata

from .common import identifier, required_text, stamp
from .mission_files import fingerprint

RULES = ("authority", "initial", "first", "then_write", "fix_by", "require_review")
DYNAMIC = ("smart", "supervised")
REQUEST_FIELDS = {"workflow_id", "request_id", "goal", "lead", "project_id", "expected_workspace", "standalone",
                  "checks", "constraints", "attachments", "todo_id", "record_id", "intelligence_id"}
# Match only an explicit, leading command. A name alone, or text inside an attachment, is not an order.
COMMAND = re.compile(r"^(?:请|帮我|麻烦你)?(?:按(?:照)?|沿用|复用|使用|用)\s*"
                     r"(?:(?:上次|上一次)(?:的)?\s*)?(?:「(?P<quoted>[^「」\n]{1,32})」|(?P<plain>[\w ·+&-]{0,32}?))"
                     r"(?:的)?(?:流程|方式)\s*[,，:：\n]\s*(?P<goal>.*)$", re.S)


def command(text):
    match = COMMAND.fullmatch(text)
    if not match:
        return None
    name = (match["quoted"] or match["plain"] or "").strip()
    if not name and "上次" not in text[:12] and "上一次" not in text[:12]:
        return None
    # Unquoted natural-language instructions such as “按常规方式” belong to ordinary chat.
    if not match["quoted"] and "流程" not in text[:match.start("goal")] and "上次" not in text[:12] and "上一次" not in text[:12]:
        return None
    return name, match["goal"].strip()


def _canonical(name):
    return unicodedata.normalize("NFKC", name).casefold().replace("与", "和").replace(" ", "")


def _route(route):
    return {k: route[k] for k in ("runtime", "model", "effort", "chatgpt", "transport", "client") if route.get(k)}


def _recipe(item):
    mode = item["mode"]
    dynamic = mode in DYNAMIC
    roles = item["pool"] if dynamic else item["routes"]
    access = "desktop" if item.get("bridge_id") else "team" if item.get("team_version") else "named"
    recipe = {"lead": item["lead"], "mode": mode, "access": access,
              "roles": {key: _route(role) for key, role in roles.items()}}
    if mode == "team":
        recipe["review_role"] = item.get("review_role", "")
    if mode == "supervised":
        recipe["rules"] = {key: item.get(key, "") for key in RULES}
    if dynamic or mode == "auto":
        recipe["planner"] = _route(item.get("planner_choice") or {"runtime": "codex"})
    # Paths, credentials and previous grant IDs never enter a reusable recipe.
    binding = {"recipe": recipe, "project": item["project_id"], "source": item["source"],
               "stamps": {k: v.get("stamp") for k, v in roles.items()}, "planner": item.get("planner_stamp")}
    if access == "team":
        binding["team"] = item["pool"]
    return {**recipe, "signature": fingerprint(binding)}


def save(store, payload):
    item = store._existing_mission(payload)
    if item["status"] != "Accepted" or item.get("trial"):
        raise ValueError("只能保存已经亲自验收的正式任务")
    store._require_project(item)
    name = unicodedata.normalize("NFKC", required_text(payload.get("name"), "流程名", 32))
    if not re.fullmatch(r"[\w ·+&-]{1,32}", name) or not re.search(r"\w", name):
        raise ValueError("流程名请使用文字、数字、空格或 · + & - _")
    recipe = _recipe(item)
    if any(r["runtime"] == "claude" for r in recipe["roles"].values()):
        raise ValueError("请改用 Cursor 内的 Claude 模型")
    settings = store.get("settings", "settings")
    entries = settings.get("workflows", [])
    if any(row["project_id"] == item["project_id"] and _canonical(row["name"]) == _canonical(name) for row in entries):
        raise ValueError("当前范围已有同名流程，请换一个名字")
    row = {"id": identifier(), "name": name, "project_id": item["project_id"], "at": stamp(), **recipe}
    store.put("settings", {**settings, "workflows": [row, *entries]})
    return {"id": row["id"], "message": f"已保存「{name}」流程"}


def remove(store, payload):
    settings = store.get("settings", "settings")
    entries = settings.get("workflows", [])
    kept = [row for row in entries if row["id"] != payload.get("id") or row["project_id"] != payload.get("project_id")]
    if len(kept) == len(entries):
        raise ValueError("流程已变更或不在当前范围，请刷新")
    store.put("settings", {**settings, "workflows": kept})
    return {"message": "已移除流程，已派发的任务不受影响"}


def resolve(settings, project_id, lead, *, name=None, key=None):
    rows = [r for r in settings.get("workflows", []) if r["project_id"] == project_id and r["lead"] == lead]
    if name:
        rows = [r for r in rows if _canonical(r["name"]) == _canonical(name)]
    if key is not None:
        rows = [r for r in rows if r["id"] == key]
    if len(rows) != 1:
        if len(rows) > 1:
            raise ValueError("这里有多个流程，请指明名称，例如按「" + rows[0]["name"] + "」流程。")
        raise ValueError("当前项目和负责人没有这条流程。请核对名称、项目及晴和砚的选择。未派发。")
    return rows[0]


def _fields(role, prefix=""):
    return {prefix + key: role.get(key, "") for key in ("runtime", "model", "effort")}


def expand(store, entry, settings):
    """Rebuild only the allowlisted selection. No previous free text, takeover or file references."""
    mode = entry["mode"]
    roles = entry["roles"]
    selection = {"mode": mode}
    if entry["access"] == "desktop":
        grant = store.partner_bridge.view() if store.partner_bridge else {}
        if (not grant.get("enabled") or grant.get("mission_id") or grant.get("project_id") != entry["project_id"]
                or entry["lead"] not in grant["leads"] or grant.get("takeover")):
            raise ValueError("请在当前范围重新授权桌面接单，保持同一负责人及成员，不接管未提交修改。未派发。")
        selection["bridge_id"] = grant["id"]
    elif entry["access"] == "team":
        team = settings.get("partner_teams", {}).get(entry["project_id"] or "standalone")
        if not team:
            raise ValueError("当前团队授权已关闭，请重新确认。未派发。")
        selection["team_version"] = team["version"]
    elif mode == "supervised":
        selection["delegates"] = list(roles)
    if mode == "supervised":
        selection.update({key: entry["rules"][key] for key in RULES})
    if entry.get("planner") and entry["access"] != "desktop":
        selection.update(_fields(entry["planner"], "planner_"))
    if mode not in DYNAMIC:
        selection.update(_fields(roles["writer"]))
        if mode == "team":
            selection["members"] = [{**_fields(roles[key]), "kind": "review" if key == entry["review_role"] else "advise"}
                                    for key in ("peer", "member2", "member3", "member4", "member5") if key in roles]
        elif "peer" in roles:
            selection.update(_fields(roles["peer"], "peer_"))
    return selection


def verify(entry, fresh):
    if _recipe(fresh)["signature"] != entry["signature"]:
        raise ValueError("流程的目录、通道、模型或分工已变化。请核对当前配置或另行指定分工。未派发。")
    fresh["workflow_name"] = entry["name"]
