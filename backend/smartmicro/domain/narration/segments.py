"""Speech segment reuse and synthesis, independent of durable job orchestration."""

import asyncio

from backend.smartmicro.domain.course.models import audio_signature
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.infra.blob import media_ref, media_store
from backend.smartmicro.infra.config import settings


class NarrationSegmentMixin:
    async def segment(
        self,
        sid,
        stage_id,
        scene_id,
        action_id,
        signature,
        *,
        actor="agent",
        operation_id=None,
        force=False,
        on_state=None,
    ):
        c = self.courses
        stage = c.scope(sid, stage_id, actor == "agent")
        if actor == "user":
            c.user_authorize(sid, stage_id, operation_id)
        action = next(
            (
                a
                for s in stage.scenes
                if s.id == scene_id
                for a in s.actions
                if a.id == action_id and a.type == "speech"
            ),
            None,
        )
        if not action or audio_signature(action, stage.teacher) != signature:
            fail("AUDIO_STALE", "讲稿或音色已经变化，旧结果不能绑定")
        media = next(
            (
                m
                for m in self.store.list("media")
                if m.get("stageId") == stage_id
                and m.get("signature") == signature
                and media_store().exists(media_ref(m))
            ),
            None,
        )
        reused = bool(media) and not force
        if force or not media:
            media = await self.providers.tts(
                stage_id, action.text, stage.teacher, signature, force=force, on_state=on_state
            )
        with c.lock(stage_id):
            current = c.scope(sid, stage_id, actor == "agent")
            target = next((a for s in current.scenes if s.id == scene_id for a in s.actions if a.id == action_id), None)
            if not target or audio_signature(target, current.teacher) != signature:
                fail("AUDIO_STALE", "合成期间讲稿或音色已变化，旧音频已保存但未绑定")
            if not (
                target.audioStatus == "ready" and target.audioId == media["id"] and target.audioSignature == signature
            ):

                def change(doc):
                    a = next(
                        a for s in doc["scenes"] if s["id"] == scene_id for a in s["actions"] if a["id"] == action_id
                    )
                    a.update(
                        audioId=media["id"], audioSignature=signature, audioStatus="ready", duration=media["duration"]
                    )

                c.mutate(
                    sid, stage_id, current.revision, change, bind_audio=True, actor=actor, operation_id=operation_id
                )
        return {
            "actionId": action_id,
            "mediaId": media["id"],
            "duration": media["duration"],
            "status": "ready",
            "reused": reused,
        }

    async def segments(
        self, sid, stage_id, scene_id, segments, *, actor="agent", operation_id=None, force=False, on_change=None
    ):
        fatal = False
        for segment in segments:
            if fatal:
                segment["status"] = "not_run"
                if on_change:
                    await on_change(segment)
                continue

            def state_update(state):
                segment["status"] = state

            try:
                stage = self.courses.stage(stage_id)
                action = next(
                    a for s in stage.scenes if s.id == scene_id for a in s.actions if a.id == segment["actionId"]
                )
                reused = (
                    not force
                    and action.audioStatus == "ready"
                    and action.audioSignature == segment["signature"]
                    and action.audioId
                )
                async with asyncio.timeout(settings.provider_timeout_seconds + 90):
                    result = await self.segment(
                        sid,
                        stage_id,
                        scene_id,
                        segment["actionId"],
                        segment["signature"],
                        actor=actor,
                        operation_id=operation_id,
                        force=force,
                        on_state=state_update,
                    )
                segment.update(result, status="ready", reused=result.get("reused", bool(reused)))
            except asyncio.CancelledError:
                segment["status"] = "cancelled"
                for remaining in segments[segments.index(segment) + 1 :]:
                    remaining["status"] = "not_run"
                if on_change:
                    await on_change(segment)
                raise
            except Exception as exc:
                code = getattr(exc, "code", "NARRATION_FAILED")
                task = self.store.find("media_task", "tts_" + stage_id + "_" + segment["signature"])
                status = (
                    "stale"
                    if code == "AUDIO_STALE"
                    else "uncertain"
                    if code == "MEDIA_UNCERTAIN" or task and task.get("status") == "requesting"
                    else "failed"
                )
                segment.update(
                    status=status,
                    error={"code": code, "message": settings.redact(str(exc))[:1000] or type(exc).__name__},
                )
                fatal = (
                    status == "uncertain"
                    or code
                    in (
                        "MISSING_CONFIG",
                        "VOICE_INCOMPATIBLE",
                        "TTS_MODEL",
                        "RUN_STOPPED",
                        "WAITING_FOR_USER",
                        "CANCELLED",
                    )
                    or any(
                        v in str(exc) for v in ("HTTP 401", "HTTP 403", "InvalidApiKey", "Unauthorized", "AccessDenied")
                    )
                )
            if on_change:
                await on_change(segment)
        ready = sum(v["status"] == "ready" for v in segments)
        return "completed" if ready == len(segments) else "partial" if ready else "failed"

    async def agent(self, sid, stage, scene, force=False, action_ids=None, on_progress=None):
        actions = [a for a in scene.actions if a.type == "speech"]
        if action_ids is not None:
            if (
                not action_ids
                or len(action_ids) != len(set(action_ids))
                or not set(action_ids) <= {a.id for a in actions}
            ):
                fail("SPEECH_NOT_FOUND", "actionIds 必须是本页唯一的 speech ID")
            actions = [a for a in actions if a.id in action_ids]
        if not actions:
            fail("SPEECH_NOT_FOUND", "本页无 speech，请先生成讲稿")
        segments = [
            {"actionId": a.id, "signature": audio_signature(a, stage.teacher), "status": "pending"} for a in actions
        ]

        async def update(segment):
            if on_progress:
                public = [{k: v for k, v in s.items() if k != "signature"} for s in segments]
                await on_progress(
                    {
                        "content": [
                            {
                                "type": "text",
                                "text": f"已处理 {sum(s['status'] not in ('pending', 'requesting', 'downloading') for s in segments)}/{len(segments)} 段",
                            }
                        ],
                        "details": {"target": {"stageId": stage.id, "sceneId": scene.id}, "segments": public},
                    }
                )

        status = await self.segments(sid, stage.id, scene.id, segments, force=force, on_change=update)
        return {
            "stageId": stage.id,
            "sceneId": scene.id,
            "revision": self.courses.stage(stage.id).revision,
            "status": status,
            "segments": [{k: v for k, v in s.items() if k != "signature"} for s in segments],
            "counts": {v: sum(s["status"] == v for s in segments) for v in {s["status"] for s in segments}},
        }


__all__ = ["NarrationSegmentMixin"]
