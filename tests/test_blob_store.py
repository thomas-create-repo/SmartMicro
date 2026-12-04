import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.smartmicro.domain.shared.errors import DomainError
from backend.smartmicro.infra.blob import media_key, media_ref, media_store, reset_blob_store
from backend.smartmicro.infra.config import settings


class BlobStoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.patch = patch("backend.smartmicro.infra.config.ROOT", Path(self.temp.name))
        self.patch.start()
        self.mode = patch.object(settings, "media_store", "local")
        self.mode.start()
        reset_blob_store()

    def tearDown(self):
        reset_blob_store()
        self.mode.stop()
        self.patch.stop()
        self.temp.cleanup()

    def test_local_round_trip(self):
        store = media_store()
        key = media_key("local", "course", "media_1", ".wav")
        ref = store.put(key, b"audio", "audio/wav")
        self.assertEqual(ref.store, "local")
        self.assertTrue(store.exists(ref))
        self.assertEqual(store.read(ref), b"audio")
        self.assertEqual(store.size(ref), 5)
        self.assertIsNone(store.presign(ref, ttl=60))
        store.delete(ref)
        self.assertFalse(store.exists(ref))

    def test_key_layout_keeps_owner_and_stage(self):
        self.assertEqual(media_key("alice", "course", "media_1", ".png"), "media/alice/course/media_1.png")
        self.assertEqual(media_key("alice", None, "media_1", ".png"), "media/alice/_session/media_1.png")

    def test_legacy_record_falls_back_to_local_file(self):
        self.assertEqual(media_ref({"file": "old.wav"}).store, "local")
        self.assertEqual(media_ref({"file": "x", "blob": {"store": "s3", "key": "media/a/b.png"}}).key, "media/a/b.png")

    def test_path_traversal_is_rejected(self):
        with self.assertRaises(DomainError) as caught:
            media_store().put("../escape.wav", b"x", "audio/wav")
        self.assertEqual(caught.exception.code, "MEDIA_PATH")


if __name__ == "__main__":
    unittest.main()
