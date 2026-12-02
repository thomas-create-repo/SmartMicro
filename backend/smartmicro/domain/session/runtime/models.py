from __future__ import annotations

from pydantic import Field

from backend.smartmicro.domain.shared.model import Model


class Message(Model):
    messageId: str = Field(min_length=1, max_length=200)
    text: str = Field(default="", max_length=30000)
    questionId: str | None = None
    planVersion: int | None = None
    approve: bool = False
    stageId: str | None = None
    targetStageIds: list[str] = Field(default_factory=list, max_length=20)
