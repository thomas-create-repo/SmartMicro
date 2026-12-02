"""Request-scoped ownership and origin checks.

The gateway may import the agent layer; this module only touches services that
are already attached to ``request.app.state.container``.
"""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse

from backend.smartmicro.domain.shared.errors import DomainError

from .errors import domain_error_response
from .origin import same_site_origin


async def request_scope(request: Request, call_next):
    container = request.app.state.container

    # Sandboxed experiments are opaque cross-site contexts. Reads still enforce media ownership.
    if request.url.path.startswith("/api/") and not request.url.path.startswith("/api/media/"):
        origin = request.headers.get("origin")
        if (
            origin == "null"
            or not same_site_origin(origin, request.headers.get("host"))
            or request.headers.get("sec-fetch-site") == "cross-site"
        ):
            return JSONResponse(
                {"error": {"code": "REQUEST_ORIGIN", "message": "实验或外部网站不能访问课程业务接口"}},
                status_code=403,
            )

    try:
        parts = request.url.path.strip("/").split("/")
        if len(parts) >= 3 and parts[0] == "api":
            if parts[1] == "courses":
                container.courses.stage(parts[2])
            elif parts[1] == "classroom-dialogues":
                container.classrooms.dialogue(parts[2])
            elif parts[1] == "classrooms":
                container.classrooms.get(parts[2])
            elif parts[1] == "sessions":
                container.store.require_session(parts[2])
            elif parts[1] == "runs":
                container.store.require_session(container.store.get("run", parts[2])["sessionId"])
            elif parts[1] == "narration-jobs":
                job = container.store.get("narration_job", parts[2])
                container.store.require_session(job["sessionId"])
                container.courses.stage(job["stageId"])
        return await call_next(request)
    except DomainError as exc:
        return domain_error_response(exc)
    except KeyError as exc:
        return JSONResponse({"error": {"code": "NOT_FOUND", "message": str(exc)}}, status_code=404)
