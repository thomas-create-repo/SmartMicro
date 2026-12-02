from __future__ import annotations

import asyncio
import ipaddress
import socket
import time
from urllib.parse import parse_qs, urljoin

import httpx
from bs4 import BeautifulSoup

from ...domain.shared.errors import DomainError, fail
from ...domain.shared.model import digest
from ..config import settings
from .common import (
    FAKE_IP_RANGE,
    bailian_media_url,
    public_url,
)


class NetworkMixin:
    def __init__(self, store):
        self.store = store
        self.client = httpx.AsyncClient(timeout=settings.provider_timeout_seconds, trust_env=False)

    async def close(self):
        await self.client.aclose()

    async def request(self, method, url, **kwargs):
        # Only configured provider endpoints. Public URL downloads use public_bytes below.
        safe_retry = method.upper() in ("GET", "HEAD")
        for attempt in range(3):
            try:
                response = await self.client.request(method, url, **kwargs)
            except (httpx.TimeoutException, httpx.NetworkError) as exc:
                if not safe_retry or attempt == 2:
                    fail("PROVIDER_NETWORK", settings.redact(str(exc)))
                await asyncio.sleep(2**attempt)
                continue
            if (
                response.status_code == 429 or (safe_retry and response.status_code in (500, 502, 503, 504))
            ) and attempt < 2:
                await asyncio.sleep(2**attempt)
                continue
            if response.status_code >= 400:
                try:
                    error = response.json()
                    message = error.get("message") or error.get("error", {}).get("message") or "提供商拒绝请求"
                except (ValueError, AttributeError):
                    message = "提供商返回非 JSON 错误"
                fail("PROVIDER_HTTP", settings.redact(f"HTTP {response.status_code}: {str(message)[:800]}"))
            value = response.json()
            if value.get("code") and not value.get("output"):
                fail("PROVIDER_ERROR", settings.redact(str(value.get("message", value["code"]))))
            return value

    async def request_audio(self, url, **kwargs):
        # Speech endpoints stream binary audio; POST is never retried to avoid double billing.
        try:
            response = await self.client.post(url, **kwargs)
        except (httpx.TimeoutException, httpx.NetworkError) as exc:
            fail("PROVIDER_NETWORK", settings.redact(str(exc)))
        if response.status_code >= 400:
            try:
                error = response.json()
                message = error.get("message") or error.get("error", {}).get("message") or "提供商拒绝请求"
            except (ValueError, AttributeError):
                message = "提供商返回非 JSON 错误"
            fail("PROVIDER_HTTP", settings.redact(f"HTTP {response.status_code}: {str(message)[:800]}"))
        if not response.content:
            fail("TTS_EMPTY", "语音服务返回空音频")
        return response.content

    async def public_bytes(self, url, limit=15_000_000):
        # Resolve and pin each redirect to a verified public IP, preserving TLS SNI.
        for _ in range(5):
            parsed = public_url(url)
            try:
                addresses = await asyncio.to_thread(
                    socket.getaddrinfo,
                    parsed.host,
                    parsed.port or (443 if parsed.scheme == "https" else 80),
                    type=socket.SOCK_STREAM,
                )
            except OSError:
                fail("URL_DNS", "公开地址解析失败")
            ips = {ipaddress.ip_address(a[4][0]) for a in addresses}
            if not ips or any(not ip.is_global and ip not in FAKE_IP_RANGE for ip in ips):
                fail("URL_RESTRICTED", "禁止本机、内网、保留地址及混合 DNS 结果")
            if any(ip in FAKE_IP_RANGE for ip in ips):
                fail("URL_FAKE_DNS", "本机代理返回 Fake-IP，无法直接绑定真实公网地址")
            ip = sorted(str(address) for address in ips)[0]
            pinned = parsed.copy_with(host=ip)
            async with self.client.stream(
                "GET",
                pinned,
                headers={"Host": parsed.host, "User-Agent": "OpenMAIC-Classroom/0.1"},
                extensions={"sni_hostname": parsed.host},
            ) as response:
                if response.is_redirect:
                    url = urljoin(url, response.headers.get("location", ""))
                    continue
                if response.status_code != 200:
                    fail("FETCH_HTTP", f"公开资源读取失败 HTTP {response.status_code}")
                result = bytearray()
                async for chunk in response.aiter_bytes():
                    result.extend(chunk)
                    if len(result) > limit:
                        fail("RESOURCE_TOO_LARGE", "公开资源超过大小限制")
                return bytes(result), response.headers.get("content-type", ""), str(parsed)
        fail("REDIRECT_LIMIT", "公开地址重定向次数超限")

    async def bailian_media_bytes(self, url, limit=15_000_000):
        # Only provider-returned media uses this path. Keep the hostname for TLS
        # and TUN/Fake-IP routing; arbitrary web URLs still use public_bytes.
        for _ in range(5):
            parsed = bailian_media_url(url)
            host = parsed.host
            expires = parse_qs(parsed.query.decode()).get("Expires", [""])[0]
            if expires.isdigit() and int(expires) <= time.time():
                fail("MEDIA_URL_EXPIRED", "百炼下载地址已过期；请点击“重新配音”重新合成")
            try:
                addresses = await asyncio.to_thread(socket.getaddrinfo, host, 443, type=socket.SOCK_STREAM)
            except OSError:
                fail("MEDIA_DNS", "百炼媒体地址解析失败")
            ips = {ipaddress.ip_address(address[4][0]) for address in addresses}
            if not ips or any(not (ip.is_global or ip in FAKE_IP_RANGE) for ip in ips):
                fail("MEDIA_URL_RESTRICTED", "百炼媒体地址解析到不允许的本机或内网地址")
            try:
                async with self.client.stream(
                    "GET", parsed, follow_redirects=False, headers={"User-Agent": "OpenMAIC-Classroom/0.1"}
                ) as response:
                    if response.is_redirect:
                        location = response.headers.get("location")
                        if not location:
                            fail("MEDIA_REDIRECT", "百炼媒体重定向缺少目标地址")
                        url = urljoin(str(parsed), location)
                        continue
                    if response.status_code != 200:
                        fail("MEDIA_HTTP", f"百炼媒体下载失败 HTTP {response.status_code}")
                    result = bytearray()
                    async for chunk in response.aiter_bytes():
                        result.extend(chunk)
                        if len(result) > limit:
                            fail("RESOURCE_TOO_LARGE", "百炼媒体超过大小限制")
                    return bytes(result), response.headers.get("content-type", ""), str(parsed)
            except httpx.HTTPError as exc:
                # Signed download URLs must not appear in tool errors or logs.
                fail("MEDIA_NETWORK", f"百炼媒体下载连接失败（{type(exc).__name__}）")
        fail("REDIRECT_LIMIT", "百炼媒体重定向次数超限")

    async def search(self, query, limit=5):
        if not settings.tavily_api_key:
            fail("MISSING_CONFIG", "请配置 TAVILY_API_KEY")
        value = await self.request(
            "POST",
            "https://api.tavily.com/search",
            json={"api_key": settings.tavily_api_key, "query": query, "max_results": limit, "search_depth": "basic"},
        )
        return [
            {
                "id": "source_" + digest(r["url"])[:20],
                "title": r.get("title", ""),
                "url": r["url"],
                "excerpt": r.get("content", "")[:12000],
            }
            for r in value.get("results", [])
        ]

    async def fetch(self, url):
        try:
            body, mime, final_url = await self.public_bytes(url, 2_000_000)
        except DomainError as exc:
            if exc.code != "URL_FAKE_DNS":
                raise
            return await self.extract_public_url(url)
        if not any(t in mime for t in ("text/html", "text/plain", "application/xhtml")):
            fail("FETCH_TYPE", "正文工具只接受 HTML 或纯文本")
        soup = BeautifulSoup(body, "html.parser")
        title = soup.title.get_text(" ", strip=True) if soup.title else final_url
        for tag in soup(["script", "style", "nav", "footer", "header", "iframe"]):
            tag.decompose()
        return {
            "id": "source_" + digest(final_url)[:20],
            "title": title,
            "url": final_url,
            "text": soup.get_text(" ", strip=True),
            "completeness": "full",
        }

    async def extract_public_url(self, url):
        # Tavily fetches remotely; never connect this process to a Fake-IP target.
        parsed = public_url(url)
        if not settings.tavily_api_key:
            fail("URL_FAKE_DNS", "本机代理使用 Fake-IP；请配置 TAVILY_API_KEY 以远程提取公开网页正文")
        value = await self.request(
            "POST",
            "https://api.tavily.com/extract",
            json={
                "api_key": settings.tavily_api_key,
                "urls": [str(parsed)],
                "extract_depth": "advanced",
                "format": "text",
            },
        )
        results = value.get("results") or []
        result = results[0] if results else {}
        text = result.get("raw_content") or ""
        if not isinstance(text, str) or not text.strip():
            failures = value.get("failed_results") or []
            reason = failures[0].get("error") if failures else None
            fail("FETCH_EXTRACT", settings.redact(str(reason or "正文提取服务未返回可用内容")))
        final_url = str(public_url(result.get("url") or str(parsed)))
        return {
            "id": "source_" + digest(final_url)[:20],
            "title": result.get("title") or final_url,
            "url": final_url,
            "text": text,
            "completeness": "truncated",
        }

    async def gateway_media_bytes(self, url):
        host = httpx.URL(url).host
        allowed = {h.strip().lower() for h in settings.image_media_hosts.split(",") if h.strip()}
        if host not in allowed:
            return await self.public_bytes(url)
        # Explicitly confirmed exact hosts only; each redirect is revalidated.
        for _ in range(5):
            parsed = httpx.URL(url)
            if (
                parsed.scheme != "https"
                or parsed.host not in allowed
                or parsed.username
                or parsed.password
                or parsed.port not in (None, 443)
            ):
                fail("MEDIA_URL_RESTRICTED", "图片下载地址超出已确认 HTTPS 媒体域名")
            try:
                addresses = await asyncio.to_thread(socket.getaddrinfo, parsed.host, 443, type=socket.SOCK_STREAM)
            except OSError:
                fail("MEDIA_DNS", "图片媒体地址解析失败")
            ips = {ipaddress.ip_address(item[4][0]) for item in addresses}
            if not ips or any(not (ip.is_global or ip in FAKE_IP_RANGE) for ip in ips):
                fail("MEDIA_URL_RESTRICTED", "图片媒体域名解析到本机或内网")
            try:
                async with self.client.stream("GET", parsed, follow_redirects=False) as response:
                    if response.is_redirect:
                        url = urljoin(str(parsed), response.headers.get("location", ""))
                        continue
                    if response.status_code != 200:
                        fail("MEDIA_HTTP", f"图片下载失败 HTTP {response.status_code}")
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > 15_000_000:
                            fail("RESOURCE_TOO_LARGE", "图片超过大小限制")
                    return bytes(body), response.headers.get("content-type", ""), str(parsed)
            except httpx.HTTPError as exc:
                fail("MEDIA_NETWORK", f"图片媒体连接失败（{type(exc).__name__}）")
        fail("REDIRECT_LIMIT", "图片重定向次数超限")
