from __future__ import annotations

import asyncio
import base64
import io

from ...domain.shared.errors import fail
from ...domain.shared.model import digest
from ..blob import media_ref, media_store
from ..config import settings


class ImageMixin:
    async def image(self, stage_id, prompt, size, operation_id):
        config = settings.image
        if not all(config[k] for k in ("apiKey", "model", "baseUrl")):
            fail("MISSING_CONFIG", "请配置 SILICONFLOW_API_KEY 与 SILICONFLOW_IMAGE_MODEL")
        if config["provider"] == "bailian":
            return await self.bailian_image(stage_id, prompt, size or "1280*720", operation_id)
        if config["provider"] == "siliconflow":
            return await self.siliconflow_image(stage_id, prompt, size or "1280*720", operation_id)
        requested_size = size
        effective = settings.image_output_size
        if requested_size and requested_size.replace("*", "x") != effective:
            fail(
                "UNSUPPORTED_IMAGE_SIZE",
                f"当前网关仅确认支持 {effective}；请求 {requested_size} 无法兑现，请显式选择支持尺寸或不指定尺寸使用供应商默认",
            )
        params = {"model": config["model"], "prompt": prompt, "n": 1, "size": effective}
        task_id = "image_" + digest(
            {
                "stageId": stage_id,
                "provider": config["provider"],
                "baseUrl": config["baseUrl"].rstrip("/"),
                "params": params,
                "requestedSize": requested_size,
            }
        )
        task = self.store.find("media_task", task_id)
        if not task:
            legacy_id = "image_" + digest(
                {
                    "stageId": stage_id,
                    "provider": config["provider"],
                    "baseUrl": config["baseUrl"].rstrip("/"),
                    "params": params,
                }
            )
            legacy = self.store.find("media_task", legacy_id)
            if legacy:
                # Same actual provider request. Resume/download or surface uncertainty;
                # changing the cache schema must never silently repeat a paid POST.
                task = {**legacy, "id": task_id, "requestedSize": requested_size, "providerSize": effective}
                self.store.put("media_task", task_id, task)
        if task and task.get("mediaId"):
            media = self.store.find("media", task["mediaId"])
            if media and media_store().exists(media_ref(media)):
                return media
        if not task:
            task = {
                "id": task_id,
                "stageId": stage_id,
                "kind": "image",
                "provider": config["provider"],
                "model": config["model"],
                "parameters": params,
                "logicalSize": size,
                "status": "requesting",
            }
            self.store.put("media_task", task_id, task)
            value = await self.request(
                "POST",
                config["baseUrl"].rstrip("/") + "/images/generations",
                headers={"Authorization": "Bearer " + config["apiKey"]},
                json=params,
            )
            item = next(iter(value.get("data", [])), {})
            if item.get("b64_json"):
                encoded = item["b64_json"]
                if len(encoded) > 20_000_000:
                    fail("RESOURCE_TOO_LARGE", "图片编码超过大小限制")
                try:
                    body = base64.b64decode(encoded, validate=True)
                except ValueError:
                    fail("IMAGE_ENCODING", "图片服务返回无效 Base64")
                output = settings.data_dir / "media-results"
                output.mkdir(parents=True, exist_ok=True)
                temp = output / (task_id + ".partial")
                temp.write_bytes(body)
                result_file = output / (task_id + ".bin")
                temp.replace(result_file)
                task["resultFile"] = result_file.name
            elif item.get("url"):
                task["url"] = item["url"]
            else:
                task["status"] = "failed"
                self.store.put("media_task", task_id, task)
                fail("IMAGE_RESULT", "图片服务未返回编码图片或结果地址")
            task["status"] = "downloading"
            self.store.put("media_task", task_id, task)
        if task.get("resultFile"):
            body = (settings.data_dir / "media-results" / task["resultFile"]).read_bytes()
        elif task.get("url"):
            body, _, _ = await self.gateway_media_bytes(task["url"])
        else:
            fail("MEDIA_UNCERTAIN", "上次生图结果未知；不会自动重复付费请求")
        if len(body) > 15_000_000:
            fail("RESOURCE_TOO_LARGE", "图片超过大小限制")
        from PIL import Image

        try:
            with Image.open(io.BytesIO(body)) as image:
                if image.width * image.height > 24_000_000:
                    fail("IMAGE_DIMENSIONS", "图片像素超过限制")
                image.verify()
            with Image.open(io.BytesIO(body)) as image:
                mime, width, height = Image.MIME.get(image.format), image.width, image.height
        except (OSError, ValueError):
            fail("IMAGE_FORMAT", "图片服务结果不是可读取的完整图片")
        media = self.save_media(
            stage_id,
            body,
            mime,
            {
                "width": width,
                "height": height,
                "prompt": prompt,
                "provider": config["provider"],
                "model": config["model"],
                "logicalSize": size,
                "requestedSize": requested_size,
                "providerSize": effective,
                "requestSatisfied": effective == "auto" or effective == f"{width}x{height}",
            },
        )
        if not media["requestSatisfied"]:
            media.update(
                status="partial",
                issues=[
                    {
                        "code": "IMAGE_SIZE_MISMATCH",
                        "message": f"请求 {effective}，实际生成 {width}x{height}，图片已保存但尺寸要求未满足",
                    }
                ],
            )
            self.store.put("media", media["id"], media)
        task.update(status="ready", mediaId=media["id"])
        self.store.put("media_task", task_id, task)
        return media

    async def siliconflow_image(self, stage_id, prompt, size, operation_id):
        config = settings.image
        model, base = config["model"], config["baseUrl"].rstrip("/")
        image_size = size.replace("*", "x")
        width, height = (int(part) for part in image_size.split("x"))
        if not 512 * 512 <= width * height <= 2048 * 2048:
            fail("UNSUPPORTED_IMAGE_SIZE", f"硅基流动要求总像素在 512x512 至 2048x2048 之间；{image_size} 不满足")
        params = {"model": model, "prompt": prompt, "image_size": image_size}
        task_id = "image_" + digest({"stageId": stage_id, "provider": "siliconflow", "baseUrl": base, "params": params})
        task = self.store.find("media_task", task_id)
        if task and task.get("mediaId"):
            media = self.store.find("media", task["mediaId"])
            if media and media_store().exists(media_ref(media)):
                return media
        urls = (task or {}).get("urls", [])
        if not task:
            task = {
                "id": task_id,
                "stageId": stage_id,
                "kind": "image",
                "provider": "siliconflow",
                "model": model,
                "parameters": params,
                "logicalSize": size,
                "status": "requesting",
            }
            self.store.put("media_task", task_id, task)
            value = await self.request(
                "POST",
                base + "/images/generations",
                headers={"Authorization": "Bearer " + config["apiKey"]},
                json=params,
            )
            urls = [item["url"] for item in value.get("images", []) if item.get("url")]
            if not urls:
                task["status"] = "failed"
                self.store.put("media_task", task_id, task)
                fail("IMAGE_RESULT", "硅基流动没有返回图片地址")
            task.update(urls=urls, status="downloading")
            self.store.put("media_task", task_id, task)
        elif task.get("status") == "requesting":
            fail("MEDIA_UNCERTAIN", "上次生图请求在保存结果前中断，不能自动重复付费请求；请确认后重试")
        body, _, _ = await self.gateway_media_bytes(urls[0])
        if len(body) > 15_000_000:
            fail("RESOURCE_TOO_LARGE", "图片超过大小限制")
        from PIL import Image

        try:
            with Image.open(io.BytesIO(body)) as image:
                if image.width * image.height > 24_000_000:
                    fail("IMAGE_DIMENSIONS", "图片像素超过限制")
                image.verify()
            with Image.open(io.BytesIO(body)) as image:
                mime, actual_width, actual_height = Image.MIME.get(image.format), image.width, image.height
        except (OSError, ValueError):
            fail("IMAGE_FORMAT", "图片服务结果不是可读取的完整图片")
        satisfied = (actual_width, actual_height) == (width, height)
        media = self.save_media(
            stage_id,
            body,
            mime,
            {
                "width": actual_width,
                "height": actual_height,
                "prompt": prompt,
                "provider": "siliconflow",
                "model": model,
                "logicalSize": size,
                "requestedSize": image_size,
                "providerSize": f"{actual_width}x{actual_height}",
                "requestSatisfied": satisfied,
            },
        )
        if not satisfied:
            media.update(
                status="partial",
                issues=[
                    {
                        "code": "IMAGE_SIZE_MISMATCH",
                        "message": f"请求 {image_size}，实际生成 {actual_width}x{actual_height}，图片已保存但尺寸要求未满足",
                    }
                ],
            )
            self.store.put("media", media["id"], media)
        task.update(status="ready", mediaId=media["id"])
        self.store.put("media_task", task_id, task)
        return media

    async def bailian_image(self, stage_id, prompt, size, operation_id):
        config = settings.image
        model, base = config["model"], config["baseUrl"].rstrip("/")
        headers = {"Authorization": "Bearer " + config["apiKey"]}
        operation_id = "image_" + digest(
            {
                "stageId": stage_id,
                "provider": "bailian",
                "baseUrl": base,
                "model": model,
                "prompt": prompt,
                "size": size,
            }
        )
        task = self.store.find("media_task", operation_id)
        if task and task.get("mediaId"):
            return self.store.get("media", task["mediaId"])
        if not task:
            task = {"id": operation_id, "stageId": stage_id, "kind": "image", "model": model, "status": "requesting"}
            self.store.put("media_task", operation_id, task)
            if model.startswith("wan2.6-t2i"):
                value = await self.request(
                    "POST",
                    base + "/api/v1/services/aigc/multimodal-generation/generation",
                    headers=headers,
                    json={
                        "model": model,
                        "input": {"messages": [{"role": "user", "content": [{"text": prompt}]}]},
                        "parameters": {"prompt_extend": True, "watermark": False, "n": 1, "size": size},
                    },
                )
                urls = [
                    c["image"]
                    for choice in value.get("output", {}).get("choices", [])
                    for c in choice.get("message", {}).get("content", [])
                    if c.get("image")
                ]
            elif model.startswith(("wan2.5-t2i", "wan2.2-t2i", "wanx2.1-t2i")):
                value = await self.request(
                    "POST",
                    base + "/api/v1/services/aigc/text2image/image-synthesis",
                    headers={**headers, "X-DashScope-Async": "enable"},
                    json={
                        "model": model,
                        "input": {"prompt": prompt},
                        "parameters": {"n": 1, "size": size, "watermark": False},
                    },
                )
                task["taskId"] = value.get("output", {}).get("task_id")
                if not task["taskId"]:
                    fail("IMAGE_TASK", "万相没有返回异步任务标识")
                task["status"] = "pending"
                self.store.put("media_task", operation_id, task)
                urls = []
            else:
                fail("IMAGE_MODEL", f"尚未适配万相模型 {model}；请配置已支持的模型 ID")
        else:
            urls = task.get("urls", [])
            if task["status"] == "requesting":
                fail("MEDIA_UNCERTAIN", "上次请求在保存提供商任务前中断，不能自动重复付费请求；请确认后重试")
        if task.get("taskId"):
            for _ in range(60):
                value = await self.request("GET", base + "/api/v1/tasks/" + task["taskId"], headers=headers)
                output = value.get("output", {})
                status = output.get("task_status")
                task["status"] = status
                self.store.put("media_task", operation_id, task)
                if status == "SUCCEEDED":
                    urls = [r["url"] for r in output.get("results", []) if r.get("url")]
                    break
                if status in ("FAILED", "CANCELED", "UNKNOWN"):
                    fail("IMAGE_TASK_FAILED", settings.redact(str(output.get("message", status))))
                await asyncio.sleep(2)
            else:
                fail("IMAGE_TIMEOUT", "万相任务等待超时，任务 ID 已保存，重试可继续查询")
        if not urls:
            fail("IMAGE_RESULT", "万相没有返回图片地址")
        task.update(urls=urls, status="downloading")
        self.store.put("media_task", operation_id, task)
        body, _, _ = await self.bailian_media_bytes(urls[0])
        from PIL import Image

        with Image.open(io.BytesIO(body)) as image:
            image.verify()
        with Image.open(io.BytesIO(body)) as image:
            mime = Image.MIME.get(image.format)
            width, height = image.size
            if width * height > 24_000_000:
                fail("IMAGE_DIMENSIONS", "图片尺寸超过限制")
        media = self.save_media(
            stage_id, body, mime, {"width": width, "height": height, "prompt": prompt, "model": model}
        )
        task.update(status="ready", mediaId=media["id"])
        self.store.put("media_task", operation_id, task)
        return media
