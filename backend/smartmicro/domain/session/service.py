"""Session queries and linking use cases.

Routers and middleware call this service instead of touching the store
directly. That keeps SQL and record kinds inside the domain/infra layer.
"""

from __future__ import annotations

import json

from backend.smartmicro.agent.tools.summary import parameter_details, safe
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.scope import Scope


class SessionService:
    def __init__(self, store, courses, scope: Scope | None = None):
        self.store = store
        self.courses = courses
        self.request_scope = scope or store.scope

    def require(self, sid: str) -> dict:
        return self.store.require_session(sid)

    def require_run(self, run_id: str) -> str:
        session_id = self.store.get("run", run_id)["sessionId"]
        self.store.require_session(session_id)
        return session_id

    def narration_job(self, job_id: str) -> dict:
        return self.store.get("narration_job", job_id)

    def create(self, stage_id: str | None = None) -> dict:
        store = self.store
        if not stage_id:
            return store.session()
        stage = self.courses.stage(stage_id)
        # Restore the most recently associated conversation; do not copy SDK history.
        links = sorted(
            [
                r
                for r in store.list("course_link")
                if r["stageId"] == stage_id and store.owned("session", r["sessionId"])
            ],
            key=lambda r: r["updatedAt"],
            reverse=True,
        )
        existing = (
            store.require_session(links[0]["sessionId"])
            if links
            else next(
                (
                    v
                    for v in store.list("session")
                    if store.owned("session", v["id"]) and stage_id in v.get("linkedStageIds", [v.get("stageId")])
                ),
                None,
            )
        )
        if existing:
            return store.link_course(existing["id"], stage_id, active=True)
        return store.session(stage.id)

    def activate_course(self, sid: str, stage_id: str) -> dict:
        self.store.require_session(sid)
        self.courses.stage(stage_id)
        return self.store.link_course(sid, stage_id, active=True)

    def list(self, q: str = "") -> list[dict]:
        store = self.store
        summaries = []
        for session in store.list("session"):
            if not store.owned("session", session["id"]):
                continue
            first = next(
                (m for m in reversed(store.list("chat")) if m["sessionId"] == session["id"] and m["role"] == "user"),
                None,
            )
            title = session.get("title") or (first["text"][:50] if first else "新对话")
            if q.casefold() not in title.casefold():
                continue
            row = store.db.execute(
                "SELECT COALESCE(MAX(created),?) FROM events WHERE session=?",
                (session["createdAt"], session["id"]),
            ).fetchone()
            summaries.append(
                {
                    "id": session["id"],
                    "stageId": session["stageId"],
                    "activeStageId": session.get("activeStageId"),
                    "linkedStageIds": session.get("linkedStageIds", []),
                    "title": title,
                    "state": session["state"],
                    "updatedAt": row[0],
                }
            )
        return sorted(summaries, key=lambda s: s["updatedAt"], reverse=True)

    def timeline(self, sid: str, before: int | None = None, limit: int = 50) -> dict:
        self.store.get("session", sid)
        return self.store.timeline(sid, before, max(1, min(limit, 100)))

    def tool_details(self, sid: str, node_id: str) -> dict:
        store = self.store
        store.get("session", sid)
        row = store.db.execute("SELECT body FROM timeline WHERE session=? AND id=?", (sid, node_id)).fetchone()
        if not row:
            raise KeyError("工具调用不存在")
        node = json.loads(row[0])
        if node["kind"] != "tool" or not node.get("runId") or not node.get("toolCallId"):
            fail("TOOL_DETAILS_UNAVAILABLE", "此记录没有工具调用详情")
        if node.get("source") == "pi":
            entry = store.find("pi_tool_detail", sid + ":" + node["runId"] + ":" + node["toolCallId"])
            return {
                "source": "pi",
                "parametersAvailable": bool(entry and entry["parametersComplete"]),
                "parametersComplete": bool(entry and entry["parametersComplete"]),
                "parameters": entry["parameters"] if entry else None,
                "available": bool(entry and entry["result"] is not None),
                "result": entry["result"] if entry else None,
            }
        result = store.cached_call(node["runId"], node["toolCallId"])
        return {
            **parameter_details(store, node),
            "source": "legacy",
            "available": result is not None,
            "result": safe(result) if result is not None else None,
        }

    def get(self, sid: str) -> dict:
        store = self.store
        session = store.get("session", sid)
        events = [
            {"seq": r[0], "kind": r[1], "data": json.loads(r[2]), "createdAt": r[3]}
            for r in store.db.execute(
                "SELECT seq,kind,body,created FROM (SELECT * FROM events WHERE session=? ORDER BY seq DESC LIMIT 100) ORDER BY seq",
                (sid,),
            )
        ]
        chat = sorted([m for m in store.list("chat") if m["sessionId"] == sid], key=lambda m: m["createdAt"])
        snapshot = store.db.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE session=?", (sid,)).fetchone()[0]
        return {**session, "events": events, "chat": chat, "snapshotSeq": snapshot}

    def events(self, sid: str, after: int = 0, limit: int = 500) -> list[dict]:
        return self.store.events(sid, after, limit)
