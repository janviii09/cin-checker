"""HTTP API. Run from the project root:

uvicorn backend.main:app --reload --env-file .env
"""

import asyncio
import logging
import os
import re
from collections import Counter
from datetime import date, datetime, timezone
from pathlib import Path
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from .models import (
    MAX_BODY_BYTES,
    ApiError,
    BulkCheckRequest,
    BulkCheckResponse,
    BulkSummary,
    CinCheckResponse,
    CompanyRecord,
    ErrorCode,
    ErrorDetail,
    ErrorEnvelope,
    RegistryResult,
    SourceFreshness,
    ValidationResult,
    Verdict,
)
from .registry import Batch, Registry, RegistryUnavailable, registry_from_env
from .validator import canonicalize, validate_cin

logger = logging.getLogger(__name__)

REQUEST_ID_HEADER = "X-Request-ID"
# Exists only after "npm run build". In development, Vite serves the frontend.
FRONTEND_BUILD = Path(__file__).parent.parent / "frontend" / "dist"
# Client-supplied IDs reach our logs, so only accept short, plain ones.
_SAFE_REQUEST_ID = re.compile(r"[A-Za-z0-9._-]{1,64}")

# Vite uses port 5173 and Create React App uses 3000.
_DEV_ORIGINS = (
    "http://localhost:5173,http://127.0.0.1:5173,"
    "http://localhost:3000,http://127.0.0.1:3000"
)

# The page loads only its own files. "data:" is for the icon and small inlined fonts.
# Not sent with /docs, which loads its scripts from a CDN.
_PAGE_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; img-src 'self' data:; font-src 'self' data:; "
        "object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'none'"
    ),
    "Referrer-Policy": "no-referrer",
}

_ERROR_CODES = {
    404: ErrorCode.ROUTE_NOT_FOUND,
    405: ErrorCode.METHOD_NOT_ALLOWED,
    413: ErrorCode.PAYLOAD_TOO_LARGE,
}


def _build_response(
    checked: ValidationResult, verdict: Verdict, result: RegistryResult | None = None
) -> CinCheckResponse:
    return CinCheckResponse(
        cin=checked.canonical,
        verdict=verdict,
        input_error=checked.input_error,
        fields=checked.fields,
        decoded=checked.decoded,
        warnings=checked.warnings,
        company=result.company if result else None,
        source_freshness=result.freshness if result else None,
    )


async def _check_cin(
    raw: str, registry: Registry, batch: Batch | None = None
) -> CinCheckResponse:
    checked = validate_cin(raw)
    if not checked.valid:
        return _build_response(checked, Verdict.INVALID_FORMAT)
    try:
        result = await registry.lookup(checked.canonical, batch)
    except RegistryUnavailable as exc:
        logger.warning("registry lookup unavailable: %s", exc)
        return _build_response(checked, Verdict.LOOKUP_UNAVAILABLE)
    verdict = Verdict.FOUND if result.company else Verdict.NOT_FOUND
    return _build_response(checked, verdict, result)


async def _check_many(raws: list[str], registry: Registry) -> BulkCheckResponse:
    batch = Batch()

    async def check(cin: str) -> CinCheckResponse:
        try:
            return await _check_cin(cin, registry, batch)
        except Exception:
            # One row hitting a bug must not lose the results of the others.
            logger.exception("a bulk row failed")
            return _build_response(validate_cin(cin), Verdict.LOOKUP_UNAVAILABLE)

    cins = [canonicalize(raw) for raw in raws]
    unique = list(dict.fromkeys(cins))
    checked = dict(zip(unique, await asyncio.gather(*map(check, unique))))
    results = [checked[cin] for cin in cins]
    counts = Counter(result.verdict for result in results)
    summary = BulkSummary(
        total=len(results),
        found=counts[Verdict.FOUND],
        not_found=counts[Verdict.NOT_FOUND],
        invalid_format=counts[Verdict.INVALID_FORMAT],
        lookup_unavailable=counts[Verdict.LOOKUP_UNAVAILABLE],
    )
    return BulkCheckResponse(summary=summary, results=results)


def _openapi_examples() -> dict[str, dict]:
    """Build the examples with the real code, so they cannot drift from it."""
    good = validate_cin("U72200DL2019PTC123456")
    bad = validate_cin("U72200DL2O19PTC123456")
    freshness = SourceFreshness(
        fetched_at=datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc), stale=False
    )
    company = CompanyRecord(
        name="EXAMPLE PRIVATE LIMITED",
        status="Active",
        registration_date=date(2019, 4, 1),
    )
    found = RegistryResult(company=company, freshness=freshness)
    missing = RegistryResult(company=None, freshness=freshness)
    responses = {
        "The format is wrong, so no lookup was made": _build_response(
            bad, Verdict.INVALID_FORMAT
        ),
        "The registry has a record": _build_response(good, Verdict.FOUND, found),
        "The registry snapshot has no record": _build_response(
            good, Verdict.NOT_FOUND, missing
        ),
        "The format is right, but the registry did not answer": _build_response(
            good, Verdict.LOOKUP_UNAVAILABLE
        ),
    }
    return {
        response.verdict.value: {
            "summary": summary,
            "value": response.model_dump(mode="json"),
        }
        for summary, response in responses.items()
    }


def _error_response(
    request: Request,
    status: int,
    code: ErrorCode,
    message: str,
    details: list[ErrorDetail] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    error = ApiError(
        code=code,
        message=message,
        request_id=request.state.request_id,
        details=details or [],
    )
    return JSONResponse(
        ErrorEnvelope(error=error).model_dump(mode="json"), status, headers=headers
    )


async def _handle_http_error(
    request: Request, exc: StarletteHTTPException
) -> JSONResponse:
    code = _ERROR_CODES.get(exc.status_code, ErrorCode.HTTP_ERROR)
    return _error_response(
        request, exc.status_code, code, str(exc.detail), headers=exc.headers
    )


async def _handle_invalid_request(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    details = [
        ErrorDetail(location=".".join(map(str, e["loc"])), message=e["msg"])
        for e in exc.errors()
    ]
    return _error_response(
        request,
        422,
        ErrorCode.INVALID_REQUEST,
        "The request is not valid. See details.",
        details,
    )


class _BodyLimitMiddleware:
    """Counts the bytes that arrive, as Content-Length can be absent or wrong."""

    def __init__(self, app: ASGIApp):
        self._app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        received = 0

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            received += len(message.get("body", b""))
            if received > MAX_BODY_BYTES:
                raise HTTPException(
                    413, f"The request is larger than {MAX_BODY_BYTES // 1024} KB."
                )
            return message

        await self._app(scope, limited_receive, send)


async def _request_id_middleware(request: Request, call_next):
    supplied = request.headers.get(REQUEST_ID_HEADER, "")
    request_id = supplied if _SAFE_REQUEST_ID.fullmatch(supplied) else str(uuid4())
    request.state.request_id = request_id
    try:
        response = await call_next(request)
    except Exception:
        # Handled here and not with an exception handler: Starlette runs a
        # catch-all handler outside CORS, so browsers could not read the 500.
        logger.exception("unhandled error, request_id=%s", request_id)
        response = _error_response(
            request, 500, ErrorCode.INTERNAL_ERROR, "Something went wrong on our side."
        )
    response.headers[REQUEST_ID_HEADER] = request_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers.setdefault("Cache-Control", "no-store")
    return response


def create_app(
    registry: Registry | None = None, frontend: Path = FRONTEND_BUILD
) -> FastAPI:
    registry = registry or registry_from_env()
    app = FastAPI(
        title="CIN checker",
        version="0.1.0",
        responses={422: {"model": ErrorEnvelope}, 500: {"model": ErrorEnvelope}},
    )

    app.add_middleware(_BodyLimitMiddleware)
    app.add_middleware(GZipMiddleware)
    app.middleware("http")(_request_id_middleware)
    # Added last so that it is outermost and covers every response.
    origins = os.getenv("CORS_ORIGINS", _DEV_ORIGINS).split(",")
    app.add_middleware(
        CORSMiddleware,
        allow_origins=[o.strip() for o in origins if o.strip()],
        allow_methods=["GET", "POST"],
        allow_headers=["Content-Type", REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER],
    )
    app.add_exception_handler(StarletteHTTPException, _handle_http_error)
    app.add_exception_handler(RequestValidationError, _handle_invalid_request)

    # ":path" lets a CIN typed with a slash reach the validator, not a 404.
    @app.get(
        "/cin/{cin:path}",
        summary="Check one CIN",
        responses={
            200: {"content": {"application/json": {"examples": _openapi_examples()}}}
        },
    )
    async def check_cin(cin: str) -> CinCheckResponse:
        """All four verdicts return 200, because the check itself succeeded."""
        return await _check_cin(cin, registry)

    @app.post(
        "/cin/bulk",
        summary="Check many CINs",
        responses={413: {"model": ErrorEnvelope}},
    )
    async def check_bulk(body: BulkCheckRequest) -> BulkCheckResponse:
        """Slow or failed lookups become LOOKUP_UNAVAILABLE rows, not errors."""
        return await _check_many(body.cins, registry)

    if frontend.is_dir():
        files = StaticFiles(directory=frontend, html=True)

        # Last, so that it only gets the paths that the API does not use. A mount
        # would also take wrong-method requests to the API and hide their 405.
        @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)
        async def serve_frontend(request: Request) -> Response:
            path = files.get_path(request.scope)
            response = await files.get_response(path, request.scope)
            response.headers.update(_PAGE_HEADERS)
            # Names in assets/ change with their content. The page itself must be
            # checked every time, or it would ask for files of an older build.
            is_asset = Path(path).parts[:1] == ("assets",)
            response.headers["Cache-Control"] = (
                "public, max-age=31536000, immutable" if is_asset else "no-cache"
            )
            return response

    return app


app = create_app()
