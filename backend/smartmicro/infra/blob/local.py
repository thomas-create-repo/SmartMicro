"""Local filesystem blobs. Keys may nest, mirroring the S3 layout."""

from __future__ import annotations

from pathlib import Path

from ...domain.shared.errors import fail
from ..config import settings
from .base import BlobRef


class LocalBlobStore:
    name = "local"

    @property
    def directory(self) -> Path:
        return (settings.data_dir / "media").resolve()

    def _path(self, key: str) -> Path:
        root = self.directory
        path = (root / key).resolve()
        if path == root or root not in path.parents:
            fail("MEDIA_PATH", "媒体路径越界")
        return path

    def put(self, key: str, data: bytes, content_type: str) -> BlobRef:
        target = self._path(key)
        target.parent.mkdir(parents=True, exist_ok=True)
        temp = target.with_name(target.name + ".partial")
        temp.write_bytes(data)
        temp.replace(target)
        return BlobRef("local", key)

    def read(self, ref: BlobRef) -> bytes:
        return self._path(ref.key).read_bytes()

    def exists(self, ref: BlobRef) -> bool:
        return self._path(ref.key).is_file()

    def size(self, ref: BlobRef) -> int | None:
        path = self._path(ref.key)
        return path.stat().st_size if path.is_file() else None

    def delete(self, ref: BlobRef) -> None:
        self._path(ref.key).unlink(missing_ok=True)

    def presign(self, ref: BlobRef, ttl: int, download_name: str | None = None) -> str | None:
        return None
