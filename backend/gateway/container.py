"""Explicit application container.

The gateway creates one container per app and hands it to routers through
FastAPI dependencies. Tests and acceptance scripts may still import the
compatibility surface in ``backend.app``.
"""

from __future__ import annotations

import os

from ..classroom_runtime import ClassroomRuntime
from ..classrooms import Classrooms
from ..config import settings
from ..courses import Courses
from ..inspection import Inspection
from ..narration import Narration
from ..providers import Providers
from ..runtime import Runtime
from ..store import Store
from ..tools import Tools


class AppContainer:
    def __init__(self) -> None:
        os.environ["PLAYWRIGHT_BROWSERS_PATH"] = str(settings.data_dir / "browsers")
        self.store = Store(settings.data_dir / "classroom.sqlite3")
        self.courses = Courses(self.store)
        self.providers = Providers(self.store)
        self.inspection = Inspection(self.courses, self.providers)
        self.narration = Narration(self.courses, self.providers)
        self.runtime = Runtime(
            self.store,
            self.courses,
            Tools(self.courses, self.providers, self.inspection, self.narration),
        )
        self.classrooms = Classrooms(self.store, self.courses, self.providers)
        self.classroom_runtime = ClassroomRuntime(self.classrooms)

    async def close(self) -> None:
        await self.runtime.close()
        await self.classrooms.close()
        await self.narration.close()
        await self.providers.close()
        self.store.close()
