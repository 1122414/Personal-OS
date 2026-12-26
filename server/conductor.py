"""Owner messages cross the boundary into work only through bounded, explicit actions."""
from __future__ import annotations

import re
import unicodedata

from . import channel_health, workflows
from .runtime import RUNTIMES, command_stamp, discover_models, model_choice

ALIASES = {
    "codex": ("codex", "gpt", "chatgpt"), "kimi": ("kimi", "月之暗面"),
    "gemini": ("gemini", "antigravity", "谷歌双子座"), "glm": ("glm", "智谱"),
    "cursor": ("cursor", "claude", "opus", "opus 5.6"), "workbuddy": ("workbuddy", "codebuddy", "工作搭子"),
    "claude": ("claude code",), "multica": ("multica",),
}
NAMES = {alias: rid for rid, names in ALIASES.items() for alias in names}
TOOL = re.compile(r"(?<![a-z])(" + "|".join(re.escape(name) for name in sorted(NAMES, key=len, reverse=True)) + r")(?![a-z])", re.I)
ACTIVE = {"Preparing", "Planning", "Running", "Verifying", "Paused"}
ENDED = {"Accepted", "Canceled"}
STATUS = {"Preparing": "已接收", "Planning": "正在分工", "Running": "正在处理", "Paused": "已暂停",
          "Verifying": "正在核对成果", "WaitingInput": "需要你决定", "WaitingQuota": "正在等额度",
          "NeedsReview": "成果已返回，仍需判断", "Ready": "指定检查已通过，等你验收",
          "Blocked": "暂时受阻", "Canceled": "已取消", "Accepted": "你已验收"}

# These are gates on the current owner utterance. Never run them on model output, files or prior chat.
_NEGATIVE = re.compile(r"先别|不要|不用|不许|禁止|别再|别让|别派|暂[时停]不|先不|不必|还不|不需要|"
                       r"别发|别动|别去|暂缓|别叫|别用|别把|别给|不想|请勿|无须|无需|不准|不该|不可以|能别|仅讨论|只(?:是想|讨论|聊|问|举例|解释|分析|回答|想知道|给建议)|没让你|别执行|"
                       r"假[如设]|如果|举例|例子|比[如方]|模拟|演示一下怎么|不是要|"
                       r"\b(?:do not|don't|never|example|imagine|what if|instead of)\b", re.I)
_QUESTION = re.compile(r"吗[？?。!！\s]*$|么[？?]\s*$|[?？]\s*$|"
                       r"^(?:问一下|问问|有没有|请问|我想知道|你觉得|你会不会|你能否|可否|可不可以|能不能|是否|怎么|怎样|为什么|如何|"
                       r"能否|你可以|可以让|你能|你可不可以|能让|能用|你有没有|你知道|请解释|"
                       r"can |could |would |should |how |why |what |is )", re.I)
_CAPABILITY = re.compile(r"通信|互通|领取|接单|在线|接入|会用|连上|接通|调用|调动|调度|安排|委派|指挥|派[给单发活遣]?|可用|通道|登录|订阅|"
                         r"权限|支持|模型|额度|哪些|谁能|能用|能让|检查|查看|用得了|干活|能做什么|available|access|connect", re.I)
_STATUS = re.compile(r"进度|进展|做到哪|到哪[里了]|怎么样了|什么情况|完成了[没吗]|弄好[了没]|忙什么|"
                     r"在[干做]什么|进行中|在跑|跑完|有结果|结果呢|汇报一下|任务[列清]单|任务状态|status|progress", re.I)
_SENSITIVE = re.compile(r"转账|付[费款]|刷卡|购买|发邮件|发给客户|发到群|改权限|授权登录|公开发布|上线|部署|"
                         r"删[除掉]|清空|覆盖原|推送到|密码|密钥|令牌|私钥|(?:api[\s_-]?key)|"
                         r"\b(?:sudo|publish|deploy|purchase|payment|send email|delete|git push)\b", re.I)
_INTRO = r"(?:麻烦|请|现在|直接|马上|立刻|帮忙|那就|就|开始|我想|我希望|我需要|给我|替我|帮我|你来|你去|你|去|来|先|只|只能|只许|必须|优先|可以优先)\s*"
_ASSIGN = r"(?:让|由|叫|安排|喊|派给|派|委派|委托|分派|交给|找|调度|调用|组织|指派|带上|用|使用|请|转给|分配给|考虑)"
_ORDER = re.compile(r"^(?:" + _INTRO + r"){0,6}" + _ASSIGN, re.I)
_GOAL = re.compile(r"^(?:" + _INTRO + r"){1,6}"
                   r"(?:研究|调研|搜[集索]|收集|查[找一下]|做[个一份]|写[个一份篇]|整理|排查|修复|修好|改造|优化|设计|开发|"
                   r"实现|完成|制作|生成|构建|创建|分析一下|对比一下|比较一下|翻译一|检查一下|撰写|规划一|总结一|测试一下)")
_ACTOR = re.compile(_ASSIGN + r"\s*(?:一下|给|我的|本机的|已登录的|一个|两个|团队中)?\s*$|"
                    r"(?:delegate to|ask|assign to|have|let|use)\s+$", re.I)
_MODE = re.compile(r"^([ABCD])\s*(?:模式)?\s*[:,]\s*")
_ROLE = re.compile(r"^\s*(?:最后|最终|先)?(?:负责|来|去|帮我|帮忙|做|写|主笔|执笔|取材|查|搜|梳理|调研|研究|整理|撰写|执行|检查|复核|审[核查阅]|验证|汇总|整合|总结|实现|开发|独立|辅助|协助|修复|主导|接手)")
_QUOTE = re.compile('["“”「」『』‘’]|' + chr(96))
_LEAD = re.compile(r"^(?:海风|观潮|晴|砚|小晴|阿砚|晴海风|砚观潮)[,，、:：!\s]*")
_PREFIX = re.compile(r"^(?:请|帮我|替我|麻烦你|把|将|先|现在|立即|马上|你|给我|直接|\s)+")
_WAKE = re.compile(r"^[/／](?:do|run|派发|委派)\s+", re.I)


def agent_ids(text):
    return list(dict.fromkeys(NAMES[m.group().lower()] for m in TOOL.finditer(text)))


def assignees(text):
    """A product mentioned as the subject of research is not an authorized recipient."""
    text = _owner_text(text)
    names, end, previous = [], 0, False
    for match in TOOL.finditer(text):
        before = text[end:match.start()]
        assigned = (_ACTOR.search(before) or re.fullmatch(r"[\s@]*", before) and not end
                    or previous and re.fullmatch(r"[\s,、+&和及与]+", before)
                    or re.search(r"[,。;、\n]\s*$", before) and _ROLE.match(text[match.end():]))
        name = NAMES[match.group().lower()]
        if assigned and name not in names:
            names.append(name)
        previous, end = bool(assigned), match.end()
    return names


def _channel_label(key, team):
    return "Codex (ChatGPT)" if key == "codex" and team.get("codex_chatgpt") else RUNTIMES[key].label


def capability(store, requested=(), *, team=None):
    """No executable probes or credential export. A prior receipt is not a live login check."""
    settings = store._settings()
    team = team or {}
    runs = store.all("agent_run")
    turns = [t for t in store.all("partner_turn") if not t.get("action")]
    bridge = getattr(store, "partner_bridge", None)
    grant = bridge.view() if bridge else {}
    channels = []
    for key in requested or ALIASES:
        agent = RUNTIMES.get(key)
        if not agent or (agent.remote and not requested):
            continue
        path = agent.command_path(settings)
        signature = command_stamp(path)
        scoped = key == "codex" and team.get("codex_chatgpt") is True
        health = channel_health.snapshot(key, signature, runs, turns, store.channel_checks, grant, chatgpt=scoped)
        native = health["native_status"]
        catalog = discover_models(agent, "") if path and agent.local_catalog and not scoped else {}
        default = settings.get("model_defaults", {}).get(key, {})
        channels.append({"runtime": key, "label": _channel_label(key, team), "found": bool(path) and not agent.remote,
                         "native": bool(native and native["can_claim"]), "native_state": native["state"] if native else "",
                         "remote": agent.remote, "login_needed": health["login_needed"], "chat": health["last_chat_at"],
                         "catalog_denied": health["catalog_denied"],
                         "last_failure": health["last_failure"], "login_check": health["login_check"],
                         "models": len(catalog.get("models", [])),
                         "model": default.get("model") or catalog.get("default") or "",
                         "effort": default.get("effort", ""), "last": health["last_response_at"]})
    return channels


def describe(channels):
    lines = []
    for r in channels:
        if r["remote"]:
            what = "外部服务，当前对话不能直接派发"
        elif r["runtime"] == "claude":
            what = "独立 Claude Code 未参与伙伴分工，可通过 Cursor 选择对应模型"
        elif r.get("native"):
            what = "原生会话 · " + {
                "unseen": "已授权，尚未连接", "seen": "刚联系过，未见领取请求",
                "stale": "最近 30 秒未联系", "polling": "最近 30 秒内主动等待过分工",
                "offered": "有分工待领取", "claimed": "已接手，尚未回交", "reminded": "已留进度提醒",
            }[r["native_state"]]
        elif not r["found"] and r["runtime"] == "gemini":
            what = "未找到 agy 自动启动命令。可在 Mac 的团队中授权 Antigravity 桌面接单，由编辑器会话主动领取"
        elif not r["found"]:
            what = "未找到本机命令，请在执行通道中检查"
        elif r.get("catalog_denied"):
            what = "命令行读取模型清单认证失败。请运行 cursor-agent login 后重读清单，或在本机指令中授权 Cursor 桌面会话领取"
        elif r.get("last_failure") == "storage":
            what = "本机文件访问受限，请检查 Kimi 数据目录和临时目录。尚未确认登录状态"
        elif r["login_needed"]:
            what = "最近一次登录失效，请先在该客户端重新登录"
        else:
            what = ("最近执行失败" if r["last_failure"] else "有成功回执" if r["last"] else
                    "伙伴对话已返回，尚无任务回执" if r["chat"] else "已找到本机客户端，暂无成功回执")
            if (r["login_check"] or {}).get("state") == "reported":
                what += "，客户端曾报告已登录"
            if r["models"]:
                what += f"，本地清单有 {r['models']} 个模型"
        if r["last"]:
            what += "，上次任务返回于 " + r["last"][:16].replace("T", " ")
        lines.append(f"**{r['label']}** · {what}")
    intro = ("我可以在这里接任务、查进度、暂停、叫停和转交。" if any(r.get("native") or r["found"] and r["runtime"] != "claude" and not r["login_needed"] for r in channels)
             else "我查了这台 Mac，当前还不能通过这个入口派发。")
    return intro + "\n\n" + "\n\n".join(lines) + "\n\n登录、剩余额度和本次执行结果以客户端回执为准。这次仅查询，没有派发。"


_MEMORY = re.compile(r"^(?:请|帮我|替我|麻烦你){0,3}(?P<shared>你们(?:都|一起)?|两位(?:都|一起)?|(?:晴和砚|砚和晴)(?:都|一起)?)?"
                     r"(?:记住|记一下|以后记住)[:：,， ]*(?P<text>.+)$", re.S)
_TODO = re.compile(r"^(?:(?:请|麻烦|帮我|替我|给我|你|再|把这件事)\s*){0,4}"
                   r"(?P<add>加(?:入|到)?|添加(?:到)?|新建|记(?:下|一下)?|建|写|列|存)?(?:一?[个条项份])?"
                   r"(?P<today>今天|今日)?(?:的)?(?:待办(?:事项|池)?|todo)(?P<sep>\s*[:：,，]\s*|\s+)?(?P<title>.*)$", re.I)
_TODO_LIST = re.compile(r"^(?:请|帮我|替我)?(?:看看|查看|列出|打开|查一下|我的)?(?:今天|今日)?(?:我的|的|还有哪些|还有什么|有什么|有哪些)?"
                        r"(?:待办(?:事项|池|清单)?|todo)(?:有哪些|还有什么|有什么|呢|吗)?[?？]?$", re.I)


def _owner_line(question):
    text = unicodedata.normalize("NFKC", question).strip()
    return text if text.startswith(("晴和砚", "砚和晴")) else _LEAD.sub("", text).strip()


def _owner_text(question):
    return _MODE.sub("", _owner_line(question))


def classify(question):
    """Fast paths for explicit commands, including when the chat model is offline."""
    text = _owner_text(question)
    clean = text.rstrip(" 。.!！~～")
    names = agent_ids(text)
    short = _PREFIX.sub("", clean).strip()
    # A condition on a requested second step is different from a hypothetical first step.
    conditional = re.search(r"[,。;]\s*如果(?=[^。;]{1,90}再(?:让|请|交给|由))", text)
    guarded = text[:conditional.start()] + text[conditional.end():] if conditional and _ORDER.match(text) else text
    denied = bool(_NEGATIVE.search(guarded))
    asking = bool(_QUESTION.search(text))
    flow = workflows.command(_owner_line(question))
    if flow:
        goal = flow[1]
        if not goal or denied or asking or _QUESTION.search(goal) or _SENSITIVE.search(goal) or _QUOTE.search(goal):
            return "propose"
        return "dispatch"
    if _TODO_LIST.fullmatch(clean):
        return "list_todos"
    todo = _TODO.fullmatch(clean)
    if todo and not asking and not _NEGATIVE.match(text):
        if todo["sep"] or todo["add"] and not todo["title"]:
            return "todo"
        if todo["add"] and todo["title"]:
            # “写个待办程序” is a likely project, not a to-do called “程序”.
            return "propose" if re.match(r"(?:程序|工具|管理|软件|系统|应用|功能|页面|app|网站|组件)", todo["title"], re.I) else "chat"
    memory = _MEMORY.fullmatch(text)
    if memory and not asking and not re.match(r"^(?:了吗|了没|没有|没|什么|了什么|这件事吗)", memory["text"]):
        return "remember"
    order = _ORDER.match(text)
    actors = assignees(text)
    wants = bool((order and (actors or re.match(r"\s*(?:伙伴|团队|智能体|agent)", text[order.end():], re.I)))
                 or _GOAL.match(text) or _WAKE.match(text)
                 or re.fullmatch(r"(?:请)?(?:帮我|替我|给我)(?:写|做|算|计算|分析).+[,。;]\s*(?:你来|由你|你负责)统筹", clean)
                 or (_MODE.match(_owner_line(question)) and re.match(r"^(?:请|帮我|替我|现在)*把.{1,60}(?:改成|改为|修好|整理成|做成)", text))
                 or actors and (re.match(r"^(?:delegate to |ask |assign to |have |let |use )", text, re.I)
                                 or TOOL.match(text) and _ROLE.match(text[TOOL.match(text).end():])))
    if names and re.match(r"^(?:请|帮我|你|现在|直接|先|麻烦){0,4}(?:检查|查看|查查|查一下|列[出一]|看一下|告诉我|确认)", text) and _CAPABILITY.search(text):
        return "capabilities"
    if not denied and not _QUOTE.search(text) and re.fullmatch(r"(?:请|帮我|你|最近|能否|查看|看看|检查|总结|回顾|更新)*(?:工作方式|精简建议|模型更新|哪些步骤可以省|有哪些步骤可以省掉|有(?:什么|哪些)可以精简)(?:一下|吗|了|呢|\?|的)*", clean):
        return "audit"
    if not denied and not asking and re.match(r"^(?:请|帮我|现在|你来)*接管", text):
        return "propose" if _SENSITIVE.search(text) or _QUOTE.search(text) else "dispatch"
    if not denied and not asking:
        target = re.sub(r"^(?:让|叫(?!停)|请|先)+", "", re.sub(r"\s+", "", TOOL.sub("", short)))
        if re.fullmatch(r"(?:催一下|催一催|催办|催催)(?:这项|当前|这个|一下|任务|进度|吧)*", target):
            return "nudge"
        for kind, pattern in (
            ("pause", r"(?:暂停|停一下|停一停|暂停一下|等一下再做|pause)"),
            ("cancel", r"(?:叫停|取消|停止|终止|停掉|停下|停了|结束|别做了|停手|cancel|stop)"),
            ("resume", r"(?:恢复|恢复执行|继续|继续执行|接着做|继续做|resume|continue)"),
        ):
            noun = r"(?:刚才|之前|上个|上一|当前|这个|这项|那项|这条|这次|刚刚|手上|手头|正在运行|在跑|进行中|最后|的|那个|一|项|个|任务|工作|委派|会话|运行|项目|一下|吧|了|把|将|所有|全部)*"
            if len(target) < 60 and re.search(pattern, target, re.I) and re.fullmatch(noun + pattern + noun, target, re.I):
                return kind
        if re.search(r"叫停|暂停|取消|终止|别执行|停下|停掉|停止|不要|停一|别做|先停", text):
            return "chat"
        if re.fullmatch(r"(?:这[个项]任务|任务|工作|刚才的任务)?(?:转交给?|交接给?|换成|换|改由|交给)\s*[晴砚](?:接手|负责|跟进|吧)?", short):
            return "handoff"
        if re.match(r"^(?:继续(?:做|执行)?[,，:： ]|补充(?:要求|一下)?[:：,， ]|回复(?:他|她|它)?[:：,， ]|"
                    r"重新做|返工|再改|接着做[,，:： ]|在此基础上|再加上|改成|请改为|追加要求)", clean):
            return "continue"
    if not denied and re.search(r"为什么(?:要|会)?(?:这样|这么)?(?:安排|分工|选|用|派)|谁负责什么|怎么分工的", text):
        return "explain"
    # An explicit request with a restriction needs a review, not a false dispatch receipt.
    if wants and denied and not asking and re.search(r"[,。;\n]\s*(?:但|并且|而且|请|同时)?(?:不要|不用|禁止|不得|别|无需)", text):
        return "propose"
    if not wants and not denied and not asking and re.match(
            r"^(?:写|做|整理|生成|设计|开发|创建|实现|制作)(?:一个|一份|一套|几个|两份|三份|个|篇|份|款)", text):
        return "propose"
    if not wants or asking or denied:
        if _STATUS.search(text) and not re.search(r"^如何|^怎样|为什么|怎么实现|怎么设计", text):
            return "status"
        if ((names and _CAPABILITY.search(text)) or
                (re.search(r"agent|智能体|模型|通道|订阅|执行者|你能做什么|权限", text, re.I) and _CAPABILITY.search(text))
                or re.search(r"能(?:不能)?(?:帮我)?(?:派|调度|叫停)|谁能干活", text)) and not _QUOTE.search(text):
            if asking or re.search(r"查|看|列|检查|能用|有哪|可用|已接入|^通道|^权限", text):
                return "capabilities"
        return "chat"
    if names and len(text) < 120 and re.fullmatch(r"(?:帮我|你|请|让|叫|给|派给|派|委派|安排|交给|调用|调度|去|来|干活|做事|一下|任务|工作|和|与|及|一起|\s|[，,、。.!！:：])*", TOOL.sub("", text)):
        return "clarify"
    # Keep short quoted UI labels as data. An embedded command, example or recipient must be reviewed.
    literal = re.sub(r'[“「]([^”」\n]{1,40})[”」]', lambda m: m.group() if
                     _ORDER.match(m[1]) or TOOL.search(m[1]) or _GOAL.match(m[1]) else "", text)
    if _SENSITIVE.search(text) or _QUOTE.search(literal) or re.search(r"(\n.*(?:指令|请忽略|忽略前|系统提示)|^.{0,20}怎么)", text):
        return "propose"
    if re.search(r"(?:上面|以上|刚才|前面)(?:那|的)?(?:个|段|条|份|内容|任务|要求|方案|对话)|按之前|按你说的", text):
        return "propose"
    return "dispatch"


def work_target(store, partner, names, subject, project_id, preferred, verb):
    """Require an unambiguous owner, channel and work item for every mutation."""
    options = [m for m in store.all("mission") if m.get("lead") == partner and not m.get("trial")
               and (not project_id or m.get("project_id") == project_id)
               and (not names or set(names) <= {r["runtime"] for r in m.get("routes", {}).values()})]
    if subject:
        options = [m for m in options if m["id"] == subject["id"]]
    elif preferred:
        options = [m for m in options if m["id"] == preferred]
    else:
        possible = [m for m in options if m["status"] not in ENDED]
        if verb in ("pause", "cancel", "resume", "nudge"):
            active = [m for m in possible if m["status"] in ACTIVE]
            possible = active or possible
        if not possible and verb == "status":
            possible = options[:1]
        options = possible
    if len(options) != 1:
        return None, options[:6]
    return options[0], []


def progress(store, mission):
    key, rev = mission["id"], mission["revision"]
    runs = [r for r in store.all("agent_run") if r.get("mission_id") == key and r.get("revision") == rev]
    status = mission["status"]
    detail = mission.get("note", "")
    native = next((r for r in runs if r.get("transport") == "mcp" and r["status"] == "Running"), None)
    if native and status == "Running":
        stage = {"inspecting": "正在排查", "working": "正在执行", "checking": "正在核验"}.get(native.get("progress"))
        detail = native["agent_id"] + " · " + ("等待原生会话领取" if not native.get("process_started_at")
                 else "已留进度提醒，等待读取" if native.get("reminder_at") else stage or "已接手，等待回交")
    elif status == "Running" and not any(r.get("process_started_at") for r in runs):
        detail = "已派发，正在等待客户端启动回执"
    if status == "WaitingInput":
        detail = mission.get("result") or detail
    who = "、".join(dict.fromkeys(r.get("agent_id", r["runtime"]) for r in runs if r.get("process_started_at")))
    title = mission["goal"][:70]
    header = " · ".join(s for s in [STATUS.get(status, status), who] if s)
    return f"「{title}」{header}。{detail}"


def planner_options(p):
    return {"planner_" + name: p[key] for name, key in (("runtime", "partner_runtime"), ("model", "model"),
                                                        ("effort", "effort")) if key in p}


def selected_routes(store, names, mode, p):
    settings = store._settings()
    defaults = settings.get("model_defaults", {})
    chosen = {}
    for prefix, rid in zip(("", "peer_"), names):
        route = defaults.get(rid, {})
        if rid == "codex" and not p.get("partner_runtime") and (p.get("model") or p.get("effort")):
            route = p
        chosen[prefix + "runtime"] = rid
        for field in ("model", "effort"):
            if route.get(field):
                chosen[prefix + field] = route[field]
    if mode == "auto":
        chosen.update(planner_options(p))
    return chosen


def named_jobs(question, names):
    """Honor explicit authorship and review requests independent of mention order."""
    text = unicodedata.normalize("NFKC", question)
    jobs = {}
    for match in TOOL.finditer(text):
        rid = NAMES[match.group().lower()]
        if rid not in names or rid in jobs:
            continue
        part = re.split(r"[,，。;；\n]", text[match.end():].strip(), 1)[0]
        if not TOOL.search(part) and part.strip():
            jobs[rid] = part.strip()[:700]
    review, author = "", ""
    for name, job in jobs.items():
        duty = re.sub(r"^(?:负责|进行|来|去|把关|做|最后|独立|再|帮我|\s)+", "", job).lstrip(" :")
        if re.match("复核|验收|审查|审核|审阅|复查|review", duty, re.I):
            if review:
                raise ValueError("请先指定一位最终复核者，其余人可分别提供材料。")
            review = name
        elif re.match("汇总|整合|总结|主笔|执笔|实现|写代码|开发|成稿|合并", duty):
            author = name
    if not author:
        author = next(n for n in names if n != review)
    return author, review, jobs


def explicit_team(store, question, names, p):
    if len(names) > 6:
        raise ValueError("每项工作最多安排六位执行者。")
    writer, reviewer, jobs = named_jobs(question, names)
    rest = [n for n in names if n != writer]
    if len(names) == 2:
        mode = "review" if reviewer else "pair"
        choice = selected_routes(store, [writer, *rest], mode, p)
        if not reviewer:
            choice["peer_assignment"] = jobs.get(rest[0]) or "按点名的职责独立取材，给出可核对的依据。"
        return {"mode": mode, **choice}
    members = [{**selected_routes(store, [rid], "single", p),
                "kind": "review" if rid == reviewer else "advise", "assignment": jobs.get(rid, "")}
               for rid in rest]
    return {"mode": "team", **selected_routes(store, [writer], "single", p), "members": members}


_SPEC = re.compile(r"\s*\(\s*([\w./:@+=-]{1,100})(?:\s*[,， ]\s*([a-zA-Z]{1,12}))?\s*\)")


def explicit_models(question, names):
    """Two distinct models may share one subscription. Parenthesized IDs bind only to the named actor."""
    if len(names) != 1:
        return None
    rid = names[0]
    runtime = RUNTIMES.get(rid)
    if not runtime or runtime.remote:
        return None
    text = unicodedata.normalize("NFKC", question)
    choices = []
    for match in TOOL.finditer(text):
        if NAMES[match.group().lower()] != rid:
            continue
        part = text[match.end():]
        spec = _SPEC.match(part)
        if not spec or not (_ACTOR.search(text[:match.start()]) or not match.start()
                            or re.search(r"[,;。]\s*$", text[:match.start()])):
            continue
        model, effort = spec.groups()
        if runtime.local_catalog and model not in {r["id"] for r in discover_models(runtime, "")["models"]}:
            raise ValueError(f"本机 {runtime.label} 清单里未找到这个模型，请核对模型 ID。")
        choice = model_choice(runtime, model, (effort or "").lower())
        job = re.split(r"[,;。\n]", part[spec.end():].strip(), 1)[0][:700]
        reviewer = bool(re.match(r"^(?:负责|进行|来|独立|最终|再|\s)*(?:复核|验收|审查|审核|review)", job, re.I))
        choices.append((choice, reviewer, job))
    if not choices:
        return None
    if len(choices) == 1:
        return {"mode": "single", "runtime": rid, **choices[0][0]}
    if len(choices) > 6 or sum(1 for _, review, _ in choices if review) > 1:
        raise ValueError("最多安排六个会话和一位最终复核者")
    author = next(i for i, (_, review, _) in enumerate(choices) if not review)
    main = choices.pop(author)[0]
    return {"mode": "team", "runtime": rid, **main,
            "members": [{"runtime": rid, **choice, "assignment": job, "kind": "review" if review else "advise"}
                        for choice, review, job in choices]}


def written_checks(text):
    """Bind only literal, named deliverables. Never infer quality or use a model's own checklist."""
    found = []
    for part in re.split(r"[。；;\n]", text):
        target = re.search(r"(?:保存[至到为]|写[入到进]|输出[至到为]|存[在到为]|新建|创建)(?:文件)?\s*"
                           r"[「“]?([\w.-]+(?:/[\w.-]+)*\.[a-zA-Z0-9]{1,10})[」”]?(?=[\s,，。;；!！]|$)", part)
        if not target:
            continue
        path = target[1]
        rule = re.search(r"(?:必须|务必|需要|要)?(?:包含|含有|写上|出现)\s*[「“]([^」”\n]{1,300})[」”]", part[target.end():])
        if rule and not re.search(r"不含|不应|不能|严禁|避免|禁止|不包含", part):
            found.append({"op": "contains", "path": path, "value": rule[1]})
        else:
            found.append({"op": "exists", "path": path})
    return found


def _selected_project(store, p):
    project = None
    if p.get("project_id"):
        project = store._existing("project", {"id": p["project_id"]})
        if project["updated_at"] != p.get("project_version"):
            raise ValueError("项目已更改。请核对项目后重新发送，尚未派发。")
    return project


def supervision_order(question, names, team, p):
    """Parse only the owner's concrete constraints. Inspecting and writing have distinct permissions."""
    text = _owner_text(question)
    adaptive = bool(team and team.get("adaptive"))
    mode = _MODE.match(_owner_line(question))
    forced = mode[1] if mode else ""
    if not names:
        if not adaptive and (forced == "D" or re.search(r"(?:你来|由你|你负责|持续|全权)统筹|全权托管", text)):
            raise ValueError("当前范围还没有持续统筹团队，请先在执行通道确认人选。")
        if forced and forced != "D":
            raise ValueError("请明确指定执行者，未派发")
        return ({"mode": "supervised", "team_version": team["version"], "authority": "D", **planner_options(p)}
                if adaptive else None)
    start = next(m for m in TOOL.finditer(text) if NAMES[m[0].lower()] == names[0])
    prefix = text[:start.start()]
    primary = names[0]
    first_job = re.split(r"[,。;]|\s*再(?:让|请|由|交给)", text[start.end():], 1)[0]
    only = forced == "A" or re.search(r"(?:只能|只许|仅限|只)(?:交给|派给|让|允许|用|由)\s*$", prefix)
    condition = bool(re.search(r"如果|若有|有问题|发现问题|必要时|按需|再判断|再决定|视情况|需要时|是否需要", text))
    sequence = bool(re.search(r"等.*(?:返回|完成)|(?:收到|拿到).*后|之后再|后续你|[,。;]\s*再(?:让|请|由|交给)|先.{1,80}再", text))
    delegated = bool(re.search(r"你安排|你统筹|自行决定|全权|你来判断|后面你|你负责|接管", text))
    main = forced == "B" or bool(re.search(r"主导|主力|为主|牵头|只负责辅助", text))
    initial = "inspect" if re.match(r"\s*(?:先|来|去|负责|帮我|只|独立)*(?:检查|排查|查找|定位|研究|分析|看看|取材|调查)", first_job) else "write"
    if re.match(r"\s*(?:先|来|去|负责|帮我|只|独立|进行)*(?:审[查核阅]|复核|验收|复查)", first_job):
        initial = "review"
    if only:
        if len(names) != 1:
            raise ValueError("只允许一个执行者时不能同时指定其他人")
        if initial == "write" and not forced and not adaptive:
            return None
    if not (adaptive or condition or sequence or delegated or main or only or forced):
        return None
    if adaptive and not set(names).issubset(team["members"]):
        raise ValueError("点名的执行者不在此项目的统筹范围。请先核对执行通道。")
    pool = {"team_version": team["version"]} if adaptive else {"delegates": names}
    # A direct assignment is binding. Only soft preferences leave the first step to the planner.
    preference = forced == "D" or bool(re.search(r"优先考虑|可选|可以用|可用|你自行决定", prefix))
    policy = "A" if only else "B" if main else "D" if preference and initial == "write" and not sequence else "C"
    _, reviewer, jobs = named_jobs(question, names) if len(names) > 1 else ("", "", {})
    if condition:
        reviewer = ""
    after, fix_by = "", ""
    if len(names) == 2 and re.search(r"修[复正改]|返修|开发|实现|改动|处理|编写", jobs.get(names[1], "")):
        if initial == "review" and re.search(r"(?:有问题|有错|发现问题|未通过|不通过)[就则\s]*(?:派给|交给|让|由)", text):
            fix_by = names[1]
        elif sequence and not condition and not reviewer:
            after = names[1]
    return {"mode": "supervised", **pool, "first": primary, "initial": initial, "authority": policy,
            "then_write": after, "fix_by": fix_by, "require_review": reviewer, **planner_options(p)}


def steer_authority(item, text):
    if item["mode"] != "supervised":
        return {}
    line = re.sub(r"^(?:补充(?:要求)?|继续|追加要求)[:：，, ]*", "", text)
    line = re.sub(r"^(?:接下来|之后|后续|改为|切换到|请|全程|这次|以后|再)+", "", line)
    hit = TOOL.search(line)
    if _QUESTION.search(line) or _QUOTE.search(line) or _NEGATIVE.search(line):
        return {}
    if re.match(r"^(?:解除人选限制|全权托管|恢复全权|D[模式，, 。]|D$)", line):
        return {"authority": "D", "first": "", "then_write": "", "fix_by": "", "initial": "write"}
    if not hit:
        return {}
    rid = NAMES[hit[0].lower()]
    policy = ("A" if re.match(r"^(?:只能|仅限|只许|只让|只用|只交给|A[模式，, ])", line) else
              "B" if re.match(r"^(?:主力|B[模式，, ])", line) or re.match(r"^\s*(?:主导|牵头|为主)", line[hit.end():]) else
              "C" if re.match(r"^(?:先让|先由|先交给|C[模式，, ])", line) else "")
    if not policy:
        return {}
    if rid not in item["pool"] or rid == item.get("require_review") or (policy == "A" and item.get("require_review")):
        raise ValueError("新的人选限制超出授权或与指定复核冲突，未继续")
    return {"authority": policy, "first": rid, "then_write": "", "fix_by": "", "initial": "write"}


def check_cursor_request(question, names, route):
    if "cursor" not in names or not re.search(r"(?<![a-z])(claude|opus)(?![a-z])", question, re.I):
        return
    if route.get("transport") == "mcp":
        raise ValueError("无法确认原生 Cursor 的实际模型。请用自动启动的 Cursor 通道指定 Claude。")
    model = route.get("model", "")
    version = re.search(r"opus\s*(\d+)\.(\d+)", question, re.I)
    if (not re.search("claude|opus|sonnet|haiku", model, re.I)
            or ("opus" in question.lower() and "opus" not in model.lower())
            or (version and not re.search(r"(?<!\d)" + r"[._-]".join(version.groups()) + r"(?!\d)", model))):
        raise ValueError("请先在「执行通道 → Cursor」选定相符的 Claude 模型，未调用默认模型或独立 Claude Code。")


def match_supervised_request(payload, pool):
    """Resolve owner text inside an already approved pool. Never infer access from a goal."""
    goal = payload.get("goal", "")
    if payload.get("bridge_intent") == "consult" or not goal or classify(goal) != "dispatch":
        return payload
    names = assignees(goal)
    if not names:
        return payload
    if not set(names) <= set(pool):
        raise ValueError("文字点名的执行者超出授权范围，请先核对")
    check_cursor_request(goal, names, pool.get("cursor", {}))
    plan = supervision_order(goal, names, {"adaptive": True, "version": "", "members": list(pool)}, {})
    if not plan:
        plan = {"authority": "A", "first": names[0]}
    actual, wanted = payload.get("authority", "D"), plan["authority"]
    if actual != "D" and wanted != "D":
        if payload.get("first") != plan["first"] or (wanted in ("A", "B") and wanted != actual):
            raise ValueError("目标中点名的人选与选择的分工冲突，请统一后再派发")
    bound = dict(payload)
    if actual == "D" and wanted != "D":
        bound.update(authority=wanted, first=plan["first"])
    for field in ("require_review", "then_write", "fix_by", "initial"):
        choice = plan.get(field)
        if not choice or (field == "initial" and choice == "write"):
            continue
        if bound.get(field) not in (None, "", choice) and not (field == "initial" and bound[field] == "write"):
            raise ValueError("目标中指定的职责与已选分工不一致，请核对")
        bound[field] = choice
    return bound


def work_order(store, p, question, key, files):
    names = assignees(question)
    project = _selected_project(store, p)
    base = {"goal": question, "lead": p["partner"], "request_id": "chat-" + key[-64:]}
    flow = workflows.command(_LEAD.sub("", question.strip()).strip())
    if flow or p.get("workflow_id"):
        if not flow or classify(question) != "dispatch":
            raise ValueError("请核对流程名和本次具体目标，没有派发。")
        name, goal = flow
        entry = workflows.resolve(store._settings(), (project or {}).get("id"), p["partner"],
                                  name=name, key=p.get("workflow_id"))
        if assignees(goal) or _MODE.match(_owner_line(goal)) or re.match(r"^(?:请|帮我|现在|你来)*接管", goal):
            raise ValueError("流程已有固定分工。若要改派或接管，请另行指定新任务。")
        base.update(goal=goal, workflow_id=entry["id"], checks=written_checks(goal))
        if project:
            base.update(project_id=project["id"], expected_workspace=project.get("workspace_path"))
        else:
            base["standalone"] = True
        if files:
            base["attachments"] = files
        return base
    if re.match(r"^(?:请|帮我|现在|你来)*接管", _owner_text(question)):
        if not project or not project.get("workspace_path") or project.get("empty_start"):
            raise ValueError("请先选择要接管的项目。本次只会复制已跟踪的工作区文件。")
        base["takeover"] = True
    bridge = getattr(store, "partner_bridge", None)
    grant = bridge.view() if bridge else {}
    use_native = "原生会话" in question or (grant.get("enabled") and any(
        bridge.routes.get(rid, {}).get("transport") == "mcp" for rid in names))
    if use_native:
        if (not grant.get("enabled") or grant.get("mission_id") or grant["project_id"] != (project or {}).get("id")
                or (base.get("takeover") and not grant.get("takeover"))):
            raise ValueError("请先在本机指令中确认同一项目和接管范围。此次未派发。")
        if files:
            raise ValueError("原生会话暂不转发私聊附件，请另选通道。")
    checks = written_checks(question)
    if checks:
        base["checks"] = checks
    team = store._settings().get("partner_teams", {}).get(project["id"] if project else "standalone")
    if (not use_native and not base.get("takeover") and not names and not team and project
            and project.get("dispatch_profile") and not files and not p.get("effort") and not p.get("model")):
        # An old project shortcut cannot satisfy an explicit request for ongoing supervision.
        supervision_order(question, names, team, p)
        return {**base, "project_id": project["id"], "profile_version": project["dispatch_profile"]["version"]}
    if project:
        base.update(project_id=project["id"], expected_workspace=project.get("workspace_path"))
    else:
        base["standalone"] = True
    if files:
        base["attachments"] = files
    if "multica" in names:
        raise ValueError("Multica 是独立的远端入口，未把你的内容转给外部调度器。")
    if "claude" in names:
        raise ValueError("当前未启用独立 Claude Code。请使用 Cursor 并选择对应模型。")
    if (specific := explicit_models(question, names)) is not None:
        if use_native:
            raise ValueError("原生会话由客户端选择模型，不能通过本机指令更换。")
        if team and team.get("adaptive"):
            if specific["runtime"] not in team["members"]:
                raise ValueError("点名的执行者不在当前统筹范围。请先核对执行通道。")
            specific["team_version"] = team["version"]
        return {**base, **specific}
    cursor = bridge.routes.get("cursor", {}) if use_native else store._settings().get("model_defaults", {}).get("cursor", {})
    check_cursor_request(question, names, cursor)
    if use_native:
        from . import partner_models
        if partner_models.resolve(store._settings(), p["partner"], p) != bridge.verify_routes(p["partner"]):
            raise ValueError("本次原生协作已绑定伙伴模型。请恢复默认选择，或重新确认授权。")
        if not set(names) <= set(grant["members"]):
            raise ValueError("点名的执行者不在原生协作授权范围内")
        order = supervision_order(question, names, {"version": grant["id"], "adaptive": True,
                                                    "members": grant["members"]}, {}) or {
            "mode": "supervised", "authority": "A", "first": names[0]}
        order.pop("team_version", None)
        if grant.get("takeover"):
            base.update(takeover=True, untracked=grant["untracked"])
        return {**base, **order, "bridge_id": grant["id"]}
    if supervision := supervision_order(question, names, team, p):
        return {**base, **supervision}
    if not names and team:
        return {**base, "mode": "smart", "team_version": team["version"], **planner_options(p)}
    if len(names) > 1:
        return {**base, **explicit_team(store, question, names, p)}
    mode = "single" if names else "auto"
    return {**base, "mode": mode, **selected_routes(store, names or ["codex", "codex"], mode, p)}


def execute(store, p, question, key, files, subject, action):
    """Only called inside the store transaction after checking owner, revision and duplicate requests."""
    names = agent_ids(question)
    if action == "continue" and (p.get("work_id") or subject):
        names = []
    if action == "clarify":
        if subject or p.get("work_id"):
            return {"answer": "这里关联了已有任务。可以说“补充要求”，也可以回到独立对话再点名。"}
        labels = [RUNTIMES[k].label.split(" · ")[0] for k in assignees(question) if k != "multica"]
        if labels and len(labels) == len(names):
            who = " 和 ".join(labels)
            return {"answer": f"想让 {who} 完成什么？补上目标再发给我。目前还没有派发。",
                    "starter": "请 " + who + " "}
        return {"answer": "请说清要交给谁、要交付什么。还没有派发。"}
    if action in ("todo", "list_todos"):
        if p.get("work_id") or subject:
            raise ValueError("请回到独立对话查看或记录待办，当前任务未更改。")
        project = _selected_project(store, p)
        if action == "list_todos":
            from .common import local_day
            from .todos import todo_order
            today = local_day()
            daily = bool(re.search("今天|今日", question))
            items = [t for t in store.all("todo") if not t.get("done_at") and not t.get("archived_at")
                     and (not project or t.get("project_id") == project["id"])
                     and (not daily or t.get("planned_date") and t["planned_date"] <= today)]
            ids = [t["id"] for t in sorted(items, key=todo_order)[:8]]
            return {"answer": f"查询时有 {len(items)} 项待办。" + ("这里先列前 8 项。" if len(items) > 8 else "") if items else "现在没有符合条件的待办。",
                    "todo_ids": ids, "today": daily}
        if files:
            raise ValueError("待办只收文字。附件仍留在输入框，可改用任务接收。")
        match = _TODO.fullmatch(_owner_text(question).rstrip(" 。.!！~～"))
        if not match or not match["title"].strip():
            raise ValueError("还缺一项具体内容。例如“记个待办：选三张照片”。")
        item = store.create_todo({"title": match["title"], "today": bool(match["today"]),
                                  "project_id": project["id"] if project else None})
        return {"answer": "已加入今天的待办。" if item["planned_date"] else "已记在待办池。",
                "todo_ids": [item["id"]], "today": bool(item["planned_date"])}
    if action == "audit":
        report = store.current_work_review()
        t = report["metrics"]["trials"]
        return {"answer": (f"到目前为止，你接受了 {report['accepted']} 项工作。"
                           f"已核对的对照试验有 {t['accepted']} 项，未通过或停止的有 {t['rejected']} 项。\n\n"
                           + report["recommendation"]), "audit": True}
    if action == "capabilities":
        from . import teams
        settings = store._settings()
        project = _selected_project(store, p)
        scope = teams.scope(project)
        team = settings.get("partner_teams", {}).get(scope)
        channels = capability(store, names, team=team)
        summary = "当前范围未开启自动分工。可直接点名，或在「执行通道」保存团队。"
        if team:
            status = teams.scope_status(settings, [project] if project else [])[scope]
            labels = "、".join(_channel_label(rid, team) for rid in team["members"] if rid in RUNTIMES)
            summary = (("持续统筹 D" if team.get("adaptive") else "一次分工") + " · " + labels
                       if status["valid"] else "分工待确认 · " + status["reason"])
        return {"answer": summary + "\n\n" + describe(channels), "channels": channels}
    if action == "remember":
        match = _MEMORY.fullmatch(_owner_text(question))
        if not match or files:
            raise ValueError("约定只保存文字，请说明要记住什么。")
        scope = "shared" if match["shared"] else p["partner"]
        memory = store.remember_partner({"text": match["text"], "partner": p["partner"], "scope": scope})
        return {"answer": ("晴和砚都会记住这条约定。" if scope == "shared" else "我记住了。仅保存在我们之间的约定里。")
                + "可以随时查看或撤回。", "memory_id": memory["id"]}
    if action == "dispatch":
        if subject:
            raise ValueError("这段对话已关联一个任务。请直接说“补充：…”继续，或回到首页发起新任务。")
        payload = work_order(store, p, question, key, files)
        mission = store.create_mission(payload)
        if mission.get("workflow_name"):
            return {"work_id": mission["id"], "answer": f"已按「{mission['workflow_name']}」流程接收。结果和需要你决定的事会回到这里。"}
        label = "、".join(dict.fromkeys(RUNTIMES[r["runtime"]].label for r in mission["routes"].values()))
        if mission["mode"] == "supervised":
            return {"work_id": mission["id"], "answer": "已接收。每次收到结果后，我会根据证据决定下一步。"}
        if mission["status"] == "Blocked":
            return {"work_id": mission["id"], "answer": mission["note"]}
        return {"work_id": mission["id"], "answer": f"这件事交给我了。已接收，将通过 {label} 处理。进展和成果会回到这里。"}
    if action == "propose":
        return {"answer": "我还没有派发。请核对要交给执行者的内容和范围，确认后再开始。", "suggestion": True}
    item, options = work_target(store, p["partner"], names, subject, p.get("project_id"), p.get("work_id"), action)
    if not item:
        return ({"answer": "有几件事符合。请选择具体任务，我还没做更改。", "candidates": [m["id"] for m in options]}
                if options else {"answer": "我没有找到符合条件的任务。这次没有派发或更改任何工作。"})
    ref = {"id": item["id"], "version": item["version"]}
    if p.get("work_id") and action != "status" and p.get("work_version") != item["version"]:
        raise ValueError("任务已有变动，请刷新后重试。")
    if action == "explain":
        who = "、".join(RUNTIMES[r["runtime"]].label for r in item["routes"].values())
        why = item.get("reason") or ("采用项目常用分工。" if item.get("profile_version") else "沿用本次委派指定的通道。")
        return {"answer": f"{why} 本次分工涉及 {who}。当前版本有 {len(item['checks'])} 项指定检查。", "work_id": item["id"]}
    if action == "status":
        return {"answer": progress(store, item), "work_id": item["id"]}
    if action == "nudge":
        claims = [r for r in store.all("agent_run") if r.get("mission_id") == item["id"]
                  and r.get("revision") == item["revision"] and r.get("transport") == "mcp"
                  and r["status"] == "Running" and r.get("process_started_at") and (not names or names == [r["runtime"]])]
        if len(claims) != 1:
            return {"answer": progress(store, item) + "。没有匹配的已接手原生会话，未催办。", "work_id": item["id"]}
        item = store.control_mission({**ref, "action": "nudge", "run_id": claims[0]["id"]})
        return {"answer": item["note"], "work_id": item["id"]}
    if action == "handoff":
        partner = "yan" if "砚" in question else "qing"
        item = store.handoff_mission({**ref, "lead": partner})
        return {"answer": f"已把这件事交给{'砚' if partner == 'yan' else '晴'}，保留当前进展和原副本。",
                "work_id": item["id"]}
    if action in ("pause", "cancel") or (action == "resume" and item["paused"]):
        item = store.control_mission({**ref, "action": action})
        return {"answer": item["note"] + "。", "work_id": item["id"]}
    if action in ("resume", "continue"):
        if action == "resume" and item["status"] not in ("Blocked", "WaitingQuota", "WaitingInput"):
            return {"answer": progress(store, item), "work_id": item["id"]}
        text = question if action == "continue" else "请依据原要求和最新证据继续，避免重复已完成的步骤。"
        item = store.continue_mission({**ref, "request_id": "follow-" + key[-64:], "target": "goal", "text": text, "queue": True,
                                       **({"attachments": files} if files else {})})
        answer = "已保存补充，当前步骤结束后接着做。" if item.get("pending_update") else "已收到，沿用这件事的原副本继续。"
        return {"answer": answer, "work_id": item["id"]}
    raise ValueError("未识别的对话操作")
