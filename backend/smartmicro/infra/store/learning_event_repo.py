"""Classroom event log access kept out of dialogue and playback services."""

from __future__ import annotations

import json

from .connection import StoreConnectionMixin


class LearningEventRepository:
    def __init__(self, store: StoreConnectionMixin):
        self.store = store

    def ensure_schema(self) -> None:
        self.store.db.executescript("""
            CREATE TABLE IF NOT EXISTS learning_events (
                seq INTEGER PRIMARY KEY AUTOINCREMENT, classroom TEXT NOT NULL,
                event_id TEXT NOT NULL UNIQUE, body TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS learning_order ON learning_events(classroom,seq);
        """)
        columns = {row["name"] for row in self.store.db.execute("PRAGMA table_info(learning_events)")}
        if "dialogue" not in columns:
            self.store.db.execute("ALTER TABLE learning_events ADD COLUMN dialogue TEXT")
        self.store.db.execute("CREATE INDEX IF NOT EXISTS learning_dialogue_order ON learning_events(dialogue,seq)")

    def append(self, classroom: str, event: dict) -> int:
        row = self.store.db.execute(
            "INSERT INTO learning_events(classroom,event_id,body,dialogue) VALUES(?,?,?,?)",
            (
                classroom,
                event["eventId"],
                json.dumps(event, ensure_ascii=False),
                event.get("dialogueId"),
            ),
        )
        return row.lastrowid

    def list(self, classroom: str, after: int = 0, limit: int = 200, dialogue: str | None = None) -> list[dict]:
        sql = "SELECT seq,body,dialogue FROM learning_events WHERE classroom=? AND seq>?"
        params: list = [classroom, max(0, after)]
        if dialogue is not None:
            sql += " AND dialogue=?"
            params.append(dialogue)
        sql += " ORDER BY seq LIMIT ?"
        params.append(max(1, min(limit, 500)))
        return [self._normalize(row) for row in self.store.db.execute(sql, params).fetchall()]

    def all(self, classroom: str) -> list[dict]:
        return [
            self._normalize(row)
            for row in self.store.db.execute(
                "SELECT seq,body,dialogue FROM learning_events WHERE classroom=? ORDER BY seq", (classroom,)
            ).fetchall()
        ]

    def recent_messages(self, classroom: str, dialogue: str, limit: int = 10) -> list[dict]:
        return [
            self._normalize(row)
            for row in self.store.db.execute(
                "SELECT seq,body,dialogue FROM learning_events WHERE dialogue=? AND classroom=? "
                "AND json_extract(body,'$.kind') IN ('user_message','message_end') ORDER BY seq DESC LIMIT ?",
                (dialogue, classroom, limit),
            ).fetchall()
        ]

    def messages(self, classroom: str, dialogue: str) -> list[dict]:
        return [
            self._normalize(row)
            for row in self.store.db.execute(
                "SELECT seq,body,dialogue FROM learning_events WHERE dialogue=? AND classroom=? "
                "AND json_extract(body,'$.kind') IN ('user_message','message_end') ORDER BY seq DESC",
                (dialogue, classroom),
            ).fetchall()
        ]

    def tool_details(self, classroom: str, *, dialogue: str | None = None, round_id: str, call_id: str) -> dict:
        sql = (
            "SELECT body FROM learning_events WHERE classroom=? "
            "AND json_extract(body,'$.roundId')=? AND json_extract(body,'$.toolCallId')=?"
        )
        params: list = [classroom, round_id, call_id]
        if dialogue is not None:
            sql += " AND dialogue=?"
            params.append(dialogue)
        result = {}
        for row in self.store.db.execute(sql + " ORDER BY seq", params):
            event = json.loads(row["body"])
            if event["kind"] == "tool_start":
                result["parameters"] = event["data"].get("parameters")
            if event["kind"] == "tool_end":
                result["result"] = event["data"].get("result")
        return result

    def assign_dialogue(self, classroom: str, dialogue: str) -> None:
        self.store.db.execute(
            "UPDATE learning_events SET dialogue=? WHERE classroom=? AND dialogue IS NULL",
            (dialogue, classroom),
        )

    @staticmethod
    def _normalize(row) -> dict:
        return {**json.loads(row["body"]), "dialogueId": row["dialogue"], "seq": row["seq"]}


__all__ = ["LearningEventRepository"]
