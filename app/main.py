from __future__ import annotations

import time
import uuid

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import Response as FastAPIResponse
from prometheus_client import CONTENT_TYPE_LATEST, generate_latest

from app.api.health import router as health_router
from app.api.personas import router as personas_router
from app.api.webhook import router as webhook_router
from app.core.config import settings
from app.core.lifespan import lifespan
from app.core.logging import logger

app = FastAPI(
    title=settings.app_name,
    description=(
        "Persona Service — owns display name, avatar, bio, and preferences "
        "for every platform user.  Other services call this instead of maintaining "
        "their own copy of identity display data."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

# [ARCHITECTURE INTENT: Strict CORS]
# Allowing credentials requires explicit origin allow-list — '*' is rejected in production.
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=settings.cors_allow_credentials,
    allow_methods=settings.cors_allow_methods,
    allow_headers=settings.cors_allow_headers,
)

app.include_router(health_router)
app.include_router(personas_router)
app.include_router(webhook_router)


@app.middleware("http")
async def request_logging_middleware(request: Request, call_next) -> Response:
    """Log every HTTP request with method, path, status code and latency.

    A unique request_id is generated per request and attached to each log
    line so individual requests can be traced across the log stream.
    """
    request_id = str(uuid.uuid4())
    start = time.perf_counter()

    logger.info(
        "http_request_started",
        request_id=request_id,
        method=request.method,
        path=request.url.path,
        client=request.client.host if request.client else "unknown",
    )

    try:
        response: Response = await call_next(request)
    except Exception:
        elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
        logger.exception(
            "http_request_error",
            request_id=request_id,
            method=request.method,
            path=request.url.path,
            elapsed_ms=elapsed_ms,
        )
        raise

    elapsed_ms = round((time.perf_counter() - start) * 1000, 2)
    logger.info(
        "http_request_finished",
        request_id=request_id,
        method=request.method,
        path=request.url.path,
        status_code=response.status_code,
        elapsed_ms=elapsed_ms,
    )
    return response


@app.get("/metrics")
async def metrics_endpoint() -> FastAPIResponse:
    """Expose Prometheus metrics for scraping."""
    data = generate_latest()
    return FastAPIResponse(content=data, media_type=CONTENT_TYPE_LATEST)
