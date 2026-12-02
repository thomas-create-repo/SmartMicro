"""HTTP request schemas for session routes."""

from __future__ import annotations

from backend.smartmicro.domain.shared.model import Model


class NewSession(Model):
    stageId: str | None = None


class ActiveCourse(Model):
    stageId: str
