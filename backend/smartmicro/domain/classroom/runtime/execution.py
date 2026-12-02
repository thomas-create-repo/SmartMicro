"""Checkpointed director/actor graph. Browser effects never count as success on send."""

import asyncio
from contextlib import suppress

from langgraph.types import Command


class ClassroomExecutionMixin:
    async def cancel(self, cid, *, preserve_pending=False):
        task = self.tasks.pop(cid, None)
        if preserve_pending and task and not task.done() and self.rooms.get(cid).get("pending"):
            # A prepared browser effect is not checkpointed until the following
            # interrupt node settles. Give that local write time to finish.
            with suppress(TimeoutError, asyncio.CancelledError):
                await asyncio.wait_for(asyncio.shield(task), 2)
        if task and not task.done():
            task.cancel()
            with suppress(asyncio.CancelledError):
                await task
        watcher = self.watchers.pop(cid, None)
        if watcher and not watcher.done():
            watcher.cancel()
        session = self.rooms.get(cid)
        for op in self.store.list("learning_op"):
            if (
                not preserve_pending
                and op["classroomId"] == cid
                and op["generation"] == session["generation"]
                and op["state"] == "pending"
            ):
                self.rooms.finish_op(op, "cancelled", {"error": "用户中断旧执行"})

    async def drive(self, cid, value):
        started = self.rooms.get(cid)
        try:
            async for mode, event in self.graph.astream(
                value, config=self.graph_config(cid), stream_mode=["custom", "updates"]
            ):
                if mode == "custom":
                    event = dict(event)
                    event.pop("classroomId", None)
                    room = self.rooms.get(cid)
                    if (
                        event.get("generation") != room["generation"]
                        or event.get("roundId") != room["roundId"]
                        or event.get("dialogueId") != room.get("activeDialogueId")
                    ):
                        continue
                    self.rooms.emit(cid, event.pop("kind"), event.pop("data", {}), source="classroom_graph", **event)
            pending = self.rooms.get(cid).get("pending")
            if pending and pending.get("operationId"):
                self.watchers[cid] = asyncio.create_task(self.timeout_receipt(cid, pending))
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self.rooms.get(cid)["generation"] != started["generation"]:
                return
            self.rooms.set_dialogue_status(cid, "interrupted", "execution_error")
            self.rooms.update(cid, state="interrupted", error=self.config.redact(str(exc)))
            self.rooms.emit(cid, "interrupted", {"error": self.config.redact(str(exc))})

    async def timeout_receipt(self, cid, pending):
        seconds = max(self.config.classroom_ack_timeout_seconds, pending.get("duration", 0) + 30)
        await asyncio.sleep(seconds)
        session = self.rooms.get(cid)
        if (session.get("pending") or {}).get("operationId") == pending["operationId"]:
            self.rooms.set_dialogue_status(cid, "interrupted", "receipt_timeout")
            self.rooms.update(cid, state="interrupted", error="客户端回执超时；请恢复互动或继续讲课")
            self.rooms.emit(cid, "receipt_timeout", {"operationId": pending["operationId"]})

    async def receipt(self, cid, operation_id):
        session = self.rooms.get(cid)
        if not session.get("pending") or session["pending"].get("operationId") != operation_id:
            return session
        if session["pending"]["kind"] == "restore":
            op = self.store.get("learning_op", operation_id)
            if op["state"] == "completed":
                return self.rooms.update(
                    cid, state="lecture", cursor=session["returnCursor"], returnCursor=None, pending=None, error=None
                )
            return self.rooms.update(cid, state="interrupted", error="恢复演示失败，讲课保持暂停")
        op = self.store.get("learning_op", operation_id)
        if op["kind"] == "audio" and op["state"] == "failed":
            return self.rooms.update(cid, state="audio_error", error="语音播放失败，请重试或仅文字继续")
        prior = self.tasks.get(cid)

        async def resume():
            if prior and not prior.done():
                await prior
            watcher = self.watchers.pop(cid, None)
            if watcher:
                watcher.cancel()
            await self.drive(cid, Command(resume={"operationId": operation_id}))

        self.tasks[cid] = asyncio.create_task(resume())
        return self.rooms.get(cid)
