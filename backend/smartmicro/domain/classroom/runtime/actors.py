"""Checkpointed director/actor graph. Browser effects never count as success on send."""

import json
import re

from backend.smartmicro.domain.classroom.prompts import actor_prompt, director_prompt
from backend.smartmicro.domain.classroom.tools import capability_instructions, tool_schemas
from backend.smartmicro.domain.shared.errors import fail

from .common import sentences


class ClassroomActorsMixin:
    async def director(self, state):
        session = self.active(state)
        if state["count"] == 0 and state["initiator"]:
            actor = state["initiator"]
            return {"actor": actor, "toolCount": 0, "messages": []}
        if state["spent"] >= self.config.classroom_generation_timeout_seconds:
            self.write("budget_reached", {"message": "本轮生成时间预算已达到，等待你追问或继续讲课"})
            return {"actor": "wait", "waitReason": "budget_reached"}
        # Recent labelled excerpts and participant previews mirror the original.
        # Metadata, not text prefixes, identifies human and AI speakers.
        rows = self.store.db.execute(
            "SELECT body FROM learning_events WHERE dialogue=? AND classroom=? AND json_extract(body,'$.kind') IN ('user_message','message_end') ORDER BY seq DESC LIMIT 10",
            (state["dialogueId"], state["classroomId"]),
        )
        history = []
        for row in rows:
            event = json.loads(row["body"])
            text = event["data"].get("text") or ""
            if text:
                history.insert(
                    0,
                    {
                        "kind": event["kind"],
                        "speakerId": event.get("speakerId") or "user",
                        "text": text[:200],
                        "truncated": len(text) > 200,
                    },
                )
        evidence = json.dumps(
            {
                "question": state["question"],
                "context": self.rooms.context(state["classroomId"]),
                "history": history,
                "turnCount": state["count"],
                "responded": [
                    {"speakerId": item["speakerId"], "text": item["text"][:200], "truncated": len(item["text"]) > 200}
                    for item in state["history"][-10:]
                ],
                "spokenRoleIds": sorted({item["speakerId"] for item in state["history"]}),
                "currentRound": state["history"][-8:],
            },
            ensure_ascii=False,
        )
        prompt = director_prompt(
            state["count"], state["initiator"], history, state["history"], session["roles"], state["question"]
        )
        saved = self.store.find(
            "learning_op", state["classroomId"] + ":" + state["roundId"] + ":director:" + str(state["count"])
        )
        if saved:
            prompt = saved["arguments"]["system"]
            evidence = saved["arguments"]["messages"][0]["content"]
        result, elapsed = await self.paid(
            state,
            "director:" + str(state["count"]),
            "model",
            {"system": prompt, "messages": [{"role": "user", "content": evidence}]},
            lambda: self.model.generate(prompt, [{"role": "user", "content": evidence}], [], lambda _: None),
        )
        try:
            decision = json.loads(result["text"].strip().removeprefix("```json").removesuffix("```").strip())
            selected = decision.get("next_agent", decision.get("next"))
            actor = {"USER": "wait", "END": "end"}.get(selected, selected)
        except (ValueError, KeyError, TypeError):
            fail("CLASSROOM_DIRECTOR", "调度器没有返回有效下一角色")
        if actor not in ("teacher", "curious", "notetaker", "thinker", "wait", "end"):
            fail("CLASSROOM_DIRECTOR", "调度器返回未知角色")
        if actor == "end" and "next_agent" not in decision and decision.get("reason") != "topic_complete":
            fail("CLASSROOM_DIRECTOR", "调度器结束原因无效")
        if len(state["history"]) >= 2 and state["history"][-1] == state["history"][-2]:
            actor = "wait"
            self.write("budget_reached", {"message": "检测到重复无进展，等待你继续"})
        return {
            "waitReason": "no_progress"
            if len(state["history"]) >= 2 and state["history"][-1] == state["history"][-2]
            else "",
            "endReason": "topic_complete" if actor == "end" else "",
            "actor": actor,
            "spent": state["spent"] + elapsed,
            "toolCount": 0,
            "messages": [],
        }

    async def actor(self, state):
        session = self.active(state)
        role = next((r for r in session["roles"] if r["id"] == state["actor"]), None)
        if role is None or role["id"] not in ("teacher", "curious", "notetaker", "thinker"):
            fail("CLASSROOM_TOOL_ROLE", "无法识别当前课堂角色，不能请求模型")
        prompt = actor_prompt(role, session["roles"], state["history"], state["initiator"], state["question"])
        context = self.rooms.context(state["classroomId"])
        tools = tool_schemas(role["id"], context["type"])
        prompt += capability_instructions(tools)
        prompt += "\n\n# Automatically supplied classroom evidence\n" + json.dumps(context, ensure_ascii=False)
        messages = state["messages"] or [
            *self.bounded_history(state["classroomId"]),
            {"role": "user", "content": "本轮问题/讨论：" + state["question"]},
        ]
        # Old checkpoints may carry a standalone evidence message. New intent
        # uses one refreshed system section; saved intent below stays frozen.
        messages = [
            m
            for m in messages
            if not (m.get("role") == "user" and str(m.get("content", "")).startswith("当前页真实证据："))
        ]
        if (
            state["toolCount"] >= self.config.classroom_max_tool_calls
            or state["spent"] >= self.config.classroom_generation_timeout_seconds
        ):
            self.write("budget_reached", {"message": "老师演示工具达到预算，等待用户"})
            return {"actor": "wait", "chunks": [], "result": {"calls": [], "text": ""}, "waitReason": "budget_reached"}
        message_id = state["roundId"] + ":message:" + str(state["modelCount"])
        saved = self.store.find(
            "learning_op", state["classroomId"] + ":" + state["roundId"] + ":actor:" + str(state["modelCount"])
        )
        policy = {
            "version": 2,
            "sceneId": context["sceneId"],
            "tools": tools,
            "roundId": state["roundId"],
            "generation": state["generation"],
            "instanceId": session["cursor"]["instanceId"],
        }
        arguments = {"system": prompt, "messages": messages, "actor": role["id"], "toolPolicy": policy}
        if saved:
            if saved["arguments"]["actor"] != role["id"]:
                fail("REQUEST_CONFLICT", "恢复角色与原模型操作不一致")
            # Frozen intent and hash must survive upgrade/replay. Completed
            # operations never call the provider again; effects are reauthorized.
            arguments = saved["arguments"]
            if saved["state"] == "pending" and arguments.get("toolPolicy") != policy:
                fail("CLASSROOM_TOOL_POLICY", "旧模型操作缺少当前工具权限或页面已变化，已保留记录；请重新提问")
            prompt, messages = arguments["system"], arguments["messages"]
        self.write("message_start", {}, speakerId=role["id"], messageId=message_id)
        result, elapsed = await self.paid(
            state,
            "actor:" + str(state["modelCount"]),
            "model",
            arguments,
            lambda: self.model.generate(
                prompt,
                messages,
                tools,
                lambda delta: self.write("text_delta", {"text": delta}, speakerId=role["id"], messageId=message_id),
            ),
        )
        # Reject explicit forged dialogue instead of voicing it as one actor.
        # Merely addressing a classmate by name remains allowed.
        labels = {"teacher": "老师", "curious": "好奇宝宝", "notetaker": "笔记员", "thinker": "思考者"}
        others = "|".join(re.escape(name) for rid, name in labels.items() if rid != role["id"])
        if re.search(r"(?:^|[\n：:；;])\s*(?:" + others + r")\s*(?:[:：]|——)", result["text"]):
            self.write(
                "message_end",
                {"text": result["text"], "finishReason": "role_conflict", "usage": result["usage"]},
                speakerId=role["id"],
                messageId=message_id,
            )
            fail("CLASSROOM_ROLE_REPLY", "角色回复冒充其他同学或老师，已停止配音；请追问或继续讲课")
        self.write(
            "message_end",
            {"text": result["text"], "finishReason": result["finishReason"], "usage": result["usage"]},
            speakerId=role["id"],
            messageId=message_id,
        )
        calls = [
            {"id": c["id"], "type": "function", "function": {"name": c["name"], "arguments": c["arguments"]}}
            for c in result["calls"]
        ]
        assistant = {"role": "assistant", "content": result["text"] or None}
        if calls:
            assistant["tool_calls"] = calls
        history = state["history"] + ([{"speakerId": role["id"], "text": result["text"]}] if result["text"] else [])
        # Calls are processed after any preceding speech, then the actor sees actual receipts.
        return {
            "result": result,
            "messages": [*messages, assistant],
            "callIndex": 0,
            "chunks": sentences(result["text"]),
            "chunkIndex": 0,
            "messageId": message_id,
            "history": history,
            "spent": state["spent"] + elapsed,
            "modelCount": state["modelCount"] + 1,
            "count": state["count"] + (0 if calls else 1),
            "pendingId": "",
        }

    def authorize_effect(self, state, call, previous=None):
        """Authorize against the saved model intent, never a newly selected page."""
        self.active(state)
        model_op = self.store.find(
            "learning_op", state["classroomId"] + ":" + state["roundId"] + ":actor:" + str(state["modelCount"] - 1)
        )
        if not model_op or model_op["generation"] != state["generation"] or model_op["roundId"] != state["roundId"]:
            fail("CLASSROOM_TOOL_POLICY", "缺少工具调用的原模型意图，不能安全续接")
        binding = model_op["arguments"].get("toolPolicy") or {}
        original_calls = (model_op.get("result") or {}).get("calls", [])
        if model_op["state"] != "completed" or not any(
            c.get("id") == call["id"] and c.get("name") == call["name"] and c.get("parameters") == call["parameters"]
            for c in original_calls
        ):
            fail("CLASSROOM_TOOL_POLICY", "工具调用与已保存模型结果不一致")
        if model_op["arguments"].get("actor") != state["actor"] or binding.get("sceneId") != state["sceneId"]:
            fail("CLASSROOM_TOOL_POLICY", "原角色或页面绑定无效，不能安全续接")
        version = binding.get("version")
        if version not in (1, 2) or call["name"] not in {t["name"] for t in binding.get("tools", [])}:
            fail("CLASSROOM_TOOL_POLICY", "工具不在原请求权限内")
        if version == 2 and (
            binding.get("roundId") != state["roundId"]
            or binding.get("generation") != state["generation"]
            or "instanceId" not in binding
        ):
            fail("CLASSROOM_TOOL_POLICY", "原执行身份不完整")
        if previous and (
            previous["generation"] != state["generation"]
            or previous["roundId"] != state["roundId"]
            or previous["arguments"].get("sceneId") != binding["sceneId"]
            or previous["arguments"].get("name") != call["name"]
            or (version == 2 and previous["arguments"].get("instanceId") != binding["instanceId"])
            or previous["arguments"].get("parameters") != call["parameters"]
        ):
            fail("CLASSROOM_STALE", "保存的演示身份与原请求不一致")
        self.rooms.validate_tool(
            state["classroomId"],
            state["actor"],
            call["name"],
            call["parameters"],
            bound_scene_id=binding["sceneId"],
            legacy=version == 1,
        )
        return binding
