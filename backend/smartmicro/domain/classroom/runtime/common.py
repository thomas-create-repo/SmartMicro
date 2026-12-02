"""Checkpointed director/actor graph. Browser effects never count as success on send."""

import re
from contextvars import ContextVar
from typing import TypedDict

event_identity = ContextVar("classroom_event_identity", default=None)


class RoundState(TypedDict, total=False):
    classroomId: str
    dialogueId: str
    sceneId: str
    endReason: str
    waitReason: str
    roundId: str
    generation: int
    question: str
    initiator: str
    actor: str
    count: int
    toolCount: int
    modelCount: int
    spent: float
    messages: list
    result: dict
    callIndex: int
    chunks: list[str]
    chunkIndex: int
    pendingId: str
    messageId: str
    history: list


def sentences(text):
    parts = re.split(r"(?<=[。！？!?\n])", text)
    chunks, current = [], ""
    for part in parts:
        while len(part) > 350:
            if current.strip():
                chunks.append(current.strip())
                current = ""
            chunks.append(part[:350])
            part = part[350:]
        if len(current) + len(part) > 350 and current.strip():
            chunks.append(current.strip())
            current = ""
        current += part
    if current.strip():
        chunks.append(current.strip())
    return chunks
