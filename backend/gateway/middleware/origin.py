"""Same-site origin checks for the local browser session."""

from __future__ import annotations

from urllib.parse import urlsplit

from backend.smartmicro.infra.config import settings


def same_site_origin(origin: str | None, host: str | None) -> bool:
    """Accept the origin the page was actually served from."""
    if not origin:
        return True
    configured = urlsplit(settings.openmaic_origin)
    parsed = urlsplit(origin)
    if origin.rstrip("/") == settings.openmaic_origin.rstrip("/"):
        return True
    if parsed.scheme not in ("http", "https"):
        return False
    if host and parsed.netloc == host:
        return True
    return parsed.hostname in ("127.0.0.1", "localhost", "::1") and parsed.port in (configured.port, 5173)
