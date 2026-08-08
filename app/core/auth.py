from __future__ import annotations

import asyncio
import time
import uuid
from dataclasses import dataclass, field
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.core.config import settings
from app.core.logging import logger


@dataclass
class CurrentUser:
    """Authenticated caller identity injected by platform_auth."""

    user_id: uuid.UUID
    roles: list[str] = field(default_factory=list)

    def is_admin(self) -> bool:
        return "platform_admin" in self.roles

    def actor_string(self) -> str:
        """Human-readable label written to the audit log."""
        return "self"  # caller is always identified by their user_id


_bearer_scheme = HTTPBearer(auto_error=False)

# --- JWKS cache (used only in full JWT mode) ---
_jwks_cache: dict | None = None
_jwks_fetched_at: float = 0.0
_jwks_lock = asyncio.Lock()
_JWKS_TTL_SECONDS = 3600  # refresh public keys once per hour


async def _fetch_jwks() -> dict:
    """Return the cached JWKS, refreshing if stale or absent."""
    global _jwks_cache, _jwks_fetched_at
    now = time.monotonic()
    async with _jwks_lock:
        if _jwks_cache is None or (now - _jwks_fetched_at) > _JWKS_TTL_SECONDS:
            import httpx

            try:
                async with httpx.AsyncClient(timeout=5.0) as client:
                    resp = await client.get(settings.jwks_url)
                    resp.raise_for_status()
                    _jwks_cache = resp.json()
                    _jwks_fetched_at = now
                    logger.info("jwks_refreshed")
            except Exception as exc:
                logger.error("jwks_fetch_failed", error=str(exc))
                if _jwks_cache is None:
                    raise HTTPException(
                        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                        detail="Auth service temporarily unavailable",
                    )
                # Keep using the stale cache rather than rejecting all requests.
    return _jwks_cache  # type: ignore[return-value]


async def platform_auth(
    request: Request,
    credentials: Annotated[
        HTTPAuthorizationCredentials | None, Security(_bearer_scheme)
    ] = None,
) -> CurrentUser:
    """Platform-wide auth dependency.

    MVP mode  (PLATFORM_AUTH_ENABLED=false):
        Reads ``X-Service-Token`` for authentication.  Identity is supplied via
        trusted internal headers ``X-User-Id`` and ``X-User-Roles`` (comma-separated).
        Suitable for service-to-service calls where a sidecar / reverse-proxy is
        responsible for perimeter auth.  Swap to full mode when you have real OIDC tokens.

    Full JWT mode  (PLATFORM_AUTH_ENABLED=true):
        Reads ``Authorization: Bearer <token>``, verifies signature against Identity's
        JWKS (cached locally, refreshed hourly), validates ``exp`` / ``iss`` / ``aud``
        claims, and checks the Redis denylist for fast revocation.
        No synchronous call to Identity per request.
    """
    if not settings.platform_auth_enabled:
        return _mvp_auth(request)
    return await _jwt_auth(request, credentials)


def _mvp_auth(request: Request) -> CurrentUser:
    """Simple shared-secret auth for MVP internal service calls."""
    token = request.headers.get("X-Service-Token", "")
    if token != settings.service_api_key:
        logger.warning("mvp_auth_failed", reason="invalid_service_token")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing X-Service-Token",
        )

    raw_user_id = request.headers.get("X-User-Id", "")
    if not raw_user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="X-User-Id header is required",
        )

    try:
        user_id = uuid.UUID(raw_user_id)
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="X-User-Id must be a valid UUID",
        )

    raw_roles = request.headers.get("X-User-Roles", "")
    roles = [r.strip() for r in raw_roles.split(",") if r.strip()] if raw_roles else []

    return CurrentUser(user_id=user_id, roles=roles)


async def _jwt_auth(
    request: Request,
    credentials: HTTPAuthorizationCredentials | None,
) -> CurrentUser:
    """Full JWT verification path."""
    from jose import JWTError, jwt

    if not credentials:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header with Bearer token is required",
        )

    jwks = await _fetch_jwks()

    try:
        payload = jwt.decode(
            credentials.credentials,
            jwks,
            algorithms=["RS256"],
            audience=settings.jwt_audience,
            issuer=settings.jwt_issuer,
        )
    except JWTError as exc:
        logger.warning("jwt_verification_failed", error=str(exc))
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
        )

    # Fast revocation: check Redis denylist before trusting the token.
    jti: str | None = payload.get("jti")
    if jti:
        resources = getattr(request.app.state, "resources", None)
        if resources and await resources.redis.exists(f"persona:denylist:{jti}"):
            logger.warning("jwt_revoked", jti=jti)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Token has been revoked",
            )

    try:
        user_id = uuid.UUID(str(payload.get("sub", "")))
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Token sub claim is not a valid UUID",
        )

    roles: list[str] = payload.get("roles", []) or []
    return CurrentUser(user_id=user_id, roles=roles)
