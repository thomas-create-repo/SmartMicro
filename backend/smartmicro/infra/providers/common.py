import ipaddress
import re
import struct

import httpx

from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.infra.config import settings

BAILIAN_VOICES = {
    "Cherry": "芊悦 · 自然女声",
    "Serena": "苏瑶 · 温柔女声",
    "Ethan": "晨煦 · 阳光男声",
    "Chelsie": "千雪 · 二次元女声",
    "longanlingxin_v3.1": "龙安灵心 · 温柔女声",
    "longanhuan_v3.1": "龙安欢 · 活泼女声",
    "longanfengyue_v3.1": "龙安风悦 · 情感女声",
    "xunanchuan_v3.1": "许南川 · 磁性男声",
}
QWEN3_TTS_MODELS = {"qwen3-tts-flash", "qwen3-tts-flash-2025-09-18", "qwen3-tts-flash-2025-11-27"}
QWEN_AUDIO_TTS_MODELS = {"qwen-audio-3.1-tts-plus"}
TTS_MODELS = QWEN3_TTS_MODELS | QWEN_AUDIO_TTS_MODELS
VOICE_MODELS = {
    "Cherry": QWEN3_TTS_MODELS,
    "Serena": QWEN3_TTS_MODELS - {"qwen3-tts-flash-2025-09-18"},
    "Ethan": QWEN3_TTS_MODELS,
    "Chelsie": QWEN3_TTS_MODELS - {"qwen3-tts-flash-2025-09-18"},
    "longanlingxin_v3.1": QWEN_AUDIO_TTS_MODELS,
    "longanhuan_v3.1": QWEN_AUDIO_TTS_MODELS,
    "longanfengyue_v3.1": QWEN_AUDIO_TTS_MODELS,
    "xunanchuan_v3.1": QWEN_AUDIO_TTS_MODELS,
}
VOICE_REFERENCE = "https://help.aliyun.com/zh/model-studio/qwen-tts-voice-list"
SILICONFLOW_VOICES = {
    "anna": "沉稳女声",
    "bella": "激情女声",
    "claire": "温柔女声",
    "diana": "欢快女声",
    "alex": "沉稳男声",
    "benjamin": "低沉男声",
    "charles": "磁性男声",
    "david": "欢快男声",
}
SILICONFLOW_VOICE_REFERENCE = "https://docs.siliconflow.cn/cn/userguide/capabilities/text-to-speech"
BAILIAN_MEDIA_HOST = re.compile(r"dashscope(?:-[a-z0-9]+)*\.oss-(?:accelerate|[a-z]{2}-[a-z0-9-]+)\.aliyuncs\.com")
FAKE_IP_RANGE = ipaddress.ip_network("198.18.0.0/15")


def public_url(url):
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, TypeError):
        fail("URL_RESTRICTED", "网页地址无效")
    if (
        parsed.scheme not in ("http", "https")
        or not parsed.host
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 80 if parsed.scheme == "http" else 443)
    ):
        fail("URL_RESTRICTED", "仅允许无凭证的公开 HTTP(S) 地址与标准端口")
    host = parsed.host.lower().rstrip(".")
    try:
        address = ipaddress.ip_address(host)
    except ValueError:
        if (
            "." not in host
            or host == "localhost.localdomain"
            or host.endswith(
                (".localhost", ".local", ".localdomain", ".internal", ".lan", ".home", ".test", ".invalid")
            )
        ):
            fail("URL_RESTRICTED", "禁止本机及内网域名")
    else:
        if not address.is_global:
            fail("URL_RESTRICTED", "禁止本机、内网及保留 IP 地址")
    return parsed


def voice_catalog():
    """Return the preset voices usable with the configured TTS model."""
    if settings.tts["provider"] == "siliconflow":
        return dict(SILICONFLOW_VOICES)
    return {voice: name for voice, name in BAILIAN_VOICES.items() if settings.tts_model in VOICE_MODELS[voice]}


def validate_teacher(teacher):
    if not teacher or teacher.model != settings.tts_model or teacher.voice not in voice_catalog():
        fail("VOICE_INCOMPATIBLE", "老师模型或音色不兼容；请从当前模型的预设音色中选择")


def bailian_media_url(url):
    """Validate the official OSS host before upgrading returned HTTP links to TLS."""
    try:
        parsed = httpx.URL(url)
    except (httpx.InvalidURL, TypeError):
        fail("MEDIA_URL_RESTRICTED", "百炼返回的媒体地址无效")
    if (
        parsed.scheme not in ("http", "https")
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 80 if parsed.scheme == "http" else 443)
        or not BAILIAN_MEDIA_HOST.fullmatch(parsed.host)
        or "-internal." in parsed.host
    ):
        fail("MEDIA_URL_RESTRICTED", "媒体下载仅允许百炼官方 OSS 地址")
    # Scheme changes do not alter OSS's signed path/query. Never send plaintext.
    return parsed.copy_with(scheme="https", port=None)


def normalize_streaming_wav(body):
    # Qwen may deliver PCM with a streaming WAV header (~2 GiB placeholder).
    # The completed HTTP body supplies the real length. Leave ordinary WAVs
    # untouched so truncated files are still rejected by the checks below.
    if (
        len(body) < 12
        or body[:4] != b"RIFF"
        or body[8:12] != b"WAVE"
        or int.from_bytes(body[4:8], "little") < 0x7FFF0000
    ):
        return body
    offset = 12
    while offset + 8 <= len(body):
        kind, size = struct.unpack_from("<4sI", body, offset)
        if kind == b"data":
            if size >= 0x7FFF0000:
                result = bytearray(body)
                struct.pack_into("<I", result, 4, len(body) - 8)
                struct.pack_into("<I", result, offset + 4, len(body) - offset - 8)
                return bytes(result)
            break
        offset += 8 + size + size % 2
    return body
