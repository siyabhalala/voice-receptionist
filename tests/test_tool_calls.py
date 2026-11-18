"""Vapi `tool-calls` + check_availability, end to end through the webhook.

Calendly is replaced by httpx.MockTransport, so NO real Calendly request, no
booking and no Vapi call happens. All payloads and credentials are SYNTHETIC;
the payload shape follows https://docs.vapi.ai/tools/custom-tools but is not
captured from a real Vapi delivery.
"""

import json
import logging

import httpx
import pytest

from conftest import (
    TEST_CALENDLY_TOKEN,
    TEST_EVENT_TYPE_URI,
    calendly_json,
)

URL = "/webhooks/vapi"
AVAIL = "check_availability"


def tool_call(call_id="call_abc", name=AVAIL, arguments=None):
    return {
        "id": call_id,
        "type": "function",
        "function": {"name": name, "arguments": {} if arguments is None else arguments},
    }


def tool_message(*calls):
    return {"message": {"type": "tool-calls", "call": {"id": "vapi-call-1"}, "toolCallList": list(calls)}}


def one_result(response):
    assert response.status_code == 200
    results = response.json()["results"]
    assert len(results) == 1
    return results[0]


# --- 1-3: valid call, toolCallId preserved, Vapi response structure -----------


def test_valid_check_availability_returns_offers(slots_client):
    client, _ = slots_client
    r = client.post(URL, json=tool_message(tool_call()))
    res = one_result(r)
    assert set(res) == {"toolCallId", "result"}  # no "error", no extras
    assert isinstance(res["result"], str)
    assert "\n" not in res["result"]  # Vapi wants a single-line string
    data = json.loads(res["result"])
    assert data["status"] == "offers_available"
    assert data["timezone"] == "Asia/Calcutta"
    assert [o["spoken"] for o in data["offers"]] == [
        "Tuesday, November 17 at 2:30 PM IST",
        "Tuesday, November 17 at 3:00 PM IST",
        "Wednesday, November 18 at 3:30 PM IST",
    ]


def test_tool_call_id_is_preserved_exactly(slots_client):
    client, _ = slots_client
    odd_id = "toolu_01DTPAzUm5Gk3zxrpJ969oMF"
    assert one_result(client.post(URL, json=tool_message(tool_call(odd_id))))["toolCallId"] == odd_id


def test_response_validates_against_documented_vapi_shape(slots_client):
    client, _ = slots_client
    body = client.post(URL, json=tool_message(tool_call())).json()
    assert list(body) == ["results"]
    assert all(isinstance(v, str) for v in body["results"][0].values())


def test_calendly_request_uses_trusted_config_and_documented_parameters(slots_client):
    client, seen = slots_client
    client.post(URL, json=tool_message(tool_call()))
    assert len(seen) == 1
    req = seen[0]
    assert req.method == "GET"
    assert str(req.url).startswith("https://api.calendly.com/event_type_available_times?")
    assert req.url.params["event_type"] == TEST_EVENT_TYPE_URI
    assert req.headers["authorization"] == f"Bearer {TEST_CALENDLY_TOKEN}"
    # Fixed clock is 06:00 UTC: window starts one minute later (must be in the future)
    # and ends at local midnight after the 7th day (18:30 UTC on 23 Nov for IST).
    assert req.url.params["start_time"] == "2026-11-17T06:01:00.000000Z"
    assert req.url.params["end_time"] == "2026-11-23T18:30:00.000000Z"


def test_caller_cannot_choose_the_event_type_or_other_settings(slots_client):
    client, seen = slots_client
    evil = tool_call(arguments={"event_type": "https://api.calendly.com/event_types/OTHER", "token": "x"})
    assert one_result(client.post(URL, json=tool_message(evil)))["toolCallId"] == "call_abc"
    assert seen[0].url.params["event_type"] == TEST_EVENT_TYPE_URI


def test_date_arguments_set_the_window(slots_client):
    client, seen = slots_client
    args = {"start_date": "2026-11-20", "end_date": "2026-11-21"}
    client.post(URL, json=tool_message(tool_call(arguments=args)))
    # 20 Nov 00:00 IST = 19 Nov 18:30 UTC ... end of 21 Nov IST = 21 Nov 18:30 UTC
    assert seen[0].url.params["start_time"] == "2026-11-19T18:30:00.000000Z"
    assert seen[0].url.params["end_time"] == "2026-11-21T18:30:00.000000Z"


def test_arguments_sent_as_a_json_string_are_accepted(tool_client_factory):
    # Slot is inside the requested window (20-26 Nov IST); slots outside it are dropped.
    body = calendly_json("2026-11-20T09:00:00.000000Z")
    client, seen = tool_client_factory(lambda r: httpx.Response(200, json=body))
    call = tool_call(arguments='{"start_date": "2026-11-20"}')
    assert json.loads(one_result(client.post(URL, json=tool_message(call)))["result"])["status"] == "offers_available"
    assert seen[0].url.params["start_time"] == "2026-11-19T18:30:00.000000Z"


# --- 4: invalid arguments --------------------------------------------------------


@pytest.mark.parametrize(
    "arguments",
    [
        {"start_date": "next tuesday"},
        {"start_date": 12345},
        {"start_date": "2026-11-20", "end_date": "2026-11-19"},  # end before start
        {"end_date": "2026-11-10"},  # whole range in the past
        {"start_date": "2026-11-20", "end_date": "2026-12-20"},  # wider than 14 days
        "not json at all",
        "[1, 2]",  # JSON, but not an object
    ],
)
def test_invalid_arguments_return_error_and_never_call_calendly(slots_client, arguments):
    client, seen = slots_client
    res = one_result(client.post(URL, json=tool_message(tool_call("c1", arguments=arguments))))
    assert res["toolCallId"] == "c1"
    assert set(res) == {"toolCallId", "error"}
    assert res["error"].startswith("Invalid arguments")
    assert "\n" not in res["error"]
    assert seen == []


# --- 5: unknown tool -------------------------------------------------------------


def test_unknown_tool_returns_error_for_that_call(slots_client):
    client, seen = slots_client
    res = one_result(client.post(URL, json=tool_message(tool_call("c9", name="book_appointment"))))
    assert res == {"toolCallId": "c9", "error": "Unknown tool."}
    assert seen == []


# --- 6: several tool calls in one message ----------------------------------------


def test_multiple_tool_calls_each_get_their_own_result_in_order(slots_client):
    client, seen = slots_client
    body = tool_message(
        tool_call("first"),
        tool_call("second", name="nope"),
        tool_call("third", arguments={"start_date": "garbage"}),
        tool_call("fourth"),
    )
    r = client.post(URL, json=body)
    assert r.status_code == 200  # a failing tool never changes the HTTP status
    results = r.json()["results"]
    assert [x["toolCallId"] for x in results] == ["first", "second", "third", "fourth"]
    assert "result" in results[0] and "result" in results[3]
    assert results[1]["error"] == "Unknown tool."
    assert results[2]["error"].startswith("Invalid arguments")
    assert len(seen) == 2  # only the two valid calls reached Calendly


def test_a_malformed_item_with_an_id_gets_an_error_and_others_still_work(slots_client):
    client, _ = slots_client
    body = tool_message({"id": "bad", "function": "oops"}, tool_call("good"))
    results = client.post(URL, json=body).json()["results"]
    assert results[0] == {"toolCallId": "bad", "error": "Invalid tool call."}
    assert results[1]["toolCallId"] == "good" and "result" in results[1]


# --- malformed envelopes ---------------------------------------------------------


def test_item_without_an_id_is_skipped_not_answered(slots_client):
    client, _ = slots_client
    no_id = {"type": "function", "function": {"name": AVAIL, "arguments": {}}}
    results = client.post(URL, json=tool_message(no_id, tool_call("keep"))).json()["results"]
    assert [x["toolCallId"] for x in results] == ["keep"]


# --- tool-calls envelope problems: ALWAYS HTTP 200 (Vapi ignores other statuses) ---
# Protocol limitation: Vapi documents no reply for a call without a toolCallId. We
# answer with the documented outer shape and zero entries, and invent nothing.

EMPTY_REPLY = {"results": []}


@pytest.mark.parametrize(
    "message",
    [
        {"type": "tool-calls"},  # no list
        {"type": "tool-calls", "toolCallList": []},
        {"type": "tool-calls", "toolCallList": None},
        {"type": "tool-calls", "toolCallList": ["junk", 7, {"function": {}}, {"id": ""}, {"id": 5}]},
        {"type": "tool-calls", "toolCallList": "nope"},  # wrong type: fails FastAPI validation
        {"type": "tool-calls", "toolCallList": {"id": "x"}},  # wrong type: an object, not a list
        {"type": "tool-calls", "toolCallList": 12},
    ],
    ids=["missing", "empty", "null", "no-usable-ids", "string", "object", "number"],
)
def test_nothing_identifiable_gets_200_with_empty_results_and_echoes_nothing(slots_client, message):
    client, seen = slots_client
    r = client.post(URL, json={"message": {**message, "note": "caller said 555-0100"}})
    assert r.status_code == 200
    assert r.json() == EMPTY_REPLY  # documented outer shape, no invented toolCallId
    assert "555-0100" not in r.text
    assert seen == []  # nothing was executed


@pytest.mark.parametrize(
    "call_field",
    ["not-an-object", 42, ["a"], {"id": ""}, {"id": 123}, {"id": "x" * 201}],
    ids=["string", "number", "list", "empty-id", "int-id", "long-id"],
)
def test_malformed_call_object_still_answers_every_identifiable_tool_call(slots_client, call_field):
    # The ENVELOPE is invalid (so it used to 422 and every call was lost), yet two
    # calls carry good ids. Each must get its own matching result; none may run.
    client, seen = slots_client
    body = tool_message(tool_call("first"), tool_call("second", name="nope"))
    body["message"]["call"] = call_field
    r = client.post(URL, json=body)
    assert r.status_code == 200
    assert r.json() == {
        "results": [
            {"toolCallId": "first", "error": "Invalid request."},
            {"toolCallId": "second", "error": "Invalid request."},
        ]
    }
    assert seen == []  # an invalid envelope never reaches Calendly


def test_invalid_envelope_skips_items_without_ids_and_invents_no_id(slots_client):
    client, _ = slots_client
    no_id = {"type": "function", "function": {"name": AVAIL, "arguments": {}}}
    body = tool_message(no_id, tool_call("keep"), "junk")
    body["message"]["call"] = "bad"
    results = client.post(URL, json=body).json()["results"]
    assert results == [{"toolCallId": "keep", "error": "Invalid request."}]


def test_every_tool_calls_failure_shape_is_http_200_with_only_a_results_key(slots_client):
    client, _ = slots_client
    bodies = [
        {"message": {"type": "tool-calls"}},
        {"message": {"type": "tool-calls", "toolCallList": "x"}},
        {"message": {"type": "tool-calls", "call": "x", "toolCallList": [{"id": "a"}]}},
        tool_message(tool_call("a", name="nope")),
        tool_message(tool_call("a", arguments={"start_date": "garbage"})),
        tool_message({"id": "a", "function": 5}),
    ]
    for body in bodies:
        r = client.post(URL, json=body)
        assert r.status_code == 200, body
        assert list(r.json()) == ["results"], body


def test_invalid_envelope_reply_still_requires_authentication(slots_client):
    client, seen = slots_client
    body = tool_message(tool_call("a"))
    body["message"]["call"] = "bad"
    r = client.post(URL, json=body, headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401  # never a 200 with results for an unauthenticated caller
    assert "results" not in r.text
    assert seen == []


def test_unidentifiable_bodies_keep_the_normal_422(slots_client):
    # Not recognisably a tool-calls message, so there is nothing to answer per call.
    client, _ = slots_client
    no_type = {"message": {"toolCallList": [tool_call("a")]}}
    assert client.post(URL, json=no_type).status_code == 422
    assert client.post(URL, json={"nothing": 1}).status_code == 422
    assert client.post(URL, content=b"{not json", headers={"content-type": "application/json"}).status_code == 422


def test_other_event_types_with_invalid_envelopes_still_get_422(slots_client):
    client, _ = slots_client
    r = client.post(URL, json={"message": {"type": "status-update", "call": "bad", "toolCallList": [{"id": "a"}]}})
    assert r.status_code == 422
    assert r.json()["error"] == "validation_error"


# --- 7-8: slots / no slots -------------------------------------------------------


def test_offers_are_capped_at_three_and_spread_over_days(monkeypatch, tool_client_factory):
    times = [f"2026-11-1{d}T09:{m}:00.000000Z" for d in (7, 8, 9) for m in ("00", "30")]
    times.append("2026-11-20T09:00:00.000000Z")
    client, _ = tool_client_factory(lambda r: httpx.Response(200, json=calendly_json(*times)))
    data = json.loads(one_result(client.post(URL, json=tool_message(tool_call())))["result"])
    assert data["slots_found"] == 7
    assert [o["spoken"] for o in data["offers"]] == [
        "Tuesday, November 17 at 2:30 PM IST",
        "Wednesday, November 18 at 2:30 PM IST",
        "Thursday, November 19 at 2:30 PM IST",
    ]


def test_no_available_slots_is_a_normal_result_not_an_error(tool_client_factory):
    client, _ = tool_client_factory(lambda r: httpx.Response(200, json={"collection": []}))
    res = one_result(client.post(URL, json=tool_message(tool_call())))
    assert "error" not in res
    data = json.loads(res["result"])
    assert data == {
        "status": "no_availability",
        "timezone": "Asia/Calcutta",
        "searched_from": "2026-11-17",
        "searched_to": "2026-11-23",
    }


def test_slots_that_are_not_available_are_not_offered(tool_client_factory):
    body = calendly_json("2026-11-17T09:00:00.000000Z", status="unavailable")
    client, _ = tool_client_factory(lambda r: httpx.Response(200, json=body))
    data = json.loads(one_result(client.post(URL, json=tool_message(tool_call())))["result"])
    assert data["status"] == "no_availability"


def test_times_are_spoken_in_the_configured_zone_not_a_hardcoded_one(tool_client_factory):
    body = calendly_json("2026-11-17T20:00:00.000000Z")  # 2:00 PM in Chicago (CST)
    client, _ = tool_client_factory(
        lambda r: httpx.Response(200, json=body), calendly_timezone="America/Chicago"
    )
    data = json.loads(one_result(client.post(URL, json=tool_message(tool_call())))["result"])
    assert data["timezone"] == "America/Chicago"
    assert data["offers"][0]["spoken"] == "Tuesday, November 17 at 2:00 PM CST"


# --- 9-11: Calendly failures -> neutral status, no leak ---------------------------

LEAKY_BODY = {"title": "Unauthenticated", "message": f"bad token {TEST_CALENDLY_TOKEN} secret-detail-91"}


def _raise_timeout(request):
    raise httpx.ReadTimeout("took too long", request=request)


def _raise_connect(request):
    raise httpx.ConnectError("boom https://api.calendly.com/?token=secret-detail-91", request=request)


@pytest.mark.parametrize(
    "handler",
    [
        lambda r: httpx.Response(401, json=LEAKY_BODY),  # authentication error
        lambda r: httpx.Response(403, json=LEAKY_BODY),  # insufficient permission
        lambda r: httpx.Response(429, json=LEAKY_BODY, headers={"Retry-After": "30"}),  # rate limit
        lambda r: httpx.Response(500, text="secret-detail-91 stack trace"),  # service error
        lambda r: httpx.Response(404, json=LEAKY_BODY),  # unknown event type
        _raise_timeout,
        _raise_connect,
        lambda r: httpx.Response(200, text="<html>secret-detail-91</html>"),  # not JSON
        lambda r: httpx.Response(200, json={"unexpected": "secret-detail-91"}),  # no collection
        lambda r: httpx.Response(200, json=["secret-detail-91"]),  # wrong top-level type
    ],
    ids=["401", "403", "429", "500", "404", "timeout", "network", "not-json", "no-collection", "wrong-type"],
)
def test_calendly_failures_become_scheduling_unavailable_without_leaking(tool_client_factory, handler):
    client, seen = tool_client_factory(handler)
    r = client.post(URL, json=tool_message(tool_call("cX")))
    res = one_result(r)
    assert res["toolCallId"] == "cX"
    assert json.loads(res["result"]) == {"status": "scheduling_unavailable"}
    assert len(seen) <= 1  # no automatic retry
    assert "secret-detail-91" not in r.text
    assert TEST_CALENDLY_TOKEN not in r.text


def test_one_failing_call_does_not_stop_the_others(tool_client_factory):
    client, _ = tool_client_factory(lambda r: httpx.Response(429))
    r = client.post(URL, json=tool_message(tool_call("a"), tool_call("b", name="nope")))
    results = r.json()["results"]
    assert json.loads(results[0]["result"]) == {"status": "scheduling_unavailable"}
    assert results[1] == {"toolCallId": "b", "error": "Unknown tool."}


def test_malformed_items_in_the_calendly_list_are_skipped(tool_client_factory):
    body = {
        "collection": [
            "junk",
            {"status": "available", "start_time": "not a date"},
            {"status": "available", "start_time": "2026-11-17T09:00:00"},  # no zone: untrusted
            {"status": "available", "start_time": "2026-11-17T09:00:00.000000Z"},
        ]
    }
    client, _ = tool_client_factory(lambda r: httpx.Response(200, json=body))
    data = json.loads(one_result(client.post(URL, json=tool_message(tool_call())))["result"])
    assert data["slots_found"] == 1


# --- 12: missing / unusable configuration ----------------------------------------


@pytest.mark.parametrize(
    "overrides",
    [
        {"calendly_api_token": None},
        {"calendly_api_token": "   "},
        {"calendly_event_type_uri": None},
        {"calendly_event_type_uri": ""},
        {"calendly_event_type_uri": "https://evil.example/event_types/abc"},  # wrong host
        {"calendly_event_type_uri": "https://api.calendly.com/users/abc"},  # not an event type
        {"calendly_timezone": None},
        {"calendly_timezone": "Not/AZone"},
    ],
    ids=["no-token", "blank-token", "no-uri", "blank-uri", "foreign-host", "not-event-type", "no-tz", "bad-tz"],
)
def test_missing_or_unusable_configuration_fails_closed(tool_client_factory, overrides):
    client, seen = tool_client_factory(lambda r: httpx.Response(200, json=calendly_json()), **overrides)
    res = one_result(client.post(URL, json=tool_message(tool_call())))
    assert json.loads(res["result"]) == {"status": "scheduling_unavailable"}
    assert seen == []  # the token is never sent anywhere without valid config


# --- security: authentication still comes first ------------------------------------


def test_unauthenticated_tool_call_is_rejected_and_never_reaches_calendly(slots_client):
    client, seen = slots_client
    r = client.post(URL, json=tool_message(tool_call()), headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401
    assert r.json() == {"error": "unauthorized", "service": "anderson-voice-receptionist"}
    assert seen == []


def test_missing_authorization_header_is_rejected(monkeypatch, tool_client_factory):
    client, seen = tool_client_factory(lambda r: httpx.Response(200, json=calendly_json()))
    client.headers.pop("Authorization")
    assert client.post(URL, json=tool_message(tool_call())).status_code == 401
    assert seen == []


# --- privacy: logs and responses ---------------------------------------------------


@pytest.fixture
def failing_calendly_client(monkeypatch):
    # Built in a fixture because create_app() resets logging (see conftest).
    from conftest import build_tool_client

    return build_tool_client(monkeypatch, lambda r: httpx.Response(401, json=LEAKY_BODY))


def test_token_and_calendly_body_never_appear_in_logs(failing_calendly_client, caplog):
    client, _ = failing_calendly_client
    with caplog.at_level(logging.DEBUG):
        r = client.post(URL, json=tool_message(tool_call()))
    assert "Calendly availability lookup failed: auth_failed" in caplog.text  # control: it logged
    assert TEST_CALENDLY_TOKEN not in caplog.text + r.text
    assert "secret-detail-91" not in caplog.text + r.text


def test_caller_data_in_arguments_is_not_logged(slots_client, caplog):
    client, _ = slots_client
    with caplog.at_level(logging.DEBUG):
        client.post(URL, json=tool_message(tool_call(arguments={"start_date": "caller-note-555-0100"})))
    assert "555-0100" not in caplog.text


# --- unexpected crash inside a tool -------------------------------------------------


def test_unexpected_handler_crash_gives_a_generic_error_and_leaks_nothing(monkeypatch, caplog):
    from app.api.routes.webhooks import get_tool_dispatcher
    from app.main import create_app
    from app.services.tool_dispatch import ToolDispatcher
    from conftest import TEST_WEBHOOK_SECRET, use_webhook_secret
    from fastapi.testclient import TestClient

    def crashing(arguments):
        raise RuntimeError("internal-detail-77 /srv/app/secret.py")

    use_webhook_secret(monkeypatch, TEST_WEBHOOK_SECRET)
    app = create_app()  # before caplog capture starts (create_app resets logging)
    app.dependency_overrides[get_tool_dispatcher] = lambda: ToolDispatcher({AVAIL: crashing})
    client = TestClient(app, headers={"Authorization": f"Bearer {TEST_WEBHOOK_SECRET}"})
    caplog.handler  # noqa: B018 - fixture is active; handler re-attached below
    logging.getLogger().addHandler(caplog.handler)
    try:
        with caplog.at_level(logging.DEBUG):
            r = client.post(URL, json=tool_message(tool_call("boom", arguments={"note": "caller-555-0100"})))
    finally:
        logging.getLogger().removeHandler(caplog.handler)
    assert r.status_code == 200
    assert r.json() == {"results": [{"toolCallId": "boom", "error": "The tool failed. Please try again."}]}
    assert "internal-detail-77" not in r.text
    assert "crashed" in caplog.text  # control: the failure was logged server-side
    assert "555-0100" not in caplog.text  # ...without the caller's arguments
