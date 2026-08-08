from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from app.cache.persona_cache import PersonaCache
from app.core.auth import CurrentUser, platform_auth
from app.dependencies import get_persona_cache, get_persona_service
from app.services.persona_service import PersonaService

router = APIRouter(prefix="/personas", tags=["Personas"])



# Request / Response schemas

class PersonaCreate(BaseModel):
    """Fields supplied when creating a persona for the authenticated caller."""

    display_name: str = Field(..., min_length=1, max_length=64)
    avatar_url: str | None = Field(default=None, max_length=2048)
    bio: str | None = Field(default=None, max_length=500)


class PersonaPublic(BaseModel):
    """Public persona fields — safe to return to any authenticated caller."""

    user_id: uuid.UUID
    display_name: str
    avatar_url: str | None
    bio: str | None

    model_config = {"from_attributes": True}


class PersonaPatch(BaseModel):
    """Partial update — only the supplied fields are changed."""

    display_name: str | None = Field(default=None, min_length=1, max_length=64)
    avatar_url: str | None = Field(default=None, max_length=2048)
    bio: str | None = Field(default=None, max_length=500)


class PreferencesPublic(BaseModel):
    """Private preferences — only returned to the owning user."""

    theme: str
    notifications: dict

    model_config = {"from_attributes": True}


class PreferencesPatch(BaseModel):
    theme: str | None = None
    notifications: dict | None = None


class BatchResponse(BaseModel):
    personas: list[PersonaPublic]



# Helpers
def _require_self_or_admin(
    path_user_id: uuid.UUID, current_user: CurrentUser, action: str = "modify"
) -> None:
    """Raise 403 unless the caller is the persona owner or a platform_admin."""
    if current_user.user_id != path_user_id and not current_user.is_admin():
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You do not have permission to {action} this persona.",
        )


def _require_self(path_user_id: uuid.UUID, current_user: CurrentUser) -> None:
    """Raise 403 unless the caller is the persona owner (admin cannot read other's prefs)."""
    if current_user.user_id != path_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only access your own preferences.",
        )


def _actor_label(path_user_id: uuid.UUID, current_user: CurrentUser) -> str:
    """Return the actor string written to the audit log."""
    if current_user.user_id == path_user_id:
        return "self"
    return f"admin:{current_user.user_id}"



# Endpoints
# NOTE: Fixed-path routes (/batch, /search) MUST be declared before the
#       parameterised /{user_id} route, otherwise FastAPI will try to parse
#       the literal words "batch" and "search" as UUID path parameters.



@router.post("", status_code=status.HTTP_201_CREATED, response_model=PersonaPublic)
async def create_persona(
    body: PersonaCreate,
    response: Response,
    current_user: Annotated[CurrentUser, Depends(platform_auth)],
    service: Annotated[PersonaService, Depends(get_persona_service)],
) -> PersonaPublic:
    """Create a persona for the authenticated caller.

    Idempotent — if a persona already exists for this ``user_id``, the existing
    record is returned with HTTP 200 instead of 201.  Safe to call on every
    app boot or registration without coordinating with other services
    (lazy provisioning — spec Option B).
    """
    persona, created = await service.create_or_get(
        user_id=current_user.user_id,
        display_name=body.display_name,
        avatar_url=body.avatar_url,
        bio=body.bio,
    )
    if not created:
        response.status_code = status.HTTP_200_OK
    return PersonaPublic.model_validate(persona)


@router.get("/batch", response_model=BatchResponse)
async def get_batch_personas(
    ids: Annotated[str, Query(description="Comma-separated list of user_id UUIDs")],
    current_user: Annotated[CurrentUser, Depends(platform_auth)],
    service: Annotated[PersonaService, Depends(get_persona_service)],
) -> BatchResponse:
    """Bulk-fetch personas by user_id — avoids N+1 calls on leaderboards / member lists.

    Returns only personas that exist; missing IDs are silently omitted.
    Cap: ``BATCH_MAX_IDS`` (default 100).  Returns 400 if exceeded.
    """
    raw_ids = [part.strip() for part in ids.split(",") if part.strip()]
    try:
        user_ids = [uuid.UUID(raw) for raw in raw_ids]
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="All values in 'ids' must be valid UUIDs.",
        )

    personas = await service.get_batch(user_ids)
    return BatchResponse(personas=[PersonaPublic.model_validate(p) for p in personas])


@router.get("/search", response_model=BatchResponse)
async def search_personas(
    current_user: Annotated[CurrentUser, Depends(platform_auth)],
    service: Annotated[PersonaService, Depends(get_persona_service)],
    q: Annotated[str, Query(min_length=1, max_length=100, description="Search term")],
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> BatchResponse:
    """Case-insensitive substring search on display_name.

    Uses the GIN trigram index (pg_trgm) — handles ``%query%`` patterns efficiently.
    Display names are public so any valid token can search.  Results are ordered
    alphabetically and paginated via ``limit`` / ``offset``.

    Example: ``GET /personas/search?q=Nova&limit=10``
    """
    personas = await service.search_by_name(query=q, limit=limit, offset=offset)
    return BatchResponse(personas=[PersonaPublic.model_validate(p) for p in personas])


@router.get("/{user_id}", response_model=PersonaPublic)
async def get_persona(
    user_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(platform_auth)],
    service: Annotated[PersonaService, Depends(get_persona_service)],
    cache: Annotated[PersonaCache, Depends(get_persona_cache)],
) -> PersonaPublic:
    """Fetch a single persona's public fields.

    Checks the Redis cache first (60 s TTL by default).  On a miss, queries the DB
    and populates the cache.  Returns 404 if not yet provisioned.
    """
    # - cache hit -
    raw = await cache.get_raw(user_id)
    if raw is not None:
        return PersonaPublic.model_validate_json(raw)

    # - cache miss: query DB, populate cache -
    persona = await service.get_public(user_id)
    result = PersonaPublic.model_validate(persona)
    await cache.set_raw(user_id, result.model_dump_json())
    return result


@router.patch("/{user_id}", response_model=PersonaPublic)
async def update_persona(
    user_id: uuid.UUID,
    body: PersonaPatch,
    current_user: Annotated[CurrentUser, Depends(platform_auth)],
    service: Annotated[PersonaService, Depends(get_persona_service)],
    cache: Annotated[PersonaCache, Depends(get_persona_cache)],
) -> PersonaPublic:
    """Update display_name, avatar_url, and/or bio.

    Only the persona owner or a ``platform_admin`` may call this.
    Every changed field is written to the audit log.
    Cache is invalidated immediately so subsequent reads reflect the change.
    """
    _require_self_or_admin(user_id, current_user, action="update")

    patch = body.model_dump(exclude_unset=True)
    if not patch:
        # Nothing to do — fetch and return the current state.
        persona = await service.get_public(user_id)
        return PersonaPublic.model_validate(persona)

    actor = _actor_label(user_id, current_user)
    persona = await service.update(user_id=user_id, actor=actor, patch=patch)
    result = PersonaPublic.model_validate(persona)

    # Invalidate stale cache entry so the next read goes to the DB.
    await cache.invalidate(user_id)
    return result


@router.delete("/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_persona(
    user_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(platform_auth)],
    service: Annotated[PersonaService, Depends(get_persona_service)],
    cache: Annotated[PersonaCache, Depends(get_persona_cache)],
) -> None:
    """Hard-delete a persona and its preferences.

    Only the persona owner or a ``platform_admin`` may call this.
    Intended for explicit account deletion / GDPR right-to-be-forgotten flows.
    Cache entry is invalidated immediately.
    """
    _require_self_or_admin(user_id, current_user, action="delete")
    await service.delete(user_id)
    await cache.invalidate(user_id)


@router.get("/{user_id}/preferences", response_model=PreferencesPublic)
async def get_preferences(
    user_id: uuid.UUID,
    current_user: Annotated[CurrentUser, Depends(platform_auth)],
    service: Annotated[PersonaService, Depends(get_persona_service)],
) -> PreferencesPublic:
    """Fetch the caller's private preferences.  Self-only — even admins cannot read others'."""
    _require_self(user_id, current_user)
    prefs = await service.get_preferences(user_id)
    return PreferencesPublic.model_validate(prefs)


@router.patch("/{user_id}/preferences", response_model=PreferencesPublic)
async def update_preferences(
    user_id: uuid.UUID,
    body: PreferencesPatch,
    current_user: Annotated[CurrentUser, Depends(platform_auth)],
    service: Annotated[PersonaService, Depends(get_persona_service)],
) -> PreferencesPublic:
    """Update theme and/or notification settings.  Self-only."""
    _require_self(user_id, current_user)

    patch = body.model_dump(exclude_unset=True)
    prefs = await service.update_preferences(user_id=user_id, patch=patch)
    return PreferencesPublic.model_validate(prefs)
