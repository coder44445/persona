from __future__ import annotations

from fastapi import Request

from app.cache.persona_cache import PersonaCache, make_persona_cache
from app.services.persona_service import PersonaService


def get_persona_service(request: Request) -> PersonaService:
    """FastAPI dependency — returns a PersonaService backed by the live session factory.

    Override this in tests via::

        app.dependency_overrides[get_persona_service] = lambda: MockPersonaService()
    """
    return PersonaService(session_factory=request.app.state.resources.session_factory)


def get_persona_cache(request: Request) -> PersonaCache:
    """FastAPI dependency — returns a PersonaCache backed by the live Redis client.

    Degrades silently: if Redis is unavailable, all cache operations are no-ops and
    requests fall through to the database.  Override in tests via::

        app.dependency_overrides[get_persona_cache] = lambda: NoopPersonaCache()
    """
    return make_persona_cache(redis=request.app.state.resources.redis)
