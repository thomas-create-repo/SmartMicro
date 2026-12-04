"""FastAPI application factory for the gateway layer."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from pydantic import ValidationError

from backend.smartmicro.domain.shared.errors import DomainError

from ..smartmicro.infra import config
from .container import AppContainer
from .middleware.errors import domain_error, key_error, validation_error
from .middleware.scope import request_scope
from .routers import classrooms, courses, sessions, system, videos


def create_app(container: AppContainer | None = None) -> FastAPI:
    container = container or AppContainer()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await container.classroom_runtime.initialize()
        try:
            yield
        finally:
            await container.close()

    app = FastAPI(
        title="SmartMicro Python Classroom",
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
    )
    app.state.container = container

    app.middleware("http")(request_scope)
    app.add_exception_handler(DomainError, domain_error)
    app.add_exception_handler(ValidationError, validation_error)
    app.add_exception_handler(KeyError, key_error)

    app.include_router(system.router)
    app.include_router(sessions.router)
    app.include_router(courses.router)
    app.include_router(classrooms.router)
    app.include_router(videos.router)

    assets = config.ROOT / "frontend/dist/assets"
    if assets.is_dir():
        app.mount("/assets", StaticFiles(directory=assets), name="assets")

    return app
