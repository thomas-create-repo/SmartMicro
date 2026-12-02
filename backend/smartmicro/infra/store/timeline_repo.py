"""Timeline table access kept out of projection and query services."""

from __future__ import annotations

import json

from .connection import StoreConnectionMixin


class TimelineRepository:
    def __init__(self, store: StoreConnectionMixin):
        self.store = store

    def get(self, session: str, node_id: str) -> dict | None:
        row = self.store.db.execute("SELECT body FROM timeline WHERE session=? AND id=?", (session, node_id)).fetchone()
        return json.loads(row[0]) if row else None

    def save(self, session: str, node_id: str, value: dict) -> None:
        self.store.db.execute(
            "INSERT INTO timeline VALUES (?,?,?,?,?) "
            "ON CONFLICT(session,id) DO UPDATE SET last_seq=excluded.last_seq,body=excluded.body",
            (
                session,
                node_id,
                value["firstSeq"],
                value["lastSeq"],
                json.dumps(value, ensure_ascii=False),
            ),
        )

    def list(self, session: str) -> list[dict]:
        return [
            json.loads(row[0])
            for row in self.store.db.execute(
                "SELECT body FROM timeline WHERE session=? ORDER BY first_seq", (session,)
            ).fetchall()
        ]

    def page(self, session: str, before: int, limit: int) -> list[dict]:
        return [
            json.loads(row[0])
            for row in self.store.db.execute(
                "SELECT body FROM timeline WHERE session=? AND first_seq<? ORDER BY first_seq DESC LIMIT ?",
                (session, before, limit),
            ).fetchall()
        ]


__all__ = ["TimelineRepository"]
