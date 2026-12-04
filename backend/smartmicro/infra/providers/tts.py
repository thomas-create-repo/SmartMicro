from __future__ import annotations

import io
import wave

from ...domain.shared.errors import fail
from ...domain.shared.model import digest
from ..blob import media_ref, media_store
from ..config import settings
from .common import (
    SILICONFLOW_VOICE_REFERENCE,
    VOICE_REFERENCE,
    normalize_streaming_wav,
    validate_teacher,
    voice_catalog,
)


class TTSMixin:
    def voices(self):
        config = settings.tts
        voices = []
        for voice, name in voice_catalog().items():
            entry = {
                "id": voice,
                "voiceId": voice,
                "name": name,
                "models": [config["model"]],
                "compatible": True,
                "sampleVerified": False,
            }
            sample = self.store.find("voice_sample", digest([config["baseUrl"], config["model"], voice]))
            media = self.store.find("media", sample["mediaId"]) if sample else None
            if media and media_store().exists(media_ref(media)):
                entry.update(sampleAudioId=media["id"], verifiedAt=sample["verifiedAt"], sampleVerified=True)
            voices.append(entry)
        if config["provider"] == "bailian":
            catalog, reference = "阿里官方文档的内置兼容子集（非实时查询接口）", VOICE_REFERENCE
        else:
            catalog, reference = "硅基流动 CosyVoice2 系统预置音色", SILICONFLOW_VOICE_REFERENCE
        return {"model": config["model"], "voices": voices, "catalog": catalog, "reference": reference}

    async def tts(self, stage_id, text, teacher, signature, *, force=False, on_state=None):
        config = settings.tts
        if not config["apiKey"]:
            missing = "BAILIAN_API_KEY" if config["provider"] == "bailian" else "SILICONFLOW_API_KEY"
            fail("MISSING_CONFIG", f"请配置 {missing}")
        validate_teacher(teacher)
        if len(text) > 600:
            fail("SPEECH_LENGTH", "单段讲稿超过 600 字，请拆成多个 speech 动作")
        task_id = "tts_" + stage_id + "_" + signature
        task = self.store.find("media_task", task_id)
        if task and not force:
            if task.get("mediaId"):
                media = self.store.find("media", task["mediaId"])
                if media and media_store().exists(media_ref(media)):
                    return media
            if not task.get("url") and not task.get("bodyFile"):
                fail("MEDIA_UNCERTAIN", "上次语音请求未保存结果，不能自动重复付费请求；确认后可显式 force 重试")
        else:
            task = {"id": task_id, "stageId": stage_id, "kind": "tts", "signature": signature, "status": "requesting"}
            self.store.put("media_task", task_id, task)
            if on_state:
                on_state("requesting")
            if config["provider"] == "bailian":
                # Qwen-Audio-TTS uses the speech-synthesis endpoint; legacy qwen3-tts-flash
                # keeps the multimodal-generation endpoint for compatibility.
                qwen_audio = teacher.model.startswith("qwen-audio-")
                path = (
                    "/api/v1/services/audio/tts/SpeechSynthesizer"
                    if qwen_audio
                    else "/api/v1/services/aigc/multimodal-generation/generation"
                )
                body = {"text": text, "voice": teacher.voice}
                if qwen_audio:
                    body.update(format="wav", sample_rate=24000)
                else:
                    body["language_type"] = teacher.language
                value = await self.request(
                    "POST",
                    config["baseUrl"].rstrip("/") + path,
                    headers={"Authorization": "Bearer " + config["apiKey"]},
                    json={"model": teacher.model, "input": body},
                )
                task["url"] = value.get("output", {}).get("audio", {}).get("url")
                task["expiresAt"] = value.get("output", {}).get("audio", {}).get("expires_at")
            else:
                # CosyVoice2 preset voices are addressed as "model:voice" and audio streams back as binary.
                body = await self.request_audio(
                    config["baseUrl"].rstrip("/") + "/audio/speech",
                    headers={"Authorization": "Bearer " + config["apiKey"], "Content-Type": "application/json"},
                    json={
                        "model": teacher.model,
                        "input": text,
                        "voice": teacher.model + ":" + teacher.voice,
                        "response_format": "wav",
                        "speed": 1.0,
                    },
                )
                output = settings.data_dir / "media-results"
                output.mkdir(parents=True, exist_ok=True)
                temp = output / (task_id + ".partial")
                temp.write_bytes(body)
                temp.replace(output / (task_id + ".bin"))
                task["bodyFile"] = task_id + ".bin"
            task["status"] = "downloading"
            self.store.put("media_task", task_id, task)
        if on_state:
            on_state("downloading")
        if config["provider"] == "bailian":
            url = task.get("url")
            if not url:
                fail("TTS_RESULT", "百炼没有返回音频 URL")
            body, _, _ = await self.bailian_media_bytes(url)
        else:
            body = (settings.data_dir / "media-results" / task["bodyFile"]).read_bytes()
        # Streaming TTS writes a placeholder data-chunk length; the HTTP body carries the real size.
        body = normalize_streaming_wav(body)
        try:
            with wave.open(io.BytesIO(body), "rb") as audio:
                channels, width, rate, count = (
                    audio.getnchannels(),
                    audio.getsampwidth(),
                    audio.getframerate(),
                    audio.getnframes(),
                )
                frames = audio.readframes(count)
                if (
                    audio.getcomptype() != "NONE"
                    or not channels
                    or not rate
                    or not count
                    or len(frames) != count * channels * width
                ):
                    fail("TTS_FORMAT", "语音服务返回的 WAV 不完整或格式不受支持，未绑定音频")
        except (wave.Error, EOFError):
            fail("TTS_FORMAT", "语音服务未返回有效 WAV，未绑定音频")
        # Provider speed is unreliable across models; playback rate is applied to the WAV itself.
        output = io.BytesIO()
        with wave.open(output, "wb") as audio:
            audio.setnchannels(channels)
            audio.setsampwidth(width)
            audio.setframerate(round(rate * teacher.speed))
            audio.writeframes(frames)
        duration = len(frames) / (channels * width * round(rate * teacher.speed))
        if duration <= 0:
            fail("TTS_EMPTY", "返回音频没有有效时长")
        media = self.save_media(
            stage_id,
            output.getvalue(),
            "audio/wav",
            {
                "signature": signature,
                "duration": duration,
                "model": teacher.model,
                "voice": teacher.voice,
                "speedMode": "wav-rate",
            },
        )
        task.update(status="ready", mediaId=media["id"])
        task.pop("url", None)
        task.pop("bodyFile", None)
        self.store.put("media_task", task_id, task)
        return media
