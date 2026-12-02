"""Checkpointed director/actor graph. Browser effects never count as success on send."""

import json

from langgraph.types import interrupt

from backend.smartmicro.domain.course.models import Teacher
from backend.smartmicro.domain.shared.errors import DomainError, fail
from backend.smartmicro.domain.shared.model import digest


class ClassroomEffectsMixin:
    async def prepare_tool(self, state):
        session = self.active(state)
        call = state["result"]["calls"][state["callIndex"]]
        identity = {"speakerId": state["actor"], "toolCallId": call["id"], "messageId": state["messageId"]}
        self.write("tool_start", {"name": call["name"], "parameters": call["parameters"]}, **identity)
        key = state["roundId"] + ":tool:" + call["id"]
        previous = self.store.find("learning_op", state["classroomId"] + ":" + key)
        # A settled effect is a recorded fact, not a request for re-execution.
        if previous and previous["state"] in ("completed", "failed"):
            old = previous["arguments"]
            if (
                previous["generation"] != state["generation"]
                or previous["roundId"] != state["roundId"]
                or old.get("sceneId") != state["sceneId"]
                or old.get("name") != call["name"]
                or old.get("parameters") != call["parameters"]
            ):
                fail("CLASSROOM_STALE", "保存的已完成演示与原请求不一致")
            result = previous["result"]
            self.write("tool_end", {"name": call["name"], "result": result}, **identity)
            brief = {
                "ok": previous["state"] == "completed",
                "observation": result.get("result"),
                "status": result["status"],
            }
            self.rooms.update(state["classroomId"], state="running", pending=None)
            return {
                "messages": [
                    *state["messages"],
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps(brief, ensure_ascii=False)[:12000],
                    },
                ],
                "callIndex": state["callIndex"] + 1,
                "pendingId": "",
                "toolCount": state["toolCount"] + 1,
            }
        try:
            if state["toolCount"] >= self.config.classroom_max_tool_calls:
                fail("CLASSROOM_TOOL_BUDGET", "本轮角色工具达到上限")
            binding = self.authorize_effect(state, call, previous)
            value = None
        except (DomainError, ValueError) as exc:
            value = {"ok": False, "error": self.config.redact(str(exc))}
        if value is not None:
            self.write("tool_end", {"name": call["name"], "result": value}, **identity)
            return {
                "messages": [
                    *state["messages"],
                    {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(value, ensure_ascii=False)},
                ],
                "callIndex": state["callIndex"] + 1,
                "pendingId": "",
                "toolCount": state["toolCount"] + 1,
            }
        arguments = {
            "name": call["name"],
            "parameters": call["parameters"],
            "sceneId": binding["sceneId"],
            "instanceId": binding.get("instanceId", session["cursor"]["instanceId"]),
            **identity,
        }
        if previous:
            # Browser delivery identity changes on refresh; journal intent does
            # not. This also reconciles a crash between intent and checkpoint.
            arguments = previous["arguments"]
        op = self.rooms.operation(state["classroomId"], key, "tool", arguments)
        if op["state"] in ("completed", "failed"):
            result = op["result"]
            self.write("tool_end", {"name": call["name"], "result": result}, **identity)
            brief = {"ok": op["state"] == "completed", "observation": result.get("result"), "status": result["status"]}
            self.rooms.update(state["classroomId"], state="running", pending=None)
            return {
                "messages": [
                    *state["messages"],
                    {
                        "role": "tool",
                        "tool_call_id": call["id"],
                        "content": json.dumps(brief, ensure_ascii=False)[:12000],
                    },
                ],
                "callIndex": state["callIndex"] + 1,
                "pendingId": "",
                "toolCount": state["toolCount"] + 1,
            }
        if op["state"] != "pending":
            fail("CLASSROOM_UNCERTAIN", "演示结果未知或已撤销，不能自动重复执行")
        delivery = {**arguments, "instanceId": session["cursor"]["instanceId"]}
        delivery["parameters"] = {**call["parameters"], "sceneId": binding["sceneId"]}
        op["deliveryInstanceId"] = delivery["instanceId"]
        self.store.put("learning_op", op["id"], op)
        self.rooms.update(
            state["classroomId"], state="waiting_tool", pending={"kind": "tool", "operationId": op["id"], **delivery}
        )
        self.write("execution_pending", {"operationId": op["id"], "kind": "tool", **delivery}, **identity)
        return {"pendingId": op["id"]}

    async def wait_tool(self, state):
        answer = interrupt({"kind": "tool", "operationId": state["pendingId"]})
        self.active(state)
        op = self.store.get("learning_op", state["pendingId"])
        if answer.get("operationId") != op["id"] or op["state"] not in ("completed", "failed"):
            fail("CLASSROOM_ACK", "演示尚无真实回执")
        result = op["result"]
        call = state["result"]["calls"][state["callIndex"]]
        self.write(
            "tool_end",
            {"name": call["name"], "result": result},
            speakerId=state["actor"],
            toolCallId=call["id"],
            messageId=state["messageId"],
        )
        if op["state"] == "completed":
            receipt = result.get("result") or {}
            changes = {"lastObservation": receipt}
            if isinstance(receipt.get("state"), dict):
                current = self.rooms.get(state["classroomId"])["cursor"]
                changes["cursor"] = {**current, "experimentState": receipt["state"]}
            self.rooms.update(state["classroomId"], **changes)
        self.rooms.update(state["classroomId"], state="running", pending=None)
        brief = {"ok": op["state"] == "completed", "observation": result.get("result"), "status": result["status"]}
        return {
            "messages": [
                *state["messages"],
                {"role": "tool", "tool_call_id": call["id"], "content": json.dumps(brief, ensure_ascii=False)[:12000]},
            ],
            "callIndex": state["callIndex"] + 1,
            "pendingId": "",
            "toolCount": state["toolCount"] + 1,
        }

    async def prepare_audio(self, state):
        session = self.active(state)
        text = state["chunks"][state["chunkIndex"]]
        role = next(r for r in session["roles"] if r["id"] == state["actor"])
        teacher = Teacher(
            model=role["model"], voice=role["voice"], speed=(session["stage"].get("teacher") or {}).get("speed", 1)
        )
        signature = digest(
            [
                session["id"],
                state["roundId"],
                state["messageId"],
                state["chunkIndex"],
                role["id"],
                teacher.model_dump(),
                text,
            ]
        )
        key = "tts:" + state["messageId"] + ":" + str(state["chunkIndex"])
        arguments = {
            "text": text,
            "speakerId": role["id"],
            "voice": role["voice"],
            "model": role["model"],
            "signature": signature,
            "sceneId": session["cursor"]["sceneId"],
        }
        try:
            media, elapsed = await self.paid(
                state,
                key,
                "tts",
                arguments,
                lambda: self.rooms.providers.tts(session["stageId"], text, teacher, signature),
            )
            self.rooms.reference_media(session["id"], media["id"])
            audio_args = {**arguments, "audioId": media["id"], "duration": media["duration"]}
            op = self.rooms.operation(session["id"], state["roundId"] + ":audio:" + signature, "audio", audio_args)
            self.rooms.update(
                session["id"], state="waiting_audio", pending={"kind": "audio", "operationId": op["id"], **audio_args}
            )
            self.write(
                "audio_ready",
                {"kind": "audio", "operationId": op["id"], **audio_args},
                speakerId=role["id"],
                messageId=state["messageId"],
            )
            return {"pendingId": op["id"], "spent": state["spent"] + elapsed}
        except (DomainError, TimeoutError) as exc:
            # Persist the failed segment, still wait for an explicit text-only/retry choice.
            op = self.rooms.operation(session["id"], state["roundId"] + ":audio:" + signature, "audio", arguments)
            self.rooms.update(
                session["id"],
                state="audio_error",
                error=str(exc),
                pending={"kind": "audio", "operationId": op["id"], **arguments, "error": str(exc), "ttsKey": key},
            )
            self.write(
                "audio_error",
                {"operationId": op["id"], "error": str(exc), **arguments},
                speakerId=role["id"],
                messageId=state["messageId"],
            )
            return {"pendingId": op["id"]}

    async def wait_audio(self, state):
        answer = interrupt({"kind": "audio", "operationId": state["pendingId"]})
        self.active(state)
        op = self.store.get("learning_op", state["pendingId"])
        if answer.get("operationId") != op["id"] or op["state"] != "completed":
            fail("CLASSROOM_AUDIO", "语音未播放完成或尚未明确仅文字继续")
        self.write(
            "audio_end",
            {"operationId": op["id"], "status": op["result"]["status"]},
            speakerId=state["actor"],
            messageId=state["messageId"],
        )
        self.rooms.update(state["classroomId"], state="running", pending=None, error=None)
        return {"chunkIndex": state["chunkIndex"] + 1, "pendingId": ""}

    async def end_dialogue(self, state):
        self.active(state)
        cid = state["classroomId"]
        with self.store.transaction():
            self.rooms.set_dialogue_status(cid, "completed", state["endReason"], source="classroom_graph")
            self.rooms.update(cid, state="waiting_lesson", pending=None, error=None)
        return {"pendingId": ""}

    async def wait_user(self, state):
        room = self.rooms.get(state["classroomId"])
        # LangGraph re-enters this node on resume with the PREVIOUS round state.
        # Its pending interrupt receives the new state before the next director.
        if room["generation"] == state["generation"] and room["roundId"] == state["roundId"]:
            self.active(state)
            with self.store.transaction():
                self.rooms.update(state["classroomId"], state="waiting_user", pending=None)
                self.rooms.set_dialogue_status(
                    state["classroomId"], "waiting_user", state.get("waitReason") or None, source="classroom_graph"
                )
            self.write("waiting_user", {"message": "可继续追问，或由你明确继续讲课"})
        answer = interrupt({"kind": "user"})
        if answer.get("kind") != "question":
            fail("CLASSROOM_INPUT", "等待用户节点仅接受新一轮问题")
        return answer["state"]
