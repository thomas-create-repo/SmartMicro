"""End-to-end smoke: upload a frame and a clip of audio, render, verify.

Usage: .venv/bin/python scripts/render_sample.py
Requires the compose stack to be up and the bucket initialized.
"""

import json
import subprocess
import sys
import time
import wave
from pathlib import Path

import boto3
import httpx
from botocore.config import Config
from PIL import Image, ImageDraw

from backend.smartmicro.domain.video.manifest import to_manifest
from backend.smartmicro.domain.video.models import Overlay, Timeline, VideoSegment
from backend.smartmicro.infra.config import settings

ROOT = Path(__file__).resolve().parent.parent
WORK = ROOT / "data" / "video-sample"


def s3():
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name=settings.s3_region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def frame(path: Path) -> None:
    image = Image.new("RGB", (1920, 1080), "#f7f9fc")
    draw = ImageDraw.Draw(image)
    draw.rectangle([120, 300, 760, 480], outline="#1971f5", width=6)
    draw.text((180, 360), "SmartMicro video sample", fill="#142032")
    image.save(path)


def audio(path: Path, seconds: float = 3.0) -> None:
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(24000)
        handle.writeframes(b"\x00\x08" * int(24000 * seconds))


def main() -> int:
    WORK.mkdir(parents=True, exist_ok=True)
    local_frame, local_audio = WORK / "frame.png", WORK / "speech.wav"
    frame(local_frame)
    audio(local_audio)

    client = s3()
    bucket = settings.s3_bucket
    frame_key = "frames/local/sample/1/scene_1@1920x1080@none.png"
    audio_key = "media/local/sample/media_1.wav"
    output_key = "videos/local/sample/sample.mp4"
    client.upload_file(str(local_frame), bucket, frame_key, ExtraArgs={"ContentType": "image/png"})
    client.upload_file(str(local_audio), bucket, audio_key, ExtraArgs={"ContentType": "audio/wav"})

    timeline = Timeline(
        stage_id="sample",
        revision=1,
        segments=[
            VideoSegment(
                scene_id="scene_1",
                action_id="a1",
                source_key=frame_key,
                duration=3.0,
                audio_id="media_1",
                audio_key=audio_key,
                caption="这是一段中文字幕测试。",
                overlays=[Overlay(type="spotlight", rect=(120, 300, 640, 180), start=0.4, end=1.8)],
            )
        ],
    )
    manifest = to_manifest(timeline, job_id="sample_job", output_key=output_key)
    headers = {"Authorization": "Bearer " + settings.video_worker_token}

    with httpx.Client(base_url=settings.video_worker_url, timeout=30) as http:
        created = http.post("/render", json=manifest, headers=headers)
        created.raise_for_status()
        job_id = created.json()["jobId"]
        print("job", job_id)
        for _ in range(120):
            time.sleep(1)
            status = http.get(f"/jobs/{job_id}", headers=headers).json()
            print("  ", status["state"], status["percent"], f"{status['segment']}/{status['of']}")
            if status["state"] in ("completed", "failed", "cancelled"):
                break
        if status["state"] != "completed":
            print(json.dumps(status, ensure_ascii=False))
            return 1

    local_out = WORK / "sample.mp4"
    client.download_file(bucket, output_key, str(local_out))
    probe = subprocess.run(
        [
            "docker",
            "run",
            "--rm",
            "-v",
            f"{local_out.parent}:/w",
            "smartmicro-video-worker",
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "stream=codec_name,width,height,r_frame_rate,sample_rate,channels:format=duration",
            "-of",
            "json",
            "/w/sample.mp4",
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    print(probe.stdout or probe.stderr)
    print("out:", local_out, local_out.stat().st_size, "bytes")
    return 0


if __name__ == "__main__":
    sys.exit(main())
