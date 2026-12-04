"""Minimal ASS writer for burned-in Chinese captions."""

from __future__ import annotations

from pathlib import Path

HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{font},{size},&H00FFFFFF,&H000000FF,&H00101010,&H64000000,0,0,0,0,100,100,0,0,1,3,1,2,80,80,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _timestamp(seconds: float) -> str:
    hours, rest = divmod(max(0.0, seconds), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{int(hours)}:{int(minutes):02d}:{seconds:05.2f}"


def _wrap(text: str, width: int = 20) -> str:
    text = " ".join(text.split())
    lines = [text[index : index + width] for index in range(0, len(text), width)]
    return r"\N".join(lines[:2]) or " "


def write(path: Path, caption: str, duration: float, font: str = "Noto Sans CJK SC", size: int = 44) -> Path:
    header = HEADER.format(font=font, size=size)
    event = f"Dialogue: 0,{_timestamp(0)},{_timestamp(duration)},Caption,,0,0,0,,{_wrap(caption)}\n"
    path.write_text(header + event, encoding="utf-8")
    return path
