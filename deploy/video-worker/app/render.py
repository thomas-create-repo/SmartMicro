"""ffmpeg segmented renderer. One segment at a time, then concat with -c copy."""

from __future__ import annotations

import asyncio
import os
import shutil
import signal
from collections.abc import Callable
from pathlib import Path

from .manifest import JobStatus, Manifest, Segment
from .storage import Storage
from .subtitles import write as write_ass


class RenderError(RuntimeError):
    pass


def _overlays(segment: Segment, width: int, height: int) -> list[str]:
    filters: list[str] = []
    for overlay in segment.overlays:
        x, y, w, h = overlay.rect
        start, end = overlay.start, overlay.end
        if overlay.type == "spotlight":
            bands = (
                (0, 0, width, y),
                (0, y + h, width, height - y - h),
                (0, y, x, h),
                (x + w, y, width - x - w, h),
            )
            for bx, by, bw, bh in bands:
                if bw > 0 and bh > 0:
                    filters.append(
                        f"drawbox=x={bx:.0f}:y={by:.0f}:w={bw:.0f}:h={bh:.0f}:"
                        f"color=black@0.55:t=fill:enable='between(t,{start},{end})'"
                    )
        else:
            filters.append(
                f"drawbox=x={x + w / 2 - 6:.0f}:y={y + h / 2 - 6:.0f}:w=12:h=12:"
                f"color=red@0.9:t=fill:enable='between(t,{start},{end})'"
            )
    return filters


def _fades(segment: Segment) -> list[str]:
    transition = segment.transition or {}
    filters: list[str] = []
    if transition.get("in"):
        filters.append(f"fade=t=in:st=0:d={transition['in']}")
    if transition.get("out"):
        filters.append(f"fade=t=out:st={segment.duration - transition['out']:.3f}:d={transition['out']}")
    return filters


def _filter(segment: Segment, manifest: Manifest, work: Path, index: int) -> str:
    width, height = manifest.output.width, manifest.output.height
    filters = [
        f"scale={width}:{height}:force_original_aspect_ratio=decrease:flags=lanczos",
        f"pad={width}:{height}:(ow-iw)/2:(oh-ih)/2:color=black",
        "setsar=1",
        *_overlays(segment, width, height),
        *_fades(segment),
    ]
    if manifest.subtitles.get("burn") and segment.caption and segment.caption.get("text"):
        subtitles = write_ass(
            work / f"seg-{index}.ass",
            segment.caption["text"],
            segment.duration,
            manifest.subtitles.get("fontName", "Noto Sans CJK SC"),
            manifest.subtitles.get("fontSize", 42),
        )
        filters.append(f"ass={subtitles}")
    return ",".join(filters) + ",format=yuv420p"


def _args(segment: Segment, manifest: Manifest, work: Path, index: int) -> list[str]:
    frame = work / f"frame-{index}.png"
    clip = work / f"clip-{index}.webm"
    audio = work / f"audio-{index}.wav"
    output = work / f"seg-{index:04d}.mp4"
    args = ["ffmpeg", "-nostdin", "-y", "-hide_banner", "-loglevel", "warning", "-progress", "pipe:1", "-nostats"]
    if segment.kind == "video":
        args += ["-i", str(clip)]
    else:
        args += ["-loop", "1", "-framerate", str(manifest.output.fps), "-i", str(frame)]
    if segment.audio:
        args += ["-i", str(audio), "-af", f"apad,atrim=0:{segment.duration}"]
    else:
        args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    args += [
        "-vf",
        _filter(segment, manifest, work, index),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-t",
        f"{segment.duration:.3f}",
        "-r",
        str(manifest.output.fps),
        "-c:v",
        "libx264",
        "-crf",
        str(manifest.output.crf),
        "-preset",
        manifest.output.preset,
        "-pix_fmt",
        "yuv420p",
        "-g",
        str(manifest.output.fps),
        "-keyint_min",
        str(manifest.output.fps),
        "-sc_threshold",
        "0",
        "-c:a",
        "aac",
        "-b:a",
        "128k",
        "-ar",
        "48000",
        "-ac",
        "2",
        str(output),
    ]
    return args


async def _run(args: list[str], duration: float, on_progress: Callable[[float], None], cancel: asyncio.Event) -> None:
    proc = await asyncio.create_subprocess_exec(
        *args,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    task = asyncio.create_task(cancel.wait())
    try:
        async for raw in proc.stdout:
            line = raw.decode(errors="ignore")
            if line.startswith("out_time_us=") and duration:
                value = line.split("=", 1)[1].strip()
                if value.isdigit():
                    on_progress(min(1.0, int(value) / 1_000_000 / duration))
        if task.done() and task.result():
            os.killpg(proc.pid, signal.SIGTERM)
    finally:
        task.cancel()
    code = await proc.wait()
    if code != 0:
        stderr = (await proc.stderr.read()).decode(errors="ignore")[-800:]
        raise RenderError(f"ffmpeg exit {code}: {stderr}")


async def render(manifest: Manifest, work: Path, storage: Storage, status: JobStatus, cancel: asyncio.Event) -> None:
    work.mkdir(parents=True, exist_ok=True)
    status.of = len(manifest.segments)
    parts: list[Path] = []
    for index, segment in enumerate(manifest.segments):
        if cancel.is_set():
            raise asyncio.CancelledError
        status.segment = index + 1
        if segment.kind == "video":
            await asyncio.to_thread(storage.download, segment.key, work / f"clip-{index}.webm")
        else:
            await asyncio.to_thread(storage.download, segment.key, work / f"frame-{index}.png")
        if segment.audio:
            await asyncio.to_thread(storage.download, segment.audio["key"], work / f"audio-{index}.wav")

        def update(value: float, index: int = index) -> None:
            status.percent = round((index + value) / status.of * 100, 1)

        await _run(_args(segment, manifest, work, index), segment.duration, update, cancel)
        parts.append(work / f"seg-{index:04d}.mp4")

    if cancel.is_set():
        raise asyncio.CancelledError
    listing = work / "list.txt"
    listing.write_text("".join(f"file 'seg-{index:04d}.mp4'\n" for index in range(len(parts))))
    final = work / "out.mp4"
    await _run(
        [
            "ffmpeg",
            "-nostdin",
            "-y",
            "-hide_banner",
            "-loglevel",
            "warning",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(listing),
            "-c",
            "copy",
            "-movflags",
            "+faststart",
            str(final),
        ],
        manifest.duration,
        lambda value: setattr(status, "percent", round(90 + value * 10, 1)),
        cancel,
    )
    await asyncio.to_thread(storage.upload, final, manifest.output.key, "video/mp4")
    status.percent = 100
    shutil.rmtree(work, ignore_errors=True)
