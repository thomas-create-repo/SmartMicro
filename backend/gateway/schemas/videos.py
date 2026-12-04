"""HTTP payloads for video export."""

from __future__ import annotations

from pydantic import Field

from backend.smartmicro.domain.shared.model import Model


class VideoRequest(Model):
    sessionId: str
    requestId: str = Field(min_length=1, max_length=200)
    sceneIds: list[str] = Field(default_factory=list)
    burnSubtitles: bool = True
    maxSeconds: int | None = Field(default=None, ge=10, le=600)
