"""Learning dialogue pagination kept out of the classroom service."""

from __future__ import annotations

import json

from .connection import StoreConnectionMixin


class DialogueRepository:
    def __init__(self, store: StoreConnectionMixin):
        self.store = store

    def list_for_stage(
        self,
        owner_id: str,
        stage_id: str,
        *,
        cursor: tuple[str, str] | None = None,
        limit: int = 50,
    ) -> list[dict]:
        params: list = [owner_id, stage_id]
        where = "kind='learning_dialogue' AND json_extract(body,'$.ownerId')=? AND json_extract(body,'$.stageId')=?"
        if cursor:
            where += " AND (json_extract(body,'$.createdAt'),id)>(?,?)"
            params.extend(cursor)
        rows = self.store.db.execute(
            "SELECT body FROM records WHERE " + where + " ORDER BY json_extract(body,'$.createdAt'),id LIMIT ?",
            (*params, limit),
        )
        return [json.loads(row["body"]) for row in rows]


__all__ = ["DialogueRepository"]
