"""Session, run, timeline and SSE routes."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from backend.smartmicro.domain.session.runtime import Message
from backend.smartmicro.domain.shared.errors import fail

from ..deps import ContainerDep
from ..schemas.sessions import ActiveCourse, NewSession

router = APIRouter()


@router.post("/api/sessions")
async def new_session(args: NewSession, container: ContainerDep):
    return container.sessions.create(args.stageId)


@router.patch("/api/sessions/{sid}/active-course")
async def active_course(sid: str, args: ActiveCourse, container: ContainerDep):
    return container.sessions.activate_course(sid, args.stageId)


@router.get("/api/sessions")
async def list_sessions(container: ContainerDep, q: str = ""):
    return container.sessions.list(q)


@router.get("/api/sessions/{sid}/timeline")
async def timeline(sid: str, container: ContainerDep, before: int | None = None, limit: int = 50):
    return container.sessions.timeline(sid, before, limit)


@router.get("/api/sessions/{sid}/tool-details")
async def tool_details(sid: str, nodeId: str, container: ContainerDep):
    return container.sessions.tool_details(sid, nodeId)


@router.get("/api/sessions/{sid}")
async def get_session(sid: str, container: ContainerDep):
    return container.sessions.get(sid)


@router.post("/api/sessions/{sid}/messages")
async def message(sid: str, args: Message, container: ContainerDep):
    return await container.runtime.submit(sid, args)


@router.get("/api/sessions/{sid}/events")
async def events(sid: str, request: Request, container: ContainerDep, after: int = 0):
    container.sessions.require(sid)
    try:
        cursor = max(after, int(request.headers.get("last-event-id", "0")))
    except ValueError:
        fail("EVENT_CURSOR", "事件序号无效")

    async def stream():
        nonlocal cursor
        while not await request.is_disconnected():
            entries = container.sessions.events(sid, cursor)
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
