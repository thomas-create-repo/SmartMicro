"""S3-compatible object storage (rustfs / MinIO / AWS)."""

from __future__ import annotations

import boto3
from botocore.config import Config
from botocore.exceptions import ClientError

from ...domain.shared.errors import fail
from ..config import settings
from .base import BlobRef


class S3BlobStore:
    name = "s3"

    def __init__(self) -> None:
        self.bucket = settings.s3_bucket
        self.client = boto3.client(
            "s3",
            endpoint_url=settings.s3_endpoint,
            aws_access_key_id=settings.s3_access_key,
            aws_secret_access_key=settings.s3_secret_key,
            region_name=settings.s3_region,
            config=Config(
                signature_version="s3v4",
                s3={"addressing_style": "path"},
                retries={"max_attempts": 3, "mode": "standard"},
                connect_timeout=5,
                read_timeout=30,
            ),
        )

    def put(self, key: str, data: bytes, content_type: str) -> BlobRef:
        try:
            self.client.put_object(Bucket=self.bucket, Key=key, Body=data, ContentType=content_type)
        except ClientError as exc:
            fail("MEDIA_UPLOAD", settings.redact(str(exc))[:500])
        return BlobRef("s3", key)

    def read(self, ref: BlobRef) -> bytes:
        try:
            return self.client.get_object(Bucket=self.bucket, Key=ref.key)["Body"].read()
        except ClientError as exc:
            fail("MEDIA_MISSING", settings.redact(str(exc))[:500])

    def exists(self, ref: BlobRef) -> bool:
        try:
            self.client.head_object(Bucket=self.bucket, Key=ref.key)
            return True
        except ClientError:
            return False

    def size(self, ref: BlobRef) -> int | None:
        try:
            return self.client.head_object(Bucket=self.bucket, Key=ref.key)["ContentLength"]
        except ClientError:
            return None

    def delete(self, ref: BlobRef) -> None:
        try:
            self.client.delete_object(Bucket=self.bucket, Key=ref.key)
        except ClientError as exc:
            fail("MEDIA_DELETE", settings.redact(str(exc))[:500])

    def presign(self, ref: BlobRef, ttl: int, download_name: str | None = None) -> str | None:
        params: dict = {"Bucket": self.bucket, "Key": ref.key}
        if download_name:
            params["ResponseContentDisposition"] = f'attachment; filename="{download_name}"'
        return self.client.generate_presigned_url("get_object", Params=params, ExpiresIn=ttl)
