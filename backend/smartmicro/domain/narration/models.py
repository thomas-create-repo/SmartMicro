"""HTTP/domain payloads for narration and teacher voice edits."""

from __future__ import annotations

from pydantic import Field

from backend.smartmicro.domain.shared.model import Model


class SpeechEdit(Model):
    sessionId: str
    expectedRevision: int = Field(ge=1)
    requestId: str = Field(min_length=1, max_length=200)
    text: str = Field(min_length=1, max_length=600)


class NarrationRequest(Model):
    sessionId: str
    expectedRevision: int = Field(ge=1)
    requestId: str = Field(min_length=1, max_length=200)
    actionIds: list[str] | None = None
    force: bool = False


class TeacherVoiceEdit(Model):
    sessionId: str
    expectedRevision: int = Field(ge=1)
    requestId: str = Field(min_length=1, max_length=200)
    voice: str


__all__ = ["NarrationRequest", "SpeechEdit", "TeacherVoiceEdit"]
