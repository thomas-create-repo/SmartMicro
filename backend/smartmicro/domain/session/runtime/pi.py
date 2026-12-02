import asyncio
import json
import os
from pathlib import Path

from pydantic import Field

from backend.smartmicro.agent.tools.result import failure
from backend.smartmicro.domain.session.legacy_tasks import historical_tasks
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import Model
from backend.smartmicro.infra.config import ROOT, settings
from backend.smartmicro.infra.store import now


class Message(Model):
    messageId: str = Field(min_length=1, max_length=200)
    text: str = Field(default="", max_length=30000)
    questionId: str | None = None
    planVersion: int | None = None
    approve: bool = False
    stageId: str | None = None
    targetStageIds: list[str] = Field(default_factory=list, max_length=20)


class RuntimePiMixin:
    async def send(self, process, session, kind, **body):
        lock = self.write_locks.setdefault(session["runId"], asyncio.Lock())
        async with lock:
            process.stdin.write(
                (
                    json.dumps(
                        {
                            "protocolVersion": 2,
                            "sessionId": session["id"],
                            "runId": session["runId"],
                            "type": kind,
                            **body,
                        },
                        ensure_ascii=False,
                    )
                    + "\n"
                ).encode()
            )
            await process.stdin.drain()

    def completion(self, sid, run):
        session = self.store.require_session(sid)
        record = self.store.get("run", run)
        allowed = session["state"] == "running" and not session["pendingQuestion"] and not record.get("haltFeedback")
        feedback = self.context.feedback(sid, run)
        return {**feedback, "allowed": bool(allowed and feedback["courses"])}

    def preserve_goals(self, sid, run):
        self.context.preserve(sid, run)

    async def run(self, session, text, answer, user_message_id):
        sid, run = session["id"], session["runId"]
        process = None
        stderr_task = None
        settled = False
        workers = set()
        tool_lock = asyncio.Lock()

        async def stderr_reader():
            log = settings.data_dir / "logs" / f"{run}.log"
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a") as target:
                while line := await process.stderr.readline():
                    target.write(settings.redact(line.decode(errors="replace")))

        async def execute(message):
            async with tool_lock:
                request = message["requestId"]

                async def progress(value):
                    await self.send(process, session, "tool_progress", requestId=request, result=value)

                try:
                    async with asyncio.timeout(settings.provider_timeout_seconds + 150):
                        result = await self.tools.call(
                            sid, run, request, message["name"], message["args"], on_progress=progress
                        )
                except Exception as exc:
                    result = (
                        self.store.cached_call(run, request)
                        if getattr(exc, "code", "")
                        not in ("REQUEST_CONFLICT", "ACCESS_OWNER", "LEGACY_RECEIPT_UNVERIFIED", "OPERATION_UNCERTAIN")
                        else None
                    )
                    result = result or failure(
                        getattr(exc, "code", "TOOL_ERROR"), str(exc), (message.get("args") or {}).get("stageId")
                    )
                    if getattr(exc, "code", "") in (
                        "MEDIA_UNCERTAIN",
                        "MISSING_CONFIG",
                        "REPAIR_BUDGET",
                        "GENERATION_BUDGET",
                        "BROWSER_MISSING",
                        "FRONTEND_MISSING",
                        "VOICE_INCOMPATIBLE",
                    ):
                        self.store.put("run", run, {**self.store.get("run", run), "haltFeedback": True})
                await self.send(process, session, "tool_result", requestId=request, result=result)

        try:
            if not settings.capabilities()["creation"]["available"]:
                fail("MISSING_CONFIG", "请配置完整 CREATION_* 后重新发送继续请求")
            skill_resources = await asyncio.to_thread(self.courses.begin_skill_run, run)
            env = {
                k: v
                for k, v in os.environ.items()
                if k
                not in {
                    "SILICONFLOW_API_KEY",
                    "DEEPSEEK_API_KEY",
                    "TAVILY_API_KEY",
                    "BAILIAN_API_KEY",
                    "CREATION_API_KEY",
                    "IMAGE_API_KEY",
                    "OPENAI_API_KEY",
                    "ANTHROPIC_API_KEY",
                }
            }
            env["PI_CODING_AGENT_DIR"] = str(settings.data_dir / "pi")
            # Node 22 needs the explicit flag; Node 23+ enables TypeScript stripping by default.
            process = await asyncio.create_subprocess_exec(
                "node",
                "--experimental-strip-types",
                "agent-runtime/main.ts",
                cwd=ROOT,
                env=env,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                limit=24_000_000,
            )
            self.processes[run] = process
            stderr_task = asyncio.create_task(stderr_reader())
            record = self.store.get("run", run)
            linked = [
                self.courses.stage(i)
                for i in self.store.get("session", sid).get("linkedStageIds", [])
                if self.store.owned("stage", i)
            ]
            approvals = [
                {
                    "approvalId": a["approvalId"],
                    "kind": a["kind"],
                    "stageId": a.get("stageId"),
                    "title": a["plan"]["title"],
                    "createdStageId": a.get("createdStageId"),
                }
                for a in self.store.list("plan_approval")
                if a["sessionId"] == sid and a["state"] in ("approved", "created")
            ][:20]
            context = {
                "stageId": record.get("previewStageId"),
                "previewStageId": record.get("previewStageId"),
                "legacyTargetHints": record.get("targetStageIds", []),
                "runContext": self.context.ensure(sid, run),
                "lastRunContext": self.store.get("session", sid).get("lastRunContext"),
                "linkedCourses": {
                    "items": [{"stageId": v.id, "title": v.title, "revision": v.revision} for v in linked[:20]],
                    "total": len(linked),
                    "hasMore": len(linked) > 20,
                },
                "approvals": approvals,
                "legacyTasks": historical_tasks(self.store.get("session", sid), record),
                "answeredQuestion": record.get("answeredQuestion"),
                "previousRequest": record.get("previousRequest"),
                "unresolvedTaskHint": self.store.get("session", sid).get("unresolvedTaskHint"),
                "capabilities": settings.capabilities(),
                "instruction": "依据当前用户正文和对话理解课程/页面及工作，正文优先于预览。先 list_stages 发现并 read_stage/list_scenes 核实目标与版本，再直接调用业务工具。页面操作使用稳定标识，跨课先读取对应课。只执行用户要求与本次新增失效的必要修复，不因目录可读而自动完善全课。歧义 ask_user，保存 candidates/requestText。旧任务和 lastRunContext 只供恢复参考，重新读取实际目标，不作为写入授权。普通明确修改无需例行确认，新课先完整方案批准并传 approvalId。课程就绪来自 CourseStatus，不来自自然语言宣称。",
            }
            await self.send(
                process,
                session,
                "answer_question" if answer else "start_run",
                text=text,
                userMessageId=user_message_id,
                context=context,
                skillResources=skill_resources,
                sessionFile=session["piSessionFile"],
                config={
                    **settings.creation,
                    "thinkingLevel": settings.thinking_level,
                    "contextWindow": settings.creation_context_window,
                    "maxTokens": settings.creation_max_tokens,
                    "compaction": settings.creation_compaction,
                    "maxToolCalls": settings.max_tool_calls,
                    "runTimeoutMs": settings.run_timeout_seconds * 1000,
                    "providerTimeoutMs": settings.provider_timeout_seconds * 1000,
                },
            )
            async with asyncio.timeout(settings.run_timeout_seconds + 10):
                while line := await process.stdout.readline():
                    try:
                        message = json.loads(line)
                    except ValueError:
                        fail("PROTOCOL_FORMAT", "Node stdout 返回了非 JSONL 消息")
                    if (
                        message.get("protocolVersion") != 2
                        or message.get("sessionId") != sid
                        or message.get("runId") != run
                    ):
                        fail("PROTOCOL_SCOPE", "Node 消息版本或关联标识错误")
                    kind = message["type"]
                    if kind in ("session_ready", "session_saved"):
                        file = message.get("sessionFile")
                        if file:
                            path = Path(file).resolve()
                            if not path.is_relative_to((settings.data_dir / "pi/sessions").resolve()):
                                fail("SESSION_PATH", "SDK 会话路径越界")
                            self.store.patch_session(sid, piSessionFile=str(path))
                    elif kind == "skill_diagnostics":
                        diagnostics = {
                            k: v
                            for k, v in message.items()
                            if k not in ("protocolVersion", "sessionId", "runId", "type")
                        }
                        self.store.put("skill_diagnostics", run, diagnostics)
                    elif kind == "pi_event":
                        self.store.pi_event(sid, run, message)
                        await self.send(process, session, "event_ack", seq=message["seq"])
                    elif kind == "tool_request":
                        task = asyncio.create_task(execute(message))
                        workers.add(task)
                    elif kind == "completion_request":
                        await self.send(
                            process,
                            session,
                            "completion_result",
                            requestId=message["requestId"],
                            result=self.completion(sid, run),
                        )
                    elif kind == "failed":
                        fail(message.get("errorCode", "AGENT_FAILED"), settings.redact(message["error"]))
                    elif kind == "settled":
                        # Node only sends this after receiving ACKs for all subscribed events.
                        await asyncio.gather(*workers)
                        settled = True
                        current = self.store.get("session", sid)
                        feedback = self.completion(sid, run)
                        results = feedback.get("courses", [])
                        ready = bool(results) and all(c["ready"] for c in results)
                        state = (
                            "waiting_for_user"
                            if current["pendingQuestion"]
                            else "cancelled"
                            if current["state"] == "cancelled" or message.get("cancelled")
                            else "completed"
                            if ready
                            else "idle"
                        )
                        self.store.patch_session(sid, state=state)
                        self.store.put("run", run, {**self.store.get("run", run), "state": state, "settledAt": now()})
                        compat = (
                            {"stageId": results[0]["stageId"], "outstanding": results[0]["outstanding"]}
                            if len(results) == 1
                            else {"stageId": None, "outstanding": []}
                        )
                        self.store.event(sid, "run_settled", {"state": state, "courses": results, **compat})
                        break
                    else:
                        fail("PROTOCOL_TYPE", "未知 Node 协议消息")
            if not settled:
                fail("PROCESS_EXIT", f"Agent 子进程在结算前退出，退出码 {process.returncode}")
        except asyncio.CancelledError:
            self.store.patch_session(sid, state="cancelled")
            record = self.store.get("run", run)
            if record["state"] != "cancelled":
                self.store.put("run", run, {**record, "state": "cancelled", "settledAt": now()})
                self.store.event(sid, "run_cancelled", {"runId": run})
        except Exception as exc:
            current = self.store.get("session", sid)
            state = (
                "waiting_for_user"
                if current["pendingQuestion"]
                else "cancelled"
                if current["state"] == "cancelled"
                else "failed"
            )
            self.store.patch_session(sid, state=state)
            self.store.put(
                "run", run, {**self.store.get("run", run), "state": state, "error": settings.redact(str(exc))}
            )
            self.store.event(sid, "run_failed", {"state": state, "error": settings.redact(str(exc))[:2000]})
        finally:
            for task in workers:
                if not task.done():
                    task.cancel()
            await asyncio.gather(*workers, return_exceptions=True)
            try:
                self.preserve_goals(sid, run)
            finally:
                self.courses.release_courses(run, sid)
            current = self.store.get("session", sid)
            if (current.get("operation") or {}).get("id") == run:
                self.store.patch_session(sid, operation=None)
            if process and process.returncode is None:
                process.terminate()
                try:
                    await asyncio.wait_for(process.wait(), 3)
                except TimeoutError:
                    process.kill()
                    await process.wait()
            if stderr_task:
                await stderr_task
            self.processes.pop(run, None)
            self.write_locks.pop(run, None)
            self.courses.end_skill_run(run)
