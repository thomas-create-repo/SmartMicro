"""Owned media resolution for the public media endpoint."""

from __future__ import annotations

from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.scope import Scope
from backend.smartmicro.infra.blob import MediaHandle, media_ref, media_store


class MediaService:
    def __init__(self, store, scope: Scope | None = None):
        self.store = store
        self.request_scope = scope or store.scope

    def resolve(self, media_id: str) -> MediaHandle:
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
        ref = media_ref(record)
        blobs = media_store()
        if ref.store == "local":
            from backend.smartmicro.infra.blob.local import LocalBlobStore

            store = LocalBlobStore()
            if not store.exists(ref):
                fail("MEDIA_PATH", "媒体文件不存在或路径越界")
            return MediaHandle(mime=record["mime"], path=store._path(ref.key))
        if not blobs.exists(ref):
            fail("MEDIA_PATH", "媒体文件不存在或路径越界")
        url = blobs.presign(ref, ttl=60, download_name=record.get("file") or ref.key.rsplit("/", 1)[-1])
        if not url:
            fail("MEDIA_PATH", "对象存储未返回可下载地址")
        return MediaHandle(mime=record["mime"], url=url)
