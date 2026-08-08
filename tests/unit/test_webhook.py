"""Unit tests for the /webhooks/identity endpoint.

No real database or Redis needed — service is overridden via dependency_overrides.
HMAC signatures are computed in the tests using the configured test secret.
"""
from __future__ import annotations

import hashlib
import hmac
import json
import uuid
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from app.core.config import settings
from app.dependencies import get_persona_service
from app.main import app

TEST_SECRET = "test-webhook-secret"
ALICE_ID = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")


def _sign(body: bytes, secret: str = TEST_SECRET) -> str:
    """Compute HMAC-SHA256 signature in the sha256=<hex> format."""
    digest = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _make_persona(user_id=ALICE_ID, display_name="Nova") -> SimpleNamespace:
    return SimpleNamespace(
        user_id=user_id,
        display_name=display_name,
        avatar_url=None,
        bio=None,
        created_at=datetime(2025, 1, 1),
        updated_at=datetime(2025, 1, 1),
    )


def _mock_service(persona=None) -> MagicMock:
    persona = persona or _make_persona()
    svc = MagicMock()
    svc.create_or_get = AsyncMock(return_value=(persona, True))
    return svc


@pytest.fixture(autouse=True)
def patch_webhook_secret(monkeypatch):
    monkeypatch.setattr(settings, "webhook_secret", TEST_SECRET)
    monkeypatch.setattr(settings, "webhook_secret_previous", "")



# Valid signature tests


class TestValidWebhook:
    def test_user_registered_creates_persona(self):
        svc = _mock_service()
        app.dependency_overrides[get_persona_service] = lambda: svc

        payload = json.dumps({
            "event": "user.registered",
            "user_id": str(ALICE_ID),
            "display_name": "Nova",
        }).encode()

        with TestClient(app) as client:
            resp = client.post(
                "/webhooks/identity",
                content=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Webhook-Signature": _sign(payload),
                },
            )

        app.dependency_overrides.clear()
        assert resp.status_code == 200
        assert resp.json()["received"] is True
        svc.create_or_get.assert_awaited_once()

    def test_idempotent_replay_accepted(self):
        """Replaying the same webhook should succeed (create_or_get is idempotent)."""
        svc = _mock_service()
        svc.create_or_get = AsyncMock(return_value=(_make_persona(), False))
        app.dependency_overrides[get_persona_service] = lambda: svc

        payload = json.dumps({
            "event": "user.registered",
            "user_id": str(ALICE_ID),
            "display_name": "Nova",
        }).encode()

        with TestClient(app) as client:
            resp = client.post(
                "/webhooks/identity",
                content=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Webhook-Signature": _sign(payload),
                },
            )

        app.dependency_overrides.clear()
        assert resp.status_code == 200

    def test_unknown_event_silently_accepted(self):
        """Unknown events return 200 but do NOT call create_or_get."""
        svc = _mock_service()
        app.dependency_overrides[get_persona_service] = lambda: svc

        payload = json.dumps({
            "event": "user.email_verified",
            "user_id": str(ALICE_ID),
        }).encode()

        with TestClient(app) as client:
            resp = client.post(
                "/webhooks/identity",
                content=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Webhook-Signature": _sign(payload),
                },
            )

        app.dependency_overrides.clear()
        assert resp.status_code == 200
        svc.create_or_get.assert_not_awaited()

    def test_missing_display_name_falls_back_to_generated(self):
        """When Identity sends no display_name, a generated one is used."""
        svc = _mock_service()
        app.dependency_overrides[get_persona_service] = lambda: svc

        payload = json.dumps({
            "event": "user.registered",
            "user_id": str(ALICE_ID),
            # display_name intentionally absent
        }).encode()

        with TestClient(app) as client:
            client.post(
                "/webhooks/identity",
                content=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Webhook-Signature": _sign(payload),
                },
            )

        app.dependency_overrides.clear()
        # Verify the display_name passed to create_or_get starts with "user_"
        call_kwargs = svc.create_or_get.call_args.kwargs
        assert call_kwargs["display_name"].startswith("user_")



# Signature validation tests


class TestWebhookSignature:
    def test_missing_signature_returns_401(self):
        payload = json.dumps({"event": "user.registered", "user_id": str(ALICE_ID)}).encode()
        with TestClient(app) as client:
            resp = client.post(
                "/webhooks/identity",
                content=payload,
                headers={"Content-Type": "application/json"},
            )
        assert resp.status_code == 401

    def test_wrong_signature_returns_401(self):
        payload = json.dumps({"event": "user.registered", "user_id": str(ALICE_ID)}).encode()
        with TestClient(app) as client:
            resp = client.post(
                "/webhooks/identity",
                content=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Webhook-Signature": "sha256=deadbeef",
                },
            )
        assert resp.status_code == 401

    def test_tampered_body_returns_401(self):
        """Signing one payload but sending another is caught."""
        signed_payload = json.dumps({"event": "user.registered", "user_id": str(ALICE_ID)}).encode()
        tampered_payload = json.dumps({"event": "user.registered", "user_id": str(uuid.uuid4())}).encode()

        with TestClient(app) as client:
            resp = client.post(
                "/webhooks/identity",
                content=tampered_payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Webhook-Signature": _sign(signed_payload),
                },
            )
        assert resp.status_code == 401

    def test_previous_secret_accepted_during_rotation(self, monkeypatch):
        """Previous secret is valid during the rotation window."""
        old_secret = "old-webhook-secret"
        monkeypatch.setattr(settings, "webhook_secret_previous", old_secret)

        svc = _mock_service()
        app.dependency_overrides[get_persona_service] = lambda: svc

        payload = json.dumps({"event": "user.registered", "user_id": str(ALICE_ID), "display_name": "Nova"}).encode()

        with TestClient(app) as client:
            resp = client.post(
                "/webhooks/identity",
                content=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Webhook-Signature": _sign(payload, secret=old_secret),
                },
            )

        app.dependency_overrides.clear()
        assert resp.status_code == 200

    def test_invalid_json_body_returns_422(self):
        payload = b"not valid json"
        with TestClient(app) as client:
            resp = client.post(
                "/webhooks/identity",
                content=payload,
                headers={
                    "Content-Type": "application/json",
                    "X-Webhook-Signature": _sign(payload),
                },
            )
        assert resp.status_code == 422
