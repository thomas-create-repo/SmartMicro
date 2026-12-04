"""Render page frames through the existing Playwright preview pipeline."""

from __future__ import annotations

import base64

from ...domain.shared.errors import fail
from ...domain.video.timeline import FRAME_HEIGHT, FRAME_WIDTH, frame_key, state_digest
from ..blob import media_store


class FrameCapture:
    """Uploads one PNG per scene/revision/state into the frame key namespace."""

    def __init__(self, inspection):
        self.inspection = inspection

    @staticmethod
    def key(owner_id: str, stage_id: str, revision: int, scene_id: str, state: dict | None = None) -> str:
        return frame_key(owner_id, stage_id, revision, scene_id, state_digest(state))

    async def ensure(self, stage, scene, state: dict | None = None) -> str:
        key = self.key(self._owner(stage), stage.id, stage.revision, scene.id, state)
        blobs = media_store()
        from ..blob.base import BlobRef

        if blobs.exists(BlobRef(blobs.name, key)):
            return key
        snapshot = await self.inspection.preview(stage, scene, FRAME_WIDTH, FRAME_HEIGHT, state)
        body = base64.b64decode(snapshot["image"]["data"])
        blobs.put(key, body, "image/png")
        if not blobs.exists(BlobRef(blobs.name, key)):
            fail("VIDEO_FRAME", f"页面 {scene.title} 截图写入对象存储失败")
        return key

    def _owner(self, stage) -> str:
        owner = getattr(self.inspection.store, "owner_id", None)
        return owner or "local"

    async def ensure_all(self, stage, scenes) -> dict[str, str]:
        keys: dict[str, str] = {}
        for scene in scenes:
            state = None
            if scene.type == "interactive":
                initial = getattr(scene.content, "initialState", None)
                state = initial or None
            keys[scene.id] = await self.ensure(stage, scene, state)
        return keys


__all__ = ["FrameCapture"]
