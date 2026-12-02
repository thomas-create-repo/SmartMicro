from backend.smartmicro.agent.tools.catalog import TOOLS
from backend.smartmicro.agent.tools.execution import ToolExecutionMixin
from backend.smartmicro.agent.tools.result import success
from backend.smartmicro.domain.session.operations import OperationRecord
from backend.smartmicro.domain.session.run_context import RunContext, active_operation
from backend.smartmicro.domain.shared.errors import fail


class Tools(ToolExecutionMixin):
    def __init__(self, courses, providers, inspection, narration):
        self.courses, self.providers, self.inspection = courses, providers, inspection
        self.store = courses.store
        self.narration = narration
        self.context = RunContext(courses)
        self.operations = OperationRecord(self.store)

    async def call(self, session_id, run_id, request_id, name, raw, on_progress=None):
        self.store.require_session(session_id)
        run = self.store.find("run", run_id)
        if not run or run["sessionId"] != session_id:
            fail("RUN_SCOPE", "运行不属于当前对话")
        operation, cached = self.operations.begin(session_id, run_id, request_id, name, raw)
        if cached:
            return cached
        context = None
        before = None
        changes = {}
        token = None
        try:
            if name == "set_course_tasks":
                fail("TOOL_REMOVED", "任务登记工具已移除；请读取目标课程/页面后直接调用业务工具，旧历史仍可查看")
            if name not in TOOLS:
                fail("UNKNOWN_TOOL", "工具不在白名单中")
            args = TOOLS[name][0].model_validate(raw)
            args = getattr(args, "root", args)
            session = self.store.require_session(session_id)
            if session["runId"] != run_id or session["state"] != "running" or session["pendingQuestion"]:
                fail("WAITING_OR_STOPPED", "当前运行已停止或等待用户，禁止继续调用工具")
            self.context.ensure(session_id, run_id)
            target_id = getattr(args, "stageId", None)
            if target_id:
                self.courses.scope(session_id, target_id)
            context = self.context.select(session_id, run_id, name, args)
            if context:
                self.courses.scope(session_id, target_id, True)
            before = self.courses.stage(target_id) if target_id else None
            if before:
                operation["inputRevision"] = before.revision
            token = active_operation.set(context)
            data = await self.execute(session_id, run_id, request_id, name, args, on_progress)
            self.context.observe(session_id, run_id, name, args, data)
            if context:
                self.context.record(context, before, data)
            target_id = target_id or (data.get("stageId") if isinstance(data, dict) else None)
            if target_id:
                self.store.link_course(session_id, target_id)
                after = self.courses.stage(target_id)
                if isinstance(data, dict):
                    data.setdefault("stageId", target_id)
                    for issue in data.get("issues", []):
                        if isinstance(issue, dict):
                            issue.setdefault("stageId", target_id)
                if before and before.id == after.id:
                    changes = self.courses.changes(before, after)
                    if isinstance(data, dict) and name not in (
                        "read_stage",
                        "grep_stage",
                        "list_scenes",
                        "fetch_url",
                        "web_search",
                        "render_scene_preview",
                        "check_scene",
                    ):
                        data.setdefault("changes", changes)
            result = success(name, data, waiting=name == "ask_user")
            if (
                name == "check_scene"
                and data.get("executed") is False
                and any(i.get("code") in ("BROWSER_MISSING", "FRONTEND_MISSING") for i in data.get("issues", []))
            ):
                self.store.put("run", run_id, {**self.store.get("run", run_id), "haltFeedback": True})
            if name == "generate_tts" and any(
                v["status"] in ("uncertain", "not_run", "cancelled") for v in data["segments"]
            ):
                self.store.put("run", run_id, {**self.store.get("run", run_id), "haltFeedback": True})
            return self.operations.finish(operation, result, changes)
        except BaseException as exc:
            if context and before:
                self.context.record(context, before, error=exc)
            self.operations.fail(operation, exc)
            raise
        finally:
            if token is not None:
                active_operation.reset(token)
