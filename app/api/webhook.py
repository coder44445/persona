from __future__ import annotations

import hashlib
import hmac
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from pydantic import BaseModel

from app.core.config import settings
from app.core.logging import logger
from app.dependencies import get_persona_service
from app.services.persona_service import PersonaService

router = APIRouter(prefix="/webhooks", tags=["Webhooks"])



# Payload schema

class IdentityWebhookPayload(BaseModel):
    """Payload sent by Identity after a user registration event.

    Unknown fields are silently ignored (``extra="ignore"``) so this endpoint
    stays forward-compatible with new event fields Identity might add later.
    """

    model_config = {"extra": "ignore"}

    event: str
    user_id: uuid.UUID
    display_name: str = ""
    avatar_url: str | None = None



# HMAC verification
_SIG_PREFIX = "sha256="


def _verify_hmac(body: bytes, signature_header: str, secret: str) -> bool:
    """Return True if ``signature_header`` is a valid HMAC-SHA256 signature of ``body``.

    Signature format (GitHub/Stripe convention): ``sha256=<hex_digest>``
    Uses ``hmac.compare_digest`` to prevent timing attacks.
    """
    if not secret or not signature_header.startswith(_SIG_PREFIX):
        return False
    expected = hmac.new(
        secret.encode(), body, hashlib.sha256
    ).hexdigest()
    provided = signature_header[len(_SIG_PREFIX):]
    return hmac.compare_digest(expected, provided)


def _check_signature(body: bytes, signature_header: str) -> None:
    """Raise 401 if the request body signature cannot be verified.

    Accepts both the current secret and the previous secret (rotation window)
    so Identity can rotate ``WEBHOOK_SECRET`` without downtime.
    """
    current_ok = _verify_hmac(body, signature_header, settings.webhook_secret)
    previous_ok = (
        bool(settings.webhook_secret_previous)
        and _verify_hmac(body, signature_header, settings.webhook_secret_previous)
    )

    if not (current_ok or previous_ok):
        logger.warning(
            "webhook_signature_invalid",
            signature_provided=bool(signature_header),
            has_current_secret=bool(settings.webhook_secret),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or missing webhook signature",
        )



# Endpoint
@router.post("/identity", status_code=status.HTTP_200_OK)
async def identity_webhook(
    request: Request,
    service: Annotated[PersonaService, Depends(get_persona_service)],
) -> dict:
    """Receive lifecycle events from the Identity Service.

    **Authentication:** HMAC-SHA256 signature in the ``X-Webhook-Signature`` header
    (value: ``sha256=<hex_digest>`` of the raw request body).  Both current and previous
    ``WEBHOOK_SECRET`` values are accepted to support zero-downtime key rotation.

    **Handled events:**

    * ``user.registered`` — creates a persona if one doesn't exist yet (idempotent).
      This implements spec event-driven provisioning.

    All other event types are silently accepted (HTTP 200) but ignored — this keeps
    the endpoint forward-compatible as Identity adds new event types.

    **Replay safety:** ``create_or_get`` is fully idempotent, so replays are safe.
    """
    body = await request.body()
    sig_header = request.headers.get("X-Webhook-Signature", "")

    _check_signature(body, sig_header)

    try:
        payload = IdentityWebhookPayload.model_validate_json(body)
    except Exception:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="Webhook payload could not be parsed as JSON",
        )

    logger.info("webhook_received", webhook_event=payload.event, user_id=str(payload.user_id))

    if payload.event == "user.registered":
        # Fall back to a generated name if Identity didn't supply one.
        display_name = payload.display_name or f"user_{str(payload.user_id)[:8]}"

        _, created = await service.create_or_get(
            user_id=payload.user_id,
            display_name=display_name,
            avatar_url=payload.avatar_url,
        )
        logger.info(
            "webhook_persona_provisioned",
            user_id=str(payload.user_id),
            created=created,
        )
    else:
        logger.debug("webhook_event_ignored", webhook_event=payload.event)

    return {"received": True, "event": payload.event}
