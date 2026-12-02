from __future__ import annotations

from typing import Any, Literal

from pydantic import Field

from backend.smartmicro.domain.shared.model import Model


class TimelineNode(Model):
    id: str
    source: Literal["pi", "workbench", "legacy"] = "legacy"
    sessionId: str
    runId: str | None = None
    messageId: str | None = None
    segmentId: str | None = None
    toolCallId: str | None = None
    kind: Literal["user", "assistant", "reasoning", "tool", "question", "course", "operation", "system"]
    status: Literal[
        "running", "streaming", "completed", "failed", "cancelled", "interrupted", "partial", "waiting", "answered"
    ] = "completed"
    firstSeq: int
    lastSeq: int
    createdAt: str
    updatedAt: str
    data: dict[str, Any] = Field(default_factory=dict)


class WorkbenchEvent(Model):
    version: int = 2
    source: Literal["pi", "workbench", "legacy"] = "workbench"
    capturedAt: str | None = None
    eventType: str | None = None
    payload: dict[str, Any] | None = None
    sessionId: str
    runId: str | None = None
    seq: int
    kind: str
    data: dict[str, Any]
    createdAt: str
    timeline: list[TimelineNode] = Field(default_factory=list)


class BridgeEvent(Model):
    protocolVersion: int = 2
    seq: int | None = None
    capturedAt: str | None = None
    payload: dict[str, Any] | None = None
    result: Any = None
    sessionId: str
    runId: str
    type: str
    messageId: str | None = None
    segmentId: str | None = None
    requestId: str | None = None
    name: str | None = None
    text: str | None = None
    failed: bool | None = None
    stopReason: str | None = None
    sessionFile: str | None = None
    error: str | None = None
    waiting: bool | None = None
    cancelled: bool | None = None
    toolCalls: int | None = None
    tools: list[str] | None = None
    args: dict[str, Any] | None = None
    argumentChars: int | None = None
    operationId: str | None = None
    reason: str | None = None
    willRetry: bool | None = None
    tokensBefore: int | None = None
    estimatedTokensAfter: int | None = None
