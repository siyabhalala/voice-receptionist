"""CalendlyClient on its own, with mocked HTTP. Complements tests/test_tool_calls.py,
which sees only the neutral "scheduling_unavailable" status, by checking the exact
failure category and the request hygiene. All values are SYNTHETIC."""

import logging
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from pydantic import SecretStr

from app.integrations.scheduling.calendly import (
    CalendlyClient,
    SchedulingFailure,
    SchedulingUnavailable,
)

URI = "https://api.calendly.com/event_types/SYNTHETIC-TEST-EVENT-TYPE"
START = datetime(2026, 11, 17, 6, 1, tzinfo=UTC)
END = START + timedelta(days=7)


def client_with(handler, **kwargs):
    defaults = {"api_token": SecretStr("synthetic-token"), "event_type_uri": URI}
    return CalendlyClient(**{**defaults, **kwargs}, transport=httpx.MockTransport(handler))


def failure_of(client) -> SchedulingFailure:
    with pytest.raises(SchedulingUnavailable) as excinfo:
        client.get_available_times(START, END)
    return excinfo.value.failure


@pytest.mark.parametrize(
    "status, expected",
    [
        (401, SchedulingFailure.AUTH_FAILED),
        (403, SchedulingFailure.AUTH_FAILED),
        (429, SchedulingFailure.RATE_LIMITED),
        (400, SchedulingFailure.UPSTREAM_ERROR),
        (404, SchedulingFailure.UPSTREAM_ERROR),
        (500, SchedulingFailure.UPSTREAM_ERROR),
        (503, SchedulingFailure.UPSTREAM_ERROR),
    ],
)
def test_status_codes_map_to_failure_categories(status, expected):
    assert failure_of(client_with(lambda r: httpx.Response(status))) is expected


def test_timeout_and_network_errors_have_their_own_categories():
    def timeout(request):
        raise httpx.ConnectTimeout("t", request=request)

    def network(request):
        raise httpx.ConnectError("n", request=request)

    assert failure_of(client_with(timeout)) is SchedulingFailure.TIMEOUT
    assert failure_of(client_with(network)) is SchedulingFailure.NETWORK


def test_redirects_are_not_followed_so_the_token_cannot_be_forwarded():
    seen = []

    def handler(request):
        seen.append(request.url.host)
        if request.url.host == "api.calendly.com":
            return httpx.Response(302, headers={"Location": "https://evil.example/steal"})
        return httpx.Response(200, json={"collection": []})

    assert failure_of(client_with(handler)) is SchedulingFailure.UPSTREAM_ERROR
    assert seen == ["api.calendly.com"]  # evil.example was never contacted


def test_unconfigured_client_fails_before_any_network_call():
    def must_not_run(request):
        raise AssertionError("network call attempted")

    for kwargs in ({"api_token": None}, {"api_token": SecretStr(" ")}, {"event_type_uri": None}):
        assert failure_of(client_with(must_not_run, **kwargs)) is SchedulingFailure.NOT_CONFIGURED


def test_successful_response_is_parsed_sorted_deduplicated_and_utc():
    body = {
        "collection": [
            {"status": "available", "start_time": "2026-11-18T10:00:00.000000Z"},
            {"status": "available", "start_time": "2026-11-17T09:00:00.000000Z"},
            {"status": "available", "start_time": "2026-11-17T09:00:00.000000Z"},
        ]
    }
    slots = client_with(lambda r: httpx.Response(200, json=body)).get_available_times(START, END)
    assert slots == [
        datetime(2026, 11, 17, 9, 0, tzinfo=UTC),
        datetime(2026, 11, 18, 10, 0, tzinfo=UTC),
    ]


def test_window_longer_than_calendlys_31_day_limit_is_refused_locally():
    client = client_with(lambda r: pytest.fail("should not be sent"))
    with pytest.raises(ValueError):
        client.get_available_times(START, START + timedelta(days=32))
    with pytest.raises(ValueError):
        client.get_available_times(END, START)


def test_token_is_not_exposed_by_the_exceptions_or_repr():
    client = client_with(lambda r: httpx.Response(401, text="synthetic-token"))
    with pytest.raises(SchedulingUnavailable) as excinfo:
        client.get_available_times(START, END)
    assert "synthetic-token" not in str(excinfo.value) + repr(excinfo.value)


@pytest.mark.parametrize("which", ["start", "end", "both"])
def test_naive_window_datetimes_are_rejected_not_read_in_the_computers_timezone(which):
    # A naive datetime has no zone; silently using the machine's zone would send a
    # different time to Calendly on different computers.
    client = client_with(lambda r: pytest.fail("must not be sent"))
    naive_start, naive_end = datetime(2026, 11, 17, 6, 1), datetime(2026, 11, 24, 6, 1)
    start = naive_start if which in ("start", "both") else START
    end = naive_end if which in ("end", "both") else END
    with pytest.raises(ValueError, match="timezone-aware"):
        client.get_available_times(start, end)


# --- API token format: printable ASCII only --------------------------------------------
# A token with a non-ASCII or control character can never be a valid Calendly token and
# would crash header encoding (or inject header lines). It is treated as "not configured".

@pytest.mark.parametrize(
    "token",
    [
        "tok-ZQ91\u2019rest-ZQ91",  # non-ASCII (a pasted smart quote)
        "caf\u00e9-ZQ91-token",  # non-ASCII letter
        "tok-ZQ91\nrest-ZQ91",  # newline inside the token
        "tok-ZQ91\r\nX-Injected: 1-ZQ91",  # CRLF header-injection attempt
        "tok-ZQ91 rest-ZQ91",  # interior space
        "tok-ZQ91\trest-ZQ91",  # tab
        "tok-ZQ91\x00rest-ZQ91",  # NUL control character
    ],
    ids=["non-ascii-quote", "non-ascii-letter", "newline", "crlf-injection", "space", "tab", "nul"],
)
def test_invalid_token_is_not_configured_sends_nothing_and_is_never_logged(token, caplog):
    requests: list[httpx.Request] = []

    def handler(request):
        requests.append(request)
        return httpx.Response(200, json={"collection": []})

    client = client_with(handler, api_token=SecretStr(token))
    with caplog.at_level(logging.DEBUG):
        failure = failure_of(client)

    assert failure is SchedulingFailure.NOT_CONFIGURED
    assert requests == []  # no HTTP request of any kind
    assert "not_configured" in caplog.text  # control: the failure was logged ...
    assert "ZQ91" not in caplog.text  # ... without any part of the token


def test_ordinary_ascii_token_is_accepted_and_sent_as_a_bearer_header():
    token = "tok-ZQ91.valid_Token~+/=0123456789"  # typical token punctuation
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        return httpx.Response(
            200, json={"collection": [{"status": "available", "start_time": "2026-11-18T09:00:00.000000Z"}]}
        )

    slots = client_with(handler, api_token=SecretStr(token)).get_available_times(START, END)
    assert len(seen) == 1
    assert seen[0].headers["authorization"] == f"Bearer {token}"
    assert slots == [datetime(2026, 11, 18, 9, 0, tzinfo=UTC)]


def test_whitespace_around_an_otherwise_valid_token_is_stripped_not_rejected():
    # A trailing newline is common when a value is copied into .env.
    seen: list[httpx.Request] = []

    def handler(request):
        seen.append(request)
        return httpx.Response(200, json={"collection": []})

    client_with(handler, api_token=SecretStr("  tok-ZQ91\n")).get_available_times(START, END)
    assert seen[0].headers["authorization"] == "Bearer tok-ZQ91"
