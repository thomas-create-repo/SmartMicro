import asyncio

from pydantic import Field

from backend.smartmicro.domain.session.run_context import RunContext
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import Model, digest, uid
from backend.smartmicro.infra.config import settings
from backend.smartmicro.infra.store import now


class Message(Model):
    messageId: str = Field(min_length=1, max_length=200)
    text: str = Field(default="", max_length=30000)
    questionId: str | None = None
    planVersion: int | None = None
    approve: bool = False
    stageId: str | None = None
    targetStageIds: list[str] = Field(default_factory=list, max_length=20)


class RuntimeLifecycleMixin:
    def __init__(self, store, courses, tools):
        self.store, self.courses, self.tools = store, courses, tools
        self.context = RunContext(courses)
        self.tasks = {}
        self.processes = {}
        self.write_locks = {}
        for occupancy in store.list("course_operation"):
            courses.release_courses(occupancy["operationId"])
        for session in store.list("session"):
            if session["state"] == "running" or (session.get("operation") or {}).get("kind") == "agent":
                store.patch_session(
                    session["id"], state="waiting_for_user" if session["pendingQuestion"] else "failed", operation=None
                )
                if session.get("runId") and store.find("run", session["runId"]):
                    self.preserve_goals(session["id"], session["runId"])
                store.event(
                    session["id"], "interrupted", {"message": "服务重启导致运行中断；已保存成果保留，可发送继续请求"}
                )

    async def submit(self, sid, message):
        self.store.require_session(sid)
        prior = self.store.find("message", sid + ":" + message.messageId)
        if prior:
            request = message.model_dump()
            legacy_hash = (
                digest({k: v for k, v in request.items() if k not in ("stageId", "targetStageIds")})
                if "stageId" not in message.model_fields_set and "targetStageIds" not in message.model_fields_set
                else None
            )
            if prior.get("requestHash") not in (digest(request), legacy_hash):
                fail("MESSAGE_CONFLICT", "同一消息标识不能对应不同内容")
            return prior["accepted"]
        session = self.store.require_session(sid)
        if sid in self.tasks and session["pendingQuestion"] and message.questionId == session["pendingQuestion"]["id"]:
            try:
                await asyncio.wait_for(asyncio.shield(self.tasks[sid]), 5)
            except TimeoutError:
                fail("RUN_ACTIVE", "正在结束提问，请稍后重试回答")
            session = self.store.get("session", sid)
        if session.get("operation"):
            fail("OPERATION_ACTIVE", "当前会话有讲稿或配音操作，请等待完成")
        if sid in self.tasks or session["state"] == "running":
            fail("RUN_ACTIVE", "当前会话正在制作，请等待或停止后继续")
        if not message.text.strip() and not message.approve:
            fail("EMPTY_MESSAGE", "请输入需求或回答")
        question = session["pendingQuestion"]
        run_id = uid("run")
        preview = message.stageId if "stageId" in message.model_fields_set else session.get("activeStageId")
        targets = list(dict.fromkeys(message.targetStageIds))
        for target in ([preview] if preview else []) + targets:
            self.courses.scope(sid, target)
        text = settings.redact(message.text or "我确认当前完整课程方案，请开始制作。")
        approval = None
        previous = self.store.find("run", question.get("runId", "")) if question else None
        answer_chain = (previous or {}).get("answerChain", []) + ([question["id"]] if question else [])
        with self.store.transaction():
            if question:
                if message.questionId != question["id"]:
                    fail("QUESTION_MISMATCH", "回答必须关联当前待回答问题")
                if question["kind"] == "plan_approval":
                    if message.planVersion != question["planVersion"]:
                        fail("PLAN_VERSION", "方案已更新，请确认当前版本")
                    if message.approve:
                        approval = self.courses.approve(sid, question, run_id)
                    else:
                        approval = self.store.get("plan_approval", question["id"])
                        self.store.put("plan_approval", question["id"], {**approval, "state": "rejected"})
                session["pendingQuestion"] = None
            elif message.questionId or message.approve:
                fail("NO_QUESTION", "当前没有可批准的问题")
            session.update(state="running", runId=run_id, operation={"kind": "agent", "id": run_id})
            accepted = {"sessionId": sid, "runId": run_id}
            self.store.put("session", sid, session)
            self.store.put(
                "message",
                sid + ":" + message.messageId,
                {
                    "sessionId": sid,
                    "messageId": message.messageId,
                    "text": text,
                    "questionId": message.questionId,
                    "stageId": preview,
                    "targetStageIds": targets,
                    "accepted": accepted,
                    "requestHash": digest(message.model_dump()),
                },
            )
            self.store.put(
                "run",
                run_id,
                {
                    "id": run_id,
                    "sessionId": sid,
                    "state": "running",
                    "createdAt": now(),
                    "previewStageId": preview,
                    "targetStageIds": targets,
                    "sourceMessageId": message.messageId,
                    "answerChain": answer_chain,
                    "answeredQuestion": question,
                    "previousRequest": self.store.find(
                        "message", sid + ":" + (previous or {}).get("sourceMessageId", "")
                    )
                    if question
                    else None,
                    "metadataVersion": 4,
                },
            )
            self.context.ensure(sid, run_id)
            if message.approve and approval and approval["kind"] == "update":
                self.context.approval(sid, run_id, approval["stageId"], approval["approvalId"])
            if not session.get("title"):
                self.store.patch_session(sid, title=text[:50])
            self.store.event(
                sid,
                "message_submitted",
                {
                    "text": text,
                    "messageId": message.messageId,
                    "questionId": message.questionId,
                    "stageId": preview,
                    "targetStageIds": targets,
                },
            )
            if question:
                self.store.put(
                    "question",
                    question["id"],
                    {**question, "answer": text, "approved": message.approve, "answeredAt": now()},
                )
                self.store.event(
                    sid,
                    "question_answered",
                    {
                        "questionId": question["id"],
                        "answer": text,
                        "approved": message.approve,
                        "messageId": message.messageId,
                    },
                )
            self.store.put(
                "chat",
                message.messageId,
                {"id": message.messageId, "sessionId": sid, "role": "user", "text": text, "createdAt": now()},
            )
            self.store.event(sid, "run_started", accepted)
        task = asyncio.create_task(self.run(session, text, bool(question), message.messageId))
        self.tasks[sid] = task
        task.add_done_callback(lambda _: self.tasks.pop(sid, None))
        return accepted

    async def cancel(self, run):
        record = self.store.get("run", run)
        sid = record["sessionId"]
        current = self.store.get("session", sid)
        if current["runId"] != run:
            fail("RUN_OLD", "不能取消旧运行")
        if record["state"] != "running":
            return {"state": record["state"]}
        with self.store.transaction():
            self.store.patch_session(sid, state="cancelled")
            self.store.put("run", run, {**record, "state": "cancelled", "settledAt": now()})
            self.store.event(sid, "run_cancelled", {"runId": run})
        if process := self.processes.get(run):
            try:
                await self.send(process, current, "cancel_run")
            except (BrokenPipeError, ConnectionResetError):
                pass
        if task := self.tasks.get(sid):
            task.cancel()
        return {"state": "cancelled"}

    async def close(self):
        for task in list(self.tasks.values()):
            task.cancel()
        await asyncio.gather(*self.tasks.values(), return_exceptions=True)
