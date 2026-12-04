"""System, media and frontend routes."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse

from backend.smartmicro.infra.config import settings

from ...smartmicro.infra import config
from ..deps import ContainerDep

router = APIRouter()


@router.get("/api/capabilities")
async def capabilities():
    return settings.capabilities()


@router.get("/api/voices")
async def list_voices(container: ContainerDep):
    return container.providers.voices()


@router.get("/api/skills")
async def skill_resources(container: ContainerDep):
    return container.courses.skills.snapshot().public()


@router.post("/api/skills/reload")
async def reload_skill_resources(container: ContainerDep):
    return await asyncio.to_thread(container.courses.reload_skills)


@router.get("/api/media/{id}")
async def media(id: str, container: ContainerDep):
    handle = container.media.resolve(id)
    if handle.url:
        # Presigned URLs expire; never let the browser cache the redirect.
        return RedirectResponse(handle.url, status_code=307, headers={"Cache-Control": "private, no-store"})
    return FileResponse(
        handle.path,
        media_type=handle.mime,
        headers={"Cache-Control": "private, max-age=31536000, immutable"},
    )


@router.get("/api/preview/{id}")
async def preview_data(id: str, token: str, container: ContainerDep):
    return container.inspection.authorize(id, token).model_dump()


@router.get("/")
@router.get("/preview")
async def frontend():
    file = config.ROOT / "frontend/dist/index.html"
    if not file.is_file():
        return JSONResponse(
            {"error": "前端尚未构建。开发模式运行 npm run dev；正式预览先 npm run build。"},
            status_code=503,
        )
    return FileResponse(file)
