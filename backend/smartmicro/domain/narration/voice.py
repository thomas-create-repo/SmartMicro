"""Teacher voice selection for narration."""

from backend.smartmicro.domain.course.models import Teacher
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import digest
from backend.smartmicro.infra.config import settings
from backend.smartmicro.infra.providers import validate_teacher


class NarrationVoiceMixin:
    def set_voice(self, stage_id, args):
        sid = args.sessionId
        self.courses.scope(sid, stage_id)
        key = sid + ":" + args.requestId
        request_hash = digest({"stageId": stage_id, **args.model_dump()})
        with self.courses.lock(stage_id), self.store.transaction():
            prior = self.store.find("voice_request", key)
            if prior:
                if prior["requestHash"] != request_hash:
                    fail("REQUEST_CONFLICT", "同一请求标识不能用于不同老师音色")
                return prior["result"]
            stage = self.courses.scope(sid, stage_id)
            teacher = Teacher(
                model=settings.tts_model,
                voice=args.voice,
                speed=stage.teacher.speed if stage.teacher else 1.0,
                language=stage.teacher.language if stage.teacher else "Chinese",
            )
            validate_teacher(teacher)
            self.courses.acquire_operation(sid, stage_id, args.requestId, "teacher_voice")
            result = self.courses.mutate(
                sid,
                stage_id,
                args.expectedRevision,
                lambda doc: doc.update(teacher=teacher.model_dump()),
                actor="user",
                operation_id=args.requestId,
            )
            self.store.put("voice_request", key, {"requestHash": request_hash, "result": result})
            self.store.event(
                sid,
                "user_operation",
                {
                    "operationId": args.requestId,
                    "operation": "teacher_voice",
                    "label": "设置老师声音",
                    "status": "completed",
                    "stageId": stage_id,
                    "revision": result["revision"],
                },
            )
            self.courses.release_operation(sid, args.requestId)
            return result


__all__ = ["NarrationVoiceMixin"]
