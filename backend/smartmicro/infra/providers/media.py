from __future__ import annotations

import base64

from ...domain.shared.errors import fail
from ...domain.shared.model import digest, uid
from ..config import settings
from ..store import now


class MediaMixin:
    def save_media(self, stage_id, body, mime, metadata=None):
        media_id = uid("media")
        suffix = {"image/png": ".png", "image/jpeg": ".jpg", "image/webp": ".webp", "audio/wav": ".wav"}.get(mime)
        if not suffix:
            fail("MEDIA_FORMAT", "媒体类型不受支持")
        directory = settings.data_dir / "media"
        directory.mkdir(parents=True, exist_ok=True)
        name = media_id + suffix
        temp = directory / (name + ".partial")
        temp.write_bytes(body)
        temp.replace(directory / name)
        record = {
            "id": media_id,
            "stageId": stage_id,
            "ownerId": self.store.owner_id,
            "file": name,
            "mime": mime,
            "size": len(body),
            "sha256": digest(base64.b64encode(body).decode()),
            "createdAt": now(),
            **(metadata or {}),
        }
        self.store.put("media", media_id, record)
        return record
