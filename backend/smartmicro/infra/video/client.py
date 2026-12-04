"""HTTP client for the ffmpeg render worker."""

from __future__ import annotations

import asyncio

import httpx

from ...domain.shared.errors import fail
from ..config import settings


class WorkerClient:
    def __init__(self, base_url: str | None = None, token: str | None = None):
        self.base_url = (base_url or settings.video_worker_url).rstrip("/")
        self.token = token or settings.video_worker_token

    def _headers(self) -> dict:
        if not self.token:
            fail("VIDEO_WORKER_DOWN", "未配置 VIDEO_WORKER_TOKEN，视频渲染不可用")
        return {"Authorization": "Bearer " + self.token}

    async def health(self) -> dict:
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=5) as client:
                response = await client.get("/healthz")
                response.raise_for_status()
                return response.json()
        except httpx.HTTPError as exc:
            fail("VIDEO_WORKER_DOWN", f"视频渲染服务不可达：{type(exc).__name__}")

    async def render(self, manifest: dict) -> str:
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=30) as client:
                response = await client.post("/render", json=manifest, headers=self._headers())
                if response.status_code == 429:
                    fail("VIDEO_WORKER_BUSY", "视频渲染服务正忙，请稍后重试")
                response.raise_for_status()
                return response.json()["jobId"]
        except httpx.HTTPError as exc:
            fail("VIDEO_WORKER_DOWN", f"提交渲染任务失败：{type(exc).__name__}")

    async def status(self, job_id: str) -> dict:
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=15) as client:
                response = await client.get(f"/jobs/{job_id}", headers=self._headers())
                response.raise_for_status()
                return response.json()
        except httpx.HTTPError as exc:
            fail("VIDEO_WORKER_DOWN", f"查询渲染进度失败：{type(exc).__name__}")

    async def cancel(self, job_id: str) -> None:
        try:
            async with httpx.AsyncClient(base_url=self.base_url, timeout=15) as client:
                await client.delete(f"/jobs/{job_id}", headers=self._headers())
        except httpx.HTTPError:
            return

    async def wait(self, job_id: str, *, on_progress=None, timeout: float = 900) -> dict:
        waited = 0.0
        while waited < timeout:
            await asyncio.sleep(1)
            waited += 1
            status = await self.status(job_id)
            if on_progress:
                on_progress(status)
            if status["state"] in ("completed", "failed", "cancelled"):
                return status
        await self.cancel(job_id)
        fail("VIDEO_TIMEOUT", "视频渲染超时")


__all__ = ["WorkerClient"]
