"""Export the real current course through the worker without touching the DB.

Usage:
    .venv/bin/python scripts/video_export_smoke.py <stageId> [sceneIndex]

Reads the stage from the running database read-only, renders each page frame with
the existing Playwright preview pipeline, uploads frames/audio to S3, then asks
the worker to compose the mp4.
"""

import asyncio
import sys
import time

import httpx

from backend.smartmicro.domain.course.service import Courses
from backend.smartmicro.domain.video.manifest import to_manifest
from backend.smartmicro.domain.video.timeline import plan
from backend.smartmicro.infra.blob import media_ref, media_store
from backend.smartmicro.infra.config import settings
from backend.smartmicro.infra.providers import Providers
from backend.smartmicro.infra.store import Store


async def main(stage_id: str, index: int | None) -> int:
    store = Store(settings.data_dir / "classroom.sqlite3")
    courses = Courses(store)
    stage = courses.stage(stage_id)
    if index is not None:
        scene = stage.scenes[index]
        timeline = plan(stage, [scene.id], owner_id=store.owner_id)
    else:
        timeline = plan(stage, None, owner_id=store.owner_id)
    print(f"pages={len(timeline.segments)} duration={timeline.duration:.1f}s")

    blobs = media_store()
    if blobs.name == "local":
        print("MEDIA_STORE is local; copy media into S3 first or set MEDIA_STORE=s3")
        return 2

    providers = Providers(store)
    try:
        for segment in timeline.segments:
            media = store.get("media", segment.audio_id)
            if not blobs.exists(segment.audio_key):
                body = blobs.read(media_ref(media))
                blobs.put(segment.audio_key, body, media["mime"])
                print("uploaded audio", segment.audio_key)
        manifest = to_manifest(
            timeline,
            job_id="smoke_" + str(int(time.time())),
            output_key=f"videos/{store.owner_id}/{stage.id}/smoke.mp4",
            burn_subtitles=True,
        )
        headers = {"Authorization": "Bearer " + settings.video_worker_token}
        with httpx.Client(base_url=settings.video_worker_url, timeout=30) as http:
            created = http.post("/render", json=manifest, headers=headers)
            created.raise_for_status()
            job = created.json()["jobId"]
            for _ in range(600):
                await asyncio.sleep(1)
                status = http.get(f"/jobs/{job}", headers=headers).json()
                if status["state"] in ("completed", "failed", "cancelled"):
                    print(status)
                    break
                print(f"  {status['state']} {status['percent']}% {status['segment']}/{status['of']}")
        return 0 if status["state"] == "completed" else 1
    finally:
        await providers.close()
        store.close()


if __name__ == "__main__":
    stage = sys.argv[1] if len(sys.argv) > 1 else ""
    page = int(sys.argv[2]) if len(sys.argv) > 2 else None
    if not stage:
        print(__doc__)
        raise SystemExit(2)
    raise SystemExit(asyncio.run(main(stage, page)))
