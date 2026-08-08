"""Unit tests for PersonaService business logic.

All repository / UoW interactions are mocked — no database required.
"""
from __future__ import annotations

import uuid
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.services.persona_service import PersonaService



# Fixtures


USER_ID = uuid.UUID("aaaaaaaa-0000-0000-0000-000000000001")
OTHER_ID = uuid.UUID("bbbbbbbb-0000-0000-0000-000000000002")


def _make_persona(**kwargs) -> SimpleNamespace:
    """Return a plain namespace that mimics a Persona ORM row.

    Using SimpleNamespace avoids triggering SQLAlchemy's ORM instrumentation
    (which requires a real DB session when using Persona.__new__ in Python 3.14+).
    """
    defaults = dict(
        user_id=USER_ID,
        display_name="Nova",
        avatar_url=None,
        bio=None,
        created_at=datetime(2025, 1, 1),
        updated_at=datetime(2025, 1, 1),
    )
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _make_prefs(**kwargs) -> SimpleNamespace:
    defaults = dict(
        user_id=USER_ID,
        theme="system",
        notifications={},
        updated_at=datetime(2025, 1, 1),
    )
    defaults.update(kwargs)
    return SimpleNamespace(**defaults)


def _make_service(uow_mock) -> PersonaService:
    """Return a PersonaService with a mocked session_factory that yields uow_mock."""
    session_factory = MagicMock()
    svc = PersonaService(session_factory=session_factory)
    # Patch UnitOfWork to return our mock as async context manager
    uow_mock.__aenter__ = AsyncMock(return_value=uow_mock)
    uow_mock.__aexit__ = AsyncMock(return_value=False)
    return svc, uow_mock



# create_or_get


@pytest.mark.asyncio
async def test_create_returns_created_true():
    """First call creates a persona and returns created=True."""
    uow = MagicMock()
    uow.personas = MagicMock()
    uow.personas.get = AsyncMock(return_value=None)
    uow.personas.create = AsyncMock()
    uow.__aenter__ = AsyncMock(return_value=uow)
    uow.__aexit__ = AsyncMock(return_value=False)

    svc = PersonaService(session_factory=MagicMock())
    with patch("app.services.persona_service.UnitOfWork", return_value=uow):
        persona, created = await svc.create_or_get(
            user_id=USER_ID, display_name="Nova"
        )

    assert created is True
    uow.personas.create.assert_awaited_once()


@pytest.mark.asyncio
async def test_create_idempotent_returns_created_false():
    """Second call with the same user_id returns existing persona and created=False."""
    existing = _make_persona()
    uow = MagicMock()
    uow.personas = MagicMock()
    uow.personas.get = AsyncMock(return_value=existing)
    uow.__aenter__ = AsyncMock(return_value=uow)
    uow.__aexit__ = AsyncMock(return_value=False)

    svc = PersonaService(session_factory=MagicMock())
    with patch("app.services.persona_service.UnitOfWork", return_value=uow):
        persona, created = await svc.create_or_get(
            user_id=USER_ID, display_name="Nova"
        )

    assert created is False
    assert persona is existing
    uow.personas.create.assert_not_called() if hasattr(uow.personas, "create") else None



# update — audit log


@pytest.mark.asyncio
async def test_update_writes_audit_log_per_changed_field():
    """Each changed field produces exactly one audit log entry."""
    original = _make_persona(display_name="Nova", bio=None)
    uow = MagicMock()
    uow.personas = MagicMock()
    uow.personas.get = AsyncMock(return_value=original)
    uow.personas.save = AsyncMock()
    uow.audit = MagicMock()
    uow.audit.append = AsyncMock()
    uow.__aenter__ = AsyncMock(return_value=uow)
    uow.__aexit__ = AsyncMock(return_value=False)

    svc = PersonaService(session_factory=MagicMock())
    with patch("app.services.persona_service.UnitOfWork", return_value=uow):
        await svc.update(
            user_id=USER_ID,
            actor="self",
            patch={"display_name": "NovaX", "bio": "New bio"},
        )

    assert uow.audit.append.await_count == 2, (
        "Expected 2 audit log entries — one per changed field"
    )


@pytest.mark.asyncio
async def test_update_no_audit_for_unchanged_fields():
    """Fields where old == new do NOT produce an audit log entry."""
    original = _make_persona(display_name="Nova")
    uow = MagicMock()
    uow.personas = MagicMock()
    uow.personas.get = AsyncMock(return_value=original)
    uow.personas.save = AsyncMock()
    uow.audit = MagicMock()
    uow.audit.append = AsyncMock()
    uow.__aenter__ = AsyncMock(return_value=uow)
    uow.__aexit__ = AsyncMock(return_value=False)

    svc = PersonaService(session_factory=MagicMock())
    with patch("app.services.persona_service.UnitOfWork", return_value=uow):
        # Same value — nothing changed
        await svc.update(user_id=USER_ID, actor="self", patch={"display_name": "Nova"})

    uow.audit.append.assert_not_awaited()



# get_batch — size limit


@pytest.mark.asyncio
async def test_batch_size_limit_raises_400():
    """Requesting more IDs than BATCH_MAX_IDS raises HTTPException 400."""
    from fastapi import HTTPException

    svc = PersonaService(session_factory=MagicMock())
    oversized_ids = [uuid.uuid4() for _ in range(101)]

    with patch("app.services.persona_service.settings") as mock_settings:
        mock_settings.batch_max_ids = 100
        with pytest.raises(HTTPException) as exc_info:
            await svc.get_batch(oversized_ids)

    assert exc_info.value.status_code == 400


@pytest.mark.asyncio
async def test_batch_at_limit_succeeds():
    """Exactly BATCH_MAX_IDS entries should not raise."""
    uow = MagicMock()
    uow.personas = MagicMock()
    uow.personas.get_batch = AsyncMock(return_value=[])
    uow.__aenter__ = AsyncMock(return_value=uow)
    uow.__aexit__ = AsyncMock(return_value=False)

    svc = PersonaService(session_factory=MagicMock())
    exactly_100 = [uuid.uuid4() for _ in range(100)]

    with patch("app.services.persona_service.UnitOfWork", return_value=uow), \
         patch("app.services.persona_service.settings") as mock_settings:
        mock_settings.batch_max_ids = 100
        result = await svc.get_batch(exactly_100)

    assert result == []



# get_public — 404 propagation


@pytest.mark.asyncio
async def test_get_public_raises_404_if_missing():
    from fastapi import HTTPException

    uow = MagicMock()
    uow.personas = MagicMock()
    uow.personas.get = AsyncMock(return_value=None)
    uow.__aenter__ = AsyncMock(return_value=uow)
    uow.__aexit__ = AsyncMock(return_value=False)

    svc = PersonaService(session_factory=MagicMock())
    with patch("app.services.persona_service.UnitOfWork", return_value=uow):
        with pytest.raises(HTTPException) as exc_info:
            await svc.get_public(USER_ID)

    assert exc_info.value.status_code == 404



# get_preferences — creates defaults if absent


@pytest.mark.asyncio
async def test_get_preferences_creates_defaults_if_absent():
    from types import SimpleNamespace

    persona = _make_persona()
    # Return a SimpleNamespace from the prefs constructor so the service can
    # set/read attributes without triggering SQLAlchemy instrumentation.
    fake_prefs = SimpleNamespace(user_id=USER_ID, theme="system", notifications={})

    uow = MagicMock()
    uow.personas = MagicMock()
    uow.personas.get = AsyncMock(return_value=persona)
    uow.preferences = MagicMock()
    uow.preferences.get = AsyncMock(return_value=None)
    uow.preferences.upsert = AsyncMock()
    uow.__aenter__ = AsyncMock(return_value=uow)
    uow.__aexit__ = AsyncMock(return_value=False)

    svc = PersonaService(session_factory=MagicMock())
    with patch("app.services.persona_service.UnitOfWork", return_value=uow), \
         patch("app.services.persona_service.PersonaPreferences", return_value=fake_prefs):
        prefs = await svc.get_preferences(USER_ID)

    uow.preferences.upsert.assert_awaited_once()
    assert prefs.theme == "system"
    assert prefs.notifications == {}

