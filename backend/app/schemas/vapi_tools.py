"""Vapi function-tool response schemas.

Source: https://docs.vapi.ai/tools/custom-tools ("Server Response Format") and
https://docs.vapi.ai/tools/custom-tools-troubleshooting. The reply to a
``tool-calls`` message is::

    {"results": [{"toolCallId": "<id from the request>", "result": "<string>"}]}

Rules taken from those pages:
- one entry per tool call, matched by ``toolCallId``;
- ``result`` (success) and ``error`` (failure) are flat strings, never objects;
- an entry carries ``result`` or ``error``, not both;
- the HTTP status must be 200 even when a tool fails (Vapi ignores any other
  status), so failures are reported through ``error``.

LIMITATIONS: the shape comes from documentation. No real Vapi delivery has been
received, so it has not been checked against live traffic.
"""

from typing import Self

from pydantic import BaseModel, model_validator


class ToolCallResult(BaseModel):
    # Field name matches Vapi's wire format exactly.
    toolCallId: str  # noqa: N815
    result: str | None = None
    error: str | None = None

    @model_validator(mode="after")
    def _exactly_one_of_result_or_error(self) -> Self:
        if (self.result is None) == (self.error is None):
            raise ValueError("a tool result needs exactly one of 'result' or 'error'")
        return self


class ToolCallsResponse(BaseModel):
    results: list[ToolCallResult]
