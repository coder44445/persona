"""Shared test fixtures for the Persona Service test suite.

Strategy
-
* No real database or Redis required — unit and integration tests mock the
  service layer and/or repositories so they run fast and without Docker.
* The ``test_app`` fixture creates a minimal FastAPI app that overrides
  ``get_persona_service`` and ``platform_auth`` so each test suite can
  inject whatever behaviour it needs.
"""
from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.auth import CurrentUser
from app.main import app




# Reusable IDs

ALICE_ID = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")
BOB_ID = uuid.UUID("bbbbbbbb-0000-0000-0000-000000000002")
ADMIN_ID = uuid.UUID("cccccccc-0000-0000-0000-000000000003")


def make_current_user(user_id: uuid.UUID, roles: list[str] | None = None) -> CurrentUser:
    return CurrentUser(user_id=user_id, roles=roles or [])


def make_admin_user(user_id: uuid.UUID = ADMIN_ID) -> CurrentUser:
    return CurrentUser(user_id=user_id, roles=["platform_admin"])



# Sync test client (no async needed for HTTP-level tests)


@pytest.fixture
def client():
    """Plain test client — auth and service are NOT overridden here.
    Individual test modules add their own overrides."""
    with TestClient(app) as c:
        yield c
