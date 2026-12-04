from __future__ import annotations

import base64

from ...domain.shared.errors import fail
from ...domain.shared.model import digest, uid
from ..blob import media_key, media_store
from ..store import now

MIME_SUFFIX = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "audio/wav": ".wav",
    "video/mp4": ".mp4",
}


class MediaMixin:
    def save_media(self, stage_id, body, mime, metadata=None):
        media_id = uid("media")
        suffix = MIME_SUFFIX.get(mime)
        if not suffix:
            fail("MEDIA_FORMAT", "媒体类型不受支持")
        owner = self.store.owner_id
        key = media_key(owner, stage_id, media_id, suffix)
        ref = media_store().put(key, body, mime)
        record = {
            "id": media_id,
            "stageId": stage_id,
            "ownerId": owner,
            "file": media_id + suffix if ref.store == "s3" else ref.key,
            "blob": {"store": ref.store, "key": ref.key},
            "mime": mime,
            "size": len(body),
            "sha256": digest(base64.b64encode(body).decode()),
            "createdAt": now(),
            **(metadata or {}),
        }
        self.store.put("media", media_id, record)
        return record
