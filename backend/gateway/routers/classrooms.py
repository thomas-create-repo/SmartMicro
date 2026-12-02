"""Classroom, dialogue and SSE routes."""

from __future__ import annotations

import asyncio
import json

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from backend.smartmicro.domain.classroom.models import ClassroomAck, ClassroomCommand, ClassroomProgress, NewClassroom
from backend.smartmicro.domain.shared.errors import DomainError, fail

from ..deps import ContainerDep

router = APIRouter()


@router.post("/api/classrooms")
async def new_classroom(args: NewClassroom, container: ContainerDep):
    return container.classrooms.create(args)


@router.get("/api/classrooms/{cid}")
async def classroom_snapshot(cid: str, container: ContainerDep):
    try:
        return container.classrooms.get(cid, live=True)
    except DomainError as exc:
        if exc.code == "REVISION_CONFLICT":
            return container.classrooms.get(cid)
        raise


@router.post("/api/classrooms/{cid}/commands")
async def classroom_command(cid: str, args: ClassroomCommand, container: ContainerDep):
    return await container.classrooms.command(cid, args)


@router.post("/api/classrooms/{cid}/progress")
async def classroom_progress(cid: str, args: ClassroomProgress, container: ContainerDep):
    return container.classrooms.progress(cid, args)


@router.post("/api/classrooms/{cid}/ack")
async def classroom_ack(cid: str, args: ClassroomAck, container: ContainerDep):
    return await container.classrooms.ack(cid, args)


@router.get("/api/classrooms/{cid}/history")
async def classroom_history(cid: str, container: ContainerDep, after: int = 0, limit: int = 200):
    return container.classrooms.events(cid, after, limit)


@router.get("/api/classrooms/{cid}/tool-details")
async def classroom_tool_details(cid: str, callId: str, roundId: str, container: ContainerDep):
    container.classrooms.get(cid)
    store = container.store
    result = {}
    for row in store.db.execute("SELECT body FROM learning_events WHERE classroom=? ORDER BY seq", (cid,)):
        event = json.loads(row["body"])
        if event.get("toolCallId") == callId and event.get("roundId") == roundId:
            if event["kind"] == "tool_start":
                result["parameters"] = event["data"]["parameters"]
            if event["kind"] == "tool_end":
                result["result"] = event["data"]["result"]
    return result


@router.get("/api/courses/{stageId}/classroom-dialogues")
async def course_dialogues(
    stageId: str,
    container: ContainerDep,
    cursor: str | None = None,
    limit: int = 50,
):
    return container.classrooms.list_dialogues(stageId, cursor, limit)


@router.get("/api/classroom-dialogues/{did}/history")
async def dialogue_history(did: str, container: ContainerDep, after: int = 0, limit: int = 200):
    return container.classrooms.dialogue_events(did, after, limit)


@router.get("/api/classroom-dialogues/{did}/tool-details")
async def dialogue_tool_details(did: str, callId: str, roundId: str, container: ContainerDep):
    return container.classrooms.dialogue_tool_details(did, roundId, callId)


@router.get("/api/classrooms/{cid}/events")
async def classroom_events(cid: str, request: Request, container: ContainerDep, afterSeq: int = 0):
    container.classrooms.get(cid)
    try:
        cursor = max(afterSeq, int(request.headers.get("last-event-id", "0")))
    except ValueError:
        fail("EVENT_CURSOR", "课堂事件游标无效")

    async def stream():
        nonlocal cursor
        while not await request.is_disconnected():
            entries = container.classrooms.events(cid, cursor)
            for event in entries:
                cursor = event["seq"]
                yield f"id: {cursor}\ndata: " + json.dumps(event, ensure_ascii=False) + "\n\n"
            if not entries:
                yield ": heartbeat\n\n"
                await asyncio.sleep(0.2)

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
