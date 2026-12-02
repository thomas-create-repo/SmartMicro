"""Durable learning records, ownership, fences and browser execution receipts."""

from backend.smartmicro.domain.classroom.models import (
    ClassroomAck,
    ClassroomCommand,
)
from backend.smartmicro.domain.classroom.tools import available_tool_names
from backend.smartmicro.domain.course.models import Action, Stage
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import digest


def fingerprint(stage):
    return digest(
        {
            "plan": stage.approvedPlan.model_dump(),
            "theme": stage.theme.model_dump(),
            "teacher": stage.teacher.model_dump() if stage.teacher else None,
            "scenes": [s.model_dump() for s in stage.scenes],
        }
    )


class ClassroomCommandsMixin:
    def validate_tool(self, cid, speaker, name, parameters, *, bound_scene_id=None, legacy=False):
        if speaker != "teacher":
            fail("CLASSROOM_TOOL_ROLE", "同学只能发言，不得操作课件")
        context = self.context(cid)
        if name not in available_tool_names(speaker, context["type"]):
            fail("CLASSROOM_TOOL_PAGE", f"当前角色和页面（{context['type']}）不支持工具 {name}")
        if not isinstance(parameters, dict):
            fail("CLASSROOM_TOOL_ARGS", "课堂工具参数必须为对象")
        pointer = name in ("spotlight", "laser")
        if pointer and bound_scene_id != context["sceneId"]:
            fail("CLASSROOM_PAGE", "指示请求缺少有效的原页面绑定或页面已切换")
        if (not pointer or legacy) and parameters.get("sceneId") != context["sceneId"]:
            fail("CLASSROOM_PAGE", "演示工具只能作用于当前页")
        fields = {
            "spotlight": {"elementId"},
            "laser": {"elementId"},
            "widget_setState": {"state"},
            "widget_highlight": {"target"},
            "widget_annotation": {"target", "content"},
            "widget_reveal": {"target"},
        }
        expected = fields[name] | ({"sceneId"} if not pointer or legacy else set())
        if set(parameters) != expected:
            fail("CLASSROOM_TOOL_ARGS", "课堂工具或参数不合法")
        session = self.get(cid, live=True)
        scene = next(s for s in Stage.model_validate(session["stage"]).scenes if s.id == context["sceneId"])
        action = Action(type=name, **{k: v for k, v in parameters.items() if k != "sceneId"})
        if name in ("spotlight", "laser"):
            if scene.type != "slide" or action.elementId not in {e.id for e in scene.content.elements}:
                fail("CLASSROOM_ELEMENT", "指示元素不存在")
        else:
            if scene.type != "interactive":
                fail("CLASSROOM_PAGE", "当前页面不是实验")
            if name == "widget_setState":
                scene.content.validate_state(action.state)
            elif action.target not in scene.content.controls:
                fail("CLASSROOM_TARGET", "实验目标不在声明控件中")
            if len(action.content) > 500:
                fail("CLASSROOM_TOOL_ARGS", "实验注释过长")
        return None

    async def command(self, cid, args: ClassroomCommand):
        self.get(cid, live=args.kind not in ("stop", "pause"))
        self.lease(cid, args.controllerId)
        key = cid + ":" + args.requestId
        with self.store.transaction():
            prior = self.store.find("learning_request", key)
            if prior:
                if prior["hash"] != digest(args.model_dump()):
                    legacy = args.model_dump(exclude={"confirmEnd", "expectedDialogueId", "expectedGeneration"})
                    if (
                        args.confirmEnd
                        or args.expectedDialogueId is not None
                        or args.expectedGeneration is not None
                        or prior["hash"] != digest(legacy)
                    ):
                        fail("REQUEST_CONFLICT", "相同课堂请求不能更换参数")
                return self.get(cid)
            self.store.put("learning_request", key, {"hash": digest(args.model_dump()), "state": "accepted"})
        try:
            result = await self.runtime.command(cid, args)
        except BaseException:
            self.store.db.execute("DELETE FROM records WHERE kind='learning_request' AND id=?", (key,))
            raise
        self.store.put("learning_request", key, {"hash": digest(args.model_dump()), "state": "completed"})
        return result

    async def ack(self, cid, args: ClassroomAck):
        session = self.get(cid, live=True)
        self.lease(cid, args.controllerId, acquire=False)
        op = self.store.get("learning_op", args.operationId)
        if args.status == "text_only":
            fail("CLASSROOM_ACK", "仅文字继续须由用户明确选择，不能作为播放完成回执")
        if op["classroomId"] != cid or op["generation"] != args.generation or args.generation != session["generation"]:
            fail("CLASSROOM_STALE", "旧操作回执已失效")
        if op["kind"] not in ("tool", "audio", "restore") or op["arguments"].get("sceneId") != args.sceneId:
            fail("CLASSROOM_ACK", "回执与执行命令不匹配")
        if (
            op["kind"] in ("tool", "restore")
            and op.get("deliveryInstanceId", op["arguments"].get("instanceId")) != args.instanceId
        ):
            fail("CLASSROOM_STALE", "实验实例已切换")
        if args.status == "completed":
            if op["kind"] == "audio" and args.result.get("ended") is not True:
                fail("CLASSROOM_ACK", "语音完成必须提供真实 ended 回执")
            if op["kind"] == "restore" and args.result.get("restored") is not True:
                fail("CLASSROOM_ACK", "播放恢复必须有实际恢复回执")
        result = args.model_dump(exclude={"controllerId"})
        if op["state"] in ("completed", "failed"):
            if op["result"] != result:
                fail("REQUEST_CONFLICT", "同一执行不能提交不同回执")
            return self.get(cid)
        self.finish_op(op, "failed" if args.status == "failed" else "completed", result)
        self.emit(cid, "execution_receipt", result, source="classroom_player")
        return await self.runtime.receipt(cid, op["id"])

    def associate_attempt(self, cid, stage_id, scene, record):
        session = self.get(cid, live=True)
        if session["stageId"] != stage_id or session["cursor"]["sceneId"] != scene.id:
            fail("CLASSROOM_QUIZ", "提交不属于当前课堂测验页")
        record.update(classroomId=cid, contentHash=digest(scene.content.model_dump()))
        self.update(cid, attempts={**session["attempts"], scene.id: record["id"]})
