import threading

from backend.smartmicro.domain.course.models import (
    Stage,
)
from backend.smartmicro.domain.shared.errors import DomainError, fail  # noqa: F401
from backend.smartmicro.domain.shared.model import digest
from backend.smartmicro.domain.shared.scope import Scope
from backend.smartmicro.infra.store import Store, now


class CourseLifecycleMixin:
    def __init__(self, store: Store, scope: Scope | None = None):
        self.store = store
        self.request_scope = scope or store.scope
        self.locks: dict[str, threading.RLock] = {}
        from backend.smartmicro.agent.skills.registry import SkillRegistry

        self.skills = SkillRegistry()
        self.skill_runs = {}

    def reload_skills(self):
        """Explicitly refresh resources without replacing active run snapshots."""
        return self.skills.reload()

    def begin_skill_run(self, run_id):
        snapshot = self.skills.snapshot(refresh=True)
        self.skill_runs[run_id] = snapshot
        return snapshot.public()

    def end_skill_run(self, run_id):
        self.skill_runs.pop(run_id, None)

    def lock(self, id):
        return self.locks.setdefault(id, threading.RLock())

    def stage(self, id: str) -> Stage:
        if not self.store.owned("stage", id):
            fail("ACCESS_OWNER", "课程不存在、已删除或不属于当前本地用户")
        return Stage.model_validate(self.store.get("stage", id))

    def scope(self, session_id: str, stage_id: str, write=False):
        session = self.store.require_session(session_id)
        stage = self.stage(stage_id)
        if write:
            self.gate(session, stage)
            self.claim_course(session_id, stage_id, session["runId"], "agent")
        return stage

    def gate(self, session, stage=None):
        if session["pendingQuestion"]:
            fail("WAITING_FOR_USER", "已向用户提问，必须等待对应问题的真实回答")
        if session["state"] != "running":
            fail("RUN_STOPPED", "当前运行已经停止")
        if stage:
            approval = self.store.find("course_approval", stage.id)
            if not approval or approval.get("planHash") != digest(stage.approvedPlan.model_dump()):
                fail("PLAN_NOT_APPROVED", "目标课程方案需要先确认")

    def claim_course(self, sid, stage_id, operation_id, kind):
        self.store.require_session(sid)
        self.stage(stage_id)
        if not operation_id:
            fail("OPERATION_REQUIRED", "写入必须关联运行或操作")
        with self.store.transaction():
            prior = self.store.find("course_operation", stage_id)
            if prior and (prior.get("operationId") != operation_id or prior.get("sessionId") != sid):
                fail("COURSE_BUSY", f"课程正在由对话 {prior['sessionId']} 执行 {prior['kind']}；请等待或停止该运行")
            self.store.put(
                "course_operation",
                stage_id,
                {
                    "stageId": stage_id,
                    "sessionId": sid,
                    "operationId": operation_id,
                    "kind": kind,
                    "createdAt": prior["createdAt"] if prior else now(),
                },
            )

    def release_courses(self, operation_id, session_id=None):
        with self.store.transaction():
            sql = "DELETE FROM records WHERE kind='course_operation' AND json_extract(body,'$.operationId')=?"
            params = [operation_id]
            if session_id:
                sql += " AND json_extract(body,'$.sessionId')=?"
                params.append(session_id)
            self.store.db.execute(sql, params)

    def user_authorize(self, session_id, stage_id, operation_id=None):
        session = self.store.require_session(session_id)
        stage = self.stage(stage_id)
        if session["pendingQuestion"]:
            fail("WAITING_FOR_USER", "请先回答当前问题，再编辑讲稿或配音")
        if session["state"] == "running":
            fail("RUN_ACTIVE", "Agent 正在制作，暂时无法编辑或配音")
        approval = self.store.find("course_approval", stage_id)
        if not approval or approval.get("planHash") != digest(stage.approvedPlan.model_dump()):
            fail("PLAN_NOT_APPROVED", "目标课程方案需要先确认")
        operation = session.get("operation")
        if operation and operation.get("id") != operation_id:
            fail("OPERATION_ACTIVE", "当前会话有讲稿或配音操作，请等待完成")
        occupancy = self.store.find("course_operation", stage_id)
        if occupancy and occupancy.get("operationId") != operation_id:
            fail("COURSE_BUSY", f"课程被对话 {occupancy['sessionId']} 占用，请等待或停止运行")

    def acquire_operation(self, session_id, stage_id, operation_id, kind):
        self.user_authorize(session_id, stage_id)
        with self.store.transaction():
            self.claim_course(session_id, stage_id, operation_id, kind)
            self.store.patch_session(session_id, operation={"id": operation_id, "kind": kind})

    def release_operation(self, session_id, operation_id):
        with self.store.transaction():
            session = self.store.get("session", session_id)
            if (session.get("operation") or {}).get("id") == operation_id:
                self.store.patch_session(session_id, operation=None)
            self.release_courses(operation_id, session_id)

    def summary(self, stage):
        from backend.smartmicro.domain.course.status import CourseStatus

        return CourseStatus(self).calculate(stage)

    def list_summaries(self) -> list[dict]:
        summaries = []
        for stage in self.store.list("stage"):
            if not self.store.owned("stage", stage["id"]):
                continue
            view = self.view(stage["id"])
            summaries.append(
                {key: view[key] for key in ("id", "title", "revision", "status", "outstanding", "updatedAt")}
            )
        return summaries

    def view(self, id):
        stage = self.stage(id)
        summary = self.summary(stage)
        stage.status = "ready" if summary["ready"] else "needs_attention" if stage.scenes else "draft"
        stage.outstanding = summary["outstanding"]
        return stage.model_dump()
