from __future__ import annotations

from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import digest
from backend.smartmicro.infra.store import now


class CourseAssessmentMixin:
    def attempts(self, stage_id: str) -> list[dict]:
        self.stage(stage_id)
        return [r for r in self.store.list("attempt") if r["stageId"] == stage_id]

    def grade(self, stage_id: str, args, associate_attempt=None) -> dict:
        key = stage_id + ":" + args.attemptId
        self.stage(stage_id)
        if prior := self.store.find("attempt", key):
            if prior["requestHash"] != digest(args.model_dump(exclude_none=True)):
                fail("ATTEMPT_CONFLICT", "相同提交标识不能对应不同答案")
            return prior
        stage = self.stage(stage_id)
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
            "stageId": stage_id,
            "sceneId": scene.id,
            "revision": stage.revision,
            "status": "skipped" if args.skip else "graded",
            "results": results,
            "requestHash": digest(args.model_dump(exclude_none=True)),
            "createdAt": now(),
        }
        with self.store.transaction():
            if args.classroomId and associate_attempt:
                associate_attempt(args.classroomId, stage_id, scene, record)
            self.store.put("attempt", key, record)
        return record
