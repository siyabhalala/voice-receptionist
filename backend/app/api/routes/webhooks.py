import logging

from fastapi import APIRouter

from app.schemas.webhooks import VapiWebhookRequest, WebhookAck
from app.services.webhook_events import is_supported

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/vapi", response_model=WebhookAck)
def receive_vapi_event(payload: VapiWebhookRequest) -> WebhookAck:
    """Receive a Vapi event.

    CURRENTLY UNAUTHENTICATED: this endpoint is a skeleton and performs no
    authentication, replay protection or deduplication. Do not expose it
    publicly. The approved direction (D-06) is Bearer authentication first
    (Stage 1, satisfying NFR-14 and AC-20), then HMAC-SHA256 later; neither
    is implemented, and Stage 1 still needs separate approval. See
    docs/research/v01_webhook_authentication_findings.md.
    Only the event type is logged, never the body.
    """
    event_type = payload.message.type
    if not is_supported(event_type):
        logger.info("Ignoring unsupported event type: %s", event_type[:50])
        return WebhookAck(status="ignored", event_type=event_type)

    logger.info("Received event type: %s", event_type)
    return WebhookAck(status="received", event_type=event_type)
