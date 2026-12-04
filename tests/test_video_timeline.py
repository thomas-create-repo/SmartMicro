import unittest

from test_tool_contracts import classroom

from backend.smartmicro.domain.course.models import Action
from backend.smartmicro.domain.course.service import DomainError
from backend.smartmicro.domain.video.timeline import frame_key, plan


def ready_stage():
    stage = classroom()
    for scene in stage.scenes:
        for action in scene.actions:
            action.audioId = "media_" + action.id
            action.audioStatus = "ready"
            action.duration = 2.5
    stage.scenes[0].actions.append(Action(id="spot", type="spotlight", elementId="title"))
    return stage


class TimelineTests(unittest.TestCase):
    def test_duration_and_caption_follow_speech(self):
        timeline = plan(ready_stage(), owner_id="local")
        self.assertEqual(timeline.duration, 15.0)
        self.assertEqual(len(timeline.segments), 6)
        self.assertEqual(timeline.segments[0].caption, "观察光线1")
        self.assertEqual(timeline.segments[0].audio_key, "media/local/course/media_a1.wav")

    def test_scene_filter_keeps_only_requested_pages(self):
        timeline = plan(ready_stage(), ["s2"], owner_id="local")
        self.assertEqual({segment.scene_id for segment in timeline.segments}, {"s2"})

    def test_missing_audio_is_rejected(self):
        stage = ready_stage()
        stage.scenes[0].actions[0].audioStatus = "missing"
        with self.assertRaises(DomainError) as caught:
            plan(stage)
        self.assertEqual(caught.exception.code, "VIDEO_AUDIO_MISSING")

    def test_overlay_uses_element_rectangle(self):
        timeline = plan(ready_stage())
        overlay = timeline.segments[0].overlays[0]
        self.assertEqual(overlay.type, "spotlight")
        self.assertEqual(overlay.rect, (20, 20, 800, 60))
        self.assertAlmostEqual(overlay.start, 0.4)
        self.assertAlmostEqual(overlay.end, 1.8)
        self.assertFalse(timeline.segments[3].overlays)

    def test_limit_and_stable_frame_key(self):
        with self.assertRaises(DomainError) as caught:
            plan(ready_stage(), max_seconds=10)
        self.assertEqual(caught.exception.code, "VIDEO_TOO_LONG")
        self.assertEqual(frame_key("local", "course", 3, "s1"), frame_key("local", "course", 3, "s1"))
        self.assertIn("/3/s1@1920x1080@none.png", frame_key("local", "course", 3, "s1"))


if __name__ == "__main__":
    unittest.main()
