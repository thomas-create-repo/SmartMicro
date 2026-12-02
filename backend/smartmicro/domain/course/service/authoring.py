from backend.smartmicro.domain.course.models import (
    Plan,
    Stage,
    Teacher,
    audio_signature,
)
from backend.smartmicro.domain.shared.errors import DomainError, fail  # noqa: F401
from backend.smartmicro.domain.shared.model import digest, uid
from backend.smartmicro.infra.config import settings
from backend.smartmicro.infra.store import now


class CourseAuthoringMixin:
    def ask(self, session_id, args):
        session = self.store.require_session(session_id)
        if session["pendingQuestion"]:
            return session["pendingQuestion"]
        stage = self.scope(session_id, args.stageId) if args.stageId else None
        version = session["planVersion"] + (1 if args.kind == "plan_approval" else 0)
        question = {
            "id": uid("question"),
            "kind": args.kind,
            "question": args.question,
            "options": args.options,
            "plan": args.plan.model_dump() if args.plan else None,
            "planVersion": version,
            "createdAt": now(),
            "runId": session["runId"],
            "stageId": args.stageId,
            "expectedRevision": stage.revision if stage else None,
        }
        if args.kind == "question":
            candidates = []
            for candidate in args.candidates:
                current = self.stage(candidate.stageId)
                if current.revision != candidate.revision:
                    fail("REVISION_CONFLICT", "澄清候选已更新，请重新查询")
                candidates.append({**candidate.model_dump(), "title": current.title})
            if any(id not in session.get("unfinishedTasks", {}) for id in args.resumeTaskIds):
                fail("TASK_RESUME_SCOPE", "澄清的待续任务不属于当前对话")
            question.update(candidates=candidates, requestText=args.requestText, resumeTaskIds=args.resumeTaskIds)
        with self.store.transaction():
            self.store.put("question", question["id"], question)
            if args.kind == "plan_approval":
                self.store.put(
                    "plan_approval",
                    question["id"],
                    {
                        "approvalId": question["id"],
                        "sessionId": session_id,
                        "kind": "update" if stage else "create",
                        "stageId": args.stageId,
                        "expectedRevision": question["expectedRevision"],
                        "plan": question["plan"],
                        "planHash": digest(question["plan"]),
                        "planVersion": version,
                        "state": "pending",
                        "createdStageId": None,
                        "version": 2,
                    },
                )
            self.store.patch_session(
                session_id, pendingQuestion=question, state="waiting_for_user", planVersion=version
            )
            self.store.event(session_id, "question", question)
        return question

    def create(self, session_id, theme, approval_id=None):
        session = self.store.require_session(session_id)
        self.gate(session)
        with self.store.transaction():
            if approval_id:
                approval = self.store.find("plan_approval", approval_id)
            else:
                choices = [
                    a
                    for a in self.store.list("plan_approval")
                    if a["sessionId"] == session_id and a["kind"] == "create" and a["state"] == "approved"
                ]
                if not choices:
                    all_approvals = [a for a in self.store.list("plan_approval") if a["sessionId"] == session_id]
                    if all(a.get("legacy") for a in all_approvals):
                        choices = [a for a in all_approvals if a["state"] == "created"]
                if len(choices) != 1:
                    fail("PLAN_NOT_APPROVED", "请提供唯一有效新课批准的 approvalId，先确认新课方案")
                approval = choices[0]
            if not approval or approval["sessionId"] != session_id or approval["kind"] != "create":
                fail("APPROVAL_TARGET", "批准不属于当前对话的新课创建")
            if approval["state"] not in ("approved", "created") or approval["planHash"] != digest(approval["plan"]):
                fail("PLAN_NOT_APPROVED", "该新课方案尚未批准或已变化")
            if approval.get("createdStageId"):
                self.store.link_course(session_id, approval["createdStageId"])
                from backend.smartmicro.domain.session.run_context import RunContext

                if approval.get("approvedRunId") == session["runId"]:
                    RunContext(self).approval(
                        session_id, session["runId"], approval["createdStageId"], approval["approvalId"]
                    )
                return {**self.view(approval["createdStageId"]), "reused": True, "approvalId": approval["approvalId"]}
            stage = Stage(
                title=approval["plan"]["title"],
                approvedPlan=Plan.model_validate(approval["plan"]),
                teacher=Teacher(model=settings.tts_model, voice=settings.tts_voice),
                theme=theme,
                sources=[],
                updatedAt=now(),
            )
            self.store.put("stage", stage.id, stage.model_dump())
            self.store.put("course_owner", stage.id, {"ownerId": self.request_scope.owner_id, "version": 2})
            self.store.put(
                "course_approval",
                stage.id,
                {
                    "stageId": stage.id,
                    "planHash": approval["planHash"],
                    "approvalId": approval["approvalId"],
                    "version": 2,
                },
            )
            self.store.put(
                "plan_approval", approval["approvalId"], {**approval, "state": "created", "createdStageId": stage.id}
            )
            self.store.link_course(session_id, stage.id, active=not session.get("activeStageId"))
            from backend.smartmicro.domain.session.run_context import RunContext

            RunContext(self).approval(session_id, session["runId"], stage.id, approval["approvalId"])
            self.claim_course(session_id, stage.id, session["runId"], "agent")
            self.store.event(
                session_id,
                "course_created",
                {"stageId": stage.id, "title": stage.title, "revision": stage.revision, "sceneCount": 0},
            )
            return {**self.view(stage.id), "reused": False, "approvalId": approval["approvalId"]}

    def approve(self, session_id, question, operation_id):
        approval = self.store.get("plan_approval", question["id"])
        if approval["sessionId"] != session_id or approval["state"] != "pending":
            fail("APPROVAL_TARGET", "批准记录不匹配")
        plan = Plan.model_validate(approval["plan"])
        if approval["kind"] == "update":
            stage_id = approval["stageId"]
            self.claim_course(session_id, stage_id, operation_id, "plan_update")
            try:
                with self.lock(stage_id), self.store.transaction():
                    stage = self.stage(stage_id)
                    if stage.revision != approval["expectedRevision"]:
                        fail("REVISION_CONFLICT", "确认方案的课程已更新；请重新确认当前版本，原问题保留")
                    stage.approvedPlan = plan
                    stage.title = plan.title
                    slots = {p.id: p.type for p in plan.pages}
                    order = [p.id for p in plan.pages]
                    stage.scenes = [s for s in stage.scenes if slots.get(s.planPageId) == s.type]
                    stage.scenes.sort(key=lambda s: order.index(s.planPageId))
                    stage.revision += 1
                    stage.updatedAt = now()
                    self.store.put("stage", stage_id, stage.model_dump())
                    self.store.put(
                        "course_approval",
                        stage_id,
                        {
                            "stageId": stage_id,
                            "planHash": approval["planHash"],
                            "approvalId": approval["approvalId"],
                            "version": 2,
                        },
                    )
                    self.store.event(
                        session_id,
                        "course_updated",
                        {
                            "stageId": stage_id,
                            "title": stage.title,
                            "revision": stage.revision,
                            "sceneCount": len(stage.scenes),
                        },
                    )
            except BaseException:
                self.release_courses(operation_id, session_id)
                raise
        self.store.put(
            "plan_approval",
            approval["approvalId"],
            {**approval, "state": "approved", "approvedAt": now(), "approvedRunId": operation_id},
        )
        return approval

    def validate_media(self, stage):
        for scene in stage.scenes:
            if scene.type == "slide":
                for element in scene.content.elements:
                    if element.type == "image":
                        media = self.store.find("media", element.mediaId)
                        if not media or media.get("stageId") != stage.id or not media["mime"].startswith("image/"):
                            fail("INVALID_MEDIA", f"{element.id} 图片媒体不存在或不属于当前课程")

            for action in scene.actions:
                if action.audioId:
                    media = self.store.find("media", action.audioId)
                    if not media or media.get("stageId") != stage.id or not media.get("mime", "").startswith("audio/"):
                        fail("INVALID_MEDIA", "讲解音频不属于目标课程")

    def normalize_audio(self, candidate: Stage, old: Stage):
        old_actions = {(s.id, a.id): a for s in old.scenes for a in s.actions}
        for scene in candidate.scenes:
            for action in scene.actions:
                if action.type != "speech":
                    action.audioId = action.audioSignature = action.duration = None
                    action.audioStatus = "missing"
                    continue
                sig = audio_signature(action, candidate.teacher)
                previous = old_actions.get((scene.id, action.id))
                if previous and previous.audioSignature == sig and previous.audioStatus == "ready":
                    action.audioId, action.audioSignature = previous.audioId, sig
                    action.duration, action.audioStatus = previous.duration, "ready"
                else:
                    action.audioId = action.audioSignature = action.duration = None
                    action.audioStatus = "stale" if previous and previous.audioId else "missing"
