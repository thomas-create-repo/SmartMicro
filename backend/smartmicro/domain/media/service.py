"""Owned media resolution for the public media endpoint."""

from __future__ import annotations

from pathlib import Path

from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.scope import Scope
from backend.smartmicro.infra.config import settings


class MediaService:
    def __init__(self, store, scope: Scope | None = None):
        self.store = store
        self.request_scope = scope or store.scope

    def resolve(self, media_id: str) -> tuple[Path, str]:
        store = self.store
        record = store.get("media", media_id)
        referenced = any(
            r["mediaId"] == media_id and r["ownerId"] == self.request_scope.owner_id
            for r in store.list("learning_media")
        )
        if record.get("ownerId", self.request_scope.owner_id) != self.request_scope.owner_id or not (
            store.owned("stage", record.get("stageId", "")) or referenced
        ):
            fail("ACCESS_OWNER", "媒体不存在或不属于当前用户")
        directory = (settings.data_dir / "media").resolve()
        path = (directory / record["file"]).resolve()
        if path.parent != directory or not path.is_file():
            fail("MEDIA_PATH", "媒体文件不存在或路径越界")
        return path, record["mime"]
