import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "deploy" / "video-worker"))

from app.manifest import Manifest  # noqa: E402
from app.subtitles import write  # noqa: E402


class WorkerContractTests(unittest.TestCase):
    def test_manifest_parses_backend_shape(self):
        manifest = Manifest.model_validate(
            {
                "version": 1,
                "jobId": "job_1",
                "output": {"key": "videos/local/course/job_1.mp4"},
                "segments": [
                    {
                        "kind": "image",
                        "key": "frames/local/course/1/s1@1920x1080@none.png",
                        "duration": 2.5,
                        "audio": {"key": "media/local/course/media_a1.wav", "offset": 0.0},
                        "caption": {"text": "你好", "start": 0.0, "end": 2.5},
                        "overlays": [{"type": "spotlight", "rect": [20, 20, 800, 60], "start": 0.4, "end": 1.8}],
                    }
                ],
            }
        )
        self.assertEqual(manifest.duration, 2.5)
        self.assertEqual(manifest.output.width, 1920)
        self.assertEqual(manifest.segments[0].overlays[0].type, "spotlight")

    def test_ass_writer_contains_caption(self):
        with tempfile.TemporaryDirectory() as directory:
            path = write(Path(directory) / "seg.ass", "光在空气和水之间拐弯了。", 3.2)
            text = path.read_text(encoding="utf-8")
        self.assertIn("Dialogue:", text)
        self.assertIn("光在空气和水之间拐弯了", text)
        self.assertIn("Noto Sans CJK SC", text)
        self.assertIn("0:00:00.00,0:00:03.20", text)


if __name__ == "__main__":
    unittest.main()
