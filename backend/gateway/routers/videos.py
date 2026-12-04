"""Video export routes. Rendering happens in the ffmpeg worker container."""

from __future__ import annotations

from fastapi import APIRouter, Response

from ..deps import ContainerDep
from ..schemas.videos import VideoRequest

router = APIRouter()


@router.post("/api/courses/{stage_id}/videos", status_code=202)
async def create_video(stage_id: str, args: VideoRequest, container: ContainerDep):
    return container.videos.start(args.sessionId, stage_id, args)


@router.get("/api/videos/{job_id}")
async def video_job(job_id: str, container: ContainerDep):
    return container.videos.status(job_id)


@router.delete("/api/videos/{job_id}", status_code=204)
async def cancel_video(job_id: str, container: ContainerDep):
    container.videos.cancel(job_id)
    return Response(status_code=204)
