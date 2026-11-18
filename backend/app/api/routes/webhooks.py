import logging

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.api.webhook_auth import BearerAuthRoute
from app.core.config import get_settings
from app.schemas.vapi_tools import ToolCallsResponse
from app.schemas.webhooks import VapiWebhookRequest, WebhookAck
from app.services.tool_dispatch import ERR_INVALID_REQUEST, ToolDispatcher, reject_tool_calls
from app.services.tool_registry import build_tool_dispatcher
from app.services.webhook_events import is_supported

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/webhooks", tags=["webhooks"], route_class=BearerAuthRoute)
VAPI_WEBHOOK_PATH = "/webhooks/vapi"


def get_tool_dispatcher() -> ToolDispatcher:
    """Dependency so tests can swap in a dispatcher that uses mocked HTTP."""
    return build_tool_dispatcher(get_settings())


@router.post(
    "/vapi",
    response_model=WebhookAck | ToolCallsResponse,
    response_model_exclude_none=True,
)
def receive_vapi_event(
    payload: VapiWebhookRequest,
    dispatcher: ToolDispatcher = Depends(get_tool_dispatcher),
) -> WebhookAck | ToolCallsResponse:
    """Receive a Vapi event.

    Stage 1 Bearer authentication (D-06) is enforced by BearerAuthRoute
    before the body is parsed and before this function runs; see
    app/api/webhook_auth.py. NOT implemented: HMAC-SHA256 signatures,
    timestamp checks, replay protection and deduplication (AC-18 pending). A
    Bearer secret alone does not stop a captured request being replayed. No
    live Vapi delivery has been tested. See
    docs/research/v01_webhook_authentication_findings.md.
    Only the event type is logged, never the body.

    "tool-calls" messages are answered with Vapi's results format (see
    app/schemas/vapi_tools.py); every other supported event is just
    acknowledged.
    """
    event_type = payload.message.type
    if not is_supported(event_type):
        logger.info("Ignoring unsupported event type: %s", event_type[:50])
        return WebhookAck(status="ignored", event_type=event_type)

    logger.info("Received event type: %s", event_type)
    if event_type == "tool-calls":
        return _answer_tool_calls(payload, dispatcher)
    return WebhookAck(status="received", event_type=event_type)


def _answer_tool_calls(
    payload: VapiWebhookRequest, dispatcher: ToolDispatcher
) -> ToolCallsResponse:
    """Always HTTP 200. Vapi ignores any other status (docs.vapi.ai/tools/custom-tools),
    so every failure travels inside the matching result's "error" instead.

    If nothing is identifiable (list missing, empty, or no item with an id) the
    reply is the documented outer structure with zero entries: {"results": []}.
    Vapi documents no reply for calls without a toolCallId, and none is invented.
    """
    results = dispatcher.dispatch(payload.message.toolCallList or [])
    if not results:
        logger.warning("tool-calls message contained no identifiable tool call")
    return ToolCallsResponse(results=results)


def reply_to_invalid_tool_calls(request: Request, body: object) -> JSONResponse | None:
    """Called by the app's 422 handler. Returns a Vapi-format 200 reply, or None.

    A tool-calls message whose ENVELOPE fails validation (for example a malformed
    ``call`` object) used to get a 422 that Vapi ignores, silently dropping calls
    that had perfectly good ids. Here every identifiable call gets its own error
    result and nothing is executed. A body that is not recognisably a tool-calls
    message (not JSON, no message.type) returns None and keeps the normal 422.
    Authentication has already succeeded by the time this runs (BearerAuthRoute
    checks first), and nothing from the body is echoed back.
    """
    if request.url.path != VAPI_WEBHOOK_PATH or not isinstance(body, dict):
        return None
    message = body.get("message")
    if not isinstance(message, dict) or message.get("type") != "tool-calls":
        return None
    raw_list = message.get("toolCallList")
    results = reject_tool_calls(raw_list if isinstance(raw_list, list) else [], ERR_INVALID_REQUEST)
    logger.warning(
        "tool-calls envelope failed validation; answered %d identifiable call(s) with an error",
        len(results),
    )
    return JSONResponse(
        status_code=200,
        content=ToolCallsResponse(results=results).model_dump(exclude_none=True),
    )
