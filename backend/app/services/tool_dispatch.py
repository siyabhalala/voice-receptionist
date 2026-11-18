"""Tool dispatch: from Vapi's ``toolCallList`` to Vapi's ``results``.

Provider-light by design: it knows the shape of one tool call (id, function
name, arguments) and the shape of one result, but nothing about FastAPI, HTTP
or Calendly. Handlers are plain callables registered by name.

Why ``toolCallId`` matters: Vapi may send several tool calls in one message
and the model is waiting on each one. The id is the only thing that tells
Vapi which answer belongs to which question, so every result echoes the id
from the request exactly.

Rules (https://docs.vapi.ai/tools/custom-tools):
- reply with one result per call, in the order received;
- ``result`` / ``error`` are flat single-line strings;
- failures are reported in ``error``; the HTTP status stays 200 (route layer).

A tool call without a usable ``id`` cannot be answered (there is nothing to
match), so it is skipped and counted in the log. Vapi's documentation defines
no reply for such a call, and this code does not invent one (no placeholder or
guessed ``toolCallId``). See docs/integrations/vapi.md, "Protocol limitation".

Never logged: arguments or results (they may hold caller data). Logged: tool
name, toolCallId and a fixed outcome word.
"""

import json
import logging
from collections.abc import Callable, Mapping
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from app.schemas.vapi_tools import ToolCallResult
from app.services.availability import InvalidToolArguments

logger = logging.getLogger(__name__)

# A handler receives the validated-as-dict arguments and returns a JSON-able dict.
ToolHandler = Callable[[dict[str, Any]], dict[str, Any]]

MAX_ARGUMENT_TEXT_LENGTH = 10_000

ERR_INVALID_CALL = "Invalid tool call."
ERR_UNKNOWN_TOOL = "Unknown tool."
ERR_INVALID_ARGUMENTS = "Invalid arguments."
ERR_INTERNAL = "The tool failed. Please try again."
ERR_INVALID_REQUEST = "Invalid request."


class _Function(BaseModel):
    model_config = ConfigDict(extra="allow")

    name: str = Field(min_length=1, max_length=100)
    arguments: dict[str, Any] | str | None = None


class _ToolCall(BaseModel):
    model_config = ConfigDict(extra="allow")

    id: str = Field(min_length=1, max_length=200)
    function: _Function


def _usable_id(item: Any) -> str | None:
    if isinstance(item, dict):
        value = item.get("id")
        if isinstance(value, str) and 0 < len(value) <= 200:
            return value
    return None


def _arguments(raw: dict[str, Any] | str | None) -> dict[str, Any]:
    """Vapi documents ``arguments`` as an object. A JSON string is also accepted
    (OpenAI-style providers send one), but only if it decodes to an object."""
    if raw is None:
        return {}
    if isinstance(raw, dict):
        return raw
    if len(raw) > MAX_ARGUMENT_TEXT_LENGTH:
        raise ValueError("arguments too long")
    if not raw.strip():
        return {}
    parsed = json.loads(raw)
    if not isinstance(parsed, dict):
        raise ValueError("arguments must be an object")
    return parsed


def reject_tool_calls(tool_call_list: list[Any], error: str) -> list[ToolCallResult]:
    """Answer EVERY identifiable call with the same ``error``; run nothing.

    Used when the envelope around the calls is unusable, so executing them would
    be unsafe, but each call that has an id must still get its matching result.
    Items without a usable id are skipped (see the module docstring).
    """
    results: list[ToolCallResult] = []
    skipped = 0
    for item in tool_call_list:
        call_id = _usable_id(item)
        if call_id is None:
            skipped += 1
        else:
            results.append(ToolCallResult(toolCallId=call_id, error=error))
    if skipped:
        logger.warning("Skipped %d tool call(s) without a usable id", skipped)
    return results


def _single_line_json(value: dict[str, Any]) -> str:
    # Vapi asks for single-line strings; compact separators, ASCII-only.
    return json.dumps(value, separators=(",", ":"), ensure_ascii=True)


class ToolDispatcher:
    def __init__(self, handlers: Mapping[str, ToolHandler]) -> None:
        self._handlers = dict(handlers)

    def dispatch(self, tool_call_list: list[Any]) -> list[ToolCallResult]:
        """Run each call in order and return one result per answerable call."""
        results: list[ToolCallResult] = []
        skipped = 0
        for item in tool_call_list:
            call_id = _usable_id(item)
            if call_id is None:
                skipped += 1
                continue
            results.append(self._run_one(call_id, item))
        if skipped:
            logger.warning("Skipped %d tool call(s) without a usable id", skipped)
        return results

    def _run_one(self, call_id: str, item: dict[str, Any]) -> ToolCallResult:
        try:
            call = _ToolCall.model_validate(item)
        except ValidationError:
            logger.warning("Tool call %s is malformed", call_id)
            return ToolCallResult(toolCallId=call_id, error=ERR_INVALID_CALL)

        name = call.function.name
        handler = self._handlers.get(name)
        if handler is None:
            logger.warning("Tool call %s names an unknown tool: %.50s", call_id, name)
            return ToolCallResult(toolCallId=call_id, error=ERR_UNKNOWN_TOOL)

        try:
            arguments = _arguments(call.function.arguments)
        except ValueError:  # includes json.JSONDecodeError
            logger.warning("Tool %s (%s): arguments are not a JSON object", name, call_id)
            return ToolCallResult(toolCallId=call_id, error=ERR_INVALID_ARGUMENTS)

        try:
            output = handler(arguments)
        except InvalidToolArguments as exc:
            logger.info("Tool %s (%s): invalid arguments", name, call_id)
            return ToolCallResult(toolCallId=call_id, error=str(exc))
        except Exception:  # noqa: BLE001 - last line of defence; never leak internals
            logger.exception("Tool %s (%s) crashed", name, call_id)  # traceback stays server-side
            return ToolCallResult(toolCallId=call_id, error=ERR_INTERNAL)

        logger.info("Tool %s (%s): ok", name, call_id)
        return ToolCallResult(toolCallId=call_id, result=_single_line_json(output))
