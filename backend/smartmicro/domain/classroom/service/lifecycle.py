"""Durable learning records, ownership, fences and browser execution receipts."""

import time

from backend.smartmicro.domain.classroom.models import (
    ClassroomRole,
    ClassroomSession,
    NewClassroom,
    PlaybackCursor,
)
from backend.smartmicro.domain.course.models import Teacher
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import digest, uid
from backend.smartmicro.domain.shared.scope import Scope
from backend.smartmicro.infra.config import settings
from backend.smartmicro.infra.providers import validate_teacher, voice_catalog
from backend.smartmicro.infra.store import now


def fingerprint(stage):
    return digest(
        {
            "plan": stage.approvedPlan.model_dump(),
            "theme": stage.theme.model_dump(),
            "teacher": stage.teacher.model_dump() if stage.teacher else None,
            "scenes": [s.model_dump() for s in stage.scenes],
        }
    )


class ClassroomLifecycleMixin:
    def __init__(self, store, courses, providers, config=settings, scope: Scope | None = None):
        self.store, self.courses, self.providers, self.config = store, courses, providers, config
        self.request_scope = scope or store.scope
        self.runtime = None
        self.store.db.executescript("""
            CREATE TABLE IF NOT EXISTS learning_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, classroom TEXT NOT NULL,
                event_id TEXT NOT NULL UNIQUE, body TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS learning_order ON learning_events(classroom,seq);
        """)
        self.migrate_dialogues()

    def get(self, cid, *, live=False):
        session = self.store.find("learning", cid)
        if not session or session["ownerId"] != self.request_scope.owner_id:
            fail("ACCESS_OWNER", "课堂不存在或不属于当前用户")
        if live:
            stage = self.courses.stage(session["stageId"])
            if fingerprint(stage) != session["fingerprint"]:
                self.set_dialogue_status(cid, "interrupted", "course_changed")
                self.update(cid, state="version_conflict", error="课件已更新，请从当前版本重新开始课堂；旧历史仍保留")
                fail("REVISION_CONFLICT", "课堂绑定的课件内容已变化，不能继续旧动作")
        session.setdefault("activeDialogueId", None)
        return session

    def update(self, cid, **changes):
        with self.store.transaction():
            session = self.get(cid)
            session.update(changes, updatedAt=now())
            self.store.put("learning", cid, session)
        return session

    def create(self, args: NewClassroom):
        stage = self.courses.stage(args.stageId)
        if stage.revision != args.expectedRevision:
            fail("REVISION_CONFLICT", "课程已更新，请刷新后开始学习")
        if not stage.scenes:
            fail("CLASSROOM_EMPTY", "尚无已保存页面")
        request = self.request_scope.owner_id + ":" + args.requestId
        with self.store.transaction():
            prior = self.store.find("learning_create", request)
            if prior:
                # Existing resume receipts were hashed with the removed selector.
                if prior["hash"] not in (digest(args.model_dump()), digest({**args.model_dump(), "intent": "resume"})):
                    fail("REQUEST_CONFLICT", "相同课堂创建标识不能使用不同参数")
                return self.get(prior["classroomId"])
            recent = next(
                (
                    s
                    for s in self.store.list("learning")
                    if s["ownerId"] == self.request_scope.owner_id and s["stageId"] == stage.id
                ),
                None,
            )
            if recent and recent["fingerprint"] == fingerprint(stage):
                session = recent
            else:
                teacher = stage.teacher or Teacher(model=self.config.tts_model, voice=self.config.tts_voice)
                validate_teacher(teacher)
                voices = list(voice_catalog())
                roles = [
                    ClassroomRole(
                        id="teacher",
                        name="老师",
                        description="讲解、演示和纠错",
                        voice=teacher.voice,
                        model=teacher.model,
                    )
                ]
                for i, (role, name, description) in enumerate(
                    [
                        ("curious", "好奇宝宝", "提出相关追问，不打断讲课"),
                        ("notetaker", "笔记员", "整理关键知识，简短归纳"),
                        ("thinker", "思考者", "提出不同角度，主动验证猜想"),
                    ]
                ):
                    roles.append(
                        ClassroomRole(
                            id=role,
                            name=name,
                            description=description,
                            voice=voices[i % len(voices)],
                            model=teacher.model,
                        )
                    )
                session = ClassroomSession(
                    id=uid("classroom"),
                    stageId=stage.id,
                    ownerId=self.request_scope.owner_id,
                    revision=stage.revision,
                    fingerprint=fingerprint(stage),
                    stage=stage,
                    roles=roles,
                    state="paused",
                    cursor=PlaybackCursor(sceneId=stage.scenes[0].id),
                    createdAt=now(),
                    updatedAt=now(),
                ).model_dump()
                self.store.put("learning", session["id"], session)
                for scene in stage.scenes:
                    ids = [a.audioId for a in scene.actions if a.audioId]
                    if scene.type == "slide":
                        ids += [e.mediaId for e in scene.content.elements if e.mediaId]
                    for media_id in ids:
                        self.reference_media(session["id"], media_id)
            self.store.put(
                "learning_create", request, {"hash": digest(args.model_dump()), "classroomId": session["id"]}
            )
        return session

    def reference_media(self, cid, media_id):
        session = self.get(cid)
        media = self.store.get("media", media_id)
        if (
            media.get("stageId") != session["stageId"]
            or media.get("ownerId", self.request_scope.owner_id) != session["ownerId"]
        ):
            fail("ACCESS_OWNER", "课堂媒体归属不一致")
        self.store.put(
            "learning_media",
            cid + ":" + media_id,
            {"classroomId": cid, "mediaId": media_id, "ownerId": session["ownerId"]},
        )

    def lease(self, cid, controller_id, *, acquire=True):
        self.get(cid)
        with self.store.transaction():
            prior = self.store.find("learning_control", cid)
            if prior and prior["expires"] > time.time() and prior["controllerId"] != controller_id:
                fail("CLASSROOM_CONTROL", "此课堂正在另一个浏览器窗口中学习")
            if not acquire and (not prior or prior["controllerId"] != controller_id):
                fail("CLASSROOM_CONTROL", "课堂控制权限已失效，请重新开始控制")
            self.store.put("learning_control", cid, {"controllerId": controller_id, "expires": time.time() + 60})

    async def close(self):
        if self.runtime:
            await self.runtime.close()
