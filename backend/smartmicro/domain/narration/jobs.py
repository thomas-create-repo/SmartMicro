"""Durable narration job lifecycle and cancellation."""

import asyncio

from backend.smartmicro.domain.course.models import audio_signature
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import digest, uid
from backend.smartmicro.infra.store import now


class NarrationJobMixin:
    def start(self, stage_id, scene_id, args):
        sid = args.sessionId
        self.courses.scope(sid, stage_id)
        key = sid + ":" + args.requestId
        request_hash = digest({"stageId": stage_id, "sceneId": scene_id, **args.model_dump()})
        with self.courses.lock(stage_id), self.store.transaction():
            prior = self.store.find("narration_request", key)
            if prior:
                if prior["requestHash"] != request_hash:
                    fail("REQUEST_CONFLICT", "同一请求 ID 对应不同配音内容")
                return self.store.get("narration_job", prior["jobId"])
            stage = self.courses.scope(sid, stage_id)
            if stage.revision != args.expectedRevision:
                fail("REVISION_CONFLICT", "课程版本已更新，请刷新后配音")
            scene = next((s for s in stage.scenes if s.id == scene_id), None)
            if not scene:
                fail("SCENE_NOT_FOUND", "页面不存在")
            actions = [a for a in scene.actions if a.type == "speech"]
            if args.actionIds is not None:
                if (
                    not args.actionIds
                    or len(args.actionIds) != len(set(args.actionIds))
                    or not set(args.actionIds) <= {a.id for a in actions}
                ):
                    fail("SPEECH_NOT_FOUND", "配音范围必须是本页已有 speech 动作")
                actions = [a for a in actions if a.id in args.actionIds]
            if not actions:
                fail("SPEECH_NOT_FOUND", "本页没有讲稿，请先制作讲稿")
            job_id = uid("narration")
            self.courses.acquire_operation(sid, stage_id, job_id, "narration")
            job = {
                "id": job_id,
                "sessionId": sid,
                "stageId": stage_id,
                "sceneId": scene_id,
                "requestId": args.requestId,
                "force": args.force,
                "target": stage.title + " · " + scene.title,
                "status": "running",
                "createdAt": now(),
                "updatedAt": now(),
                "segments": [
                    {"actionId": a.id, "signature": audio_signature(a, stage.teacher), "status": "pending"}
                    for a in actions
                ],
            }
            self.store.put("narration_request", key, {"requestHash": request_hash, "jobId": job_id})
            self.store.put("narration_job", job_id, job)
            self.publish(job)
        task = asyncio.create_task(self.run(job))
        self.tasks[job_id] = task
        task.add_done_callback(lambda _: self.tasks.pop(job_id, None))
        return job

    async def run(self, job):
        async def update(segment):
            job["updatedAt"] = now()
            with self.store.transaction():
                self.store.put("narration_job", job["id"], job)
                self.publish(job)

        try:
            job["status"] = await self.segments(
                job["sessionId"],
                job["stageId"],
                job["sceneId"],
                job["segments"],
                actor="user",
                operation_id=job["id"],
                force=job.get("force", False),
                on_change=update,
            )
        except asyncio.CancelledError:
            job["status"] = "interrupted"
            for segment in job["segments"]:
                if segment["status"] in ("pending", "requesting", "downloading"):
                    segment["status"] = "not_run"
        finally:
            job["updatedAt"] = now()
            with self.store.transaction():
                self.store.put("narration_job", job["id"], job)
                self.courses.release_operation(job["sessionId"], job["id"])
                self.publish(job)

    async def close(self):
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)


__all__ = ["NarrationJobMixin"]
