"""Course, scene, narration and quiz routes."""

from __future__ import annotations

from fastapi import APIRouter

from backend.smartmicro.domain.narration.service import NarrationRequest, SpeechEdit, TeacherVoiceEdit
from backend.smartmicro.domain.shared.errors import fail

from ..deps import ContainerDep
from ..schemas.courses import Attempt

router = APIRouter()


@router.patch("/api/courses/{stage_id}/teacher-voice")
async def set_teacher_voice(stage_id: str, args: TeacherVoiceEdit, container: ContainerDep):
    return container.narration.set_voice(stage_id, args)


@router.patch("/api/courses/{stage_id}/scenes/{scene_id}/speech/{action_id}")
async def edit_speech(
    stage_id: str,
    scene_id: str,
    action_id: str,
    args: SpeechEdit,
    container: ContainerDep,
):
    if not args.text.strip():
        fail("EMPTY_SPEECH", "讲稿不能为空")
    return container.courses.edit_speech(args.sessionId, stage_id, scene_id, action_id, args)


@router.post("/api/courses/{stage_id}/scenes/{scene_id}/tts")
async def regenerate_tts(stage_id: str, scene_id: str, args: NarrationRequest, container: ContainerDep):
    return container.narration.start(stage_id, scene_id, args)


@router.get("/api/narration-jobs/{job_id}")
async def narration_job(job_id: str, container: ContainerDep):
    return container.sessions.narration_job(job_id)


@router.get("/api/courses")
async def list_courses(container: ContainerDep):
    return container.courses.list_summaries()


@router.get("/api/courses/{id}")
async def get_course(id: str, container: ContainerDep):
    return container.courses.view(id)


@router.get("/api/courses/{id}/inspections")
async def get_inspections(id: str, container: ContainerDep):
    return container.courses.summary(container.courses.stage(id))


@router.get("/api/courses/{id}/quiz-attempts")
async def get_attempts(id: str, container: ContainerDep):
    return container.courses.attempts(id)


@router.post("/api/courses/{id}/quiz-attempts")
async def grade(id: str, args: Attempt, container: ContainerDep):
    return container.courses.grade(id, args, container.classrooms.associate_attempt)
