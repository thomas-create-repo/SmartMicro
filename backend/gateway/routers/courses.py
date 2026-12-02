"""Course, scene, narration and quiz routes."""

from __future__ import annotations

from fastapi import APIRouter

from backend.smartmicro.domain.narration.service import NarrationRequest, SpeechEdit, TeacherVoiceEdit
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import digest
from backend.smartmicro.infra.store import now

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
    return container.store.get("narration_job", job_id)


@router.get("/api/courses")
async def list_courses(container: ContainerDep):
    store = container.store
    summaries = []
    for stage in store.list("stage"):
        if not store.owned("stage", stage["id"]):
            continue
        view = container.courses.view(stage["id"])
        summaries.append({key: view[key] for key in ("id", "title", "revision", "status", "outstanding", "updatedAt")})
    return summaries


@router.get("/api/courses/{id}")
async def get_course(id: str, container: ContainerDep):
    return container.courses.view(id)


@router.get("/api/courses/{id}/inspections")
async def get_inspections(id: str, container: ContainerDep):
    return container.courses.summary(container.courses.stage(id))


@router.get("/api/courses/{id}/quiz-attempts")
async def get_attempts(id: str, container: ContainerDep):
    container.courses.stage(id)
    return [r for r in container.store.list("attempt") if r["stageId"] == id]


@router.post("/api/courses/{id}/quiz-attempts")
async def grade(id: str, args: Attempt, container: ContainerDep):
    store = container.store
    courses = container.courses
    classrooms = container.classrooms
    key = id + ":" + args.attemptId
    courses.stage(id)
    if prior := store.find("attempt", key):
        if prior["requestHash"] != digest(args.model_dump(exclude_none=True)):
            fail("ATTEMPT_CONFLICT", "相同提交标识不能对应不同答案")
        return prior
    stage = courses.stage(id)
    if args.revision != stage.revision:
        fail("REVISION_CONFLICT", "课程版本已更新，请重新打开课堂后作答")
    scene = next((s for s in stage.scenes if s.id == args.sceneId), None)
    if not scene or scene.type != "quiz":
        fail("QUIZ_SCENE", "测验页不存在")
    questions = {q.id: q for q in scene.content.questions}
    if not set(args.answers) <= set(questions):
        fail("QUIZ_QUESTION", "答案包含未知题目")
    if not args.skip and set(args.answers) != set(questions):
        fail("QUIZ_INCOMPLETE", "请先回答全部问题，或选择跳过")
    results = []
    for question in questions.values():
        selected = args.answers.get(question.id)
        if selected is not None and selected not in {o.id for o in question.options}:
            fail("QUIZ_OPTION", "提交了未知选项，没有保存评分")
        result = {
            "questionId": question.id,
            "selected": selected,
            "correct": None if args.skip else selected == question.answer,
        }
        if not args.skip:
            result.update(answer=question.answer, explanation=question.explanation)
        results.append(result)
    record = {
        "id": key,
        "stageId": id,
        "sceneId": scene.id,
        "revision": stage.revision,
        "status": "skipped" if args.skip else "graded",
        "results": results,
        "requestHash": digest(args.model_dump(exclude_none=True)),
        "createdAt": now(),
    }
    with store.transaction():
        if args.classroomId:
            classrooms.associate_attempt(args.classroomId, id, scene, record)
        store.put("attempt", key, record)
    return record
