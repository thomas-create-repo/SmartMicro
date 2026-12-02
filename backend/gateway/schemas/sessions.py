"""HTTP request schemas for session routes."""

from __future__ import annotations

from ...models import Model


class NewSession(Model):
    stageId: str | None = None


class ActiveCourse(Model):
    stageId: str
