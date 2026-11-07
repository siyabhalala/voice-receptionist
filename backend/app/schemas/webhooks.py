"""Webhook schemas.

Vapi's documentation describes each server event as
{"message": {"type": "...", "call": {...}, ...}} (see
docs/architecture/system_architecture.md, Appendix A). Only the fields we need
are validated; everything else is tolerated, because event payloads differ by
type.

LIMITATIONS: this shape comes from documentation only and has not been checked
against a real webhook delivery. The exact field names inside `call` (here
`call.id`) are still unconfirmed (Q-08), and the schema has been tested only
with synthetic payloads.
"""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class CallInfo(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str | None = Field(default=None, min_length=1, max_length=200)


class VapiMessage(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: str = Field(min_length=1, max_length=100)
    call: CallInfo | None = None


class VapiWebhookRequest(BaseModel):
    message: VapiMessage


class WebhookAck(BaseModel):
    status: Literal["received", "ignored"]
    event_type: str
