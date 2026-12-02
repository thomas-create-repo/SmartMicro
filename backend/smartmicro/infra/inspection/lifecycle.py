import asyncio
import base64
import secrets
import time
from contextlib import asynccontextmanager
from urllib.parse import urlencode, urlparse

from backend.smartmicro.domain.course.models import (
    program_fingerprint,
    render_fingerprint,
    visual_fingerprint,
)
from backend.smartmicro.domain.shared.errors import fail
from backend.smartmicro.domain.shared.model import uid
from backend.smartmicro.infra.config import settings
from backend.smartmicro.infra.store import now


class InspectionLifecycleMixin:
    def __init__(self, courses, providers):
        self.courses, self.providers = courses, providers
        self.store = courses.store
        self.tokens = {}
        self.browser_lock = asyncio.Semaphore(1)

    def authorize(self, stage_id, token):
        entry = self.tokens.get(token)
        if not entry or entry["stageId"] != stage_id or entry["expires"] < time.monotonic():
            fail("PREVIEW_AUTH", "内部预览凭据无效或过期")
        stage = self.courses.stage(stage_id)
        scene = next((s for s in stage.scenes if s.id == entry["sceneId"]), None)
        if not scene or render_fingerprint(stage, scene, store=self.store) != entry["fingerprint"]:
            fail("PREVIEW_STALE", "页面版本已经变化")
        return stage

    @asynccontextmanager
    async def page(self, stage, scene, width, height):
        if not settings.capabilities()["preview"]["available"]:
            fail("BROWSER_MISSING", "请在 Python 项目内安装 Playwright Chromium，见 README")
        if not (settings.data_dir.parent / "frontend/dist/index.html").is_file():
            fail("FRONTEND_MISSING", "请先构建前端：npm run build")
        from playwright.async_api import async_playwright

        token = secrets.token_urlsafe(32)
        self.tokens[token] = {
            "stageId": stage.id,
            "sceneId": scene.id,
            "fingerprint": render_fingerprint(stage, scene, store=self.store),
            "expires": time.monotonic() + 300,
        }
        browser = None
        try:
            async with self.browser_lock, async_playwright() as playwright:
                browser = await playwright.chromium.launch(headless=True)
                context = await browser.new_context(viewport={"width": width, "height": height}, device_scale_factor=1)
                allowed = urlparse(settings.openmaic_origin).netloc

                async def restrict(route):
                    if urlparse(route.request.url).netloc not in ("", allowed):
                        await route.abort()
                    else:
                        await route.continue_()

                await context.route("**/*", restrict)
                page = await context.new_page()
                page.openmaic_errors = []
                page.on("pageerror", lambda error: page.openmaic_errors.append(str(error)))
                page.set_default_timeout(8000)
                url = (
                    settings.openmaic_origin
                    + "/preview?"
                    + urlencode({"stage": stage.id, "scene": scene.id, "token": token})
                )
                await page.goto(url, wait_until="networkidle", timeout=20000)
                await page.wait_for_function(
                    'window.openmaicPreview?.ready === true || !!document.querySelector("[data-preview-error]")',
                    timeout=10000,
                )
                if await page.locator("[data-preview-error]").count():
                    fail("PREVIEW_LOAD", await page.locator("[data-preview-error]").inner_text())
                await page.evaluate("document.fonts.ready")
                await page.wait_for_function("Array.from(document.images).every(i=>i.complete)")
                if await page.locator("[data-preview-error]").count():
                    fail("PREVIEW_LOAD", await page.locator("[data-preview-error]").inner_text())
                try:
                    yield page
                finally:
                    await context.close()
                    await browser.close()
                    browser = None
        finally:
            self.tokens.pop(token, None)
            if browser:
                try:
                    await browser.close()
                except Exception:
                    pass

    async def widget(self, page, type, payload=None):
        return await page.evaluate(
            "(args)=>window.openmaicPreview.request(args.type,args.payload)", {"type": type, "payload": payload or {}}
        )

    def current(self, stage, scene, mode="program"):
        fn = render_fingerprint if mode == "render" else visual_fingerprint if mode == "visual" else program_fingerprint
        current = self.courses.stage(stage.id)
        target = next((s for s in current.scenes if s.id == scene.id), None)
        if not target or fn(current, target, store=self.store) != fn(stage, scene, store=self.store):
            fail("INSPECTION_STALE", "检查期间页面或音频已改变，结果不适用于新版本")

    async def preview(self, stage, scene, width, height, state):
        if state is not None and scene.type != "interactive":
            fail("PREVIEW_STATE", "只有实验支持状态预览")
        if state is not None:
            scene.content.validate_state(state)
        async with self.page(stage, scene, width, height) as page:
            actual = (
                await self.widget(page, "SET_STATE", {"state": state})
                if state is not None
                else await self.widget(page, "GET_STATE")
                if scene.type == "interactive"
                else None
            )
            # SET_STATE may update Canvas/SVG in the next animation frame.
            await page.evaluate(
                "() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))"
            )
            if page.openmaic_errors:
                fail("PREVIEW_RUNTIME", settings.redact("; ".join(page.openmaic_errors))[:2000])
            body = await page.screenshot(type="png", full_page=False)
            targets = await page.locator("[data-element-id]").evaluate_all(
                "(nodes)=>nodes.map(n=>({id:n.dataset.elementId,rect:{x:n.getBoundingClientRect().x,y:n.getBoundingClientRect().y,width:n.getBoundingClientRect().width,height:n.getBoundingClientRect().height}}))"
            )
        self.current(stage, scene, "render")
        media = self.providers.save_media(
            stage.id, body, "image/png", {"width": width, "height": height, "kind": "snapshot"}
        )
        snapshot = {
            "id": uid("snapshot"),
            "stageId": stage.id,
            "sceneId": scene.id,
            "revision": stage.revision,
            "fingerprintVersion": 2,
            "fingerprint": render_fingerprint(
                stage, scene, width, height, actual.get("state") if isinstance(actual, dict) else None, self.store
            ),
            "viewport": {"width": width, "height": height},
            "state": actual,
            "mediaId": media["id"],
            "createdAt": now(),
        }
        self.store.put("snapshot", snapshot["id"], snapshot)
        return {
            **snapshot,
            "snapshotId": snapshot["id"],
            "targets": targets,
            "image": {"data": base64.b64encode(body).decode(), "mimeType": "image/png"},
        }
