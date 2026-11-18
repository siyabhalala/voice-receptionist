# Vapi integration

## Function-tool request flow (`tool-calls`)

```
Caller -> Vapi -> POST /webhooks/vapi  (Authorization: Bearer <secret>)
  BearerAuthRoute        authenticates BEFORE the body is read   (app/api/webhook_auth.py)
  receive_vapi_event     parses the envelope, sees type "tool-calls"
  ToolDispatcher         one result per toolCallList item, in order   (app/services/tool_dispatch.py)
  check_availability     validates arguments, builds the date window,
                         validates the slots it gets back              (app/services/availability.py)
  SchedulingProvider     the interface it depends on                   (app/services/scheduling.py)
  CalendlyClient         implements it: GET /event_type_available_times (app/integrations/scheduling/calendly.py)
  <- {"results": [{"toolCallId": "...", "result": "<one-line JSON string>"}]}   HTTP 200
```

Protocol source (official docs, read 2026-11-17):
- https://docs.vapi.ai/server-url/events (message shape: `message.type`, `message.toolCallList[]` with `id` and `function.name` / `function.arguments`)
- https://docs.vapi.ai/tools/custom-tools (response format, `result` vs `error`, HTTP 200 rule)
- https://docs.vapi.ai/tools/custom-tools-troubleshooting (flat strings, match `toolCallId` exactly, multiple tools)

Rules the code follows:
- Every result echoes the request's `toolCallId` exactly. Vapi uses it to match answers to questions.
- `result` and `error` are flat single-line strings; an entry has one of them, never both.
- HTTP status is 200 even when a tool fails; the failure goes in `error`. (Vapi ignores other statuses.)
- Several tool calls in one message get several results, same order as received, handled one after another.
- Once a message is recognised as `tool-calls` (and authenticated), the reply is ALWAYS HTTP 200; see "Protocol limitation" below. Non-200 statuses happen only before that point: 401 for a missing or wrong Bearer token, and 422 for a body that is not recognisably a tool-calls message.
- We send `toolCallId` plus `result`/`error` only. The events page's example also shows a `name` field; the function-tools page, which is the dedicated contract, does not. Verify with a real delivery which Vapi prefers (open item).

## Protocol limitation: calls without a usable `toolCallId`

Vapi's documentation requires HTTP 200 and says every result must carry the `toolCallId` of the call it answers. It does NOT define any reply for a call that has no `toolCallId`, and it says non-200 replies are ignored. So for such a call there is nothing correct to send, and this code does not invent anything (no placeholder id, no guessed id, no extra fields).

Strategy, applied to every tool-calls path that previously produced a 422:

| Situation | Reply |
|---|---|
| Normal message, a call has a bad name, bad arguments or crashes | 200, that call's `error` string; other calls unaffected |
| An item has no usable `id` (missing, empty, not a string, over 200 chars) | The item is skipped (counted in the log, never printed). Every other call is still answered |
| Nothing identifiable at all (`toolCallList` missing, null, empty, wrong type, or no item with an id) | 200 `{"results": []}`: the documented outer shape with zero entries |
| The ENVELOPE fails validation (for example a malformed `call` object) but calls have ids | 200; EVERY identifiable call gets `{"toolCallId": "<its id>", "error": "Invalid request."}`; nothing is executed |
| Body is not JSON, or has no `message.type`, or the type is not `tool-calls` | Unchanged: 422 `validation_error` (nothing to answer per call) |
| Missing or wrong Bearer token | Unchanged: 401, before the body is parsed |

Why not keep the 422: Vapi ignores it, so calls that did carry valid ids were silently lost. Why not execute calls inside an invalid envelope: the envelope is untrusted, so each call is answered with an error instead.

Unverified: how Vapi reacts to `{"results": []}` (success, failure or ignored) is not documented, and has not been observed with a real delivery. The empty reply only happens when Vapi sent nothing we can match, so there is no id to lose.

## Tool: `check_availability`

| | |
|---|---|
| Arguments | optional `start_date`, `end_date` as `YYYY-MM-DD`, read in `CALENDLY_TIMEZONE`. Default: today through the next 6 days. Maximum range 14 days. A past `start_date` means "from now"; a past `end_date` is an error. Unknown arguments are ignored. |
| Slot validation | Slots returned by the provider are dropped unless they are timezone-aware, not before the effective start (local midnight, or now + 1 minute), before the exclusive end, and strictly after now. Survivors are sorted and de-duplicated. If the provider returns something that is not a list, the result is `scheduling_unavailable`. |
| Clock | The service requires a timezone-aware `now` and raises `ValueError` for a naive one; the computer's time zone is never assumed. The production clock is `datetime.now(UTC)`. |
| Success `result` | `{"status":"offers_available","timezone":"Asia/Calcutta","offers":[{"spoken":"Tuesday, November 17 at 2:30 PM IST"}, ...],"slots_found":N,"searched_from":"...","searched_to":"..."}` (max 3 offers, spread over different days) |
| No slots | `{"status":"no_availability","timezone":"...","searched_from":"...","searched_to":"..."}` (a normal result) |
| Calendly or config problem | `{"status":"scheduling_unavailable"}` (normal result, no reason given to the model; the reason is in the server log) |
| `error` string | bad arguments (`Invalid arguments: ...`), `Unknown tool.`, `Invalid tool call.`, `Invalid request.` (envelope failed validation), or `The tool failed. Please try again.` for an unexpected crash |

The assistant's prompt/tool definition on the Vapi side (tool name `check_availability`, the two optional string parameters, server URL, credential) is NOT configured by this code and is not yet created.

## Status (project vocabulary, `project_overview.md` section 7)

| Item | Status |
|---|---|
| Authenticated webhook, tool-call parsing, dispatcher, result format, error handling | **Tested locally** (synthetic payloads) |
| `check_availability` service logic: windows, IST/DST, offer selection, slot validation, clock safety | **Tested locally** (fake provider, fixed clock) |
| `check_availability` end to end through the webhook with Calendly HTTP mocked | **Tested with mocked integrations** |
| Calendly API operations (auth, event type, availability, test booking, cancellation) on the owner's own test account | **Tested against provider sandbox**, performed manually by the owner BEFORE this code existed. It did not go through `CalendlyClient` |
| `CalendlyClient` itself against live Calendly | Not verified |
| Request/response shape vs Vapi's official docs | Matches the docs (re-read 2026-11-18). Not compared with a real delivery |
| A live Vapi request reaching this endpoint | **Not verified** (no public URL, no tool configured on the assistant) |
| A live voice call (phone or web) | **Not verified** (no phone number configured; none placed) |
| Which header Vapi sends the Bearer credential in | Unverified (see `docs/research/v01_webhook_authentication_findings.md`) |
| Idempotency by `toolCall.id`, call-bound slot tokens, 7-to-14-day window widening | Not implemented (slot tokens and idempotency need PostgreSQL). `check_availability` is read-only, so a repeated call is harmless |

### Remaining scope (not started; later milestones)

Booking creation, cancellation and rescheduling; HubSpot; PostgreSQL; lead qualification; human call transfer; call summaries; outbound calling; production deployment and CD; live phone-number integration. The delivery plan in `docs/requirements/project_overview.md` section 6 places the voice receptionist behaviour (greeting, intent, lead capture, FAQ, call outcomes) in Week 2 and Calendly booking plus HubSpot in Week 3.
