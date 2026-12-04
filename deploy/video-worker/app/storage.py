"""S3 access for the worker: read sources, write the final mp4."""

from __future__ import annotations

import os
from pathlib import Path

import boto3
from botocore.config import Config


class Storage:
    def __init__(self) -> None:
        self.bucket = os.environ.get("S3_BUCKET", "smartmicro")
        self.client = boto3.client(
            "s3",
            endpoint_url=os.environ.get("S3_ENDPOINT", "http://rustfs:9000"),
            aws_access_key_id=os.environ["S3_ACCESS_KEY"],
            aws_secret_access_key=os.environ["S3_SECRET_KEY"],
            region_name=os.environ.get("S3_REGION", "us-east-1"),
            config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
        )

    def download(self, key: str, target: Path) -> Path:
        target.parent.mkdir(parents=True, exist_ok=True)
        self.client.download_file(self.bucket, key, str(target))
        return target

    def upload(self, source: Path, key: str, content_type: str) -> None:
        self.client.upload_file(str(source), self.bucket, key, ExtraArgs={"ContentType": content_type})
