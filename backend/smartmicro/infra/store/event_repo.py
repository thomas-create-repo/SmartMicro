"""Event table projections used by session queries and receipt recovery."""

from __future__ import annotations

import json

from .connection import StoreConnectionMixin


class EventRepository:
    def __init__(self, store: StoreConnectionMixin):
        self.store = store

    def max_created(self, session: str, fallback: str) -> str:
        return self.store.db.execute(
            "SELECT COALESCE(MAX(created),?) FROM events WHERE session=?", (fallback, session)
        ).fetchone()[0]

    def batch(self, session: str, limit: int = 100) -> list[dict]:
        return [
            {"seq": row["seq"], "kind": row["kind"], "data": json.loads(row["body"]), "createdAt": row["created"]}
            for row in self.store.db.execute(
                "SELECT seq,kind,body,created FROM "
                "(SELECT * FROM events WHERE session=? ORDER BY seq DESC LIMIT ?) ORDER BY seq",
                (session, limit),
            ).fetchall()
        ]

    def max_seq(self, session: str) -> int:
        return self.store.db.execute("SELECT COALESCE(MAX(seq),0) FROM events WHERE session=?", (session,)).fetchone()[
            0
        ]

    def sdk_events(self, session: str, run: str, request_id: str) -> dict[str, int]:
        return {
            row["kind"]: row["seq"]
            for row in self.store.db.execute(
                "SELECT kind,seq FROM events WHERE session=? AND json_extract(body,'$.runId')=? "
                "AND json_extract(body,'$.toolCallId')=? AND json_extract(body,'$._source')='pi' ORDER BY seq",
                (session, run, request_id),
            )
        }


__all__ = ["EventRepository"]
