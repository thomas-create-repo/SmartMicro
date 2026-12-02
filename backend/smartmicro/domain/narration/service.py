"""Shared speech synthesis and durable user jobs; independent of Agent execution."""

from backend.smartmicro.infra.store import now

from .jobs import NarrationJobMixin
from .models import NarrationRequest, SpeechEdit, TeacherVoiceEdit
from .segments import NarrationSegmentMixin
from .voice import NarrationVoiceMixin

__all__ = ["Narration", "NarrationRequest", "SpeechEdit", "TeacherVoiceEdit"]


class Narration(NarrationVoiceMixin, NarrationSegmentMixin, NarrationJobMixin):
    def __init__(self, courses, providers):
        self.courses, self.providers, self.store = courses, providers, courses.store
        self.tasks = {}
        for job in self.store.list("narration_job"):
            if job["status"] == "running":
                job.update(status="interrupted", updatedAt=now())
                for segment in job["segments"]:
                    if segment["status"] in ("pending", "requesting", "downloading"):
                        segment.update(
                            status="interrupted",
                            error={
                                "code": "INTERRUPTED",
                                "message": "服务重启；可重新提交以复用音频或续下载，未知付费结果不会自动重放",
                            },
                        )
                with self.store.transaction():
                    self.store.put("narration_job", job["id"], job)
                    self.courses.release_operation(job["sessionId"], job["id"])
                    self.publish(job)

    def publish(self, job):
        self.store.event(
            job["sessionId"],
            "user_operation",
            {
                "operationId": job["id"],
                "operation": "narration",
                "label": "重新配音",
                "status": job["status"],
                "stageId": job["stageId"],
                "sceneId": job["sceneId"],
                "segments": job["segments"],
                "target": job.get("target"),
                "updatedAt": job["updatedAt"],
            },
        )
