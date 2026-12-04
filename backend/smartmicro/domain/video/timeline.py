"""Stage -> Timeline. Pure function: identical input yields identical keys."""

from __future__ import annotations

import hashlib
import json

from backend.smartmicro.domain.course.models import Stage
from backend.smartmicro.domain.shared.errors import fail

from .models import Overlay, Timeline, VideoSegment

VISUAL_SECONDS = 1.4
VISUAL_START = 0.4


FRAME_WIDTH = 1280
FRAME_HEIGHT = 720


def frame_key(owner_id: str, stage_id: str, revision: int, scene_id: str, state: str = "none") -> str:
    """Design-space frame; the worker scales it up to the requested output size."""
    return f"frames/{owner_id}/{stage_id}/{revision}/{scene_id}@{state}.png"


def state_digest(state: dict | None) -> str:
    if not state:
        return "none"
    return hashlib.sha256(json.dumps(state, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:12]


def audio_key(owner_id: str, stage_id: str, media_id: str, mime: str = "audio/wav") -> str:
    suffix = {"audio/wav": ".wav", "audio/mpeg": ".mp3", "audio/aac": ".aac"}.get(mime, ".wav")
    return f"media/{owner_id}/{stage_id}/{media_id}{suffix}"


def plan(
    stage: Stage,
    scene_ids: list[str] | None = None,
    *,
    owner_id: str = "local",
    max_seconds: int = 600,
    resolve_audio=None,
) -> Timeline:
    selected = [scene for scene in stage.scenes if not scene_ids or scene.id in scene_ids]
    if not selected:
        fail("VIDEO_EMPTY", "没有可导出的页面")
    segments: list[VideoSegment] = []
    for scene in selected:
        speeches = [action for action in scene.actions if action.type == "speech"]
        if not speeches:
            fail("VIDEO_NO_SPEECH", f"页面 {scene.title} 没有讲解，无法导出")
        if any(action.audioStatus != "ready" or not action.duration or not action.audioId for action in speeches):
            fail("VIDEO_AUDIO_MISSING", f"页面 {scene.title} 的讲解音频未就绪，请先配音")
        overlays = [
            _overlay(scene, action)
            for action in scene.actions
            if action.type in ("spotlight", "laser") and action.elementId
        ]
        for index, speech in enumerate(speeches):
            segments.append(
                VideoSegment(
                    scene_id=scene.id,
                    action_id=speech.id,
                    source_key=frame_key(
                        owner_id,
                        stage.id,
                        stage.revision,
                        scene.id,
                        state_digest(getattr(scene.content, "initialState", None)),
                    ),
                    duration=speech.duration,
                    audio_id=speech.audioId,
                    audio_key=(
                        resolve_audio(speech.audioId)
                        if resolve_audio
                        else audio_key(owner_id, stage.id, speech.audioId)
                    ),
                    caption=speech.text,
                    overlays=overlays if index == 0 else [],
                )
            )
    timeline = Timeline(stage_id=stage.id, revision=stage.revision, segments=segments)
    if timeline.duration > max_seconds:
        fail("VIDEO_TOO_LONG", f"成片 {timeline.duration:.0f} 秒超过上限 {max_seconds} 秒，请分页导出")
    return timeline


def _overlay(scene, action) -> Overlay:
    elements = getattr(scene.content, "elements", [])
    element = next((item for item in elements if item.id == action.elementId), None)
    if element is None:
        fail("VIDEO_TARGET_MISSING", f"指示元素 {action.elementId} 不存在")
    return Overlay(
        type=action.type,
        rect=(element.x, element.y, element.width, element.height),
        start=VISUAL_START,
        end=VISUAL_START + VISUAL_SECONDS,
    )
