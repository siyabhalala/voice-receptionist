import logging

from fastapi import APIRouter

from app.schemas.webhooks import VapiWebhookRequest, WebhookAck
from app.services.webhook_events import is_supported

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"])


@router.post("/vapi", response_model=WebhookAck)
def receive_vapi_event(payload: VapiWebhookRequest) -> WebhookAck:
    """Receive a Vapi event.

    NOT AUTHENTICATED: Vapi's real authentication mechanism has not been
    verified yet (spike V-01). Do not expose this endpoint publicly.
    Only the event type is logged, never the body.
    """
    event_type = payload.message.type
    if not is_supported(event_type):
        logger.info("Ignoring unsupported event type: %s", event_type[:50])
        return WebhookAck(status="ignored", event_type=event_type)

    logger.info("Received event type: %s", event_type)
    return WebhookAck(status="received", event_type=event_type)
