# 微视频导出：完整实施方案

> 目标读者：在**另一个环境**里从零实现这个功能的人（或未来的自己）。
> 本文自带前置条件、文件清单、完整代码骨架、命令与小步验收点，不依赖本机路径之外的口头上下文。
>
> 决策依据：`decisions/002-video-export.md`（已按建议定稿：A/A/A/A/A/C/B/A + 默认项）。
> 基线：仓库 `SmartMicro`，Python 3.12+ / Node 22+ / SQLite，现有 140 个 Python 测试 + 13 个 Node 测试。
> 本文件所有代码骨架是**可直接落地的参考实现**，不是伪代码；落地时以仓库实际 API 为准。

---

## 0. 一句话方案

**把现有音频和图片收进 rustfs（S3 兼容对象存储），由宿主上的 backend 生成「剪辑清单」，交给一个只装 ffmpeg 的容器去渲染，成片写回 rustfs，前端按现有轮询模式显示进度并提供下载与预览。**

三件事不做：不做竖屏重排版、不做浏览器实时录屏、不做 BGM/片头片尾/水印。

---

## 1. 架构

```text
┌──────────────────────────────┐
│ backend (宿主, uvicorn :8000)│
│  ├ domain/video/  ← 纯逻辑   │
│  ├ infra/blob/    ← 存储抽象 │
│  ├ infra/video/   ← 出帧+派活│
│  └ gateway/routers/videos.py │
└───────┬──────────────┬───────┘
        │ HTTP (Bearer)│ S3 (boto3)
        ▼              ▼
┌────────────────┐  ┌──────────────────────┐
│ video-worker   │─▶│ rustfs :9000 (S3)    │
│ (容器, ffmpeg)  │  │ console :9001        │
│ 无宿主端口      │  │ volume ./data/rustfs │
└────────────────┘  └──────────────────────┘
        ▲
        │ 播放 /api/media/{id}
┌───────┴───────┐
│ frontend      │
│ 导出按钮+进度  │
└───────────────┘
```

职责边界（必须守住）：

| 组件 | 只负责 | 禁止 |
| --- | --- | --- |
| `domain/video/` | 分段规则、清单模型 | 任何 I/O、ffmpeg、boto3、fastapi |
| `infra/blob/` | 对象读写、签名 URL | 业务判断 |
| `infra/video/` | 出帧（Playwright）、调 worker、ffprobe 元数据 | 直接拼 ffmpeg 参数 |
| `video-worker` | 解析清单、跑 ffmpeg、上传结果 | 认识课程模型 |
| `gateway/` | HTTP 入参校验、进度透传 | SQL、subprocess |

---

## 2. 另一个环境的准备

### 2.1 必需软件

| 软件 | 版本 | 检查命令 |
| --- | --- | --- |
| Docker Engine | ≥ 24 | `docker version` |
| Docker Compose | v2+（`docker compose`）| `docker compose version` |
| uv | ≥ 0.5 | `uv --version` |
| Node.js | 22+ | `node -v` |
| Playwright Chromium | 项目内安装 | `ls data/browsers` |

**宿主不需要安装 ffmpeg**。所有编码都在容器里，避免版本漂移。

### 2.2 资源建议

| 资源 | 最低 | 建议 |
| --- | --- | --- |
| CPU | 4 核 | 6 核（worker 3 核 + 浏览器 2 核） |
| 内存 | 8 GB | 16 GB（worker 限 4G，Chromium 约 1.5G） |
| 磁盘 | 50 GB | 100 GB+（1080p 教学视频约 20MB/分钟） |

### 2.3 仓库初始化

```bash
cd SmartMicro
npm ci --ignore-scripts --cache "$PWD/data/npm-cache"
uv sync --locked
PLAYWRIGHT_BROWSERS_PATH="$PWD/data/browsers" .venv/bin/python -m playwright install chromium
mkdir -p data
```

### 2.4 环境变量

在 `.env` 追加（`deploy/.env.example` 也同步一份）：

```dotenv
# ---------- 对象存储 ----------
MEDIA_STORE=local                 # local | s3（切换开关，先 local 后 s3）
S3_ENDPOINT=http://127.0.0.1:9000
S3_BUCKET=smartmicro
S3_REGION=us-east-1
S3_ACCESS_KEY=change-me-backend
S3_SECRET_KEY=change-me-backend-secret

# ---------- rustfs 容器 ----------
RUSTFS_ACCESS_KEY=change-me-root
RUSTFS_SECRET_KEY=change-me-root-secret

# ---------- video-worker ----------
VIDEO_WORKER_ACCESS_KEY=change-me-worker
VIDEO_WORKER_SECRET_KEY=change-me-worker-secret
VIDEO_WORKER_TOKEN=change-me-shared-token
VIDEO_WORKER_URL=http://127.0.0.1:8080
VIDEO_MAX_SECONDS=600
VIDEO_FPS=30
VIDEO_CRF=20
VIDEO_PRESET=veryfast
```

三个账号分工：

| 账号 | 用途 | 权限 |
| --- | --- | --- |
| `RUSTFS_*` | rustfs 自身 root | 全权（只在容器里） |
| `S3_ACCESS_KEY` | backend | `media/*`、`frames/*`、`clips/*`、`videos/*`、`jobs/*` 读写 |
| `VIDEO_WORKER_*` | worker | 前三类只读，`videos/*`、`jobs/*` 只写 |

> 单机自用也可以三个账号共用一个 root，但**不要**把 root 凭据给 worker：它一旦被打穿，整桶都能删。

---

## 3. 文件清单

### 3.0 当前实现进度（2026-12-04，已在本机跑通）

已完成并在本地验证：

| 层 | 文件 | 状态 |
| --- | --- | --- |
| 对象存储 | `deploy/compose.yml`、`scripts/init_bucket.py` | rustfs 健康，桶已建 |
| 存储抽象 | `infra/blob/{base,local,s3}.py` | 本地与 S3 双实现，11 处读盘点已切换 |
| 迁移 | `scripts/migrate_media_to_s3.py` | 106 个媒体迁移 + 校验全通过 |
| 时间线 | `domain/video/{models,timeline,manifest}.py` | 纯函数 + 12 条测试 |
| 帧捕获 | `infra/video/frames.py` | 复用 Playwright 预览，1280×720 出帧 |
| 渲染容器 | `deploy/video-worker/` | ffmpeg 7.1.5 + Noto CJK，`/healthz` 全绿 |
| 导出服务 | `domain/video/service.py` + `gateway/routers/videos.py` | 幂等、进度、取消 |
| 冒烟 | `scripts/render_sample.py`、`scripts/video_export_smoke.py` | 已产出真实课程 mp4 |

实测结果：真实课程《沁园春·雪》导出 9 段 157.9s、1920×1080、30fps、AAC 48k、约 19MB，字幕烧录正常。

尚未做：前端导出入口（P7）、聚光/激光端到端验证（P8）、整课预览播放器。

### 3.1 新增

```text
deploy/
├── compose.yml
├── .env.example
└── video-worker/
    ├── Dockerfile
    ├── requirements.txt
    └── app/
        ├── main.py          # FastAPI 服务
        ├── manifest.py      # 清单解析与校验
        ├── render.py        # ffmpeg 渲染
        ├── subtitles.py     # ASS 生成
        └── storage.py       # S3 读写

backend/smartmicro/domain/video/
├── __init__.py
├── models.py        # Segment / Timeline / VideoJob（pydantic 或 dataclass）
├── timeline.py      # 纯函数：Stage -> Timeline
└── service.py       # VideoExport：就绪校验、幂等、任务状态

backend/smartmicro/infra/blob/
├── __init__.py      # media_store() 工厂 + reset_blob_store()
├── base.py          # BlobRef / BlobStore 协议 / MediaHandle
├── local.py         # 现有 data/media 行为
└── s3.py            # boto3 实现

backend/smartmicro/infra/video/
├── __init__.py
├── frames.py        # 复用浏览器池出 PNG
├── manifest.py      # Timeline -> 线上 JSON
└── client.py        # 调 worker 的 HTTP 客户端

backend/gateway/routers/videos.py
backend/gateway/schemas/videos.py

scripts/
├── init_bucket.py           # 建桶 + 设策略
├── migrate_media_to_s3.py   # 迁移 + 校验 + 回滚
└── render_sample.py         # 冒烟：一张图 + 一段音 -> mp4

tests/
├── test_blob_store.py
├── test_video_timeline.py
└── test_video_manifest.py
```

### 3.2 修改

| 文件 | 改动 |
| --- | --- |
| `pyproject.toml` | 加 `boto3>=1.35,<2` |
| `backend/smartmicro/infra/config.py` | 新增 S3 / video 配置项，`capabilities()` 加 `video` |
| `backend/smartmicro/infra/providers/media.py` | `save_media` 走 `BlobStore`，`MIME_SUFFIX` 支持 `video/mp4` |
| `backend/smartmicro/infra/providers/tts.py` | 4 处 `data_dir / "media" / file` → `blob.exists(ref)` |
| `backend/smartmicro/infra/providers/image.py` | 2 处同上 |
| `backend/smartmicro/domain/narration/segments.py` | 1 处同上 |
| `backend/smartmicro/domain/course/status.py` | 2 处同上 |
| `backend/smartmicro/domain/course/fingerprints.py` | `readable` 改走 blob |
| `backend/smartmicro/domain/media/service.py` | `resolve` 返回 `MediaHandle`（path 或 url） |
| `backend/smartmicro/infra/store/connection.py` | `remove_media` 支持 blob 删除与视频引用 |
| `backend/gateway/routers/system.py` | `/api/media/{id}` 支持 302 presign |
| `backend/gateway/container.py` | 构造 `VideoExport` |
| `backend/gateway/main.py` | 注册 `videos.router` |
| `tests/test_architecture_boundary.py` | 增加 `subprocess` 与 `boto3` 的归属约束 |
| `.github/workflows/ci.yml` | 增加 `compose config` 校验 |
| `docs/structure.md` | 补充新目录 |

---

## 4. P0 · 对象存储起起来（0.5 天）

### 4.1 `deploy/compose.yml`

```yaml
name: smartmicro

services:
  # rustfs 以 uid 10001 运行；宿主机 bind mount 必须先交给它，否则启动即 FATAL
  rustfs-init:
    image: rustfs/rustfs:latest
    user: "0:0"
    entrypoint: ["/bin/sh", "-c", "mkdir -p /data /logs && chown -R 10001:10001 /data /logs"]
    volumes:
      - ../data/rustfs:/data
      - ../data/rustfs-logs:/logs
    restart: "no"

  rustfs:
    image: rustfs/rustfs:latest
    restart: unless-stopped
    environment:
      RUSTFS_ACCESS_KEY: ${RUSTFS_ACCESS_KEY:?set in .env}
      RUSTFS_SECRET_KEY: ${RUSTFS_SECRET_KEY:?set in .env}
      RUSTFS_VOLUMES: /data
      RUSTFS_OBS_LOGGER_LEVEL: warn
      RUSTFS_OBS_LOG_DIRECTORY: /logs
    ports:
      - "127.0.0.1:9000:9000"   # S3 API，只绑本机
      - "127.0.0.1:9001:9001"   # 控制台
    volumes:
      - ../data/rustfs:/data
      - ../data/rustfs-logs:/logs
    healthcheck:
      test: ["CMD-SHELL", "curl -fsS http://127.0.0.1:9000/health >/dev/null || exit 1"]
      interval: 10s
      timeout: 3s
      retries: 12
      start_period: 20s

  video-worker:
    build: ./video-worker
    restart: unless-stopped
    environment:
      S3_ENDPOINT: http://rustfs:9000
      S3_BUCKET: ${S3_BUCKET:-smartmicro}
      S3_ACCESS_KEY: ${VIDEO_WORKER_ACCESS_KEY:?set in .env}
      S3_SECRET_KEY: ${VIDEO_WORKER_SECRET_KEY:?set in .env}
      WORKER_TOKEN: ${VIDEO_WORKER_TOKEN:?set in .env}
      FFMPEG_THREADS: "3"
      MAX_CONCURRENT: "1"
      JOB_TIMEOUT_SECONDS: "900"
      SEGMENT_TIMEOUT_SECONDS: "120"
    depends_on:
      rustfs-init:
        condition: service_completed_successfully
      rustfs:
        condition: service_healthy
    ports:
      - "127.0.0.1:8080:8080"   # 仅本机，供 backend 调用
    read_only: true
    tmpfs:
      - /tmp:size=4g
    security_opt:
      - no-new-privileges:true
    mem_limit: 4g
    cpus: "3.0"
```

> 为什么 worker 也绑 127.0.0.1：backend 跑在宿主，需要访问它；但绝不对外网暴露。

### 4.2 `deploy/video-worker/Dockerfile`

```dockerfile
FROM python:slim

# ffmpeg 来自 debian 官方包；fonts-noto-cjk 用于烧录中文字幕
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ffmpeg fonts-noto-cjk ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app ./app

RUN useradd -r -u 10001 worker && mkdir -p /tmp/work && chown worker /tmp/work
USER 10001
EXPOSE 8080
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8080", "--workers", "1"]
```

`requirements.txt`：

```text
fastapi==0.115.*
uvicorn[standard]==0.32.*
boto3==1.35.*
pydantic==2.9.*
```

### 4.3 `scripts/init_bucket.py`

```python
"""Create the bucket and verify credentials. Idempotent."""

import boto3
from botocore.config import Config

from backend.smartmicro.infra.config import settings


def client():
    return boto3.client(
        "s3",
        endpoint_url=settings.s3_endpoint,
        aws_access_key_id=settings.s3_access_key,
        aws_secret_access_key=settings.s3_secret_key,
        region_name=settings.s3_region,
        config=Config(signature_version="s3v4", s3={"addressing_style": "path"}),
    )


def main() -> None:
    s3 = client()
    bucket = settings.s3_bucket
    existing = {b["Name"] for b in s3.list_buckets().get("Buckets", [])}
    if bucket not in existing:
        s3.create_bucket(Bucket=bucket)
        print(f"created bucket {bucket}")
    else:
        print(f"bucket {bucket} already exists")
    s3.put_public_access_block(
        Bucket=bucket,
        PublicAccessBlockConfiguration={
            "BlockPublicAcls": True,
            "IgnorePublicAcls": True,
            "BlockPublicPolicy": True,
            "RestrictPublicBuckets": True,
        },
    )
    print("public access blocked; presigned URLs still work")


if __name__ == "__main__":
    main()
```

> **关键**：rustfs 必须用 `addressing_style="path"`（`http://host:9000/bucket/key`），不能用 virtual-host 风格，否则 DNS 解析失败。

### 4.4 P0 验收

```bash
docker compose -f deploy/compose.yml up -d rustfs
docker compose -f deploy/compose.yml ps          # rustfs healthy
curl -sf http://127.0.0.1:9000/health && echo OK
.venv/bin/python scripts/init_bucket.py
```

浏览器打开 `http://127.0.0.1:9001` 能用 `.env` 里的 root 账号登录，看到 `smartmicro` 桶。

---

## 5. P1 · 存储抽象层（1 天）—— 行为零变化

这一步的目的：把"文件在哪"这件事收口，**不改任何对外行为**，140 个测试必须全绿。

### 5.1 `infra/blob/base.py`

```python
"""Blob references shared by local files and S3 objects."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


@dataclass(frozen=True, slots=True)
class BlobRef:
    store: str          # "local" | "s3"
    key: str            # local: 扁平文件名；s3: 完整 object key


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


def key_for(owner_id: str, stage_id: str | None, media_id: str, suffix: str) -> str:
    stage = stage_id or "_session"
    return f"media/{owner_id}/{stage}/{media_id}{suffix}"
```

### 5.2 `infra/blob/local.py`

```python
"""Existing on-disk behaviour, unchanged."""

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

    def put(self, key: str, data: bytes, content_type: str) -> BlobRef:
        target = (self.directory / key).resolve()
        if target.parent != self.directory:
            fail("MEDIA_PATH", "媒体路径越界")
        self.directory.mkdir(parents=True, exist_ok=True)
        temp = target.with_suffix(target.suffix + ".partial")
        temp.write_bytes(data)
        temp.replace(target)
        return BlobRef("local", key)

    def read(self, ref: BlobRef) -> bytes:
        return (self.directory / ref.key).read_bytes()

    def exists(self, ref: BlobRef) -> bool:
        path = self.directory / ref.key
        return path.is_file() and path.parent.resolve() == self.directory

    def size(self, ref: BlobRef) -> int | None:
        return (self.directory / ref.key).stat().st_size if self.exists(ref) else None

    def delete(self, ref: BlobRef) -> None:
        (self.directory / ref.key).unlink(missing_ok=True)

    def presign(self, ref: BlobRef, ttl: int, download_name: str | None = None) -> str | None:
        return None  # 本地模式下由网关直接 FileResponse
```

### 5.3 `infra/blob/__init__.py`

```python
"""Blob store factory keyed by settings.media_store."""

from __future__ import annotations

from ..config import settings
from .base import BlobRef, BlobStore, MediaHandle, key_for, media_ref

_store: BlobStore | None = None


def media_store() -> BlobStore:
    global _store
    if _store is None or getattr(_store, "name", None) != settings.media_store:
        if settings.media_store == "s3":
            from .s3 import S3BlobStore

            _store = S3BlobStore()
        else:
            from .local import LocalBlobStore

            _store = LocalBlobStore()
    return _store


def reset_blob_store() -> None:
    """Tests switch settings and rebuild."""
    global _store
    _store = None


__all__ = ["BlobRef", "BlobStore", "MediaHandle", "key_for", "media_ref", "media_store", "reset_blob_store"]
```

### 5.4 替换 11 处读盘点

统一成下面这种写法（以 `providers/tts.py` 为例）：

```python
# 之前
media and (settings.data_dir / "media" / media["file"]).is_file()
# 之后
media and media_store().exists(media_ref(media))
```

全仓库共 **11 处** `settings.data_dir / "media"`（用
`grep -rn 'settings.data_dir / "media"' backend --include='*.py'` 核对），逐一替换：

| 文件 | 处数 | 用途 |
| --- | --- | --- |
| `infra/providers/tts.py` | 2 | TTS 结果与试听样本缓存判断 |
| `infra/providers/image.py` | 2 | 生图结果缓存判断 |
| `infra/providers/media.py` | 1 | `save_media` 写盘（见下节） |
| `domain/course/status.py` | 2 | 图片元素与音频动作可读性检查 |
| `domain/course/fingerprints.py` | 1 | `readable` 字段 |
| `domain/narration/segments.py` | 1 | 配音复用判断 |
| `domain/media/service.py` | 1 | `resolve()`（见 5.5） |
| `infra/inspection/checks.py` | 1 | 程序检查里的 `AUDIO_INVALID` 判断 |

> `infra/inspection/checks.py` 最容易漏：它直接判断音频文件是否存在，漏掉会让 S3 模式下「课程就绪」永远显示缺音频。

`save_media` 改造：

```python
def save_media(self, stage_id, body, mime, metadata=None):
    media_id = uid("media")
    suffix = MIME_SUFFIX.get(mime)
    if not suffix:
        fail("MEDIA_FORMAT", "媒体类型不受支持")
    key = key_for(self.store.owner_id, stage_id, media_id, suffix)
    ref = media_store().put(key, body, mime)
    record = {
        "id": media_id,
        "stageId": stage_id,
        "ownerId": self.store.owner_id,
        "file": ref.key if ref.store == "local" else media_id + suffix,
        "blob": {"store": ref.store, "key": ref.key},
        "mime": mime,
        "size": len(body),
        "sha256": digest(base64.b64encode(body).decode()),
        "createdAt": now(),
        **(metadata or {}),
    }
    self.store.put("media", media_id, record)
    return record
```

把内联字典提成常量并加 `"video/mp4": ".mp4"`：

```python
MIME_SUFFIX = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "audio/wav": ".wav",
    "video/mp4": ".mp4",
}
```

### 5.4b `remove_media` 也要走 blob

`infra/store/connection.py::remove_media(media_id, directory)` 现在自己拼路径删文件。改成：

```python
def remove_media(self, media_id: str):
    ...  # owner 与 pinned 校验不变
    ref = media_ref(record)
    media_store().delete(ref)          # local 实现内部做越界校验
    self.db.execute("DELETE FROM records WHERE kind='media' AND id=?", (media_id,))
```

`directory` 参数直接删掉（当前没有调用方，`grep -rn remove_media backend` 只命中定义本身），避免调用方再传本地路径。

同时把「视频产物被引用」纳入保护：`pinned` 判断除了 `learning_media` 和课程动作/元素，还要检查 `video_job` 是否引用该 `mediaId`。

### 5.5 `MediaService.resolve`

```python
def resolve(self, media_id: str) -> MediaHandle:
    ...  # owner / stage 校验逻辑保持不变
    ref = media_ref(record)
    store = media_store()
    if not store.exists(ref):
        fail("MEDIA_PATH", "媒体文件不存在或路径越界")
    url = store.presign(ref, ttl=60, download_name=record["file"])
    if url:
        return MediaHandle(mime=record["mime"], url=url)
    return MediaHandle(mime=record["mime"], path=(settings.data_dir / "media" / ref.key).resolve())
```

### 5.6 网关切

```python
@router.get("/api/media/{id}")
async def media(id: str, container: ContainerDep):
    handle = container.media.resolve(id)
    if handle.url:
        return RedirectResponse(handle.url, status_code=307, headers={"Cache-Control": "private, no-store"})
    return FileResponse(handle.path, media_type=handle.mime,
                        headers={"Cache-Control": "private, max-age=31536000, immutable"})
```

> 302 那一路不要带长缓存：presign 60 秒过期后，浏览器缓存了旧 URL 就会 403。

### 5.7 P1 验收

```bash
.venv/bin/python -m unittest discover -s tests   # 应仍为 140 OK
npm run build && node --test tests/*.mjs
```

UI 手测：打开课程 → 播放课堂音频 → 编辑器预览图片 → 全部正常（此时 `MEDIA_STORE` 仍是 `local`）。

---

## 6. P2 · S3 实现与迁移（1 天）

### 6.1 `infra/blob/s3.py`

```python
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
        self.client.delete_object(Bucket=self.bucket, Key=ref.key)

    def presign(self, ref: BlobRef, ttl: int, download_name: str | None = None) -> str | None:
        params = {"Bucket": self.bucket, "Key": ref.key}
        if download_name:
            params["ResponseContentDisposition"] = f'attachment; filename="{download_name}"'
        return self.client.generate_presigned_url("get_object", Params=params, ExpiresIn=ttl)
```

### 6.2 迁移脚本 `scripts/migrate_media_to_s3.py`

行为要求：

```text
--dry-run   只统计，不写
--apply     上传 + 更新 media 记录（保留 file 字段）
--verify    抽查 sha256 与 size
--rollback  把 store=s3 的记录改回 local（本地文件从未删除）
```

核心逻辑：

```python
for record in store.list("media"):
    if record.get("blob", {}).get("store") == "s3":
        continue                                   # 幂等
    source = settings.data_dir / "media" / record["file"]
    if not source.is_file():
        report.missing.append(record["id"]); continue
    data = source.read_bytes()
    if hashlib.sha256(data).hexdigest() != record["sha256"] ...:  # 现有 sha256 是 base64 包装的 digest，按现状比对
        report.mismatch.append(record["id"]); continue
    key = record.get("blob", {}).get("key") or f"media/{record['ownerId']}/{record.get('stageId') or '_session'}/{record['id']}{source.suffix}"
    s3.put_object(Bucket=bucket, Key=key, Body=data, ContentType=record["mime"])
    store.put("media", record["id"], {**record, "blob": {"store": "s3", "key": key}})
```

> 现有 `sha256` 字段是 `digest(base64.b64encode(body).decode())`，不是裸 sha256。迁移脚本必须**沿用同一个函数**，不要自己算 md5/sha256，否则全量 mismatch。

`media-results/` 里的 `.bin`（TTS 中间结果、生图中间结果）**先不迁**：它们是可丢弃的重试缓存，迁了只是把垃圾搬进桶。在 README 注明"清空 `data/media-results` 不影响已完成的课程"。

### 6.3 切换流程

```bash
# 1) 备份
cp data/classroom.sqlite3 data/backups/classroom-$(date +%s).sqlite3
# 2) 演练
.venv/bin/python scripts/migrate_media_to_s3.py --dry-run
# 3) 执行
.venv/bin/python scripts/migrate_media_to_s3.py --apply
# 4) 校验
.venv/bin/python scripts/migrate_media_to_s3.py --verify
# 5) 切开关
sed -i 's/^MEDIA_STORE=.*/MEDIA_STORE=s3/' .env
# 6) 重启 backend，手测：播放课堂音频、打开含图页面、下载图片
```

回滚：`--rollback` + `MEDIA_STORE=local` + 重启。本地文件一直在，`data/rustfs` 可随时删。

### 6.4 P2 验收

- `MEDIA_STORE=s3` 下，课堂音频能播（Network 面板能看到 307 → presign URL）
- 带图页面正常渲染
- 重启 backend 后仍正常（说明不依赖内存状态）
- `MEDIA_STORE=local` 回切后一切照旧

---

## 7. P3 · 剪辑清单（0.5 天）—— 纯 Python，可单测

### 7.1 `domain/video/models.py`

```python
"""Video export domain models. No I/O, no ffmpeg, no fastapi."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field


class Overlay(BaseModel):
    type: Literal["spotlight", "laser"]
    rect: tuple[float, float, float, float]          # 源页面坐标系
    start: float = Field(ge=0)
    end: float = Field(gt=0)


class VideoSegment(BaseModel):
    kind: Literal["image", "video"] = "image"
    scene_id: str
    action_id: str | None = None
    source_key: str                                   # frames/... 或 clips/...
    duration: float = Field(gt=0, le=600)
    audio_key: str | None = None
    audio_offset: float = 0.0
    caption: str = ""
    overlays: list[Overlay] = Field(default_factory=list)


class Timeline(BaseModel):
    stage_id: str
    revision: int
    width: int = 1920
    height: int = 1080
    fps: int = 30
    segments: list[VideoSegment]

    @property
    def duration(self) -> float:
        return sum(s.duration for s in self.segments)
```

### 7.2 `domain/video/timeline.py`

```python
"""Stage -> Timeline. Pure function: same input always yields the same keys."""

from __future__ import annotations

from ...domain.shared.errors import fail
from .models import Overlay, Timeline, VideoSegment

FRAME_KEY = "frames/{owner}/{stage}/{revision}/{scene}@{width}x{height}@{state}.png"
DEFAULT_VISUAL_SECONDS = 1.4
DISCUSSION_PAUSE = 0.6


def frame_key(owner_id: str, stage_id: str, revision: int, scene_id: str, state: str = "none") -> str:
    return FRAME_KEY.format(
        owner=owner_id, stage=stage_id, revision=revision, scene=scene_id, width=1920, height=1080, state=state
    )


def plan(stage, scene_ids: list[str], *, owner_id: str, max_seconds: int = 600) -> Timeline:
    scenes = [s for s in stage.scenes if not scene_ids or s.id in scene_ids]
    if not scenes:
        fail("VIDEO_EMPTY", "没有可导出的页面")
    segments: list[VideoSegment] = []
    for scene in scenes:
        speeches = [a for a in scene.actions if a.type == "speech"]
        if not speeches:
            fail("VIDEO_NO_SPEECH", f"页面 {scene.title} 没有讲解，无法导出")
        if any(a.audioStatus != "ready" or not a.duration for a in speeches):
            fail("VIDEO_AUDIO_MISSING", f"页面 {scene.title} 的讲解音频未就绪，请先配音")
        overlays: list[Overlay] = []
        for action in scene.actions:
            if action.type == "spotlight" and action.elementId:
                overlays.append(_overlay(scene, action, "spotlight"))
            elif action.type == "laser" and action.elementId:
                overlays.append(_overlay(scene, action, "laser"))
        for index, speech in enumerate(speeches):
            segments.append(
                VideoSegment(
                    scene_id=scene.id,
                    action_id=speech.id,
                    source_key=frame_key(owner_id, stage.id, stage.revision, scene.id),
                    duration=speech.duration,
                    audio_key=f"media/{owner_id}/{stage.id}/{speech.audioId}.wav",
                    caption=speech.text,
                    overlays=overlays if index == 0 else [],
                )
            )
    timeline = Timeline(stage_id=stage.id, revision=stage.revision, segments=segments)
    if timeline.duration > max_seconds:
        fail("VIDEO_TOO_LONG", f"成片 {timeline.duration:.0f} 秒超过上限 {max_seconds} 秒，请分页导出")
    return timeline


def _overlay(scene, action, kind):
    element = next((e for e in scene.content.elements if e.id == action.elementId), None)
    if element is None:
        fail("VIDEO_TARGET_MISSING", f"指示元素 {action.elementId} 不存在")
    return Overlay(
        type=kind,
        rect=(element.x, element.y, element.width, element.height),
        start=0.4,
        end=0.4 + DEFAULT_VISUAL_SECONDS,
    )
```

> 这里有个已知简化：**同一页的多个 speech 共用同一张帧**（因为 `Action` 上只有讲解文本，视觉动作靠 overlay 表达）。如果以后要"讲到第 3 句时页面变了"，那属于"分步动画"，另开决策。

### 7.3 `tests/test_video_timeline.py`

```python
class TimelineTests(unittest.TestCase):
    def test_duration_is_sum_of_speech(self): ...
    def test_missing_audio_is_rejected(self): ...
    def test_over_limit_is_rejected(self): ...
    def test_overlay_uses_element_rect(self): ...
    def test_frame_key_is_stable(self):        # 同输入同 key，保证可缓存
```

### 7.4 P3 验收

```bash
.venv/bin/python -m unittest tests.test_video_timeline -v
```

无 Docker、无 ffmpeg、无网络即可通过。

---

## 8. P4 · video-worker 容器（1.5 天）

### 8.1 接口

| 方法 | 路径 | 说明 |
| --- | --- | --- |
| `GET` | `/healthz` | 返回 ffmpeg 版本、可用滤镜、并发状态 |
| `POST` | `/render` | Body = manifest，返回 `202 {"jobId": "..."}` |
| `GET` | `/jobs/{id}` | `{"state","percent","segment","of","error","elapsed"}` |
| `DELETE` | `/jobs/{id}` | 取消并清理 |

鉴权：`Authorization: Bearer $WORKER_TOKEN`，除 `/healthz` 外全部校验。

### 8.2 `app/manifest.py`

```python
from pydantic import BaseModel, Field


class Overlay(BaseModel):
    type: Literal["spotlight", "laser"]
    rect: tuple[float, float, float, float]
    start: float
    end: float


class Segment(BaseModel):
    kind: Literal["image", "video"] = "image"
    key: str
    duration: float = Field(gt=0)
    audio: dict | None = None            # {"key": "...", "offset": 0.0}
    caption: dict | None = None          # {"text": "...", "start": 0, "end": 6.4}
    overlays: list[Overlay] = []
    transition: dict | None = None       # {"in": 0.2, "out": 0.2}


class Output(BaseModel):
    key: str
    width: int = 1920
    height: int = 1080
    fps: int = 30
    crf: int = 20
    preset: str = "veryfast"


class Manifest(BaseModel):
    version: Literal[1] = 1
    jobId: str
    output: Output
    audio: dict = {"sampleRate": 48000, "channels": 2}
    subtitles: dict = {"burn": True, "fontName": "Noto Sans CJK SC", "fontSize": 44}
    segments: list[Segment]
```

### 8.3 `app/render.py` 核心

```python
async def render_segment(seg, out_dir, index, manifest, progress):
    W, H, fps = manifest.output.width, manifest.output.height, manifest.output.fps
    frame = out_dir / f"in-{index}-frame"
    audio = out_dir / f"in-{index}-audio.wav"
    await storage.download(seg.key, frame)
    if seg.audio:
        await storage.download(seg.audio["key"], audio)
    sub = subtitles.write_ass(out_dir / f"seg-{index}.ass", seg, manifest)  # 0 基时间

    filters = [f"scale={W}:{H}:force_original_aspect_ratio=decrease:flags=lanczos",
               f"pad={W}:{H}:(ow-iw)/2:(oh-ih)/2:color=black", "setsar=1", "format=yuv420p"]
    filters += overlay_filters(seg, W, H)
    filters += fade_filters(seg)
    if manifest.subtitles.get("burn"):
        filters.append(f"ass={sub.name}")
    vf = ",".join(filters)

    args = ["ffmpeg", "-nostdin", "-y", "-hide_banner", "-loglevel", "warning",
            "-progress", "pipe:1", "-nostats",
            "-loop", "1", "-framerate", str(fps), "-i", str(frame)]
    if seg.audio:
        args += ["-i", str(audio), "-af", f"apad,atrim=0:{seg.duration}"]
    else:
        args += ["-f", "lavfi", "-i", "anullsrc=r=48000:cl=stereo"]
    args += ["-filter_complex", f"[0:v]{vf}[v]", "-map", "[v]", "-map", "1:a",
             "-t", f"{seg.duration:.3f}", "-r", str(fps),
             "-c:v", "libx264", "-crf", str(manifest.output.crf),
             "-preset", manifest.output.preset, "-pix_fmt", "yuv420p",
             "-g", str(fps), "-keyint_min", str(fps), "-sc_threshold", "0",
             "-c:a", "aac", "-b:a", "128k", "-ar", "48000", "-ac", "2",
             str(out_dir / f"seg-{index:04d}.mp4")]
    await run_ffmpeg(args, seg.duration, progress)
    return out_dir / f"seg-{index:04d}.mp4"
```

`overlay_filters`：

```python
def overlay_filters(seg, W, H):
    out = []
    for ov in seg.overlays:
        x, y, w, h = ov.rect
        t0, t1 = ov.start, ov.end
        if ov.type == "spotlight":
            # drawbox 不能"挖洞"，用四条压暗带拼出聚光效果
            for bx, by, bw, bh in ((0, 0, W, y), (0, y + h, W, H - y - h), (0, y, x, h), (x + w, y, W - x - w, h)):
                if bw > 0 and bh > 0:
                    out.append(
                        f"drawbox=x={bx:.0f}:y={by:.0f}:w={bw:.0f}:h={bh:.0f}:"
                        f"color=black@0.55:t=fill:enable='between(t,{t0},{t1})'"
                    )
        else:
            out.append(
                f"drawbox=x={x + w / 2 - 6:.0f}:y={y + h / 2 - 6:.0f}:w=12:h=12:"
                f"color=red@0.9:t=fill:enable='between(t,{t0},{t1})'"
            )
    return out


def fade_filters(seg):
    tr = seg.transition or {}
    out = []
    if tr.get("in"):
        out.append(f"fade=t=in:st=0:d={tr['in']}")
    if tr.get("out"):
        out.append(f"fade=t=out:st={seg.duration - tr['out']:.3f}:d={tr['out']}")
    return out
```

### 8.4 合并与上传

```python
list_file.write_text("".join(f"file '{p.name}'\n" for p in parts))
await run_ffmpeg(["ffmpeg", "-nostdin", "-y", "-f", "concat", "-safe", "0",
                  "-i", str(list_file), "-c", "copy", "-movflags", "+faststart",
                  str(out_dir / "out.mp4")], total, progress)
await storage.upload(out_dir / "out.mp4", manifest.output.key, "video/mp4")
```

### 8.5 进度解析

```python
async def run_ffmpeg(args, segment_duration, progress):
    proc = await asyncio.create_subprocess_exec(
        *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        start_new_session=True,
    )
    async for raw in proc.stdout:
        line = raw.decode(errors="ignore")
        if line.startswith("out_time_us="):
            us = int(line.split("=", 1)[1])
            progress(min(1.0, (us / 1_000_000) / segment_duration))
    code = await proc.wait()
    if code != 0:
        raise RenderError(f"ffmpeg exit {code}: {(await proc.stderr.read()).decode()[-800:]}")
```

### 8.6 取消与超时

- 取消：`os.killpg(proc.pid, signal.SIGTERM)`，5 秒后 `SIGKILL`
- 单段超时 120s、整单 900s，超时按取消处理并标记 `TIMEOUT`
- 临时目录 `/tmp/work/<jobId>`，结束后 `shutil.rmtree`

### 8.7 P4 验收

```bash
docker compose -f deploy/compose.yml build video-worker
docker compose -f deploy/compose.yml up -d
curl -s http://127.0.0.1:8080/healthz | jq
# 用一张图 + 一段音跑冒烟
.venv/bin/python scripts/render_sample.py --frame data/media/<某张图> --audio data/media/<某段音>
```

预期：`data/rustfs` 里出现 `videos/.../sample.mp4`，`ffprobe` 显示 1920×1080、30fps、AAC 48k，时长和音频一致。

---

## 9. P5 · 后端服务与 API（1.5 天）

### 9.1 `domain/video/service.py`

```python
class VideoExport:
    def __init__(self, courses, media, frames, client):
        self.courses, self.media, self.frames, self.client = courses, media, frames, client
        self.store = courses.store

    def start(self, session_id: str, stage_id: str, args) -> dict:
        stage = self.courses.scope(session_id, stage_id)
        key = session_id + ":" + args.requestId
        timeline = plan(stage, args.sceneIds, owner_id=self.store.owner_id, max_seconds=settings.video_max_seconds)
        request_hash = digest({"stageId": stage_id, "timeline": timeline.model_dump(exclude={"segments"})})
        with self.store.transaction():
            prior = self.store.find("video_request", key)
            if prior:
                if prior["requestHash"] != request_hash:
                    fail("REQUEST_CONFLICT", "同一请求标识对应不同导出内容")
                return self.store.get("video_job", prior["jobId"])
            job = {...}                       # 与 narration_job 同构
            self.store.put("video_request", key, {"requestHash": request_hash, "jobId": job["id"]})
            self.store.put("video_job", job["id"], job)
        asyncio.create_task(self._run(job, timeline))
        return job
```

`_run` 的步骤：

1. 为每段出帧（`frames.capture(stage, scene)`），上传到 `frames/...`，已存在则跳过
2. 生成 manifest，`client.render(manifest)`
3. 每 1 秒轮询 `client.status(jobId)`，更新 `video_job.percent` 并推事件
4. 完成后：把 `videos/...` 登记成 `media` 记录（`kind: "video"`），写回 job
5. 失败：记录 `error`，清临时状态

### 9.2 路由

```python
@router.post("/api/courses/{stage_id}/videos", status_code=202)
async def create_video(stage_id: str, args: VideoRequest, container: ContainerDep):
    return container.videos.start(args.sessionId, stage_id, args)


@router.get("/api/videos/{job_id}")
async def video_job(job_id: str, container: ContainerDep):
    return container.videos.status(job_id)


@router.delete("/api/videos/{job_id}", status_code=204)
async def cancel_video(job_id: str, container: ContainerDep):
    container.videos.cancel(job_id)
```

`VideoRequest`：

```python
class VideoRequest(Model):
    sessionId: str
    requestId: str = Field(min_length=1, max_length=200)
    sceneIds: list[str] = []          # 空 = 整课
    burnSubtitles: bool = True
```

### 9.3 幂等与状态机

```text
queued → rendering_frames → rendering_video → uploading → completed
                    └──────────────┴──────────────┴──► failed / cancelled
```

同一 `stageId + revision + sceneIds + burnSubtitles` 已有 `completed` 任务时，直接返回旧 job 且 `reused: true`。

### 9.4 P5 验收

```bash
curl -s -X POST localhost:8000/api/courses/<stage>/videos \
  -H 'content-type: application/json' \
  -d '{"sessionId":"<sid>","requestId":"t1","sceneIds":["<scene>"],"burnSubtitles":true}'
curl -s localhost:8000/api/videos/<jobId>
```

进度从 0 涨到 100，最后返回 `mediaId`，`GET /api/media/<mediaId>` 能下到 mp4。

---

## 10. P6 · 字幕与转场（0.5 天）

- 字幕用 `ass` 滤镜在**分段阶段**烧录（`-c copy` 合并时可以保留）
- 每段 ASS 时间是 0 基的，避免拼接后整体偏移
- 长文本按中文标点切成 ≤ 20 字/行，最多 2 行
- 页间转场用每段自己的 `fade in/out`（0.2s），比 `xfade` 便宜且不破坏 `-c copy`
- 字体缺失时 `/healthz` 报 `fonts: missing`，渲染前直接拒绝并给安装提示

ASS 头部模板：

```text
[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,Noto Sans CJK SC,44,&H00FFFFFF,&H000000FF,&H00101010,&H64000000,0,0,0,0,100,100,0,0,1,3,1,2,80,80,60,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
```

---

## 11. P7 · 整课导出与前端预览（0.5 天）

- `sceneIds: []` 即整课；按 `stage.approvedPlan.pages` 顺序
- 单页失败只影响该页：整课失败时返回 `failedSegments` 列表
- 前端在 `CoursePane` 加「导出微视频」按钮 + 预设（当前页 / 整课）+ 字幕开关
- 新增 `core/workbench/useVideoExport.ts`，轮询模式与 `useNarration` 完全一致
- 完成后在应用内用现有播放器组件预览 + 下载按钮

---

## 12. P8（可选）· 视觉动作与交互页（1.5 天）

| 能力 | 做法 | 成本 |
| --- | --- | --- |
| 聚光 | 4 条 `drawbox` 压暗带 | 已有，P6 一起做 |
| 激光 | 移动小方块，`enable='between(t,a,b)'` + `eval=frame` | 0.5 天 |
| 实验状态变化 | `SET_STATE` 前后各截一帧，两段 + 0.3s 淡入淡出 | 1 天 |
| 真实录屏 | Playwright `record_video` 出 webm，作为 `kind: "video"` 段 | 额外 2 天，**不建议** |

---

## 13. 契约附录

### 13.1 S3 key 规范

```text
media/{ownerId}/{stageId|_session}/{mediaId}{ext}
frames/{ownerId}/{stageId}/{revision}/{sceneId}@{width}x{height}@{stateHash}.png
clips/{ownerId}/{stageId}/{revision}/{sceneId}.webm
videos/{ownerId}/{stageId}/{jobId}.mp4
jobs/{ownerId}/{jobId}/manifest.json
```

- `stateHash`：`none` 或实验 state 的短哈希，保证不同状态帧不互相覆盖
- 所有 key 以 `ownerId` 开头，为将来多租户留位
- 路径里禁止出现用户输入（标题、文件名），只用 id

### 13.2 manifest（线上格式）

```json
{
  "version": 1,
  "jobId": "video_9f2c1a",
  "output": {"key": "videos/local/stage_x/video_9f2c1a.mp4",
             "width": 1920, "height": 1080, "fps": 30, "crf": 20, "preset": "veryfast"},
  "audio": {"sampleRate": 48000, "channels": 2},
  "subtitles": {"burn": true, "fontName": "Noto Sans CJK SC", "fontSize": 44},
  "segments": [
    {
      "kind": "image",
      "key": "frames/local/stage_x/3/scene_1@1920x1080@none.png",
      "duration": 6.4,
      "audio": {"key": "media/local/stage_x/media_a1.wav", "offset": 0.0},
      "caption": {"text": "光在空气和水之间拐弯了。", "start": 0.0, "end": 6.4},
      "transition": {"in": 0.2, "out": 0.2},
      "overlays": [{"type": "spotlight", "rect": [120, 300, 640, 180], "start": 0.4, "end": 1.8}]
    }
  ]
}
```

### 13.3 worker 错误码

| code | 含义 | 后端处理 |
| --- | --- | --- |
| `WORKER_BUSY` | 并发已满 | 30 秒后重试，最多 20 次 |
| `INVALID_MANIFEST` | 结构不合法 | 直接失败，提示用户重试导出 |
| `SOURCE_MISSING` | S3 里找不到帧或音频 | 重新出帧后重试一次 |
| `FFMPEG_FAILED` | 编码失败 | 记录 stderr 尾部 800 字符 |
| `UPLOAD_FAILED` | 上传成片失败 | 重试 2 次 |
| `TIMEOUT` | 超时 | 失败，保留已完成段日志 |
| `CANCELLED` | 用户取消 | 静默 |

### 13.4 后端错误码

| code | 含义 |
| --- | --- |
| `VIDEO_EMPTY` | 没有可导出页面 |
| `VIDEO_NO_SPEECH` | 页面缺少讲解 |
| `VIDEO_AUDIO_MISSING` | 讲解音频未就绪 |
| `VIDEO_TOO_LONG` | 超过 `video_max_seconds` |
| `VIDEO_TARGET_MISSING` | 聚光/激光目标元素不存在 |
| `VIDEO_WORKER_DOWN` | worker 不可达 |

---

## 14. 配置清单

`backend/smartmicro/infra/config.py` 追加：

```python
media_store: Literal["local", "s3"] = "local"
s3_endpoint: str = "http://127.0.0.1:9000"
s3_bucket: str = "smartmicro"
s3_region: str = "us-east-1"
s3_access_key: str = ""
s3_secret_key: str = ""
video_worker_url: str = "http://127.0.0.1:8080"
video_worker_token: str = ""
video_max_seconds: int = 600
video_fps: int = 30
video_crf: int = 20
video_preset: str = "veryfast"
```

`capabilities()` 增加：

```python
"media": {"available": True, "provider": self.media_store, "missing": None},
"video": {
    "available": bool(self.video_worker_url and self.video_worker_token),
    "provider": "ffmpeg (container)",
    "missing": None if self.video_worker_token else "VIDEO_WORKER_TOKEN",
},
```

> 真正的健康检查由 `infra/video/client.py` 的 `health()` 做（带 3 秒超时），`capabilities()` 只反映"配置是否齐全"，避免每次渲染能力面板都打一次网络。

`redact()` 要加上 `self.s3_secret_key`、`self.video_worker_token`，防止泄漏进日志。

---

## 15. 测试计划

| 测试 | 内容 | 依赖 |
| --- | --- | --- |
| `test_blob_store.py` | Local 实现的 put/read/exists/size/delete/越界拒绝；`media_ref` 旧记录回退 | 无 |
| `test_video_timeline.py` | 时长求和、缺音频、超上限、overlay 取元素矩形、key 稳定性 | 无 |
| `test_video_manifest.py` | Timeline → JSON → 反序列化等价 | 无 |
| `test_media_handle.py` | `local` 返回 path、`s3` 返回 url、owner 校验 | 无（stub） |
| `test_s3_blob.py` | 真连 rustfs：建桶、put、presign、range 读取 | `skipUnless(S3_TEST_ENDPOINT)` |
| `test_render_smoke.py` | 一张图 + 一段音 → mp4，`ffprobe` 校验时长/分辨率 | `skipUnless(WORKER_URL)` |

CI 只跑前四个；后两个用环境变量开启，`docker compose` 在本地或独立 job 里跑。

架构约束追加到 `tests/test_architecture_boundary.py`：

```python
def test_subprocess_is_confined_to_infra(self):
    """只有 infra/video 和 worker 可以起子进程。"""
    allowed = {ROOT / "backend/smartmicro/infra/video"}
    ...

def test_boto3_is_confined_to_infra(self):
    """boto3 只允许出现在 infra/blob 与 infra/video。"""
```

---

## 16. CI 改动

`backend` job 增加：

```yaml
      - name: Compose syntax
        run: docker compose -f deploy/compose.yml config > /dev/null
```

> GitHub Actions 默认带 `docker compose`；`config` 只做校验，不拉镜像，秒级完成。

新增可选 job（`workflow_dispatch` 触发）：

```yaml
  video-smoke:
    if: github.event_name == 'workflow_dispatch'
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - run: docker compose -f deploy/compose.yml up -d --build rustfs video-worker
      - run: .venv/bin/python scripts/init_bucket.py       # 需先 setup-uv
      - run: .venv/bin/python scripts/render_sample.py
```

---

## 17. 运维手册

### 17.1 日常命令

```bash
docker compose -f deploy/compose.yml up -d
docker compose -f deploy/compose.yml ps
docker compose -f deploy/compose.yml logs -f video-worker --tail 100
docker stats --no-stream
```

### 17.2 排障对照表

| 现象 | 原因 | 处理 |
| --- | --- | --- |
| `MEDIA_UPLOAD` / `SignatureDoesNotMatch` | 时钟漂移或账号错 | `date -u` 检查；确认 `S3_*` 与 rustfs 用户一致 |
| `NoSuchBucket` | 没初始化 | 跑 `scripts/init_bucket.py` |
| 浏览器 403 拿媒体 | presign 过期被缓存 | 302 那一路必须是 `no-store` |
| 视频里中文是方框 | 缺 CJK 字体 | 确认镜像装了 `fonts-noto-cjk`；`/healthz` 看 `fonts` |
| 音画不同步 | 采样率不统一 | 所有段强制 `-ar 48000 -ac 2`，且 `atrim` 到段长 |
| `ffmpeg` 被杀 | 内存超限 | 降 `crf` 不降分辨率；看 `dmesg` OOM |
| 渲染卡在 0% | S3 下载失败 | worker 日志里会有 `SOURCE_MISSING` |
| 容器起不来 | `read_only` 导致写失败 | 临时目录必须在 `tmpfs` 下 |
| 合并后画面闪黑 | 段间 `-c copy` 但参数不一致 | 确认每段 `-pix_fmt/-r/-g` 完全一致 |

### 17.3 磁盘与清理

- `data/rustfs` 会持续增长，视频约 20MB/分钟
- 清理顺序：`frames/`（可再生）→ `clips/` → `jobs/*/manifest.json` → 旧 `videos/`
- `frames/` 只在 revision 变化后失效，可整目录删除
- 不建议自动 GC；先给 `scripts/gc_blobs.py --dry-run` 观察

---

## 18. 验收清单

功能：

- [ ] `MEDIA_STORE=local` 下全部现有测试通过（140 + 13）
- [ ] `MEDIA_STORE=s3` 下课堂音频、配图、课程预览全部正常
- [ ] 迁移脚本 `--verify` 无 mismatch
- [ ] 单页导出：进度从 0 到 100，成片可下载、可拖动进度条
- [ ] 重复导出同一版本：返回 `reused: true`，不重复渲染
- [ ] 整课导出：页序正确、总时长等于各页之和（±0.2s）
- [ ] 字幕开启时中文正常显示；关闭时无字幕
- [ ] 取消任务后 worker 进程结束（`docker exec ps` 无残留 ffmpeg）
- [ ] worker 停机时，任务停在排队并自动重试，恢复后能继续

质量门：

- [ ] `ruff check` / `ruff format --check`
- [ ] `prettier --check`
- [ ] `scripts/check_size.py --check`（新文件都低于 400 行）
- [ ] 架构边界测试通过（含新增的 subprocess / boto3 约束）
- [ ] `docker compose config` 无警告

---

## 18.5 本机实测踩到的坑

| 现象 | 原因 | 修法 |
| --- | --- | --- |
| rustfs 启动即 `FATAL: File access denied`，容器反复重启 | 容器以 uid 10001 运行，bind mount 的 `data/rustfs` 属于 root | 加 `rustfs-init` 一次性服务 `chown -R 10001:10001`，`rustfs` 依赖它 `service_completed_successfully` |
| worker 渲到 0% 就 `failed`，错误 `invalid literal for int() with base 10: 'N/A'` | ffmpeg 第一行进度是 `out_time_us=N/A` | 解析前判断 `value.isdigit()` |
| 导出的页面只占左上角，右侧大片空白 | 预览页 `scale = min(1, width/content.width)` 不会放大 | 帧固定按设计尺寸 1280×720 截取，由 worker 的 `scale` 滤镜放大到 1920×1080 |
| 字幕盖住页面底部文字、换行断在词中 | ASS 单行长度固定切分 | 按中文标点分段打包，最多两行，`BorderStyle=3` 加半透明底框 |
| 幂等复用导致"改了字幕样式但视频没变" | 同一 `stageId+revision+sceneIds+burnSubtitles` 命中已完成任务 | 验证时换 `requestId` 且改变 `sceneIds`，或临时删掉 `video_job` 记录 |
| 本地 `MEDIA_STORE=s3` 后全量测试连不上 rustfs | 测试读取真实 `.env` | `tests/support.py::local_media()` 在 setUp 里强制本地存储 |

## 19. 风险与回滚

| 风险 | 概率 | 影响 | 缓解 |
| --- | --- | --- | --- |
| 迁移后媒体读不到 | 中 | 高 | `blob` 字段缺失时自动回退 local；本地文件不删 |
| rustfs 单点故障 | 低 | 高 | 本地模式开关；`data/rustfs` 定期备份 |
| ffmpeg 吃满 CPU 拖慢课堂 | 中 | 中 | worker 限 3 核；单任务并发；播放时不出片 |
| 中文字体缺失 | 中 | 中 | 镜像内置 + healthz 检查 + 渲染前拒绝 |
| 磁盘写满 | 中 | 高 | 出片前检查剩余空间（< 2GB 直接拒绝） |
| 视频体积失控 | 中 | 中 | `crf 20` + 10 分钟上限 + 分辨率固定 |
| 密钥泄漏 | 低 | 高 | 三个账号分权；worker 只写不删；`.env` 不入库 |

回滚路径（任一步都可独立回退）：

1. `MEDIA_STORE=local` → 立即回到改造前行为
2. `scripts/migrate_media_to_s3.py --rollback` → 记录切回本地
3. `docker compose down` → 删掉 worker 与 rustfs，backend 功能不受影响（只是不能导出视频）

---

## 20. 工作量估算

| 阶段 | 内容 | 人日 |
| --- | --- | --- |
| P0 | rustfs + compose + 建桶 | 0.5 |
| P1 | BlobStore 抽象 + 替换 11 处读盘点 | 1.0 |
| P2 | S3 实现 + 迁移 + 网关 302 | 1.0 |
| P3 | 剪辑清单 + 单测 | 0.5 |
| P4 | worker 容器 + 渲染 + 合并 | 1.5 |
| P5 | VideoExport + API + 前端导出（单页） | 1.5 |
| P6 | 字幕 + 转场 | 0.5 |
| P7 | 整课 + 预览 | 0.5 |
| **合计** | | **7.0** |
| P8（可选） | 视觉动作 + 交互页关键帧 | +1.5 |

---

## 21. 建议的执行顺序（也是提交顺序）

```text
1  chore(deploy): add rustfs compose stack
2  refactor(blob): introduce blob store abstraction
3  refactor(media): route media reads through blob store
4  feat(blob): add s3 implementation and migration script
5  feat(video): add pure timeline planner with tests
6  feat(worker): add ffmpeg render worker container
7  feat(video): add export service and api
8  feat(video): add export entry point in course pane
9  feat(video): burn subtitles and add page transitions
10 feat(video): support whole-course export and inline preview
11 docs: document video export and operations
```

每一条都能独立回滚，且 1–4 不改变任何用户可见行为。
