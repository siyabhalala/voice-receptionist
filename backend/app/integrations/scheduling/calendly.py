"""Calendly client: availability lookup only.

Endpoint: GET https://api.calendly.com/event_type_available_times
Docs: https://developer.calendly.com/api-docs/calendly-api/event-types/list-event-type-available-times
      https://developer.calendly.com/docs/api-guides/view-event-type-and-user-calendar-availability-data

Documented contract used here: ``event_type``, ``start_time`` and ``end_time``
are all required; ``start_time`` must be in the future; the window may span at
most 31 days (raised from 7 on 2026-07-09); the response is
``{"collection": [{"status": "available", "invitees_remaining": n,
"start_time": "<UTC ISO>", "scheduling_url": "..."}]}``.

Security rules for this module:
- The base URL is a constant. Neither the caller nor the AI model can point the
  token at another host, and redirects are NOT followed (a redirect would
  forward the Authorization header).
- The event type comes from trusted configuration only.
- The token, the response body and exception messages are never logged or
  returned. Callers get a ``SchedulingFailure`` category and nothing else.

LIMITATIONS: verified against Calendly only by the manual checks reported by
the project owner, and here with mocked HTTP. Calendly's exact error-body
formats and rate-limit numbers are not documented in the pages above, so this
code reacts to HTTP status codes only. There is no retry: a voice caller is
waiting, so a failed lookup is reported at once.
"""

import logging
import re
from datetime import UTC, datetime, timedelta

import httpx
from pydantic import SecretStr

# The failure vocabulary is defined by the application (the "port"), not by this
# adapter. Re-exported here so existing imports from this module keep working.
from app.services.scheduling import SchedulingFailure, SchedulingUnavailable

__all__ = ["CalendlyClient", "SchedulingFailure", "SchedulingUnavailable"]

logger = logging.getLogger(__name__)

CALENDLY_API_BASE_URL = "https://api.calendly.com"
AVAILABLE_TIMES_PATH = "/event_type_available_times"
# Calendly documents a 31-day maximum per request.
MAX_WINDOW = timedelta(days=31)
# Architecture budget for a Calendly availability call is 4 s (application_flow.md).
DEFAULT_TIMEOUT_SECONDS = 4.0

_EVENT_TYPE_URI_RE = re.compile(r"^https://api\.calendly\.com/event_types/[A-Za-z0-9_-]+$")
_TIME_FORMAT = "%Y-%m-%dT%H:%M:%S.%fZ"  # the documented example format
# A usable API token is printable ASCII with no spaces: 0x21 ("!") to 0x7E ("~").
# Anything else (non-ASCII, control characters, CR/LF, spaces) cannot be a real token
# and would break or inject into the Authorization header. fullmatch, not "$", so a
# trailing newline cannot slip through.
_API_TOKEN_RE = re.compile(r"[\x21-\x7E]+")


def _is_usable_event_type_uri(value: str | None) -> bool:
    return bool(value) and _EVENT_TYPE_URI_RE.fullmatch(value.strip()) is not None


class CalendlyClient:
    def __init__(
        self,
        *,
        api_token: SecretStr | None,
        event_type_uri: str | None,
        timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS,
        transport: httpx.BaseTransport | None = None,
    ) -> None:
        self._api_token = api_token
        self._event_type_uri = event_type_uri.strip() if event_type_uri else None
        self._timeout_seconds = timeout_seconds
        self._transport = transport  # tests pass httpx.MockTransport; None = real network

    def _fail(self, failure: SchedulingFailure, **detail: object) -> SchedulingUnavailable:
        # Only the fixed category and non-sensitive facts (e.g. a status code).
        logger.warning("Calendly availability lookup failed: %s %s", failure.value, detail or "")
        return SchedulingUnavailable(failure)

    def get_available_times(self, start: datetime, end: datetime) -> list[datetime]:
        """Return available slot start times (timezone-aware UTC), earliest first.

        ``start`` and ``end`` must be timezone-aware. Raises SchedulingUnavailable.
        """
        for moment in (start, end):
            # Never guess a zone for a naive datetime (it would be the machine's).
            if moment.tzinfo is None or moment.utcoffset() is None:
                raise ValueError("start and end must be timezone-aware datetimes")

        token = self._api_token.get_secret_value().strip() if self._api_token else ""
        if not token:
            raise self._fail(SchedulingFailure.NOT_CONFIGURED, missing="token")
        if _API_TOKEN_RE.fullmatch(token) is None:
            # Never log or return the token or any part of it; only the fixed reason.
            raise self._fail(SchedulingFailure.NOT_CONFIGURED, invalid="token_format")
        if not _is_usable_event_type_uri(self._event_type_uri):
            # Unset, blank, or not a Calendly event type URI: refuse to send the token.
            raise self._fail(SchedulingFailure.NOT_CONFIGURED, missing="event_type_uri")

        start_utc, end_utc = start.astimezone(UTC), end.astimezone(UTC)
        if not start_utc < end_utc or end_utc - start_utc > MAX_WINDOW:
            # A programming error in the caller, not a Calendly problem.
            raise ValueError("availability window must be positive and at most 31 days")

        params = {
            "event_type": self._event_type_uri,
            "start_time": start_utc.strftime(_TIME_FORMAT),
            "end_time": end_utc.strftime(_TIME_FORMAT),
        }
        try:
            with httpx.Client(
                base_url=CALENDLY_API_BASE_URL,
                timeout=self._timeout_seconds,
                follow_redirects=False,
                transport=self._transport,
            ) as http:
                response = http.get(
                    AVAILABLE_TIMES_PATH,
                    params=params,
                    headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
                )
        except httpx.TimeoutException:
            raise self._fail(SchedulingFailure.TIMEOUT) from None
        except httpx.HTTPError as exc:
            # Class name only: exception text can contain URLs.
            raise self._fail(SchedulingFailure.NETWORK, error=type(exc).__name__) from None

        return self._parse(response)

    def _parse(self, response: httpx.Response) -> list[datetime]:
        status = response.status_code
        if status in (401, 403):
            raise self._fail(SchedulingFailure.AUTH_FAILED, status=status)
        if status == 429:
            raise self._fail(SchedulingFailure.RATE_LIMITED, status=status)
        if status != 200:
            # Includes 400/404 (bad window or unknown event type) and 5xx.
            raise self._fail(SchedulingFailure.UPSTREAM_ERROR, status=status)

        try:
            body = response.json()
        except ValueError:
            raise self._fail(SchedulingFailure.BAD_RESPONSE, reason="not_json") from None
        collection = body.get("collection") if isinstance(body, dict) else None
        if not isinstance(collection, list):
            raise self._fail(SchedulingFailure.BAD_RESPONSE, reason="no_collection")

        slots: list[datetime] = []
        skipped = 0
        for item in collection:
            slot = self._slot_start(item)
            if slot is None:
                skipped += 1
            else:
                slots.append(slot)
        if skipped:
            logger.warning("Ignored %d unusable item(s) in the Calendly response", skipped)
        return sorted(set(slots))

    @staticmethod
    def _slot_start(item: object) -> datetime | None:
        if not isinstance(item, dict) or item.get("status") != "available":
            return None
        raw = item.get("start_time")
        if not isinstance(raw, str):
            return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return None  # Calendly documents UTC; an unlabeled time is not trustworthy
        return parsed.astimezone(UTC)
