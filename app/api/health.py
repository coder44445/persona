from __future__ import annotations

import asyncio
import time
from typing import Any

from fastapi import APIRouter, HTTPException, Request, status
from sqlalchemy import text

from app.core.logging import logger

router = APIRouter(tags=["Health"])


def _get_resources(request: Request):
    return getattr(request.app.state, "resources", None)


async def _check_redis(redis) -> bool:
    try:
        return await asyncio.wait_for(redis.ping(), timeout=1.5)
    except Exception:
        return False


async def _check_db(session_factory) -> bool:
    try:
        async with session_factory() as session:
            await asyncio.wait_for(session.execute(text("SELECT 1")), timeout=2.0)
        return True
    except Exception:
        return False


@router.get("/livez")
async def livez() -> dict[str, str]:
    """Liveness probe — confirms the process is running.  Must NOT depend on external systems."""
    return {"status": "alive"}


@router.get("/readyz")
async def readyz(request: Request) -> dict[str, str]:
    """Readiness probe — confirms DB and Redis are reachable before accepting traffic."""
    resources = _get_resources(request)
    if resources is None:
        logger.warning("readiness_check_failed", reason="resources_not_initialized")
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="resources not initialized",
        )

    db_ok, redis_ok = await asyncio.gather(
        _check_db(resources.session_factory),
        _check_redis(resources.redis),
    )

    if not (db_ok and redis_ok):
        logger.warning("readiness_check_failed", db_ok=db_ok, redis_ok=redis_ok)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail={"status": "not_ready", "db": db_ok, "redis": redis_ok},
        )

    logger.info("readiness_check_passed")
    return {"status": "ready"}


@router.get("/healthz")
async def healthz(request: Request) -> dict[str, Any]:
    """Diagnostic health endpoint — for monitoring/observability only, not for routing decisions."""
    resources = _get_resources(request)
    db_ok = False
    redis_ok = False

    if resources:
        db_ok, redis_ok = await asyncio.gather(
            _check_db(resources.session_factory),
            _check_redis(resources.redis),
        )

    startup_time = getattr(request.app.state, "startup_time", None)
    uptime = int(time.time() - startup_time) if startup_time else None

    return {
        "status": "ok" if (db_ok and redis_ok) else "degraded",
        "db": db_ok,
        "redis": redis_ok,
        "uptime_seconds": uptime,
    }
