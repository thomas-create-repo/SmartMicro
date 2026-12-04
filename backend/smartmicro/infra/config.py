from pathlib import Path
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT = Path(__file__).resolve().parents[3]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=ROOT / ".env", extra="ignore")
    # 硅基流动：一个 Key 同时驱动对话、生图和语音合成
    siliconflow_api_key: str = ""
    siliconflow_base_url: str = "https://api.siliconflow.cn/v1"
    siliconflow_chat_model: str = "Qwen/Qwen3-VL-32B-Instruct"
    siliconflow_image_model: str = "Qwen/Qwen-Image"
    siliconflow_tts_model: str = "FunAudioLLM/CosyVoice2-0.5B"
    siliconflow_tts_voice: str = "anna"
    creation_provider: str | None = None
    creation_base_url: str | None = None
    creation_model: str | None = None
    creation_api: Literal["openai-responses", "openai-completions"] | None = None
    creation_api_key: str | None = None
    creation_context_window: int = Field(default=262144, ge=8192)
    creation_max_tokens: int = Field(default=65536, ge=1024)
    creation_compaction_enabled: bool = True
    creation_compaction_reserve_tokens: int = Field(default=70000, ge=0)
    creation_compaction_keep_recent_tokens: int = Field(default=20000, ge=0)
    creation_thinking_level: Literal["off", "minimal", "low", "medium", "high"] | None = None
    classroom_provider: str | None = None
    classroom_base_url: str | None = None
    classroom_model: str | None = None
    classroom_api: Literal["openai-responses", "openai-completions"] | None = None
    classroom_api_key: str | None = None
    classroom_max_tool_calls: int = Field(default=8, ge=1, le=30)
    classroom_max_tokens: int = Field(default=4096, ge=256, le=32768)
    classroom_context_tokens: int = Field(default=24000, ge=4096, le=100000)
    classroom_provider_timeout_seconds: int = Field(default=90, ge=10, le=600)
    classroom_generation_timeout_seconds: int = Field(default=180, ge=30, le=1800)
    classroom_ack_timeout_seconds: int = Field(default=45, ge=10, le=300)
    image_provider: Literal["siliconflow", "bailian", "gateway"] = "siliconflow"
    image_base_url: str | None = None
    image_model: str | None = None
    image_api_key: str | None = None
    image_output_size: str = "auto"
    image_media_hosts: str = ""
    tts_provider: Literal["siliconflow", "bailian"] = "siliconflow"
    generation_max_tokens: int = Field(default=65536, ge=1024, le=393216)
    simulation_max_tokens: int = Field(default=65536, ge=1024, le=393216)
    tavily_api_key: str = ""
    bailian_api_key: str = ""
    bailian_base_url: str = "https://dashscope.aliyuncs.com"
    bailian_image_model: str = "wan2.6-t2i"
    bailian_tts_model: str = "qwen3-tts-flash"
    bailian_tts_voice: str = "Cherry"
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
    openmaic_port: int = 8000
    openmaic_origin: str = "http://127.0.0.1:8000"
    max_tool_calls: int = 120
    run_timeout_seconds: int = 1800
    provider_timeout_seconds: int = 180
    max_repair_rounds: int = Field(default=2, ge=0)

    @property
    def data_dir(self) -> Path:
        return ROOT / "data"

    @property
    def creation(self) -> dict:
        explicit = any(
            getattr(self, "creation_" + k) is not None for k in ("provider", "base_url", "model", "api", "api_key")
        )
        if explicit:
            return {
                "provider": self.creation_provider or "gateway",
                "baseUrl": self.creation_base_url or "",
                "model": self.creation_model or "",
                "api": self.creation_api or "openai-responses",
                "apiKey": self.creation_api_key or "",
            }
        return {
            "provider": "siliconflow",
            "baseUrl": self.siliconflow_base_url,
            "model": self.siliconflow_chat_model,
            "api": "openai-completions",
            "apiKey": self.siliconflow_api_key,
        }

    @property
    def classroom(self) -> dict:
        fields = ("provider", "base_url", "model", "api", "api_key")
        if not any(getattr(self, "classroom_" + field) is not None for field in fields):
            return dict(self.creation)
        return {
            "provider": self.classroom_provider or "gateway",
            "baseUrl": self.classroom_base_url or "",
            "model": self.classroom_model or "",
            "api": self.classroom_api or "openai-responses",
            "apiKey": self.classroom_api_key or "",
        }

    @property
    def image(self) -> dict:
        explicit = (
            any(getattr(self, "image_" + k) is not None for k in ("base_url", "model", "api_key"))
            or self.image_provider != "siliconflow"
        )
        if explicit:
            if self.image_provider == "bailian":
                return {
                    "provider": "bailian",
                    "baseUrl": self.bailian_base_url,
                    "model": self.image_model or self.bailian_image_model,
                    "apiKey": self.image_api_key or self.bailian_api_key,
                }
            return {
                "provider": self.image_provider,
                "baseUrl": self.image_base_url or "",
                "model": self.image_model or "",
                "apiKey": self.image_api_key or "",
            }
        return {
            "provider": "siliconflow",
            "baseUrl": self.siliconflow_base_url,
            "model": self.siliconflow_image_model,
            "apiKey": self.siliconflow_api_key,
        }

    @property
    def tts(self) -> dict:
        if self.tts_provider == "bailian":
            return {
                "provider": "bailian",
                "baseUrl": self.bailian_base_url,
                "model": self.bailian_tts_model,
                "voice": self.bailian_tts_voice,
                "apiKey": self.bailian_api_key,
            }
        return {
            "provider": "siliconflow",
            "baseUrl": self.siliconflow_base_url,
            "model": self.siliconflow_tts_model,
            "voice": self.siliconflow_tts_voice,
            "apiKey": self.siliconflow_api_key,
        }

    @property
    def tts_model(self) -> str:
        return self.tts["model"]

    @property
    def tts_voice(self) -> str:
        return self.tts["voice"]

    @property
    def thinking_level(self) -> str:
        return self.creation_thinking_level or ("low" if self.creation["api"] == "openai-responses" else "off")

    @property
    def creation_compaction(self) -> dict:
        return {
            "enabled": self.creation_compaction_enabled,
            "reserveTokens": self.creation_compaction_reserve_tokens,
            "keepRecentTokens": self.creation_compaction_keep_recent_tokens,
        }

    def redact(self, text: str) -> str:
        for key in (
            self.siliconflow_api_key,
            self.tavily_api_key,
            self.bailian_api_key,
            self.creation_api_key,
            self.image_api_key,
            self.classroom_api_key,
            self.s3_secret_key,
            self.video_worker_token,
        ):
            if key:
                text = text.replace(key, "[redacted]")
        return text

    def capabilities(self) -> dict:
        tts = self.tts
        services = {
            "creation": (
                all(self.creation[k] for k in ("apiKey", "baseUrl", "model")),
                self.creation["provider"],
                "SILICONFLOW_API_KEY / SILICONFLOW_CHAT_MODEL",
            ),
            "search": (bool(self.tavily_api_key), "Tavily", "TAVILY_API_KEY"),
            "image": (
                all(self.image[k] for k in ("apiKey", "baseUrl", "model")),
                self.image["provider"],
                "SILICONFLOW_API_KEY / SILICONFLOW_IMAGE_MODEL",
            ),
            "tts": (
                bool(tts["apiKey"] and tts["model"]),
                "百炼 TTS" if tts["provider"] == "bailian" else "硅基流动 TTS",
                "SILICONFLOW_API_KEY / SILICONFLOW_TTS_MODEL",
            ),
            "preview": (any((self.data_dir / "browsers").glob("chromium*")), "浏览器预览", "项目内 Chromium"),
            "video": (bool(self.video_worker_token), "ffmpeg 容器", "VIDEO_WORKER_TOKEN"),
        }
        result = {
            key: {"available": ok, "provider": name, "missing": None if ok else missing}
            for key, (ok, name, missing) in services.items()
        }
        result["creation"].update(
            model=self.creation["model"],
            api=self.creation["api"],
            thinkingLevel=self.thinking_level,
            contextWindow=self.creation_context_window,
            maxTokens=self.creation_max_tokens,
            compaction=self.creation_compaction,
        )
        result["image"].update(model=self.image["model"])
        result["tts"].update(model=tts["model"], voice=tts["voice"])
        result["video"].update(
            worker=self.video_worker_url,
            maxSeconds=self.video_max_seconds,
            fps=self.video_fps,
            size=[self.video_crf, self.video_preset],
        )
        result["media"] = {"available": True, "provider": self.media_store, "missing": None}
        result["classroom"] = {
            "available": all(self.classroom[k] for k in ("apiKey", "baseUrl", "model")),
            "provider": self.classroom["provider"],
            "model": self.classroom["model"],
            "api": self.classroom["api"],
            "maxToolCalls": self.classroom_max_tool_calls,
            "maxTokens": self.classroom_max_tokens,
        }
        return result


settings = Settings()
