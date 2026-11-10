import logging

from fastapi import APIRouter

from app.api.webhook_auth import BearerAuthRoute
from app.schemas.webhooks import VapiWebhookRequest, WebhookAck
from app.services.webhook_events import is_supported

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"], route_class=BearerAuthRoute)


@router.post("/vapi", response_model=WebhookAck)
def receive_vapi_event(payload: VapiWebhookRequest) -> WebhookAck:
    """Receive a Vapi event.

    Stage 1 Bearer authentication (D-06) is enforced by BearerAuthRoute
    before the body is parsed and before this function runs; see
    app/api/webhook_auth.py. NOT implemented: HMAC-SHA256 signatures,
    timestamp checks, replay protection and deduplication (AC-18 pending). A
    Bearer secret alone does not stop a captured request being replayed. No
    live Vapi delivery has been tested. See
    docs/research/v01_webhook_authentication_findings.md.
    Only the event type is logged, never the body.
    """
    event_type = payload.message.type
    if not is_supported(event_type):
        logger.info("Ignoring unsupported event type: %s", event_type[:50])
        return WebhookAck(status="ignored", event_type=event_type)

    logger.info("Received event type: %s", event_type)
    return WebhookAck(status="received", event_type=event_type)
