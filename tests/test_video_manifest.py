import unittest

from test_video_timeline import ready_stage

from backend.smartmicro.domain.video.manifest import to_manifest
from backend.smartmicro.domain.video.timeline import plan


class ManifestTests(unittest.TestCase):
    def test_segments_and_caption_times_are_cumulative(self):
        timeline = plan(ready_stage())
        manifest = to_manifest(timeline, job_id="job_1", output_key="videos/local/course/job_1.mp4")
        self.assertEqual(manifest["version"], 1)
        self.assertEqual(manifest["output"]["width"], 1920)
        self.assertEqual(manifest["subtitles"]["burn"], True)
        self.assertEqual(manifest["segments"][0]["caption"]["start"], 0)
        self.assertEqual(manifest["segments"][0]["caption"]["end"], 2.5)
        self.assertEqual(manifest["segments"][1]["caption"]["start"], 2.5)
        self.assertEqual(manifest["segments"][-1]["caption"]["end"], 15.0)
        self.assertEqual(manifest["segments"][0]["audio"]["key"], "media/local/course/media_a1.wav")

    def test_overlays_are_plain_json(self):
        manifest = to_manifest(plan(ready_stage()), job_id="job_1", output_key="out.mp4", burn_subtitles=False)
        overlay = manifest["segments"][0]["overlays"][0]
        self.assertEqual(overlay["type"], "spotlight")
        self.assertEqual(overlay["rect"], [20, 20, 800, 60])
        self.assertFalse(manifest["segments"][3]["overlays"])
        self.assertFalse(manifest["subtitles"]["burn"])


if __name__ == "__main__":
    unittest.main()
