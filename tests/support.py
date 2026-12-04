"""Shared test helpers."""

from contextlib import contextmanager
from unittest.mock import patch

from backend.smartmicro.infra.blob import reset_blob_store
from backend.smartmicro.infra.config import settings


@contextmanager
def local_media():
    """Force on-disk media so tests never depend on a running object store."""
    with patch.object(settings, "media_store", "local"):
        reset_blob_store()
        try:
            yield
        finally:
            reset_blob_store()
