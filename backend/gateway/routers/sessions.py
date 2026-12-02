"""Session, run, timeline and SSE routes."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from backend.smartmicro.agent.tools.summary import parameter_details, safe
from backend.smartmicro.domain.session.runtime import Message
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import digest

from ..deps import ContainerDep
from ..schemas.sessions import ActiveCourse, NewSession

router = APIRouter()


@router.post("/api/sessions")
async def new_session(args: NewSession, container: ContainerDep):
    store = container.store
    courses = container.courses
    if args.stageId:
        stage = courses.stage(args.stageId)
        # Restore the most recently associated conversation; do not copy SDK history.
        links = sorted(
            [
                r
                for r in store.list("course_link")
                if r["stageId"] == args.stageId and store.owned("session", r["sessionId"])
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
                    if store.owned("session", v["id"]) and args.stageId in v.get("linkedStageIds", [v.get("stageId")])
                ),
                None,
            )
        )
        if existing:
            return store.link_course(existing["id"], args.stageId, active=True)
        return store.session(stage.id)
    return store.session()


@router.patch("/api/sessions/{sid}/active-course")
async def active_course(sid: str, args: ActiveCourse, container: ContainerDep):
    container.store.require_session(sid)
    container.courses.stage(args.stageId)
    return container.store.link_course(sid, args.stageId, active=True)


@router.get("/api/sessions")
async def list_sessions(container: ContainerDep, q: str = ""):
    store = container.store
    summaries = []
    for session in store.list("session"):
        if not store.owned("session", session["id"]):
            continue
        first = next(
            (m for m in reversed(store.list("chat")) if m["sessionId"] == session["id"] and m["role"] == "user"), None
        )
        title = session.get("title") or (first["text"][:50] if first else "新对话")
        if q.casefold() in title.casefold():
            row = store.db.execute(
                "SELECT COALESCE(MAX(created),?) FROM events WHERE session=?", (session["createdAt"], session["id"])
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


@router.get("/api/sessions/{sid}/timeline")
async def timeline(sid: str, container: ContainerDep, before: int | None = None, limit: int = 50):
    container.store.get("session", sid)
    return container.store.timeline(sid, before, max(1, min(limit, 100)))


@router.get("/api/sessions/{sid}/tool-details")
async def tool_details(sid: str, nodeId: str, container: ContainerDep):
    store = container.store
    store.get("session", sid)
    row = store.db.execute("SELECT body FROM timeline WHERE session=? AND id=?", (sid, nodeId)).fetchone()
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


@router.get("/api/sessions/{sid}")
async def get_session(sid: str, container: ContainerDep):
    store = container.store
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


@router.post("/api/sessions/{sid}/messages")
async def message(sid: str, args: Message, container: ContainerDep):
    return await container.runtime.submit(sid, args)


@router.get("/api/sessions/{sid}/events")
async def events(sid: str, request: Request, container: ContainerDep, after: int = 0):
    store = container.store
    store.get("session", sid)
    try:
        cursor = max(after, int(request.headers.get("last-event-id", "0")))
    except ValueError:
        fail("EVENT_CURSOR", "事件序号无效")

    async def stream():
        nonlocal cursor
        while not await request.is_disconnected():
            entries = store.events(sid, cursor)
            for event in entries:
                cursor = event["seq"]
                yield f"id: {cursor}\ndata: " + json.dumps(event, ensure_ascii=False) + "\n\n"
            if not entries:
                yield ": heartbeat\n\n"
                await asyncio.sleep(0.15)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/api/runs/{run}/cancel")
async def cancel(run: str, container: ContainerDep):
    return await container.runtime.cancel(run)


__all__ = ["Message", "digest"]
