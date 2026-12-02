"""Course history and topic identity, independent of playback and paid operations."""

import json

from backend.smartmicro.domain.classroom.models import ClassroomDialogue
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import uid
from backend.smartmicro.infra.store import now


class DialogueRecords:
    def migrate_dialogues(self):
        with self.store.transaction():
            # Only old rooms are mapped. New rooms always persist the optional field.
            for room in self.store.list("learning"):
                if "activeDialogueId" in room:
                    continue
                events = self.store.learning_repo.all(room["id"])
                interactive = any(event["kind"] in ("user_message", "message_end", "tool_start") for event in events)
                did = "legacy:" + room["id"]
                room["activeDialogueId"] = None
                if interactive:
                    active = bool(room.get("returnCursor"))
                    scene = next((s for s in room["stage"]["scenes"] if s["id"] == room["cursor"]["sceneId"]), None)
                    record = ClassroomDialogue(
                        id=did,
                        ownerId=room["ownerId"],
                        stageId=room["stageId"],
                        sourceClassroomId=room["id"],
                        sceneId=room["cursor"]["sceneId"],
                        planPageId=scene.get("planPageId") if scene else None,
                        type="legacy",
                        title="旧版课堂互动（话题边界未记录）",
                        status="interrupted",
                        createdAt=room["createdAt"],
                        updatedAt=room["updatedAt"],
                    ).model_dump()
                    self.store.put("learning_dialogue", did, record)
                    # Never change the original event body, event_id or seq.
                    self.store.learning_repo.assign_dialogue(room["id"], did)
                    if active:
                        room["activeDialogueId"] = did
                self.store.put("learning", room["id"], room)
            if not self.store.find("migration", "classroom-dialogues-v1"):
                self.store.put("migration", "classroom-dialogues-v1", {"version": 1, "createdAt": now()})

    def dialogue(self, did):
        record = self.store.find("learning_dialogue", did)
        if not record or record["ownerId"] != self.request_scope.owner_id:
            fail("ACCESS_OWNER", "互动会话不存在或不属于当前用户")
        room = self.get(record["sourceClassroomId"])
        self.courses.stage(record["stageId"])
        if room["stageId"] != record["stageId"] or room["ownerId"] != record["ownerId"]:
            fail("ACCESS_OWNER", "互动会话的课程归属不一致")
        return record

    def list_dialogues(self, stage_id, cursor=None, limit=50):
        self.courses.stage(stage_id)
        limit = max(1, min(limit, 100))
        params = [self.request_scope.owner_id, stage_id]
        where = "kind='learning_dialogue' AND json_extract(body,'$.ownerId')=? AND json_extract(body,'$.stageId')=?"
        if cursor:
            record = self.dialogue(cursor)
            if record["stageId"] != stage_id:
                fail("ACCESS_OWNER", "会话分页游标不属于该课程")
            where += " AND (json_extract(body,'$.createdAt'),id)>(?,?)"
            params.extend([record["createdAt"], cursor])
        rows = self.store.db.execute(
            "SELECT body FROM records WHERE " + where + " ORDER BY json_extract(body,'$.createdAt'),id LIMIT ?",
            (*params, limit + 1),
        ).fetchall()
        items = [{k: v for k, v in json.loads(r["body"]).items() if k != "summary"} for r in rows[:limit]]
        return {"items": items, "nextCursor": items[-1]["id"] if len(rows) > limit else None}

    def dialogue_events(self, did, after=0, limit=200):
        record = self.dialogue(did)
        return self.store.learning_repo.list(record["sourceClassroomId"], after, max(1, min(limit, 500)), dialogue=did)

    def dialogue_tool_details(self, did, round_id, call_id):
        record = self.dialogue(did)
        return self.store.learning_repo.tool_details(
            record["sourceClassroomId"], dialogue=did, round_id=round_id, call_id=call_id
        )

    def begin_dialogue(self, cid, text, kind="qa"):
        room = self.get(cid)
        scene = next(s for s in room["stage"]["scenes"] if s["id"] == room["cursor"]["sceneId"])
        pages = room["stage"]["approvedPlan"]["pages"]
        page_number = next((i + 1 for i, p in enumerate(pages) if p["id"] == scene["planPageId"]), None)
        record = ClassroomDialogue(
            id=uid("dialogue"),
            ownerId=room["ownerId"],
            stageId=room["stageId"],
            sourceClassroomId=cid,
            sceneId=scene["id"],
            planPageId=scene["planPageId"],
            startingPageNumber=page_number,
            type=kind,
            title=text.split("\n")[0][:100],
            status="active",
            createdAt=now(),
            updatedAt=now(),
        ).model_dump()
        with self.store.transaction():
            self.store.put("learning_dialogue", record["id"], record)
            self.update(cid, activeDialogueId=record["id"])
            self.emit(cid, "dialogue_started", {"dialogue": {k: v for k, v in record.items() if k != "summary"}})
        return record

    def set_dialogue_status(self, cid, status, reason=None, *, source="classroom_service"):
        with self.store.transaction():
            room = self.get(cid)
            did = room.get("activeDialogueId")
            if not did:
                return room
            record = self.dialogue(did)
            record.update(status=status, endReason=reason, updatedAt=now())
            self.store.put("learning_dialogue", did, record)
            self.emit(cid, "dialogue_" + status, {"status": status, "reason": reason}, source=source, dialogueId=did)
            if status == "completed":
                room = self.update(cid, activeDialogueId=None)
            return room

    def require_exit_confirmation(self, room, args):
        conflict = bool(room.get("activeDialogueId")) or room["state"] == "discussion_prompt"
        if not conflict:
            return
        if not args.confirmEnd:
            fail("CLASSROOM_CONFIRMATION", "请先确认结束当前互动再执行此操作")
        if args.expectedDialogueId != room.get("activeDialogueId") or args.expectedGeneration != room["generation"]:
            fail("CLASSROOM_STALE", "互动已变化，请重新确认")
