"""Video export use cases: readiness, idempotency and job progress."""

from __future__ import annotations

import asyncio

from backend.smartmicro.domain.course.models import Stage
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import digest, uid
from backend.smartmicro.infra.blob import BlobRef, media_ref, media_store
from backend.smartmicro.infra.store import now

from .manifest import to_manifest
from .models import Timeline
from .timeline import plan


class VideoExport:
    def __init__(self, courses, media, frames, worker):
        self.courses, self.media, self.frames, self.worker = courses, media, frames, worker
        self.store = courses.store
        self.tasks: dict[str, asyncio.Task] = {}

    # ------------------------------------------------------------------ public
    def start(self, session_id: str, stage_id: str, args) -> dict:
        stage = self.courses.scope(session_id, stage_id)
        timeline = self._plan(stage, args)
        request_hash = digest({"stage": stage.id, "revision": stage.revision, "timeline": timeline.model_dump()})
        with self.store.transaction():
            prior = self.store.find("video_request", session_id + ":" + args.requestId)
            if prior:
                if prior["requestHash"] != request_hash:
                    fail("REQUEST_CONFLICT", "同一请求标识对应不同导出内容")
                return self.store.get("video_job", prior["jobId"])
            done = next(
                (
                    job
                    for job in self.store.list("video_job")
                    if job["requestHash"] == request_hash and job["status"] == "completed"
                ),
                None,
            )
            if done:
                return {**done, "reused": True}
            job = {
                "id": uid("video"),
                "sessionId": session_id,
                "stageId": stage.id,
                "requestId": args.requestId,
                "requestHash": request_hash,
                "revision": stage.revision,
                "sceneIds": [segment.scene_id for segment in timeline.segments],
                "status": "queued",
                "percent": 0,
                "segments": len(timeline.segments),
                "duration": timeline.duration,
                "burnSubtitles": args.burnSubtitles,
                "mediaId": None,
                "error": None,
                "createdAt": now(),
                "updatedAt": now(),
            }
            self.store.put(
                "video_request", session_id + ":" + args.requestId, {"requestHash": request_hash, "jobId": job["id"]}
            )
            self.store.put("video_job", job["id"], job)
        self.tasks[job["id"]] = asyncio.create_task(self._run(job, stage, timeline))
        self.tasks[job["id"]].add_done_callback(lambda _: self.tasks.pop(job["id"], None))
        return job

    def status(self, job_id: str) -> dict:
        return self.store.get("video_job", job_id)

    def cancel(self, job_id: str) -> None:
        job = self.store.get("video_job", job_id)
        if job["status"] in ("queued", "rendering_frames", "rendering_video"):
            task = self.tasks.get(job_id)
            if task:
                task.cancel()
            self._save(job_id, status="cancelled", updatedAt=now())

    async def close(self) -> None:
        tasks = list(self.tasks.values())
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)

    # ----------------------------------------------------------------- private
    def _plan(self, stage: Stage, args) -> Timeline:
        owner = self.store.owner_id

        def resolve_audio(media_id: str) -> str:
            record = self.store.find("media", media_id) or {}
            return _key_of(record, media_id)

        return plan(
            stage,
            args.sceneIds or None,
            owner_id=owner,
            max_seconds=args.maxSeconds or 600,
            resolve_audio=resolve_audio,
        )

    async def _run(self, job: dict, stage: Stage, timeline: Timeline) -> None:
        try:
            self._save(job["id"], status="rendering_frames", updatedAt=now())
            keys = await self.frames.ensure_all(
                stage, [scene for scene in stage.scenes if scene.id in {s.scene_id for s in timeline.segments}]
            )
            timeline = timeline.model_copy(
                update={
                    "segments": [
                        segment.model_copy(update={"source_key": keys.get(segment.scene_id, segment.source_key)})
                        for segment in timeline.segments
                    ]
                }
            )
            manifest = to_manifest(
                timeline,
                job_id=job["id"],
                output_key=f"videos/{self.store.owner_id}/{stage.id}/{job['id']}.mp4",
                burn_subtitles=job["burnSubtitles"],
            )
            self._save(job["id"], status="rendering_video", updatedAt=now())
            worker_job = await self.worker.render(manifest)

            def progress(status: dict) -> None:
                self._save(job["id"], percent=status["percent"], updatedAt=now())

            status = await self.worker.wait(worker_job, on_progress=progress)
            if status["state"] != "completed":
                fail("VIDEO_FAILED", status.get("error") or "视频渲染失败")

            self._save(job["id"], status="uploading", updatedAt=now())
            media = self._register(stage, job, manifest)
            self._save(job["id"], status="completed", percent=100, mediaId=media["id"], updatedAt=now())
        except asyncio.CancelledError:
            self._save(job["id"], status="cancelled", updatedAt=now())
        except Exception as exc:  # noqa: BLE001
            code = getattr(exc, "code", None) or "VIDEO_FAILED"
            detail = str(exc)[:300]
            self._save(job["id"], status="failed", error=code, message=detail, updatedAt=now())

    def _register(self, stage: Stage, job: dict, manifest: dict) -> dict:
        blobs = media_store()
        key = manifest["output"]["key"]
        body = blobs.read(BlobRef(blobs.name, key))
        media_id = uid("media")
        record = {
            "id": media_id,
            "stageId": stage.id,
            "ownerId": self.store.owner_id,
            "file": job["id"] + ".mp4",
            "blob": {"store": blobs.name, "key": key},
            "mime": "video/mp4",
            "size": len(body),
            "sha256": digest([key, len(body)]),
            "createdAt": now(),
            "kind": "video",
            "jobId": job["id"],
            "duration": job["duration"],
            "width": manifest["output"]["width"],
            "height": manifest["output"]["height"],
        }
        self.store.put("media", media_id, record)
        return record

    def _save(self, job_id: str, **changes) -> dict:
        with self.store.transaction():
            job = self.store.get("video_job", job_id)
            job.update(changes)
            return self.store.put("video_job", job_id, job)


def _key_of(record: dict, media_id: str) -> str:
    ref = media_ref(record) if record else None
    if ref and ref.key:
        return ref.key
    return f"media/{record.get('ownerId', 'local')}/{record.get('stageId') or '_session'}/{media_id}.wav"


__all__ = ["VideoExport"]
