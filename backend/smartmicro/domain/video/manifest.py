"""Timeline -> worker manifest. Pure data conversion, no I/O."""

from __future__ import annotations

from .models import Timeline


def to_manifest(
    timeline: Timeline,
    *,
    job_id: str,
    output_key: str,
    burn_subtitles: bool = True,
    crf: int = 20,
    preset: str = "veryfast",
) -> dict:
    segments = []
    cursor = 0.0
    for segment in timeline.segments:
        cursor_end = cursor + segment.duration
        item = {
            "kind": "image",
            "key": segment.source_key,
            "duration": segment.duration,
            "audio": {"key": segment.audio_key, "offset": 0.0},
            "caption": {"text": segment.caption, "start": cursor, "end": cursor_end},
            "overlays": [
                {"type": overlay.type, "rect": list(overlay.rect), "start": overlay.start, "end": overlay.end}
                for overlay in segment.overlays
            ],
        }
        segments.append(item)
        cursor = cursor_end
    return {
        "version": 1,
        "jobId": job_id,
        "output": {
            "key": output_key,
            "width": timeline.width,
            "height": timeline.height,
            "fps": timeline.fps,
            "crf": crf,
            "preset": preset,
        },
        "audio": {"sampleRate": 48000, "channels": 2},
        "subtitles": {"burn": burn_subtitles, "fontName": "Noto Sans CJK SC", "fontSize": 44},
        "segments": segments,
    }
