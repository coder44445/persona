"""Unit tests for the platform_auth middleware dependency.

Tests run against a minimal FastAPI app with a dummy route so we can exercise
the auth logic over the HTTP wire using FastAPI's TestClient.
"""
from __future__ import annotations

import uuid

import pytest
from fastapi import FastAPI, Depends
from fastapi.testclient import TestClient

from app.core.auth import CurrentUser, platform_auth
from app.core.config import settings


# Minimal test app wired to the real platform_auth dependency
_test_app = FastAPI()

ALICE_ID = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")


@_test_app.get("/whoami")
async def whoami(user: CurrentUser = Depends(platform_auth)) -> dict:
    return {"user_id": str(user.user_id), "roles": user.roles, "is_admin": user.is_admin()}


@pytest.fixture
def auth_client(monkeypatch):
    """Test client with PLATFORM_AUTH_ENABLED=false (MVP mode)."""
    monkeypatch.setattr(settings, "platform_auth_enabled", False)
    monkeypatch.setattr(settings, "service_api_key", "test-secret")
    with TestClient(_test_app, raise_server_exceptions=True) as c:
        yield c



# MVP mode tests


class TestMVPAuth:
    def test_valid_token_injects_user(self, auth_client):
        resp = auth_client.get(
            "/whoami",
            headers={
                "X-Service-Token": "test-secret",
                "X-User-Id": str(ALICE_ID),
                "X-User-Roles": "",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["user_id"] == str(ALICE_ID)
        assert data["roles"] == []
        assert data["is_admin"] is False

    def test_valid_token_with_admin_role(self, auth_client):
        resp = auth_client.get(
            "/whoami",
            headers={
                "X-Service-Token": "test-secret",
                "X-User-Id": str(ALICE_ID),
                "X-User-Roles": "platform_admin",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["is_admin"] is True

    def test_missing_service_token_returns_401(self, auth_client):
        resp = auth_client.get(
            "/whoami",
            headers={"X-User-Id": str(ALICE_ID)},
        )
        assert resp.status_code == 401

    def test_wrong_service_token_returns_401(self, auth_client):
        resp = auth_client.get(
            "/whoami",
            headers={
                "X-Service-Token": "wrong-secret",
                "X-User-Id": str(ALICE_ID),
            },
        )
        assert resp.status_code == 401

    def test_missing_user_id_returns_401(self, auth_client):
        resp = auth_client.get(
            "/whoami",
            headers={"X-Service-Token": "test-secret"},
        )
        assert resp.status_code == 401

    def test_malformed_user_id_returns_401(self, auth_client):
        resp = auth_client.get(
            "/whoami",
            headers={
                "X-Service-Token": "test-secret",
                "X-User-Id": "not-a-uuid",
            },
        )
        assert resp.status_code == 401

    def test_multiple_roles_parsed_correctly(self, auth_client):
        resp = auth_client.get(
            "/whoami",
            headers={
                "X-Service-Token": "test-secret",
                "X-User-Id": str(ALICE_ID),
                "X-User-Roles": "platform_admin, moderator, viewer",
            },
        )
        assert resp.status_code == 200
        roles = resp.json()["roles"]
        assert "platform_admin" in roles
        assert "moderator" in roles
        assert "viewer" in roles
