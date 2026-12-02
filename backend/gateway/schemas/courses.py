"""HTTP request schemas for course routes."""

from __future__ import annotations

from pydantic import Field

from backend.smartmicro.domain.shared.model import Model


class Attempt(Model):
    attemptId: str = Field(min_length=1, max_length=200)
    sceneId: str
    revision: int = Field(ge=1)
    answers: dict[str, str] = Field(default_factory=dict)
    skip: bool = False
    classroomId: str | None = None
