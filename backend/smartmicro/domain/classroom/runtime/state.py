"""Checkpointed director/actor graph. Browser effects never count as success on send."""

import asyncio
import json
import time

from langgraph.config import get_stream_writer

from backend.smartmicro.domain.shared.errors import DomainError, fail

from .common import event_identity


class ClassroomStateMixin:
    def active(self, state):
        session = self.rooms.get(state["classroomId"], live=True)
        if session["generation"] != state["generation"] or session["roundId"] != state["roundId"]:
            fail("CLASSROOM_STALE", "旧课堂轮次已撤销")
        did = state.get("dialogueId") or session.get("activeDialogueId")
        if did != session.get("activeDialogueId"):
            fail("CLASSROOM_STALE", "旧互动会话已结束")
        state["dialogueId"] = did
        if not state.get("sceneId"):
            state["sceneId"] = session["cursor"]["sceneId"]
        if state["sceneId"] != session["cursor"]["sceneId"]:
            fail("CLASSROOM_STALE", "旧页面已撤销")
        event_identity.set(
            {
                "classroomId": session["id"],
                "dialogueId": did,
                "roundId": state["roundId"],
                "generation": state["generation"],
                "sceneId": state["sceneId"],
            }
        )
        return session

    async def paid(self, state, key, kind, arguments, callback):
        self.active(state)
        op = self.rooms.operation(state["classroomId"], state["roundId"] + ":" + key, kind, arguments)
        if op["state"] == "completed":
            return op["result"], 0
        if op["state"] != "pending":
            fail("CLASSROOM_UNCERTAIN", "该操作中断或结果未知，不能自动重复请求；请停止后明确重试")
        self.rooms.finish_op(op, "running")
        started = time.monotonic()
        try:
            async with asyncio.timeout(self.config.classroom_provider_timeout_seconds):
                result = await callback()
            self.active(state)
            self.rooms.finish_op(op, "completed", result)
            return result, time.monotonic() - started
        except BaseException as exc:
            uncertain = isinstance(exc, (asyncio.CancelledError, TimeoutError)) or (
                isinstance(exc, DomainError)
                and exc.code in ("MEDIA_UNCERTAIN", "PROVIDER_NETWORK", "CLASSROOM_MODEL_NETWORK")
            )
            self.rooms.finish_op(
                op, "unknown" if uncertain else "failed", {"error": self.config.redact(str(exc)) or type(exc).__name__}
            )
            raise

    def write(self, kind, data=None, **identity):
        frozen = event_identity.get() or {}
        get_stream_writer()({"kind": kind, "data": data or {}, **frozen, **identity})

    def bounded_history(self, cid):
        room = self.rooms.get(cid)
        did = room.get("activeDialogueId")
        if not did:
            return []
        dialogue = self.rooms.dialogue(did)
        # Filter final messages BEFORE pagination; token deltas cannot evict speech.
        rows = self.store.db.execute(
            "SELECT body FROM learning_events WHERE dialogue=? AND classroom=? AND json_extract(body,'$.kind') IN ('user_message','message_end') ORDER BY seq DESC",
            (did, cid),
        )
        budget = self.config.classroom_context_tokens // 3
        recent, size, older = [], 0, []
        for row in rows:
            event = json.loads(row["body"])
            text = event["data"].get("text")
            if not text:
                continue
            content = f"[{event.get('speakerId') or '用户'}] {text}"
            length = len(content.encode("utf-8")) // 2 + 1
            if size + length <= budget // 2 and not older:
                recent.insert(0, {"role": "user", "content": content})
                size += length
            else:
                # Bounded extractive evidence; full original remains in event log.
                older.insert(0, content[:180])
                if sum(map(len, older)) >= 2000:
                    break
        summary = "\n".join(older)[-2000:]
        if summary != dialogue["summary"]:
            dialogue.update(summary=summary)
            self.store.put("learning_dialogue", did, dialogue)
        return (
            [{"role": "user", "content": "当前话题较早发言摘录（按上下文预算省略，事实以当前证据为准）：\n" + summary}]
            if summary
            else []
        ) + recent
