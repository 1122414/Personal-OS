"""One temporary grant, one goal and a single Store. Client labels are scoped to a trusted macOS account."""
from __future__ import annotations

import hmac
import os
import secrets
import tempfile
import time

from . import native_work, partner_models
from .command_bridge import CommandBridge, private_folder
from .common import identifier, stamp
from .mission_files import fingerprint, takeover_files
from .partner_mcp import CLIENTS, SOCKET, validate
from .partners import request_key
from .runtime import command_stamp
from .teams import MAX_MEMBERS, local_route

RID = {"codex": "codex", "cursor": "cursor", "antigravity": "gemini"}
DELIVERED = ("Ready", "NeedsReview", "Accepted")
RECENT_SECONDS = 30


def _members(value, valid):
    if (not isinstance(value, list) or not all(isinstance(x, str) and x in valid for x in value)
            or len(set(value)) != len(value)):
        raise ValueError("原生客户端或分工范围无效")
    return value


def route_for(rid, settings):
    if rid in ("multica", "claude") or not isinstance(rid, str):
        raise ValueError("请选择现有本机订阅。Claude 请在 Cursor 中选择。")
    pick = settings.get("model_defaults", {}).get(rid, {})
    return local_route(rid, pick.get("model"), settings, pick.get("effort"))


def make_keys(root, clients):
    folder = private_folder(root, create=True)
    keys = {}
    for client in clients:
        token = secrets.token_hex(32)
        with tempfile.NamedTemporaryFile(dir=folder, mode="w", delete=False) as handle:
            handle.write(token)
        os.replace(handle.name, folder / (client + ".key"))
        keys[client] = token
    return keys


class PartnerBridge(CommandBridge):
    def __init__(self, store):
        super().__init__(store)
        self.pending = {}
        self.keys = {}

    def close(self):
        super().close()
        self.keys.clear()
        self.pending.clear()

    def presence(self):
        now = time.monotonic()
        runs = {r["runtime"]: r for key in self.pending if (r := self.store.get("agent_run", key))
                and r["status"] == "Running"}
        rows = {}
        for client in self.grant["clients"]:
            run = runs.get(RID[client])
            activity = self.contacts.get(client, {})
            recent = now - activity.get("seen", -RECENT_SECONDS) < RECENT_SECONDS
            polling = now - activity.get("poll", -RECENT_SECONDS) < RECENT_SECONDS
            if run and run.get("process_started_at"):
                state = "reminded" if run.get("reminder_at") else "claimed"
            elif run:
                state = "offered"
            elif polling:
                state = "polling"
            else:
                state = "seen" if recent else "stale" if activity else "unseen"
            rows[client] = {"state": state, "recent": recent, "last_contact_at": activity.get("at"),
                            "last_return_at": activity.get("returned")}
        return rows

    def view(self):
        if self.server and time.time() >= self.grant["expires"]:
            self.close()
        view = super().view()
        if self.server:
            view["presence"] = rows = self.presence()
            view["connected"] = sorted(client for client, row in rows.items() if row["recent"])
            # A native request can complete without a running worker in either polling snapshot.
            changes = [(client, row["state"], row["recent"], row["last_return_at"]) for client, row in rows.items()]
            view["activity"] = fingerprint([view["id"], view["mission_id"], view["remaining"], changes])
        return view

    def configure(self, data):
        if data.get("enabled") is False:
            self.close()
            return self.view()
        if self.view()["enabled"] or data.get("enabled") is not True or data.get("confirmed") is not True:
            raise ValueError("请先结束上一次授权，再确认本次范围")
        clients = _members(data.get("clients"), CLIENTS)
        native = _members(data.get("native", []), clients)
        project = self.store._existing("project", {"id": data["project_id"]}) if data.get("project_id") else None
        source = self.store._project_source(project) if project else None
        if project and (not source or project["updated_at"] != data.get("project_version")):
            raise ValueError("项目或目录已变化，请重新核对")
        scope = takeover_files(data)
        if scope and not source:
            raise ValueError("接管修改需要指定项目")
        settings = self.store._settings()
        members = data.get("members")
        if not clients or not isinstance(members, list) or not all(isinstance(r, str) for r in members):
            raise ValueError("请选择发起客户端和可用通道")
        routes = {r: route_for(r, settings) for r in members}
        for client in native:
            rid = RID[client]
            routes[rid] = {"runtime": rid, "transport": "mcp", "model": "", "effort": "", "client": client}
        if not 1 <= len(routes) <= MAX_MEMBERS or len(routes) != len(members) + len(native):
            raise ValueError("请选择 1 到 6 个不同的执行通道，同一通道不能同时使用命令行和原生会话")
        leads = {}
        for who in ("qing", "yan"):
            try:
                choice = partner_models.resolve(settings, who, {})
                leads[who] = [choice, command_stamp(partner_models.command(self.store, choice))]
            except ValueError:
                continue
        if not leads:
            raise ValueError("晴和砚的通道均不可用，请先选择已接入的模型")
        keys = make_keys(self.store.path.parent, clients)
        self.keys, self.routes, self.source, self.leads = keys, routes, source, leads
        self.start_digest = None
        self.contacts = {}
        grant = {"id": identifier(), "project_id": (project or {}).get("id"),
                 "project_name": project["name"] if project else "不关联项目", "clients": clients,
                 "native": native, "members": list(routes), "leads": list(leads),
                 "expires": int(time.time()) + 3600, "mission_id": None, "remaining": 2, **scope}
        return self.listen(SOCKET, grant)

    def check(self, grant_id, mission_id=None):
        grant = self.grant
        if (not self.server or not grant or grant_id != grant["id"] or time.time() >= grant["expires"]
                or (mission_id and grant["mission_id"] != mission_id)):
            raise ValueError("本次原生协作已关闭、过期或不匹配，未继续派发")
        if grant["project_id"]:
            project = self.store.get("project", grant["project_id"])
            if self.store._project_source(project) != self.source:
                raise ValueError("项目范围已变更，原授权失效")
        return grant

    def verify_routes(self, lead):
        settings = self.store._settings()
        for rid, route in self.routes.items():
            if route.get("transport") != "mcp" and route_for(rid, settings) != route:
                raise ValueError("执行通道已变更，请在本机指令中重新确认")
        choice = partner_models.resolve(settings, lead, {})
        if self.leads.get(lead) != [choice, command_stamp(partner_models.command(self.store, choice))]:
            raise ValueError("负责人通道已变更或不可用，请在本机指令中重新确认")
        return choice

    def selection(self, payload, project_id, lead):
        grant = self.check(payload["bridge_id"])
        if grant["mission_id"] or payload.get("mode") != "supervised":
            raise ValueError("此授权仅接收一个新的统筹目标")
        consult = payload.get("bridge_intent") == "consult"
        if ((not consult and (project_id != grant["project_id"] or takeover_files(payload) != takeover_files(grant)))
                or (consult and project_id is not None)
                or payload.get("attachments") or payload.get("reference_ids")
                or payload.get("team_version") or payload.get("delegates")
                or any(k.startswith("planner_") for k in payload)):
            raise ValueError("项目、模型或材料不在原生协作授权范围内")
        self.verify_routes(lead)
        return self.routes

    def start(self, name, client, args):
        lead = "qing" if name == "ask_qing" else "yan"
        grant = self.grant
        request_key("native", args["request_id"])
        digest = fingerprint([name, client, args])
        if grant["mission_id"]:
            if self.start_digest != digest:
                raise ValueError("本次授权已经有目标，不能提交第二个")
            return self.status(self.store.get("mission", grant["mission_id"]), {})
        intent = args.get("intent", "delegate")
        first = args.get("first", "")
        policy = args.get("authority", "C" if first else "D")
        initial = {"help": "inspect", "review": "review"}.get(intent, "write")
        if intent in ("review", "help"):
            if not first or policy != "C" or (intent == "review" and first == RID[client]):
                raise ValueError("审核或排查请用 C 指定首步，提交方不能独立审核自己的成果")
        if "fix_by" in args and intent != "review":
            raise ValueError("按反例指定返修人只能用于先审核的任务")
        if intent == "consult" and set(args) - {"goal", "intent", "request_id"}:
            raise ValueError("咨询只接收文字，不能附带分工")
        payload = {"request_id": "native-" + digest, "goal": args["goal"], "mode": "supervised", "lead": lead,
                   "first": first, "authority": policy, "initial": initial, "require_review": args.get("reviewer", ""),
                   "fix_by": args.get("fix_by", ""),
                   "bridge_id": grant["id"], "bridge_origin": client, "bridge_intent": intent}
        if intent != "consult" and grant["project_id"]:
            payload.update(project_id=grant["project_id"], **takeover_files(grant))
        else:
            payload["standalone"] = True
        if self.store.get("mission", request_key("mission", payload["request_id"])):
            raise ValueError("请求编号曾用于之前的授权，请先在工作台核对原目标")
        item = self.store.action("create_mission", payload)
        self.start_digest = digest
        return self.status(item, {})

    def status(self, item, args):
        result = {k: item[k] for k in ("id", "status", "lead", "revision", "version", "calls", "repairs")}
        delivery = item["status"] in DELIVERED
        result["waiting"] = item["status"] in ("Preparing", "Planning", "Running", "Verifying")
        result["history"] = [{k: j.get(k) for k in ("action", "channel", "verdict", "run_id")}
                             for j in item["journal"][-8:]]
        for run_id in self.pending:
            run = self.store.get("agent_run", run_id)
            if run and run["status"] == "Running" and run["mission_id"] == item["id"]:
                result["current"] = {"channel": run["runtime"], "claimed": bool(run.get("process_started_at")),
                                     "progress": run.get("progress"), "reminded": bool(run.get("reminder_at"))}
                break
        if item["status"] in ("WaitingQuota", "Blocked", "Paused"):
            result["note"] = {"Blocked": "请在工作台核对受阻原因，勿重复提交。",
                              "Paused": "目标已暂停。", "WaitingQuota": "客户端额度不足，未切换计费方式。"}[item["status"]]
            if item["status"] == "Blocked" and item.get("journal"):
                # Never export raw exception strings, paths or worker logs to the submitting client.
                run = self.store.get("agent_run", item["journal"][-1].get("run_id", "")) or {}
                result["note"] = {"login": "指定通道登录已失效，请在客户端恢复登录后继续。",
                                  **native_work.EXPIRED,
                                  "incomplete": "未取得完整回执，请在工作台核对副本。",
                                  "model": "实际模型与指定模型不一致，未采用结果。"}.get(run.get("failure_reason"), result["note"])
        if delivery and not self.store._delivery_intact(item):
            raise ValueError("交付已经变化，不返回过期内容")
        if delivery or item["status"] == "WaitingInput":
            offset = args.get("offset", 0)
            result.update(result=item["result"][offset:offset + native_work.PAGE],
                          next=offset + native_work.PAGE if offset + native_work.PAGE < len(item["result"]) else None)
        if delivery:
            evidence = item["evidence"]
            result.update(digest=evidence["digest"], verdict=evidence["verdict"],
                          review=evidence.get("review"), changes=evidence["changes"][:16])
        return result

    def handle(self, request):
        if not isinstance(request, dict) or not self.grant or self.store._stopping:
            raise ValueError("本机入口未启用")
        client, token, ttl = (request.get(k) for k in ("client", "key", "expires"))
        if (set(request) != {"client", "key", "expires", "op", "args"} or type(ttl) is not int
                or not time.time() < ttl <= time.time() + 60 or not isinstance(client, str) or client not in self.keys
                or not isinstance(token, str) or not hmac.compare_digest(self.keys[client], token)):
            raise ValueError("本次授权已失效或不包含此客户端")
        grant = self.check(self.grant["id"])
        name, args = request["op"], request["args"]
        validate(name, args)
        contact = self.contacts.setdefault(client, {})
        contact.update(seen=time.monotonic(), at=stamp())
        item = self.store.get("mission", grant["mission_id"]) if grant["mission_id"] else None
        if name == "partner_status":
            return {"enabled": True, "client": client, "channels": grant["members"], "leads": grant["leads"],
                    "can_claim": client in grant["native"], "expires": grant["expires"],
                    "work_state": self.presence()[client]["state"],
                    "project_bound": bool(grant["project_id"]), "takeover": grant.get("takeover", False),
                    "id": item["id"] if item and item.get("bridge_origin") == client else None}
        if name in ("ask_qing", "ask_yan"):
            return self.start(name, client, args)
        if name in ("claim_work", "read_work", "return_work"):
            if client not in grant["native"]:
                raise ValueError("未授权此原生会话领取工作")
            response = native_work.handle_work(self, item, RID[client], name, args)
            if name == "claim_work" and response.get("waiting"):
                contact["poll"] = time.monotonic()
            elif name == "claim_work":
                contact.pop("poll", None)
            elif name == "return_work" and not response.get("repeated"):
                contact["returned"] = stamp()
            return response
        if (not item or item.get("bridge_origin") != client or item.get("bridge_id") != grant["id"]
                or item["id"] != args["id"]):
            raise ValueError("只允许发起客户端查询本次目标")
        if name == "mission_status":
            return self.status(item, args)
        if name == "read_delivery":
            if item["status"] not in DELIVERED or not self.store._delivery_intact(item):
                raise ValueError("当前还没有可核对的交付")
            return native_work.read_copy(self.store._candidate(item), item["evidence"]["digest"], args)
        if name == "follow_up":
            if item.get("bridge_intent") == "consult":
                raise ValueError("本次是一次性文字咨询")
            self.verify_routes(item["lead"])
            key = request_key("continue", args["request_id"])
            receipt = self.store.get("mission_receipt", key)
            if receipt and receipt["mission_id"] != item["id"]:
                raise ValueError("请求编号冲突")
            if not receipt and grant["remaining"] <= 0:
                raise ValueError("本次补充次数已用完")
            item = self.store.action("continue_mission", {**args, "queue": True})
            if not receipt:
                grant["remaining"] -= 1
            return self.status(item, args)
        raise ValueError("没有授权此操作")
