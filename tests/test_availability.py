"""The availability SERVICE on its own: a fake provider and a fixed clock.

No HTTP, no FastAPI, no Vapi, no Calendly. Everything is synthetic.
Expected values (DST lengths, IST offsets) were checked against the IANA zone
database, not assumed.
"""

import ast
import subprocess
import sys
import time
from datetime import UTC, date, datetime, timedelta, tzinfo
from pathlib import Path
from zoneinfo import ZoneInfo
import os 

import pytest

import app.services.availability as availability_module
import app.services.scheduling as scheduling_module
from app.services.availability import InvalidToolArguments, check_availability
from app.services.scheduling import SchedulingFailure, SchedulingUnavailable

IST = "Asia/Calcutta"
CHICAGO = "America/Chicago"
NOW = datetime(2026, 11, 17, 6, 0, tzinfo=UTC)  # 11:30 on Tue 17 Nov in IST


def u(text: str) -> datetime:
    """'2026-11-17T09:00:00Z' -> aware UTC datetime."""
    return datetime.fromisoformat(text)


class FakeProvider:
    """Records every window it is asked for and returns canned slots."""

    def __init__(self, slots=(), *, result=None, error: Exception | None = None):
        self._slots, self._result, self._error = list(slots), result, error
        self.calls: list[tuple[datetime, datetime]] = []

    def get_available_times(self, start, end):
        self.calls.append((start, end))
        if self._error:
            raise self._error
        return self._slots if self._result is None else self._result


def run(args=None, *, slots=(), tz=IST, now=NOW, provider=None):
    provider = provider or FakeProvider(slots)
    result = check_availability(args or {}, provider=provider, timezone_name=tz, now=now)
    return result, provider


def window_of(provider: FakeProvider) -> tuple[datetime, datetime]:
    assert len(provider.calls) == 1
    return provider.calls[0]


def spoken(result) -> list[str]:
    return [o["spoken"] for o in result["offers"]]


# --- default and explicit windows -----------------------------------------------


def test_default_window_is_seven_days_starting_now_in_the_configured_zone():
    result, provider = run()
    start, end = window_of(provider)
    assert start == u("2026-11-17T06:01:00Z")  # now + 1 minute: Calendly needs a future start
    assert end == u("2026-11-23T18:30:00Z")  # midnight ending Mon 23 Nov in IST
    assert (result["searched_from"], result["searched_to"]) == ("2026-11-17", "2026-11-23")
    assert result["status"] == "no_availability" and result["timezone"] == IST


def test_provider_receives_timezone_aware_utc_datetimes():
    _, provider = run()
    for moment in window_of(provider):
        assert moment.utcoffset() == timedelta(0)


@pytest.mark.parametrize(
    "args, start, end, searched",
    [
        ({"start_date": "2026-11-20", "end_date": "2026-11-22"}, "2026-11-19T18:30:00Z", "2026-11-22T18:30:00Z", ("2026-11-20", "2026-11-22")),
        ({"start_date": "2026-11-20", "end_date": "2026-11-20"}, "2026-11-19T18:30:00Z", "2026-11-20T18:30:00Z", ("2026-11-20", "2026-11-20")),
        ({"start_date": "2026-11-20"}, "2026-11-19T18:30:00Z", "2026-11-26T18:30:00Z", ("2026-11-20", "2026-11-26")),
        ({"end_date": "2026-11-19"}, "2026-11-17T06:01:00Z", "2026-11-19T18:30:00Z", ("2026-11-17", "2026-11-19")),
    ],
    ids=["range", "single-day", "start-only", "end-only"],
)
def test_explicit_dates_are_read_in_the_configured_zone(args, start, end, searched):
    result, provider = run(args)
    assert window_of(provider) == (u(start), u(end))
    assert (result["searched_from"], result["searched_to"]) == searched


def test_unknown_arguments_are_ignored_not_trusted():
    _, provider = run({"event_type": "https://api.calendly.com/event_types/OTHER", "timezone": "UTC"})
    assert window_of(provider)[1] == u("2026-11-23T18:30:00Z")  # still the IST default


@pytest.mark.parametrize("args", [{"start_date": "next tuesday"}, {"start_date": 12345}, {"end_date": "2026-13-45"}, {"start_date": ["2026-11-20"]}])
def test_unparseable_dates_are_rejected_before_the_provider_is_called(args):
    provider = FakeProvider()
    with pytest.raises(InvalidToolArguments, match="^Invalid arguments"):
        run(args, provider=provider)
    assert provider.calls == []


# --- past dates, ordering, maximum range ------------------------------------------


def test_a_start_date_in_the_past_means_from_now():
    result, provider = run({"start_date": "2026-11-10"})
    assert window_of(provider) == (u("2026-11-17T06:01:00Z"), u("2026-11-23T18:30:00Z"))
    assert result["searched_from"] == "2026-11-17"


def test_past_start_with_a_future_end_searches_from_today_to_that_end():
    result, provider = run({"start_date": "2026-11-10", "end_date": "2026-11-19"})
    assert window_of(provider) == (u("2026-11-17T06:01:00Z"), u("2026-11-19T18:30:00Z"))
    assert (result["searched_from"], result["searched_to"]) == ("2026-11-17", "2026-11-19")


def test_an_end_date_of_today_is_allowed():
    result, _ = run({"end_date": "2026-11-17"})
    assert (result["searched_from"], result["searched_to"]) == ("2026-11-17", "2026-11-17")


@pytest.mark.parametrize("args", [{"end_date": "2026-11-16"}, {"start_date": "2026-11-01", "end_date": "2026-11-10"}])
def test_an_end_date_in_the_past_is_rejected_with_a_clear_message(args):
    provider = FakeProvider()
    with pytest.raises(InvalidToolArguments, match="end_date is in the past"):
        run(args, provider=provider)
    assert provider.calls == []


def test_end_date_before_start_date_is_rejected():
    provider = FakeProvider()
    with pytest.raises(InvalidToolArguments, match="end_date is before start_date"):
        run({"start_date": "2026-11-22", "end_date": "2026-11-20"}, provider=provider)
    assert provider.calls == []


def test_fourteen_days_is_the_maximum_range():
    result, provider = run({"start_date": "2026-11-20", "end_date": "2026-12-03"})  # exactly 14 days
    assert window_of(provider)[1] == u("2026-12-03T18:30:00Z")
    assert result["searched_to"] == "2026-12-03"
    run({"end_date": "2026-11-30"})  # today through 30 Nov is also 14 days


@pytest.mark.parametrize("args", [{"start_date": "2026-11-20", "end_date": "2026-12-04"}, {"end_date": "2026-12-01"}])
def test_fifteen_days_is_rejected(args):
    provider = FakeProvider()
    with pytest.raises(InvalidToolArguments, match="at most 14 days"):
        run(args, provider=provider)
    assert provider.calls == []


# --- time-zone conversion -------------------------------------------------------------


@pytest.mark.parametrize(
    "slot, expected",
    [
        ("2026-11-17T09:00:00Z", "Tuesday, November 17 at 2:30 PM IST"),
        ("2026-11-17T06:30:00Z", "Tuesday, November 17 at 12:00 PM IST"),  # noon
        ("2026-11-17T18:29:00Z", "Tuesday, November 17 at 11:59 PM IST"),
        ("2026-11-17T18:30:00Z", "Wednesday, November 18 at 12:00 AM IST"),  # local midnight
        ("2026-11-17T18:45:00Z", "Wednesday, November 18 at 12:15 AM IST"),
        ("2026-11-22T00:00:00Z", "Sunday, November 22 at 5:30 AM IST"),  # half-hour zone, UTC midnight
    ],
)
def test_slots_are_spoken_in_ist_with_a_twelve_hour_clock(slot, expected):
    result, _ = run(slots=[u(slot)])
    assert spoken(result) == [expected]


def test_the_configured_zone_is_used_not_a_hardcoded_one():
    result, _ = run(slots=[u("2026-11-17T20:00:00Z")], tz=CHICAGO)
    assert result["timezone"] == CHICAGO
    assert spoken(result) == ["Tuesday, November 17 at 2:00 PM CST"]


# --- daylight-saving transitions -----------------------------------------------------


def test_fall_back_window_is_25_hours_long_on_the_transition_day():
    now = datetime(2026, 10, 1, tzinfo=UTC)
    _, provider = run({"start_date": "2026-10-31", "end_date": "2026-11-02"}, tz=CHICAGO, now=now)
    start, end = window_of(provider)
    assert (start, end) == (u("2026-10-31T05:00:00Z"), u("2026-11-03T06:00:00Z"))  # CDT -> CST
    assert end - start == timedelta(days=3, hours=1)


def test_spring_forward_window_is_23_hours_short_on_the_transition_day():
    now = datetime(2026, 3, 1, tzinfo=UTC)
    _, provider = run({"start_date": "2026-03-07", "end_date": "2026-03-09"}, tz=CHICAGO, now=now)
    start, end = window_of(provider)
    assert (start, end) == (u("2026-03-07T06:00:00Z"), u("2026-03-10T05:00:00Z"))  # CST -> CDT
    assert end - start == timedelta(days=3) - timedelta(hours=1)


def test_the_repeated_hour_is_told_apart_by_its_zone_abbreviation():
    slots = [u("2026-11-01T06:30:00Z"), u("2026-11-01T07:30:00Z")]  # both 1:30 AM local
    result, _ = run({"start_date": "2026-11-01", "end_date": "2026-11-01"}, slots=slots, tz=CHICAGO, now=datetime(2026, 10, 1, tzinfo=UTC))
    assert spoken(result) == ["Sunday, November 1 at 1:30 AM CDT", "Sunday, November 1 at 1:30 AM CST"]


@pytest.mark.parametrize(
    "tz, first_day",
    [(CHICAGO, date(2026, 3, 6)), (CHICAGO, date(2026, 10, 30)), ("America/Havana", date(2026, 3, 6))],
    ids=["chicago-spring", "chicago-fall", "havana-spring"],
)
def test_consecutive_days_leave_no_gap_and_no_overlap_across_a_transition(tz, first_day):
    now = datetime(2026, 1, 1, tzinfo=UTC)
    windows = []
    for offset in range(5):
        day = (first_day + timedelta(days=offset)).isoformat()
        _, provider = run({"start_date": day, "end_date": day}, tz=tz, now=now)
        windows.append(window_of(provider))
    for (_, end), (next_start, _) in zip(windows, windows[1:], strict=False):
        assert end == next_start


def test_a_day_whose_local_midnight_does_not_exist_starts_at_its_first_real_instant():
    # Havana skips 00:00-01:00 on 8 Mar 2026, so that day begins at 01:00 local.
    now = datetime(2026, 1, 1, tzinfo=UTC)
    _, provider = run({"start_date": "2026-03-08", "end_date": "2026-03-08"}, tz="America/Havana", now=now)
    start, _ = window_of(provider)
    local = start.astimezone(ZoneInfo("America/Havana"))
    assert (local.date(), local.hour) == (date(2026, 3, 8), 1)


# --- midnight boundaries ----------------------------------------------------------------


@pytest.mark.parametrize(
    "now, today",
    [
        (datetime(2026, 11, 17, 18, 29, 59, tzinfo=UTC), "2026-11-17"),  # 23:59:59 IST
        (datetime(2026, 11, 17, 18, 30, 0, tzinfo=UTC), "2026-11-18"),  # 00:00:00 IST
        (datetime(2026, 11, 17, 18, 30, 1, tzinfo=UTC), "2026-11-18"),
    ],
)
def test_today_flips_at_local_midnight_not_at_utc_midnight(now, today):
    result, _ = run(now=now)
    assert result["searched_from"] == today


def test_the_window_end_is_exclusive_and_the_window_start_is_inclusive():
    args = {"start_date": "2026-11-20", "end_date": "2026-11-20"}  # 19 Nov 18:30Z .. 20 Nov 18:30Z
    slots = [
        u("2026-11-19T18:29:59Z"),  # one second before local midnight: previous day
        u("2026-11-19T18:30:00Z"),  # exactly local midnight: in
        u("2026-11-20T18:29:59.999999Z"),  # last microsecond: in
        u("2026-11-20T18:30:00Z"),  # exactly the end: out
    ]
    result, _ = run(args, slots=slots)
    assert result["slots_found"] == 2
    assert spoken(result) == ["Friday, November 20 at 12:00 AM IST", "Friday, November 20 at 11:59 PM IST"]


def test_days_are_grouped_by_local_date_not_utc_date():
    # All three slots share one UTC date, but 18:00Z is 23:30 IST on the 17th
    # while 19:00Z and 20:00Z are on the 18th in IST.
    slots = [u("2026-11-17T18:00:00Z"), u("2026-11-17T19:00:00Z"), u("2026-11-17T20:00:00Z")]
    result, _ = run(slots=slots)
    assert spoken(result) == [
        "Tuesday, November 17 at 11:30 PM IST",
        "Wednesday, November 18 at 12:30 AM IST",
        "Wednesday, November 18 at 1:30 AM IST",
    ]


# --- choosing offers --------------------------------------------------------------------


def test_three_offers_come_from_three_different_days():
    slots = [u(f"2026-11-{d}T{t}:00Z") for d, t in [(17, "09:00"), (17, "09:30"), (18, "09:00"), (18, "09:30"), (19, "09:00"), (20, "09:00")]]
    result, _ = run(slots=slots)
    assert result["slots_found"] == 6
    assert spoken(result) == [
        "Tuesday, November 17 at 2:30 PM IST",
        "Wednesday, November 18 at 2:30 PM IST",
        "Thursday, November 19 at 2:30 PM IST",
    ]


def test_many_slots_on_one_day_give_the_three_earliest():
    slots = [u(f"2026-11-17T{t}:00Z") for t in ("11:00", "09:00", "10:30", "09:30", "10:00")]  # unsorted on purpose
    result, _ = run(slots=slots)
    assert spoken(result) == [f"Tuesday, November 17 at {t} PM IST" for t in ("2:30", "3:00", "3:30")]


def test_when_there_are_fewer_days_than_offers_the_rest_come_from_the_earliest_slots():
    slots = [u("2026-11-17T09:00:00Z"), u("2026-11-17T09:30:00Z"), u("2026-11-17T10:00:00Z"), u("2026-11-19T09:00:00Z")]
    result, _ = run(slots=slots)
    assert spoken(result) == [
        "Tuesday, November 17 at 2:30 PM IST",
        "Tuesday, November 17 at 3:00 PM IST",
        "Thursday, November 19 at 2:30 PM IST",
    ]


@pytest.mark.parametrize("count", [1, 2])
def test_fewer_than_three_slots_offers_only_what_exists(count):
    slots = [u("2026-11-17T09:00:00Z"), u("2026-11-18T09:00:00Z")][:count]
    result, _ = run(slots=slots)
    assert result["status"] == "offers_available"
    assert len(result["offers"]) == count and result["slots_found"] == count


def test_no_slots_is_a_normal_result():
    result, provider = run(slots=[])
    assert result == {
        "status": "no_availability",
        "timezone": IST,
        "searched_from": "2026-11-17",
        "searched_to": "2026-11-23",
    }
    assert len(provider.calls) == 1


# --- validating what the provider returns -------------------------------------------------


def test_naive_slots_are_rejected():
    naive = datetime(2026, 11, 18, 9, 0)  # no tzinfo: which zone? unknowable
    result, _ = run(slots=[naive, u("2026-11-19T09:00:00Z")])
    assert result["slots_found"] == 1
    assert spoken(result) == ["Thursday, November 19 at 2:30 PM IST"]


def test_slots_before_the_effective_start_are_rejected():
    slots = [
        u("2026-11-17T06:00:30Z"),  # inside the 1-minute future buffer
        u("2026-11-17T06:00:59Z"),
        u("2026-11-17T06:01:00Z"),  # exactly the effective start: in
    ]
    result, _ = run(slots=slots)
    assert result["slots_found"] == 1
    assert spoken(result) == ["Tuesday, November 17 at 11:31 AM IST"]


def test_slots_before_the_requested_start_date_are_rejected():
    result, _ = run({"start_date": "2026-11-20"}, slots=[u("2026-11-19T18:29:00Z"), u("2026-11-20T09:00:00Z")])
    assert result["slots_found"] == 1


def test_slots_at_or_after_the_requested_end_are_rejected():
    # Default window ends at 2026-11-23T18:30:00Z (the end is exclusive).
    result, _ = run(slots=[u("2026-11-23T18:30:00Z"), u("2026-11-24T09:00:00Z"), u("2026-11-23T18:29:59Z")])
    assert result["slots_found"] == 1
    assert spoken(result) == ["Monday, November 23 at 11:59 PM IST"]


def test_slots_that_are_not_in_the_future_are_rejected():
    slots = [u("2026-11-16T09:00:00Z"), NOW, u("2026-11-17T05:59:59Z")]  # yesterday, exactly now, just past
    result, _ = run(slots=slots)
    assert result["status"] == "no_availability"


def test_the_future_check_is_an_independent_guard_in_the_validator():
    # check_availability always starts its window after "now", which already hides
    # past slots. The validator must not depend on that: given a window that starts
    # in the past, it must still refuse slots that are not strictly after "now".
    from app.services.availability import _validated_slots

    kept = _validated_slots(
        [NOW - timedelta(minutes=30), NOW, NOW + timedelta(seconds=1)],
        window_start=NOW - timedelta(hours=1),
        window_end=NOW + timedelta(hours=1),
        now=NOW,
    )
    assert kept == [NOW + timedelta(seconds=1)]


def test_valid_slots_are_sorted_and_deduplicated_even_across_zone_representations():
    ist = ZoneInfo(IST)
    slots = [
        u("2026-11-18T09:00:00Z"),
        u("2026-11-17T09:00:00Z"),
        u("2026-11-17T09:00:00Z"),  # exact duplicate
        u("2026-11-17T09:00:00Z").astimezone(ist),  # the same instant in another zone
        u("2026-11-17T09:00:00Z").astimezone(ZoneInfo(CHICAGO)),
    ]
    result, _ = run(slots=slots)
    assert result["slots_found"] == 2
    assert spoken(result) == ["Tuesday, November 17 at 2:30 PM IST", "Wednesday, November 18 at 2:30 PM IST"]


@pytest.mark.parametrize("junk", ["2026-11-18T09:00:00Z", None, 1795000000, date(2026, 11, 18), {"start_time": "x"}, [u("2026-11-18T09:00:00Z")]])
def test_items_that_are_not_datetimes_are_rejected(junk):
    result, _ = run(slots=[junk, u("2026-11-19T09:00:00Z")])
    assert result["slots_found"] == 1


def test_when_every_returned_slot_is_invalid_the_answer_is_no_availability():
    result, _ = run(slots=[datetime(2026, 11, 18, 9, 0), u("2026-11-01T09:00:00Z"), "junk"])
    assert result["status"] == "no_availability"


@pytest.mark.parametrize("bad", [{"collection": []}, "slots", 5, iter([u("2026-11-18T09:00:00Z")])])
def test_a_provider_that_does_not_return_a_list_is_a_bad_response(bad):
    provider = FakeProvider(result=bad)
    with pytest.raises(SchedulingUnavailable) as exc:
        run(provider=provider)
    assert exc.value.failure is SchedulingFailure.BAD_RESPONSE


@pytest.mark.parametrize("failure", list(SchedulingFailure))
def test_provider_failures_propagate_with_their_category(failure):
    provider = FakeProvider(error=SchedulingUnavailable(failure))
    with pytest.raises(SchedulingUnavailable) as exc:
        run(provider=provider)
    assert exc.value.failure is failure


def test_rejection_logging_counts_slots_but_never_prints_them(caplog):
    import logging

    with caplog.at_level(logging.WARNING):
        run(slots=[datetime(2026, 11, 18, 9, 0), "secret-junk-31", u("2026-11-19T09:00:00Z")])
    assert "Dropped 2 invalid slot(s)" in caplog.text
    assert "secret-junk-31" not in caplog.text and "2026-11-18" not in caplog.text


# --- the clock must be timezone-aware ------------------------------------------------------


def test_a_naive_clock_is_rejected_with_a_clear_deterministic_error():
    provider = FakeProvider()
    with pytest.raises(ValueError, match="now must be a timezone-aware datetime") as first:
        run(now=datetime(2026, 11, 17, 6, 0), provider=provider)
    with pytest.raises(ValueError) as second:
        run(now=datetime(1999, 1, 1), provider=provider)
    assert str(first.value) == str(second.value)  # same message whatever the input
    assert provider.calls == []  # nothing happens before the clock is validated


@pytest.mark.skipif(
    not hasattr(time, "tzset"),
    reason="time.tzset does not exist on Windows",
)
def test_a_naive_clock_is_rejected_whatever_the_computers_timezone(monkeypatch):
    original_tz = os.environ.get("TZ")

    try:
        for zone in ("UTC", "Asia/Kolkata", "America/Chicago"):
            monkeypatch.setenv("TZ", zone)
            time.tzset()

            with pytest.raises(ValueError, match="timezone-aware"):
                run(now=datetime(2026, 11, 17, 6, 0))
    finally:
        if original_tz is None:
            os.environ.pop("TZ", None)
        else:
            os.environ["TZ"] = original_tz

        time.tzset()


def test_a_tzinfo_that_yields_no_offset_counts_as_naive():
    class NoOffset(tzinfo):
        def utcoffset(self, dt):
            return None

        def dst(self, dt):
            return None

        def tzname(self, dt):
            return None

    with pytest.raises(ValueError, match="timezone-aware"):
        run(now=datetime(2026, 11, 17, 6, 0, tzinfo=NoOffset()))


@pytest.mark.parametrize("not_a_datetime", ["2026-11-17T06:00:00Z", 1795000000, None, date(2026, 11, 17)])
def test_a_clock_that_is_not_a_datetime_is_rejected(not_a_datetime):
    with pytest.raises(TypeError, match="now must be a datetime"):
        run(now=not_a_datetime)


def test_any_aware_zone_for_the_clock_gives_the_same_answer():
    slots = [u("2026-11-17T09:00:00Z")]
    reference, ref_provider = run(slots=slots)
    for zone in ("Asia/Tokyo", CHICAGO, IST, "UTC"):
        result, provider = run(slots=slots, now=NOW.astimezone(ZoneInfo(zone)))
        assert result == reference and provider.calls == ref_provider.calls


# --- invalid timezone configuration ----------------------------------------------------------


@pytest.mark.parametrize("name", [None, "", "   ", "Not/AZone", "../../etc/passwd", "Asia/Calcutta\x00", "/etc/localtime", 'UTC"; DROP'])
def test_an_unusable_timezone_setting_fails_closed_before_the_provider_is_called(name):
    provider = FakeProvider([u("2026-11-17T09:00:00Z")])
    with pytest.raises(SchedulingUnavailable) as exc:
        run(tz=name, provider=provider)
    assert exc.value.failure is SchedulingFailure.NOT_CONFIGURED
    assert provider.calls == []


def test_surrounding_whitespace_in_the_timezone_setting_is_tolerated():
    result, _ = run(tz="  Asia/Calcutta  ")
    assert result["timezone"] == "Asia/Calcutta"


# --- architecture: the service must stay independent -------------------------------------------

FORBIDDEN_ROOTS = {"fastapi", "starlette", "httpx"}
FORBIDDEN_APP_PREFIXES = ("app.integrations", "app.schemas", "app.api", "app.core", "app.main")


def _imports(path: str) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(Path(path).read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            names.add(node.module)
    return names


@pytest.mark.parametrize("module", [availability_module, scheduling_module], ids=["availability", "scheduling"])
def test_module_source_imports_no_framework_http_provider_or_vapi_code(module):
    imported = _imports(module.__file__)
    assert not {n for n in imported if n.split(".")[0] in FORBIDDEN_ROOTS}
    assert not {n for n in imported if n.startswith(FORBIDDEN_APP_PREFIXES)}
    assert not {n for n in imported if "calendly" in n.lower() or "vapi" in n.lower()}


def test_availability_may_only_import_the_scheduling_abstraction_from_the_app():
    app_imports = {n for n in _imports(availability_module.__file__) if n.startswith("app.")}
    assert app_imports == {"app.services.scheduling"}


def test_importing_the_service_loads_no_framework_http_or_provider_modules():
    backend_dir = Path(availability_module.__file__).parents[2]
    code = (
        "import sys, app.services.availability\n"
        "bad = sorted(m for m in sys.modules if m.split('.')[0] in {'fastapi','starlette','httpx'}"
        " or m.startswith(('app.integrations','app.schemas','app.api','app.core')))\n"
        "print(','.join(bad))"
    )
    out = subprocess.run(
        [sys.executable, "-c", code], cwd=backend_dir, capture_output=True, text=True, check=True
    )
    assert out.stdout.strip() == ""


def test_the_calendly_adapter_uses_the_applications_failure_types():
    from app.integrations.scheduling import calendly

    assert calendly.SchedulingFailure is SchedulingFailure
    assert calendly.SchedulingUnavailable is SchedulingUnavailable
    assert callable(calendly.CalendlyClient.get_available_times)  # satisfies SchedulingProvider
