"""Single-concurrency ffmpeg render worker."""

from __future__ import annotations

import asyncio
import os
import subprocess
import uuid
from pathlib import Path

from fastapi import FastAPI, Header, HTTPException
from fastapi import status as http_status
from pydantic import BaseModel

from .manifest import JobStatus, Manifest
from .render import RenderError, render
from .storage import Storage

app = FastAPI(title="SmartMicro video worker", docs_url=None, redoc_url=None)
storage = Storage()
jobs: dict[str, Job] = {}
health_cache: dict | None = None
JOB_TIMEOUT = int(os.environ.get("JOB_TIMEOUT_SECONDS", "900"))
TOKEN = os.environ.get("WORKER_TOKEN", "")


class Accepted(BaseModel):
    jobId: str


class Job:
    def __init__(self, manifest: Manifest):
        self.manifest = manifest
        self.status = JobStatus(state="queued", of=len(manifest.segments))
        self.cancel = asyncio.Event()
        self.task: asyncio.Task | None = None


def authorize(authorization: str | None) -> None:
    if not TOKEN or authorization != "Bearer " + TOKEN:
        raise HTTPException(status_code=http_status.HTTP_401_UNAUTHORIZED, detail="unauthorized")


def health() -> dict:
    global health_cache
    if health_cache is not None:
        return health_cache
    version = subprocess.run(["ffmpeg", "-version"], capture_output=True, text=True, check=False)
    filters = subprocess.run(["ffmpeg", "-hide_banner", "-filters"], capture_output=True, text=True, check=False)
    fonts = subprocess.run(["fc-match", "Noto Sans CJK SC"], capture_output=True, text=True, check=False)
    health_cache = {
        "ffmpeg": version.stdout.splitlines()[0] if version.stdout else None,
        "subtitles": " subtitles " in filters.stdout or " ass " in filters.stdout,
        "fonts": "Noto Sans CJK SC" in fonts.stdout,
        "jobs": len(jobs),
    }
    return health_cache


async def execute(job: Job) -> None:
    job.status.state = "running"
    work = Path("/tmp/work") / job.manifest.jobId
    try:
        await asyncio.wait_for(render(job.manifest, work, storage, job.status, job.cancel), timeout=JOB_TIMEOUT)
        job.status.state = "completed"
    except asyncio.CancelledError:
        job.status.state = "cancelled"
    except TimeoutError:
        job.status.state = "failed"
        job.status.error = "TIMEOUT"
    except RenderError as error:
        job.status.state = "failed"
        job.status.error = str(error)[:800]
    except Exception as error:  # noqa: BLE001
        job.status.state = "failed"
        job.status.error = str(error)[:800]


@app.get("/healthz")
async def healthz():
    return health()


@app.post("/render", status_code=202, response_model=Accepted)
async def create(manifest: Manifest, authorization: str | None = Header(default=None)):
    authorize(authorization)
    if any(job.status.state in ("queued", "running") for job in jobs.values()):
        raise HTTPException(status_code=http_status.HTTP_429_TOO_MANY_REQUESTS, detail="WORKER_BUSY")
    manifest.jobId = manifest.jobId or uuid.uuid4().hex
    job = Job(manifest)
    jobs[manifest.jobId] = job
    job.task = asyncio.create_task(execute(job))
    return {"jobId": manifest.jobId}


@app.get("/jobs/{job_id}", response_model=JobStatus)
async def status(job_id: str, authorization: str | None = Header(default=None)):
    authorize(authorization)
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="not found")
    return job.status


@app.delete("/jobs/{job_id}", status_code=204)
async def cancel(job_id: str, authorization: str | None = Header(default=None)):
    authorize(authorization)
    job = jobs.get(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="not found")
    job.cancel.set()
    job.status.state = "cancelled"
    return None
