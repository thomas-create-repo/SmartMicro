"""Blob references shared by local files and S3 objects."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True, slots=True)
class BlobRef:
    store: str  # "local" | "s3"
    key: str  # local: flat filename; s3: full object key


@dataclass(frozen=True, slots=True)
class MediaHandle:
    mime: str
    path: Path | None = None
    url: str | None = None


class BlobStore(Protocol):
    name: str

    def put(self, key: str, data: bytes, content_type: str) -> BlobRef: ...
    def read(self, ref: BlobRef) -> bytes: ...
    def exists(self, ref: BlobRef) -> bool: ...
    def size(self, ref: BlobRef) -> int | None: ...
    def delete(self, ref: BlobRef) -> None: ...
    def presign(self, ref: BlobRef, ttl: int, download_name: str | None = None) -> str | None: ...


def media_ref(record: dict) -> BlobRef:
    """Records written before the blob column existed fall back to local files."""
    blob = record.get("blob")
    if blob:
        return BlobRef(store=blob["store"], key=blob["key"])
    return BlobRef(store="local", key=record["file"])


def media_key(owner_id: str, stage_id: str | None, media_id: str, suffix: str) -> str:
    stage = stage_id or "_session"
    return f"media/{owner_id}/{stage}/{media_id}{suffix}"
