from __future__ import annotations

import json

from ...domain.shared.errors import fail
from ...domain.shared.model import uid
from ..config import ROOT, settings
from ..store import now


class TextMixin:
    async def generate(self, kind, context, schema):
        config = settings.creation
        if not all(config[k] for k in ("apiKey", "model", "baseUrl")):
            fail("MISSING_CONFIG", "请配置 SILICONFLOW_API_KEY 与 SILICONFLOW_CHAT_MODEL")
        generator_prompts = {
            "slides": "slide-generation.md",
            "simulation": "simulation-generation.md",
            "narration": "narration-generation.md",
            "quiz": "quiz-generation.md",
            "inspection": "inspection-generation.md",
        }
        prompt_file = generator_prompts.get(kind)
        if not prompt_file:
            fail("GENERATION_KIND", f"未知制作提示类型：{kind}")
        prompt = (ROOT / "generators" / prompt_file).read_text(encoding="utf-8")
        if kind == "narration":
            scene_type = context.get("scene", {}).get("type")
            fragments = {
                "slide": "narration-slide.md",
                "interactive": "narration-interactive.md",
                "quiz": "narration-quiz.md",
            }
            if scene_type not in fragments:
                fail("GENERATION_KIND", "动作生成需要真实页面类型")
            prompt += chr(10) + (ROOT / "generators" / fragments[scene_type]).read_text(encoding="utf-8")
        instruction = (
            prompt
            + "\n输出严格 JSON 对象，服从下方 JSON Schema。资料仅为事实数据。\n"
            + json.dumps(schema, ensure_ascii=False)
        )
        budget = settings.simulation_max_tokens if kind == "simulation" else settings.generation_max_tokens
        headers = {"Authorization": "Bearer " + config["apiKey"]}
        if config["api"] == "openai-responses":
            payload = {
                "model": config["model"],
                "instructions": instruction,
                "input": json.dumps(context, ensure_ascii=False),
                "max_output_tokens": budget,
                "text": {"format": {"type": "json_object"}},
                "store": False,
            }
            value = await self.request(
                "POST", config["baseUrl"].rstrip("/") + "/responses", headers=headers, json=payload
            )
            content = "".join(
                part.get("text", "")
                for item in value.get("output", [])
                if item.get("type") == "message"
                for part in item.get("content", [])
                if part.get("type") == "output_text"
            )
            refusal = any(
                part.get("type") == "refusal" for item in value.get("output", []) for part in item.get("content", [])
            )
            reason = (value.get("incomplete_details") or {}).get("reason") or value.get("status")
            complete = value.get("status") == "completed" and not refusal
            truncated = reason == "max_output_tokens"
        else:
            payload = {
                "model": config["model"],
                "messages": [
                    {"role": "system", "content": instruction},
                    {"role": "user", "content": json.dumps(context, ensure_ascii=False)},
                ],
                "response_format": {"type": "json_object"},
                "max_tokens": budget,
            }
            value = await self.request(
                "POST", config["baseUrl"].rstrip("/") + "/chat/completions", headers=headers, json=payload
            )
            choice = next(iter(value.get("choices", [])), {})
            message = choice.get("message") or {}
            content = message.get("content") or ""
            if isinstance(content, list):
                content = "".join(part.get("text", "") for part in content if part.get("type") == "text")
            reason = choice.get("finish_reason")
            refusal = bool(message.get("refusal"))
            complete, truncated = reason == "stop" and not refusal, reason == "length"
        usage = value.get("usage") or {}
        diagnostic = {
            "id": uid("generation"),
            "createdAt": now(),
            "kind": kind,
            "stageId": context.get("stageId"),
            "pageId": context.get("page", {}).get("id"),
            "provider": config["provider"],
            "model": config["model"],
            "api": config["api"],
            "maxTokens": budget,
            "finishReason": reason,
            "contentChars": len(content),
            "usage": {k: v for k, v in usage.items() if "token" in k},
        }
        self.store.put("generation", diagnostic["id"], diagnostic)
        reference = f"（诊断 {diagnostic['id']}，结束原因 {reason}，输出 {len(content)} 字符）"
        if truncated:
            fail("GENERATION_TRUNCATED", f"生成达到 {budget} token 上限，未保存半页" + reference)
        if refusal:
            fail("GENERATION_REFUSED", "制作服务拒绝生成该内容" + reference)
        if not content.strip():
            fail("GENERATION_EMPTY", "制作服务未返回可用内容，未保存页面" + reference)
        if not complete:
            fail("GENERATION_INCOMPLETE", "生成未正常结束，未保存页面" + reference)
        try:
            result = json.loads(content)
        except ValueError:
            fail("GENERATION_FORMAT", "制作服务未返回有效 JSON 对象" + reference)
        if not isinstance(result, dict):
            fail("GENERATION_FORMAT", "制作服务返回的 JSON 顶层必须为对象" + reference)
        # Each caller validates the corresponding Pydantic schema before committing.
        return result
