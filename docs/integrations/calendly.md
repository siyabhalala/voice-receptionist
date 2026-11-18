# Calendly integration

## Availability lookup (implemented)

`CalendlyClient.get_available_times(start, end)` calls
`GET https://api.calendly.com/event_type_available_times` with `event_type`, `start_time`, `end_time`
and `Authorization: Bearer <token>`.

Official docs (read 2026-11-17):
- https://developer.calendly.com/api-docs/calendly-api/event-types/list-event-type-available-times
- https://developer.calendly.com/docs/api-guides/view-event-type-and-user-calendar-availability-data
- https://developer.calendly.com/release-notes/2026/7/9 (range limit raised from 7 to 31 days)

Documented constraints used: all three parameters required; `start_time` must be in the future; at most
31 days between them (our own cap is 14); response `collection[]` items have `status`, `invitees_remaining`,
`start_time` (UTC) and `scheduling_url`.

## Where the code lives

The availability service (`app/services/availability.py`) does not import this client. It depends on the
`SchedulingProvider` interface and the failure types in `app/services/scheduling.py`; `CalendlyClient`
implements that interface. Swapping Calendly for another provider means writing another adapter, not
changing the service. The service also re-validates every slot the provider returns (aware, inside the
requested window, in the future) before offering it, so a misbehaving provider cannot cause a bad offer.

## Configuration (environment variables)

| Variable | Meaning |
|---|---|
| `CALENDLY_API_TOKEN` | Personal access token (secret, `SecretStr`). Never commit it. |
| `CALENDLY_EVENT_TYPE_URI` | `https://api.calendly.com/event_types/<id>`. The only event type ever queried; never taken from the caller. Anything not matching that pattern is refused before the token is sent. |
| `CALENDLY_TIMEZONE` | IANA zone for reading dates and speaking times. Test account: `Asia/Calcutta`. The simulated client's zone would be `America/Chicago`. No default. |

If any is missing or invalid, `check_availability` returns `scheduling_unavailable` and nothing is sent to Calendly.

## Failure handling

| Calendly outcome | Category (logged) | Caller-facing result |
|---|---|---|
| 401, 403 | `auth_failed` | `scheduling_unavailable` |
| 429 | `rate_limited` | `scheduling_unavailable` |
| Timeout (4 s) | `timeout` | `scheduling_unavailable` |
| Other network error | `network_error` | `scheduling_unavailable` |
| 400, 404, 5xx, redirects | `upstream_error` | `scheduling_unavailable` |
| Not JSON / no `collection` list | `bad_response` | `scheduling_unavailable` |
| Empty list | (not a failure) | `no_availability` |

No retries (a caller is waiting). Redirects are not followed, so the token cannot be forwarded elsewhere.
Tokens, response bodies and exception text are never logged or returned. Calendly's error-body formats and rate-limit figures are not
in the pages above, so only status codes are used.

## Verification status (project vocabulary, `project_overview.md` section 7)

| Item | Status |
|---|---|
| Client code, response parsing, failure handling | **Tested with mocked integrations** (`tests/test_calendly_client.py`, `tests/test_tool_calls.py`) |
| API authentication, event type fetch, availability, test booking and cancellation | **Tested against provider sandbox**: done manually by the project owner on their own test account BEFORE this milestone, not through this code |
| THIS code path (`CalendlyClient`) against live Calendly | Not verified |
| Booking, cancelling, rescheduling | Not implemented (later milestones) |
