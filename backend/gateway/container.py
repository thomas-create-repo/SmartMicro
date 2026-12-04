"""Explicit application container.

The gateway creates one container per app and hands it to routers through
FastAPI dependencies. Tests and acceptance scripts construct their own
container instead of relying on import-time globals.
"""

from __future__ import annotations

import os

from backend.smartmicro.agent.tools.registry import Tools
from backend.smartmicro.domain.classroom.runtime import ClassroomRuntime
from backend.smartmicro.domain.classroom.service import Classrooms
from backend.smartmicro.domain.course.service import Courses
from backend.smartmicro.domain.media.service import MediaService
from backend.smartmicro.domain.narration.service import Narration
from backend.smartmicro.domain.session.runtime import Runtime
from backend.smartmicro.domain.session.service import SessionService
from backend.smartmicro.domain.shared.scope import Scope
from backend.smartmicro.domain.video.service import VideoExport
from backend.smartmicro.infra.config import settings
from backend.smartmicro.infra.inspection import Inspection
from backend.smartmicro.infra.providers import Providers
from backend.smartmicro.infra.store import Store
from backend.smartmicro.infra.video import FrameCapture, WorkerClient


class AppContainer:
    def __init__(self, scope: Scope | None = None) -> None:
        self.scope = scope or Scope.local()
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(settings.data_dir / "browsers")
        self.store = Store(settings.data_dir / "classroom.sqlite3", self.scope)
        self.courses = Courses(self.store, self.scope)
        self.sessions = SessionService(self.store, self.courses, self.scope)
        self.media = MediaService(self.store, self.scope)
        self.providers = Providers(self.store)
        self.inspection = Inspection(self.courses, self.providers)
        self.narration = Narration(self.courses, self.providers)
        self.runtime = Runtime(
            self.store,
            self.courses,
            Tools(self.courses, self.providers, self.inspection, self.narration),
        )
        self.classrooms = Classrooms(self.store, self.courses, self.providers, scope=self.scope)
        self.videos = VideoExport(self.courses, self.media, FrameCapture(self.inspection), WorkerClient())
        self.classroom_runtime = ClassroomRuntime(self.classrooms)

    async def close(self) -> None:
        await self.videos.close()
        await self.classroom_runtime.close()
        await self.runtime.close()
        await self.classrooms.close()
        await self.narration.close()
        await self.providers.close()
        self.store.close()
