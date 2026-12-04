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
Style: Caption,{font},{size},&H00FFFFFF,&H000000FF,&H00101010,&H99000000,0,0,0,0,100,100,0,0,3,1,0,2,60,60,42,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


def _timestamp(seconds: float) -> str:
    hours, rest = divmod(max(0.0, seconds), 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{int(hours)}:{int(minutes):02d}:{seconds:05.2f}"


def _wrap(text: str, width: int = 26) -> str:
    """Pack clauses ending at punctuation, then hard-split anything still too long."""
    text = " ".join(text.split())
    clauses: list[str] = []
    buffer = ""
    for char in text:
        buffer += char
        if char in "。！？；，、,.;!?":
            clauses.append(buffer)
            buffer = ""
    if buffer:
        clauses.append(buffer)

    lines: list[str] = []
    current = ""
    for clause in clauses:
        while len(clause) > width:
            if current:
                lines.append(current)
                current = ""
            lines.append(clause[:width])
            clause = clause[width:]
        if len(current) + len(clause) <= width:
            current += clause
        else:
            if current:
                lines.append(current)
            current = clause
    if current:
        lines.append(current)
    # A clause may start with punctuation; keep it at the end of the previous line.
    fixed: list[str] = []
    for line in lines:
        if fixed and line[:1] in "，。、；：！？,.;:!?":
            fixed[-1] += line[0]
            line = line[1:]
        if line:
            fixed.append(line)
    return r"\N".join(fixed[:2]) or " "


def write(path: Path, caption: str, duration: float, font: str = "Noto Sans CJK SC", size: int = 44) -> Path:
    header = HEADER.format(font=font, size=size)
    event = f"Dialogue: 0,{_timestamp(0)},{_timestamp(duration)},Caption,,0,0,0,,{_wrap(caption)}\n"
    path.write_text(header + event, encoding="utf-8")
    return path
