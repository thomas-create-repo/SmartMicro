"""Checkpointed director/actor graph. Browser effects never count as success on send."""

import asyncio
import re

from langgraph.types import Command

from backend.smartmicro.domain.course.models import Teacher
from backend.smartmicro.domain.shared.errors import DomainError, fail
from backend.smartmicro.domain.shared.model import uid

from .common import RoundState


class ClassroomCommandsMixin:
    async def command(self, cid, args):
        await self.initialize()
        async with self.locks.setdefault(cid, asyncio.Lock()):
            session = self.rooms.get(cid, live=args.kind not in ("stop", "pause"))
            if args.kind == "navigate" or (args.kind == "stop" and args.confirmEnd):
                self.rooms.require_exit_confirmation(session, args)
            if args.cursor is not None and args.kind in ("continue", "start", "resume_interaction"):
                cursor = self.rooms.cursor(session, args.cursor)
                if cursor["sceneId"] != session["cursor"]["sceneId"]:
                    fail("CLASSROOM_PAGE", "恢复前不能改变当前页面")
                session = self.rooms.update(cid, cursor=cursor)
            if args.kind in ("question", "join"):
                text, initiator = args.text.strip(), ""
                if args.kind == "join":
                    marker = (session.get("pending") or {}).get("marker")
                    if not marker or marker["id"] != args.markerId or args.markerId in session["consumedDiscussions"]:
                        fail("CLASSROOM_MARKER", "讨论点已处理或不在当前页")
                    text = marker["topic"] + "\n" + marker["prompt"]
                    initiator = marker["initiatorId"]
                if not text:
                    fail("CLASSROOM_INPUT", "请输入问题")
                if args.cursor is None:
                    fail("CLASSROOM_CURSOR", "提问前须确认暂停播放现场")
                cursor = self.rooms.cursor(session, args.cursor)
                if cursor["playing"]:
                    fail("CLASSROOM_CURSOR", "讲课尚未暂停")
                if cursor["sceneId"] != session["cursor"]["sceneId"]:
                    fail("CLASSROOM_PAGE", "提问或参与讨论不能改变当前页面，请先切页")
                if args.kind == "question" and re.fullmatch(
                    r"(明白了[，, ]*)?(继续讲课|继续上课|回到讲课)[。！! ]*", text
                ):
                    session = self.rooms.update(cid, cursor=cursor)
                    return await self.continue_lecture(cid, session)
                await self.cancel(cid)
                round_id, generation = uid("round"), session["generation"] + 1
                self.rooms.update(cid, roundId=round_id, generation=generation)
                did = session.get("activeDialogueId")
                if args.kind == "join" and did:
                    self.rooms.set_dialogue_status(cid, "completed", "new_discussion", source="classroom_player")
                    did = None
                if not did:
                    did = self.rooms.begin_dialogue(cid, text, "discussion" if args.kind == "join" else "qa")["id"]
                else:
                    self.rooms.set_dialogue_status(cid, "active", source="classroom_player")
                changes = {
                    "generation": generation,
                    "roundId": round_id,
                    "state": "running",
                    "cursor": cursor,
                    "pending": None,
                    "error": None,
                    "lastObservation": None,
                    "returnCursor": session["returnCursor"] or cursor,
                }
                if args.kind == "join":
                    changes["consumedDiscussions"] = {**session["consumedDiscussions"], args.markerId: "joined"}
                self.rooms.update(cid, **changes)
                self.rooms.emit(
                    cid, "user_message", {"text": text}, source="classroom_player", messageId=args.requestId
                )
                state = RoundState(
                    classroomId=cid,
                    dialogueId=did,
                    sceneId=cursor["sceneId"],
                    roundId=round_id,
                    generation=generation,
                    question=text,
                    initiator=initiator,
                    actor="",
                    count=0,
                    toolCount=0,
                    modelCount=0,
                    spent=0,
                    messages=[],
                    result={},
                    callIndex=0,
                    chunks=[],
                    chunkIndex=0,
                    pendingId="",
                    messageId="",
                    history=[],
                    waitReason="",
                    endReason="",
                )
                snapshot = await self.graph.aget_state(self.graph_config(cid))
                if snapshot.next == ("wait_user",) and snapshot.values.get("dialogueId", did) == did:
                    value = Command(resume={"kind": "question", "state": state})
                elif snapshot.next:
                    await self.graph.aupdate_state(self.graph_config(cid), state, as_node="wait_user")
                    value = None
                else:
                    # New input state restarts START without rewriting old paid intent.
                    value = state
                self.tasks[cid] = asyncio.create_task(self.drive(cid, value))
            elif args.kind == "continue":
                return await self.continue_lecture(cid, session)
            elif args.kind == "skip":
                marker = (session.get("pending") or {}).get("marker")
                if not marker or marker["id"] != args.markerId:
                    fail("CLASSROOM_MARKER", "没有对应待参与讨论")
                cursor = dict(session["cursor"], phase="after", playing=False)
                self.rooms.update(
                    cid,
                    state="lecture",
                    generation=session["generation"] + 1,
                    pending=None,
                    cursor=cursor,
                    consumedDiscussions={**session["consumedDiscussions"], args.markerId: "skipped"},
                )
            elif args.kind in ("pause", "stop", "navigate"):
                # Validate before cancelling; malformed navigation has no side effects.
                cursor = self.rooms.cursor(session, args.cursor) if args.cursor else session["cursor"]
                if args.kind == "navigate" and not args.cursor:
                    fail("CLASSROOM_CURSOR", "切页必须提交新页稳定位置")
                await self.cancel(cid)
                if args.kind == "navigate" or (args.kind == "stop" and args.confirmEnd):
                    self.rooms.set_dialogue_status(cid, "completed", "user_" + args.kind, source="classroom_player")
                elif session.get("activeDialogueId"):
                    self.rooms.set_dialogue_status(cid, "interrupted", "user_" + args.kind, source="classroom_player")
                self.rooms.update(
                    cid,
                    generation=session["generation"] + 1,
                    state="paused",
                    cursor=cursor,
                    returnCursor=None if args.kind == "navigate" else session["returnCursor"],
                    pending=None,
                    lastObservation=None if args.kind == "navigate" else session.get("lastObservation"),
                )
                if args.kind == "stop":
                    self.store.db.execute("DELETE FROM records WHERE kind='learning_control' AND id=?", (cid,))
            elif args.kind == "start":
                if session["returnCursor"] or session.get("pending"):
                    fail("CLASSROOM_WAITING", "请先恢复互动或继续讲课")
                self.rooms.update(cid, state="lecture", error=None)
            elif args.kind == "resume_interaction":
                if self.tasks.get(cid) and not self.tasks[cid].done():
                    fail("RUN_ACTIVE", "课堂正在生成")
                pending = session.get("pending")
                if pending and pending.get("operationId"):
                    op = self.store.get("learning_op", pending["operationId"])
                    if op["state"] == "pending":
                        if op["kind"] == "tool":
                            snapshot = await self.graph.aget_state(self.graph_config(cid))
                            frozen = dict(snapshot.values)
                            try:
                                if not frozen.get("result") or frozen.get("callIndex", -1) not in range(
                                    len(frozen["result"].get("calls", []))
                                ):
                                    fail("CLASSROOM_TOOL_POLICY", "缺少原工具检查点，不能安全续接")
                                call = frozen["result"]["calls"][frozen["callIndex"]]
                                binding = self.authorize_effect(frozen, call, op)
                            except (DomainError, ValueError) as exc:
                                self.rooms.update(cid, state="interrupted", error=self.config.redact(str(exc)))
                                self.rooms.set_dialogue_status(cid, "interrupted", "execution_error")
                                raise
                            pending = {**pending, "parameters": {**call["parameters"], "sceneId": binding["sceneId"]}}
                        if op["kind"] in ("tool", "restore"):
                            op["deliveryInstanceId"] = session["cursor"]["instanceId"]
                            self.store.put("learning_op", op["id"], op)
                            pending = {**pending, "instanceId": op["deliveryInstanceId"]}
                        snapshot = await self.graph.aget_state(self.graph_config(cid))
                        if op["kind"] != "restore" and snapshot.next not in (("wait_tool",), ("wait_audio",)):
                            self.rooms.update(cid, state="running", error=None, pending=pending)
                            self.tasks[cid] = asyncio.create_task(self.drive(cid, None))
                        else:
                            self.rooms.update(
                                cid,
                                state="waiting_audio" if op["kind"] == "audio" else "waiting_tool",
                                error=None,
                                pending=pending,
                            )
                    elif op["state"] == "completed":
                        snapshot = await self.graph.aget_state(self.graph_config(cid))
                        if op["kind"] != "restore" and snapshot.next not in (("wait_tool",), ("wait_audio",)):
                            self.rooms.update(cid, state="running", error=None)
                            self.tasks[cid] = asyncio.create_task(self.drive(cid, None))
                        else:
                            return await self.receipt(cid, op["id"])
                    else:
                        fail("CLASSROOM_UNCERTAIN", "操作失败或结果未知，请明确重试语音、追问或继续讲课")
                else:
                    snapshot = await self.graph.aget_state(self.graph_config(cid))
                    if snapshot.next and snapshot.next != ("wait_user",):
                        self.rooms.update(cid, state="running", error=None)
                        self.tasks[cid] = asyncio.create_task(self.drive(cid, None))
                    else:
                        self.rooms.update(cid, state="waiting_user", error=None)
            elif args.kind in ("text_only", "retry_audio"):
                return await self.audio_choice(cid, session, args.kind)
            else:
                fail("CLASSROOM_INPUT", "未知课堂命令")
            self.rooms.emit(cid, "state", {"state": self.rooms.get(cid)["state"]}, source="classroom_player")
            return self.rooms.get(cid)

    async def continue_lecture(self, cid, session):
        if not session["returnCursor"]:
            fail("CLASSROOM_CURSOR", "没有待恢复的讲课位置")
        await self.cancel(cid)
        self.rooms.set_dialogue_status(cid, "completed", "user_continue", source="classroom_player")
        generation = session["generation"] + 1
        self.rooms.update(cid, generation=generation)
        cursor = session["returnCursor"]
        op = self.rooms.operation(
            cid,
            "restore:" + str(generation),
            "restore",
            {"sceneId": cursor["sceneId"], "instanceId": session["cursor"]["instanceId"], "cursor": cursor},
        )
        return self.rooms.update(
            cid, state="waiting_tool", pending={"kind": "restore", "operationId": op["id"], **op["arguments"]}
        )

    async def audio_choice(self, cid, session, kind):
        pending = session.get("pending")
        if not pending or pending.get("kind") != "audio":
            fail("CLASSROOM_AUDIO", "当前没有待处理语音")
        op = self.store.get("learning_op", pending["operationId"])
        if kind == "text_only":
            self.rooms.finish_op(op, "completed", {"status": "text_only", "result": {}})
            self.rooms.emit(cid, "text_only", {"operationId": op["id"]}, source="classroom_player")
            return await self.receipt(cid, op["id"])
        if pending.get("audioId"):
            self.rooms.finish_op(op, "pending")
            return self.rooms.update(cid, state="waiting_audio", error=None)
        # Retry runs outside the command lock so stop/new question can cancel it.
        self.rooms.update(cid, state="waiting_audio", error=None)
        self.tasks[cid] = asyncio.create_task(self.retry_audio(cid, session, pending, op))
        return self.rooms.get(cid)

    async def retry_audio(self, cid, session, pending, op):
        # Explicit user retry: a new operation and force flag, never automatic paid replay.
        role = next(r for r in session["roles"] if r["id"] == pending["speakerId"])
        retry = self.rooms.operation(cid, uid("retry"), "tts", pending)
        self.rooms.finish_op(retry, "running")
        try:
            async with asyncio.timeout(self.config.classroom_provider_timeout_seconds):
                media = await self.rooms.providers.tts(
                    session["stageId"],
                    pending["text"],
                    Teacher(model=role["model"], voice=role["voice"]),
                    pending["signature"],
                    force=True,
                )
            self.rooms.finish_op(retry, "completed", media)
            self.rooms.reference_media(cid, media["id"])
        except BaseException as exc:
            self.rooms.finish_op(retry, "unknown", {"error": self.config.redact(str(exc))})
            if isinstance(exc, asyncio.CancelledError):
                raise
            if self.rooms.get(cid)["generation"] == session["generation"]:
                self.rooms.update(cid, state="audio_error", error=self.config.redact(str(exc)))
            return
        if self.rooms.get(cid)["generation"] != session["generation"]:
            return
        self.rooms.finish_op(op, "pending")
        self.rooms.update(
            cid,
            state="waiting_audio",
            error=None,
            pending={**pending, "audioId": media["id"], "duration": media["duration"]},
        )
