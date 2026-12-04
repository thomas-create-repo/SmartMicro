"""Wire format accepted by the ffmpeg worker."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Overlay(BaseModel):
    type: Literal["spotlight", "laser"]
    rect: tuple[float, float, float, float]
    start: float = Field(ge=0)
    end: float = Field(gt=0)


class Segment(BaseModel):
    kind: Literal["image", "video"] = "image"
    key: str
    duration: float = Field(gt=0, le=600)
    audio: dict | None = None
    caption: dict | None = None
    overlays: list[Overlay] = Field(default_factory=list)
    transition: dict | None = None


class Output(BaseModel):
    key: str
    width: int = 1920
    height: int = 1080
    fps: int = 30
    crf: int = 20
    preset: str = "veryfast"


class Manifest(BaseModel):
    version: Literal[1] = 1
    jobId: str
    output: Output
    audio: dict = {"sampleRate": 48000, "channels": 2}
    subtitles: dict = {"burn": True, "fontName": "Noto Sans CJK SC", "fontSize": 44}
    segments: list[Segment]

    @property
    def duration(self) -> float:
        return sum(segment.duration for segment in self.segments)


class JobStatus(BaseModel):
    state: Literal["queued", "running", "completed", "failed", "cancelled"] = "queued"
    percent: float = 0
    segment: int = 0
    of: int = 0
    error: str | None = None
