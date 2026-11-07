"""Webhook schemas.

ASSUMPTION (unverified, see spike V-01): Vapi wraps each server event as
{"message": {"type": "...", "call": {"id": "..."}, ...}}. Only the fields we
need are validated; everything else is tolerated, because event payloads differ
by type and we have not yet checked the official documentation.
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
