"""check_availability: turn a caller's date request into spoken offers.

Framework-free, HTTP-free and provider-free. Allowed imports: the standard
library, pydantic and ``app.services.scheduling`` (the abstraction a provider
implements). It must NOT import FastAPI, httpx, a provider client (Calendly)
or Vapi schemas; tests/test_availability.py enforces this. The provider is
injected, so the service can be tested with a fake and reused if the scheduling
or voice provider changes.

Design points:
- The caller may only influence a date range. The event type, token and time
  zone come from trusted configuration (see app/core/config.py).
- Unknown arguments are IGNORED, not trusted: if the AI model invents an
  ``event_type`` argument it is simply dropped.
- ``now`` MUST be timezone-aware. A naive datetime is rejected with a
  ValueError; the computer's own time zone is never assumed.
- Whatever the provider returns is validated before it is offered (aware, inside
  the requested window, still in the future); invalid slots are dropped.
- Times are spoken in the configured time zone (CALENDLY_TIMEZONE).
- At most 3 offers, spread over different days where possible
  (docs/architecture/application_flow.md, check_availability).

NOT here yet: call-bound slot tokens (they need PostgreSQL) and widening the
default 7-day window to 14 when it is empty. Both are later milestones.
"""

import logging
from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, ConfigDict, ValidationError

from app.services.scheduling import (
    SchedulingFailure,
    SchedulingProvider,
    SchedulingUnavailable,
)

logger = logging.getLogger(__name__)

DEFAULT_WINDOW_DAYS = 7
MAX_WINDOW_DAYS = 14
MAX_OFFERS = 3
# Calendly requires start_time to be in the future.
START_BUFFER = timedelta(minutes=1)

__all__ = [
    "InvalidToolArguments",
    "SchedulingProvider",
    "check_availability",
]


class InvalidToolArguments(Exception):
    """The arguments are unusable. The message is safe to send to Vapi."""


class AvailabilityArgs(BaseModel):
    # Pydantic parses "YYYY-MM-DD" strings into dates and rejects anything else.
    model_config = ConfigDict(extra="ignore")

    start_date: date | None = None
    end_date: date | None = None


def _is_aware(value: datetime) -> bool:
    # Python's own definition: aware means a tzinfo that yields a UTC offset.
    return value.tzinfo is not None and value.utcoffset() is not None


def _require_aware_now(now: object) -> datetime:
    if not isinstance(now, datetime):
        raise TypeError("now must be a datetime")
    if not _is_aware(now):
        raise ValueError(
            "now must be a timezone-aware datetime; a naive datetime is ambiguous "
            "and the computer's time zone is never assumed"
        )
    return now


def _load_timezone(name: str | None) -> ZoneInfo:
    if not name or not name.strip():
        raise SchedulingUnavailable(SchedulingFailure.NOT_CONFIGURED)
    try:
        return ZoneInfo(name.strip())
    except (ZoneInfoNotFoundError, ValueError, OSError):
        logger.error("CALENDLY_TIMEZONE is not a valid IANA time zone")
        raise SchedulingUnavailable(SchedulingFailure.NOT_CONFIGURED) from None


def _spoken(slot_utc: datetime, tz: ZoneInfo) -> str:
    local = slot_utc.astimezone(tz)
    hour = local.hour % 12 or 12
    return (
        f"{local:%A}, {local:%B} {local.day} at {hour}:{local:%M} {local:%p} {local:%Z}"
    )


def _validated_slots(
    raw: object,
    *,
    window_start: datetime,
    window_end: datetime,
    now: datetime,
) -> list[datetime]:
    """Keep only slots that are safe to offer; return them sorted, unique, in UTC.

    Dropped (and counted in the log, never printed): non-datetimes, naive
    datetimes, slots before ``window_start``, slots at or after ``window_end``
    (the end is exclusive) and slots that are not strictly after ``now``.
    """
    if not isinstance(raw, (list, tuple)):
        logger.warning("Scheduling provider returned %s instead of a list", type(raw).__name__)
        raise SchedulingUnavailable(SchedulingFailure.BAD_RESPONSE)

    valid: set[datetime] = set()
    rejected = 0
    for slot in raw:
        if (
            not isinstance(slot, datetime)
            or not _is_aware(slot)
            or slot < window_start
            or slot >= window_end
            or slot <= now
        ):
            rejected += 1
            continue
        valid.add(slot.astimezone(UTC))
    if rejected:
        logger.warning("Dropped %d invalid slot(s) returned by the scheduling provider", rejected)
    return sorted(valid)


def _pick_offers(slots: list[datetime], tz: ZoneInfo) -> list[datetime]:
    """First slot of each local day, then fill with the earliest remaining slots."""
    chosen: list[datetime] = []
    seen_days: set[date] = set()
    for slot in slots:
        day = slot.astimezone(tz).date()
        if day not in seen_days:
            seen_days.add(day)
            chosen.append(slot)
        if len(chosen) == MAX_OFFERS:
            break
    for slot in slots:
        if len(chosen) == MAX_OFFERS:
            break
        if slot not in chosen:
            chosen.append(slot)
    return sorted(chosen)


def check_availability(
    raw_args: dict,
    *,
    provider: SchedulingProvider,
    timezone_name: str | None,
    now: datetime,
) -> dict:
    """Return a JSON-serialisable result dict.

    Raises:
      ValueError / TypeError  ``now`` is naive or not a datetime (a programming
                              error, not something a caller can cause).
      InvalidToolArguments    bad caller input; the message is safe to send on.
      SchedulingUnavailable   configuration problem or provider failure; the
                              caller turns it into a neutral status.
    """
    now = _require_aware_now(now)

    try:
        args = AvailabilityArgs.model_validate(raw_args)
    except ValidationError:
        raise InvalidToolArguments(
            "Invalid arguments: start_date and end_date must be dates like 2026-11-20."
        ) from None

    tz = _load_timezone(timezone_name)
    today = now.astimezone(tz).date()

    if args.end_date is not None and args.end_date < today:
        raise InvalidToolArguments("Invalid arguments: end_date is in the past.")

    first_day = args.start_date or today
    if first_day < today:
        first_day = today  # "from yesterday" just means "from now"
    last_day = args.end_date or (first_day + timedelta(days=DEFAULT_WINDOW_DAYS - 1))
    if last_day < first_day:
        raise InvalidToolArguments("Invalid arguments: end_date is before start_date.")
    if (last_day - first_day).days + 1 > MAX_WINDOW_DAYS:
        raise InvalidToolArguments(
            f"Invalid arguments: the date range can cover at most {MAX_WINDOW_DAYS} days."
        )

    now_utc = now.astimezone(UTC)
    window_start = max(
        datetime.combine(first_day, time.min, tzinfo=tz).astimezone(UTC),
        now_utc + START_BUFFER,
    )
    window_end = datetime.combine(last_day + timedelta(days=1), time.min, tzinfo=tz).astimezone(UTC)
    searched = {"searched_from": first_day.isoformat(), "searched_to": last_day.isoformat()}

    raw_slots = provider.get_available_times(window_start, window_end)  # may raise SchedulingUnavailable
    slots = _validated_slots(
        raw_slots, window_start=window_start, window_end=window_end, now=now_utc
    )

    if not slots:
        return {"status": "no_availability", "timezone": tz.key, **searched}
    offers = _pick_offers(slots, tz)
    return {
        "status": "offers_available",
        "timezone": tz.key,
        "offers": [{"spoken": _spoken(s, tz)} for s in offers],
        "slots_found": len(slots),
        **searched,
    }
