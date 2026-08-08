"""Integration tests for the /personas HTTP API.

Strategy: the ``PersonaService`` and ``platform_auth`` dependencies are both
overridden so no database or Redis is required.  These tests verify:
  - HTTP status codes
  - Request/response schema correctness
  - Authorization rules (self vs admin vs stranger)
  - Edge cases (empty patch, oversized batch, 404s)
"""
from __future__ import annotations

import uuid
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.auth import CurrentUser, platform_auth
from app.dependencies import get_persona_service
from app.main import app


# Helpers


ALICE_ID = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")
BOB_ID = uuid.UUID("bbbbbbbb-0000-0000-0000-000000000002")
ADMIN_ID = uuid.UUID("cccccccc-0000-0000-0000-000000000003")


def _persona(user_id=ALICE_ID, display_name="Nova", avatar_url=None, bio=None) -> SimpleNamespace:
    return SimpleNamespace(
        user_id=user_id,
        display_name=display_name,
        avatar_url=avatar_url,
        bio=bio,
        created_at=datetime(2025, 1, 1),
        updated_at=datetime(2025, 1, 1),
    )


def _prefs(user_id=ALICE_ID, theme="dark", notifications=None) -> SimpleNamespace:
    return SimpleNamespace(
        user_id=user_id,
        theme=theme,
        notifications=notifications or {},
        updated_at=datetime(2025, 1, 1),
    )


def _auth_as(user_id: uuid.UUID, roles: list[str] | None = None):
    """Return a dependency override that injects the given user."""
    def override():
        return CurrentUser(user_id=user_id, roles=roles or [])
    return override


def _auth_as_admin(admin_id: uuid.UUID = ADMIN_ID):
    def override():
        return CurrentUser(user_id=admin_id, roles=["platform_admin"])
    return override


def _mock_service(**methods) -> MagicMock:
    """Build a mock PersonaService with specified async methods."""
    svc = MagicMock()
    for name, return_value in methods.items():
        if isinstance(return_value, Exception):
            setattr(svc, name, AsyncMock(side_effect=return_value))
        else:
            setattr(svc, name, AsyncMock(return_value=return_value))
    return svc



# POST /personas
class TestCreatePersona:
    def test_create_returns_201(self):
        persona = _persona()
        svc = _mock_service(create_or_get=(persona, True))
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.post("/personas", json={"display_name": "Nova"})

        app.dependency_overrides.clear()
        assert resp.status_code == 201
        assert resp.json()["display_name"] == "Nova"
        assert resp.json()["user_id"] == str(ALICE_ID)

    def test_idempotent_create_returns_200(self):
        persona = _persona()
        svc = _mock_service(create_or_get=(persona, False))
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.post("/personas", json={"display_name": "Nova"})

        app.dependency_overrides.clear()
        assert resp.status_code == 200

    def test_missing_display_name_returns_422(self):
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: MagicMock()

        with TestClient(app) as client:
            resp = client.post("/personas", json={})

        app.dependency_overrides.clear()
        assert resp.status_code == 422

    def test_unauthenticated_returns_401(self):
        with TestClient(app) as client:
            resp = client.post("/personas", json={"display_name": "Nova"})
        assert resp.status_code == 401



# GET /personas/batch
class TestBatchPersonas:
    def test_batch_returns_all_found(self):
        personas = [_persona(ALICE_ID, "Nova"), _persona(BOB_ID, "Rex")]
        svc = _mock_service(get_batch=personas)
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.get(f"/personas/batch?ids={ALICE_ID},{BOB_ID}")

        app.dependency_overrides.clear()
        assert resp.status_code == 200
        names = {p["display_name"] for p in resp.json()["personas"]}
        assert names == {"Nova", "Rex"}

    def test_oversized_batch_returns_400(self):
        svc = _mock_service(
            get_batch=HTTPException(status_code=400, detail="Batch size exceeds maximum")
        )
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        ids = ",".join(str(uuid.uuid4()) for _ in range(101))
        with TestClient(app) as client:
            resp = client.get(f"/personas/batch?ids={ids}")

        app.dependency_overrides.clear()
        assert resp.status_code == 400

    def test_malformed_uuid_in_batch_returns_422(self):
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: MagicMock()

        with TestClient(app) as client:
            resp = client.get("/personas/batch?ids=not-a-uuid")

        app.dependency_overrides.clear()
        assert resp.status_code == 422



# GET /personas/{user_id}
class TestGetPersona:
    def test_get_existing_persona_200(self):
        svc = _mock_service(get_public=_persona())
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.get(f"/personas/{ALICE_ID}")

        app.dependency_overrides.clear()
        assert resp.status_code == 200
        assert resp.json()["display_name"] == "Nova"

    def test_get_unknown_persona_404(self):
        svc = _mock_service(
            get_public=HTTPException(status_code=404, detail="not found")
        )
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.get(f"/personas/{BOB_ID}")

        app.dependency_overrides.clear()
        assert resp.status_code == 404



# PATCH /personas/{user_id}
class TestUpdatePersona:
    def test_self_update_succeeds(self):
        updated = _persona(display_name="NovaX")
        svc = _mock_service(update=updated)
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.patch(
                f"/personas/{ALICE_ID}", json={"display_name": "NovaX"}
            )

        app.dependency_overrides.clear()
        assert resp.status_code == 200
        assert resp.json()["display_name"] == "NovaX"

    def test_admin_can_update_other(self):
        updated = _persona(BOB_ID, "RexUpdated")
        svc = _mock_service(update=updated)
        app.dependency_overrides[platform_auth] = _auth_as_admin()
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.patch(
                f"/personas/{BOB_ID}", json={"display_name": "RexUpdated"}
            )

        app.dependency_overrides.clear()
        assert resp.status_code == 200

    def test_stranger_update_returns_403(self):
        app.dependency_overrides[platform_auth] = _auth_as(BOB_ID)
        app.dependency_overrides[get_persona_service] = lambda: MagicMock()

        with TestClient(app) as client:
            resp = client.patch(
                f"/personas/{ALICE_ID}", json={"display_name": "Hacked"}
            )

        app.dependency_overrides.clear()
        assert resp.status_code == 403

    def test_empty_patch_fetches_current_state(self):
        """PATCH with no fields in body should not fail — returns current persona."""
        svc = _mock_service(get_public=_persona())
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.patch(f"/personas/{ALICE_ID}", json={})

        app.dependency_overrides.clear()
        assert resp.status_code == 200



# DELETE /personas/{user_id}
class TestDeletePersona:
    def test_self_delete_returns_204(self):
        svc = _mock_service(delete=None)
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.delete(f"/personas/{ALICE_ID}")

        app.dependency_overrides.clear()
        assert resp.status_code == 204

    def test_stranger_delete_returns_403(self):
        app.dependency_overrides[platform_auth] = _auth_as(BOB_ID)
        app.dependency_overrides[get_persona_service] = lambda: MagicMock()

        with TestClient(app) as client:
            resp = client.delete(f"/personas/{ALICE_ID}")

        app.dependency_overrides.clear()
        assert resp.status_code == 403

    def test_delete_nonexistent_returns_404(self):
        svc = _mock_service(
            delete=HTTPException(status_code=404, detail="not found")
        )
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.delete(f"/personas/{ALICE_ID}")

        app.dependency_overrides.clear()
        assert resp.status_code == 404



# GET /personas/{user_id}/preferences
class TestGetPreferences:
    def test_self_can_read_preferences(self):
        svc = _mock_service(get_preferences=_prefs())
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.get(f"/personas/{ALICE_ID}/preferences")

        app.dependency_overrides.clear()
        assert resp.status_code == 200
        assert resp.json()["theme"] == "dark"

    def test_admin_cannot_read_others_preferences(self):
        """Even admins are forbidden from reading another user's preferences."""
        app.dependency_overrides[platform_auth] = _auth_as_admin()
        app.dependency_overrides[get_persona_service] = lambda: MagicMock()

        with TestClient(app) as client:
            resp = client.get(f"/personas/{ALICE_ID}/preferences")

        app.dependency_overrides.clear()
        assert resp.status_code == 403

    def test_other_user_cannot_read_preferences(self):
        app.dependency_overrides[platform_auth] = _auth_as(BOB_ID)
        app.dependency_overrides[get_persona_service] = lambda: MagicMock()

        with TestClient(app) as client:
            resp = client.get(f"/personas/{ALICE_ID}/preferences")

        app.dependency_overrides.clear()
        assert resp.status_code == 403



# PATCH /personas/{user_id}/preferences
class TestUpdatePreferences:
    def test_self_can_update_preferences(self):
        updated_prefs = _prefs(theme="light")
        svc = _mock_service(update_preferences=updated_prefs)
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.patch(
                f"/personas/{ALICE_ID}/preferences", json={"theme": "light"}
            )

        app.dependency_overrides.clear()
        assert resp.status_code == 200
        assert resp.json()["theme"] == "light"

    def test_other_user_cannot_update_preferences(self):
        app.dependency_overrides[platform_auth] = _auth_as(BOB_ID)
        app.dependency_overrides[get_persona_service] = lambda: MagicMock()

        with TestClient(app) as client:
            resp = client.patch(
                f"/personas/{ALICE_ID}/preferences", json={"theme": "light"}
            )

        app.dependency_overrides.clear()
        assert resp.status_code == 403



# GET /personas/search  (Phase 2)
class TestSearchPersonas:
    def test_search_returns_matching_personas(self):
        results = [_persona(ALICE_ID, "Nova"), _persona(BOB_ID, "Novak")]
        svc = _mock_service(search_by_name=results)
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.get("/personas/search?q=Nov")

        app.dependency_overrides.clear()
        assert resp.status_code == 200
        names = {p["display_name"] for p in resp.json()["personas"]}
        assert names == {"Nova", "Novak"}

    def test_search_empty_query_returns_422(self):
        """q must be at least 1 character — enforced by Pydantic Query constraint."""
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: MagicMock()

        with TestClient(app) as client:
            resp = client.get("/personas/search?q=")

        app.dependency_overrides.clear()
        assert resp.status_code == 422

    def test_search_no_query_param_returns_422(self):
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: MagicMock()

        with TestClient(app) as client:
            resp = client.get("/personas/search")

        app.dependency_overrides.clear()
        assert resp.status_code == 422

    def test_search_unauthenticated_returns_401(self):
        with TestClient(app) as client:
            resp = client.get("/personas/search?q=Nova")
        assert resp.status_code == 401

    def test_search_empty_result_returns_empty_list(self):
        svc = _mock_service(search_by_name=[])
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.get("/personas/search?q=zzznomatch")

        app.dependency_overrides.clear()
        assert resp.status_code == 200
        assert resp.json()["personas"] == []

    def test_search_pagination_params_accepted(self):
        svc = _mock_service(search_by_name=[])
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc

        with TestClient(app) as client:
            resp = client.get("/personas/search?q=Nova&limit=5&offset=10")

        app.dependency_overrides.clear()
        assert resp.status_code == 200
        # Verify the service was called with pagination params
        svc.search_by_name.assert_awaited_once_with(query="Nova", limit=5, offset=10)



# Cache integration (Phase 2) — verifies cache dependency is injectable
class TestCacheIntegration:
    def test_get_persona_uses_cache_hit(self):
        """When cache returns data the service should NOT be called."""
        from app.cache.persona_cache import PersonaCache
        from app.dependencies import get_persona_cache
        from unittest.mock import AsyncMock, MagicMock

        # Build a mock cache that returns a valid persona JSON
        mock_cache = MagicMock(spec=PersonaCache)
        mock_cache.get_raw = AsyncMock(
            return_value=(
                f'{{"user_id":"{ALICE_ID}","display_name":"CachedNova",'
                f'"avatar_url":null,"bio":null}}'
            )
        )
        mock_cache.set_raw = AsyncMock()

        svc = MagicMock()  # service should NOT be called
        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc
        app.dependency_overrides[get_persona_cache] = lambda: mock_cache

        with TestClient(app) as client:
            resp = client.get(f"/personas/{ALICE_ID}")

        app.dependency_overrides.clear()
        assert resp.status_code == 200
        assert resp.json()["display_name"] == "CachedNova"
        svc.get_public.assert_not_called()

    def test_patch_persona_invalidates_cache(self):
        """PATCH should call cache.invalidate after updating the persona."""
        from app.cache.persona_cache import PersonaCache
        from app.dependencies import get_persona_cache
        from unittest.mock import AsyncMock, MagicMock

        updated = _persona(ALICE_ID, "NovaX")
        svc = _mock_service(update=updated)

        mock_cache = MagicMock(spec=PersonaCache)
        mock_cache.invalidate = AsyncMock()

        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc
        app.dependency_overrides[get_persona_cache] = lambda: mock_cache

        with TestClient(app) as client:
            client.patch(f"/personas/{ALICE_ID}", json={"display_name": "NovaX"})

        app.dependency_overrides.clear()
        mock_cache.invalidate.assert_awaited_once_with(ALICE_ID)

    def test_delete_persona_invalidates_cache(self):
        """DELETE should call cache.invalidate after removing the persona."""
        from app.cache.persona_cache import PersonaCache
        from app.dependencies import get_persona_cache
        from unittest.mock import AsyncMock, MagicMock

        svc = _mock_service(delete=None)

        mock_cache = MagicMock(spec=PersonaCache)
        mock_cache.invalidate = AsyncMock()

        app.dependency_overrides[platform_auth] = _auth_as(ALICE_ID)
        app.dependency_overrides[get_persona_service] = lambda: svc
        app.dependency_overrides[get_persona_cache] = lambda: mock_cache

        with TestClient(app) as client:
            client.delete(f"/personas/{ALICE_ID}")

        app.dependency_overrides.clear()
        mock_cache.invalidate.assert_awaited_once_with(ALICE_ID)

