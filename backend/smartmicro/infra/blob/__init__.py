"""Blob store factory keyed by ``settings.media_store``."""

from __future__ import annotations

from ..config import settings
from .base import BlobRef, BlobStore, MediaHandle, media_key, media_ref

_store: BlobStore | None = None


def media_store() -> BlobStore:
    global _store
    if _store is None or _store.name != settings.media_store:
        if settings.media_store == "s3":
            from .s3 import S3BlobStore

            _store = S3BlobStore()
        else:
            from .local import LocalBlobStore

            _store = LocalBlobStore()
    return _store


def reset_blob_store() -> None:
    """Tests switch settings and rebuild the store."""
    global _store
    _store = None


__all__ = [
    "BlobRef",
    "BlobStore",
    "MediaHandle",
    "media_key",
    "media_ref",
    "media_store",
    "reset_blob_store",
]
