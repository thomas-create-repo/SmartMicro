"""Video export timeline models.

Pure data: no storage, ffmpeg or HTTP concerns.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from backend.smartmicro.domain.shared.model import Model


class Overlay(Model):
    type: Literal["spotlight", "laser"]
    rect: tuple[float, float, float, float]
    start: float = Field(ge=0)
    end: float = Field(gt=0)


class VideoSegment(Model):
    kind: Literal["image", "video"] = "image"
    scene_id: str
    action_id: str
    source_key: str
    duration: float = Field(gt=0, le=600)
    audio_id: str
    audio_key: str
    caption: str = ""
    overlays: list[Overlay] = Field(default_factory=list)


class Timeline(Model):
    stage_id: str
    revision: int
    width: int = 1920
    height: int = 1080
    fps: int = 30
    segments: list[VideoSegment]

    @property
    def duration(self) -> float:
        return sum(segment.duration for segment in self.segments)
