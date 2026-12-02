"""HTTP error responses for the gateway layer."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from backend.smartmicro.domain.shared.errors import DomainError

CONFLICT_CODES = {
    "REVISION_CONFLICT",
    "RUN_ACTIVE",
    "OPERATION_ACTIVE",
    "WAITING_FOR_USER",
    "REQUEST_CONFLICT",
    "PLAN_VERSION",
    "QUESTION_MISMATCH",
    "COURSE_BUSY",
    "CLASSROOM_CONTROL",
    "CLASSROOM_STALE",
    "CLASSROOM_WAITING",
}


def domain_error_response(exc: DomainError) -> JSONResponse:
    if exc.code in CONFLICT_CODES:
        status = 409
    elif exc.code == "ACCESS_OWNER":
        status = 403
    else:
        status = 400
    return JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=status)


async def domain_error(request: Request, exc: DomainError) -> JSONResponse:
    return domain_error_response(exc)


async def validation_error(request: Request, exc: ValidationError) -> JSONResponse:
    return JSONResponse({"error": {"code": "INVALID_DOCUMENT", "message": str(exc)}}, status_code=422)


async def key_error(request: Request, exc: KeyError) -> JSONResponse:
    return JSONResponse({"error": {"code": "NOT_FOUND", "message": str(exc)}}, status_code=404)
