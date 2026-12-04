import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from test_video_timeline import ready_stage

from backend.smartmicro.domain.course.service import Courses, DomainError
from backend.smartmicro.domain.shared.model import digest
from backend.smartmicro.domain.video.service import VideoExport
from backend.smartmicro.infra.store import Store


class FakeFrames:
    async def ensure_all(self, stage, scenes):
        return {scene.id: f"frames/local/{stage.id}/1/{scene.id}@1920x1080@none.png" for scene in scenes}


class FakeWorker:
    def __init__(self, state="completed"):
        self.state = state
        self.manifests = []

    async def render(self, manifest):
        self.manifests.append(manifest)
        return "worker_job"

    async def wait(self, job_id, on_progress=None):
        if on_progress:
            on_progress({"percent": 55})
        return {"state": self.state, "percent": 100, "error": None}


class FakeMedia:
    pass


class VideoExportTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = patch("backend.smartmicro.infra.config.ROOT", Path(self.temp.name))
        self.root.start()
        self.store = Store(Path(self.temp.name) / "video.sqlite3")
        self.courses = Courses(self.store)
        self.stage = ready_stage()
        self.store.put("stage", self.stage.id, self.stage.model_dump())
        self.store.put("course_owner", self.stage.id, {"ownerId": "local"})
        self.store.put("course_approval", self.stage.id, {"planHash": digest(self.stage.approvedPlan.model_dump())})
        self.sid = self.store.session(self.stage.id)["id"]
        self.worker = FakeWorker()
        self.export = VideoExport(self.courses, FakeMedia(), FakeFrames(), self.worker)
        self.args = SimpleNamespace(requestId="r1", sceneIds=[], burnSubtitles=True, maxSeconds=None)

    async def asyncTearDown(self):
        await self.export.close()
        self.store.close()
        self.root.stop()
        self.temp.cleanup()

    async def test_rejects_missing_audio_before_rendering(self):
        stage = self.stage.model_copy(deep=True)
        stage.scenes[0].actions[0].audioStatus = "missing"
        self.store.put("stage", stage.id, stage.model_dump())
        with self.assertRaises(DomainError) as caught:
            self.export.start(self.sid, stage.id, self.args)
        self.assertEqual(caught.exception.code, "VIDEO_AUDIO_MISSING")
        self.assertEqual(self.worker.manifests, [])

    async def test_request_replay_returns_same_job(self):
        first = self.export.start(self.sid, self.stage.id, self.args)
        replay = self.export.start(self.sid, self.stage.id, SimpleNamespace(**vars(self.args)))
        self.assertEqual(first["id"], replay["id"])

    async def test_failed_render_marks_job(self):
        self.worker.state = "failed"
        job = self.export.start(self.sid, self.stage.id, self.args)
        await self.export.tasks[job["id"]] if job["id"] in self.export.tasks else None
        for _ in range(50):
            status = self.export.status(job["id"])
            if status["status"] in ("failed", "completed", "cancelled"):
                break
            await __import__("asyncio").sleep(0.02)
        self.assertEqual(status["status"], "failed")


if __name__ == "__main__":
    unittest.main()
