"""Durable learning records, ownership, fences and browser execution receipts."""

import json

from backend.smartmicro.domain.classroom.models import (
    ClassroomProgress,
    PlaybackCursor,
)
from backend.smartmicro.domain.course.models import Stage
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import digest, uid
from backend.smartmicro.infra.store import now


def fingerprint(stage):
    return digest(
        {
            "plan": stage.approvedPlan.model_dump(),
            "theme": stage.theme.model_dump(),
            "teacher": stage.teacher.model_dump() if stage.teacher else None,
            "scenes": [s.model_dump() for s in stage.scenes],
        }
    )


class ClassroomProgressMixin:
    def cursor(self, session, cursor: PlaybackCursor):
        stage = Stage.model_validate(session["stage"])
        scene = next((s for s in stage.scenes if s.id == cursor.sceneId), None)
        if not scene:
            fail("CLASSROOM_PAGE", "播放位置不属于当前课程")
        if cursor.actionId:
            action = next((a for a in scene.actions if a.id == cursor.actionId), None)
            if not action:
                fail("CLASSROOM_ACTION", "播放动作不存在，不能使用数组下标恢复")
            if cursor.audioId or cursor.audioSignature:
                if (
                    action.type != "speech"
                    or cursor.audioId != action.audioId
                    or cursor.audioSignature != action.audioSignature
                ):
                    fail("CLASSROOM_AUDIO", "播放语音与当前动作不一致")
                if action.duration and cursor.audioTime > action.duration + 1:
                    fail("CLASSROOM_AUDIO", "音频位置超出当前片段")
        elif cursor.audioId or cursor.audioSignature or cursor.audioTime:
            fail("CLASSROOM_AUDIO", "音频位置必须关联稳定动作")
        if cursor.experimentState is not None:
            if scene.type != "interactive":
                fail("CLASSROOM_STATE", "非实验页不能提交实验状态")
            scene.content.validate_state(cursor.experimentState)
        if len(json.dumps(cursor.model_dump())) > 100000:
            fail("CLASSROOM_STATE", "播放现场过大")
        return cursor.model_dump()

    def progress(self, cid, args: ClassroomProgress):
        session = self.get(cid, live=True)
        self.lease(cid, args.controllerId, acquire=False)
        if args.generation != session["generation"]:
            fail("CLASSROOM_STALE", "旧轮次播放进度已失效")
        cursor = self.cursor(session, args.cursor)
        if session["state"] not in ("paused", "lecture", "discussion_prompt"):
            if cursor["sceneId"] != session["cursor"]["sceneId"] or args.markerId:
                fail("CLASSROOM_STALE", "互动期间不能由播放进度切页或触发新讨论，请使用课堂命令")
        changes = {"cursor": cursor}
        if args.markerId:
            scene = next(s for s in session["stage"]["scenes"] if s["id"] == cursor["sceneId"])
            marker = next((a for a in scene["actions"] if a["id"] == args.markerId and a["type"] == "discussion"), None)
            if not marker:
                fail("CLASSROOM_MARKER", "当前页没有该讨论点")
            if args.markerId not in session["consumedDiscussions"]:
                changes.update(state="discussion_prompt", pending={"kind": "discussion", "marker": marker})
        elif session["state"] in ("paused", "lecture"):
            changes["state"] = "lecture" if args.cursor.playing else "paused"
        return self.update(cid, **changes)

    def emit(self, cid, kind, data=None, *, source="classroom_service", **identity):
        session = self.get(cid)
        with self.store.transaction():
            event = {
                "eventId": uid("event"),
                "classroomId": cid,
                "roundId": session["roundId"],
                "dialogueId": session.get("activeDialogueId"),
                "generation": session["generation"],
                "source": source,
                "kind": kind,
                "speakerId": None,
                "messageId": None,
                "toolCallId": None,
                "sceneId": session["cursor"]["sceneId"],
                "data": data or {},
                "createdAt": now(),
                **identity,
            }
            # Redact before saving so credentials never enter history/details.
            event = json.loads(self.config.redact(json.dumps(event, ensure_ascii=False)))
            row = self.store.db.execute(
                "INSERT INTO learning_events(classroom,event_id,body,dialogue) VALUES(?,?,?,?)",
                (cid, event["eventId"], json.dumps(event, ensure_ascii=False), event.get("dialogueId")),
            )
            event["seq"] = row.lastrowid
        return event

    def events(self, cid, after=0, limit=200):
        self.get(cid)
        return [
            {**json.loads(r["body"]), "dialogueId": r["dialogue"], "seq": r["seq"]}
            for r in self.store.db.execute(
                "SELECT seq,body,dialogue FROM learning_events WHERE classroom=? AND seq>? ORDER BY seq LIMIT ?",
                (cid, after, min(max(limit, 1), 500)),
            )
        ]

    def operation(self, cid, key, kind, arguments):
        session = self.get(cid)
        operation_id = cid + ":" + key
        with self.store.transaction():
            operation = self.store.find("learning_op", operation_id)
            if operation:
                if operation["requestHash"] != digest(arguments):
                    fail("REQUEST_CONFLICT", "同一课堂操作的参数已变化")
                return operation
            operation = {
                "id": operation_id,
                "classroomId": cid,
                "roundId": session["roundId"],
                "generation": session["generation"],
                "kind": kind,
                "requestHash": digest(arguments),
                "arguments": arguments,
                "state": "pending",
                "result": None,
                "createdAt": now(),
                "updatedAt": now(),
            }
            return self.store.put("learning_op", operation_id, operation)

    def finish_op(self, operation, state, result=None):
        operation = {**operation, "state": state, "result": result, "updatedAt": now()}
        self.store.put("learning_op", operation["id"], operation)
        return operation

    def tool_details(self, cid: str, call_id: str, round_id: str) -> dict:
        self.get(cid)
        result = {}
        for row in self.store.db.execute("SELECT body FROM learning_events WHERE classroom=? ORDER BY seq", (cid,)):
            event = json.loads(row["body"])
            if event.get("toolCallId") == call_id and event.get("roundId") == round_id:
                if event["kind"] == "tool_start":
                    result["parameters"] = event["data"]["parameters"]
                if event["kind"] == "tool_end":
                    result["result"] = event["data"]["result"]
        return result

    def context(self, cid):
        session = self.get(cid, live=True)
        scene = next(s for s in session["stage"]["scenes"] if s["id"] == session["cursor"]["sceneId"])
        context = {
            "stageId": session["stageId"],
            "sceneId": scene["id"],
            "title": scene["title"],
            "brief": scene["brief"],
            "type": scene["type"],
            "objectives": session["stage"]["approvedPlan"]["objectives"],
        }
        scenes = session["stage"]["scenes"]
        context.update(
            course={"title": session["stage"]["title"], "description": session["stage"].get("description", "")},
            totalScenes=len(scenes),
            sceneDirectory=[{k: s[k] for k in ("id", "title", "type")} for s in scenes[:5]],
            remainingScenes=max(0, len(scenes) - 5),
        )
        if scene["type"] == "slide":
            context["elements"] = [
                {k: e.get(k) for k in ("id", "type", "text", "alt", "rows", "points")}
                for e in scene["content"]["elements"]
            ]
        elif scene["type"] == "interactive":
            context["experiment"] = {
                k: scene["content"][k] for k in ("variables", "controls", "presets", "initialState")
            }
            context["observed"] = session.get("lastObservation") or session["cursor"].get("experimentState")
        else:
            context["questions"] = [{k: q[k] for k in ("id", "text", "options")} for q in scene["content"]["questions"]]
            record = self.store.find("attempt", session["attempts"].get(scene["id"], ""))
            if record and record.get("classroomId") == cid and record.get("contentHash") == digest(scene["content"]):
                context["attempt"] = {k: record[k] for k in ("status", "results")}
            else:
                context["attempt"] = {"status": "not_submitted"}

        # Semantic evidence only. Keep identity/grades; shorten display text and
        # long tabular/point lists before they enter any role's model context.
        def excerpt(value):
            if isinstance(value, str):
                return value if len(value) <= 1200 else value[:1200] + "…（证据摘录）"
            if isinstance(value, list):
                return [excerpt(v) for v in value[:80]]
            if isinstance(value, dict):
                return {k: excerpt(v) for k, v in value.items()}
            return value

        limited = excerpt(context)
        limit = self.config.classroom_context_tokens * 2 // 3
        if len(json.dumps(limited, ensure_ascii=False).encode("utf-8")) > limit:
            for field in ("elements", "questions"):
                while (
                    len(limited.get(field, [])) > 1
                    and len(json.dumps(limited, ensure_ascii=False).encode("utf-8")) > limit
                ):
                    limited[field].pop()
        if limited != context:
            limited["evidenceOmitted"] = True
        return limited
