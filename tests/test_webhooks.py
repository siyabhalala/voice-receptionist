# All payloads below are SYNTHETIC, not captured from Vapi.
import pytest


@pytest.fixture
def client(authed_client):
    # POST /webhooks/vapi now requires Stage 1 Bearer authentication (the
    # authentication tests are in test_webhook_auth.py). The payload-handling
    # tests below therefore run as an authenticated caller. Their bodies and
    # assertions are unchanged from before authentication existed.
    return authed_client


def post(client, body):
    return client.post("/webhooks/vapi", json=body)


def test_valid_supported_event(client):
    r = post(client, {"message": {"type": "status-update", "call": {"id": "call-1"}}})
    assert r.status_code == 200
    assert r.json() == {"status": "received", "event_type": "status-update"}


def test_extra_fields_tolerated(client):
    r = post(client, {"message": {"type": "status-update", "status": "ended", "x": 1}})
    assert r.status_code == 200


def test_unknown_event_type_ignored_safely(client):
    r = post(client, {"message": {"type": "something-new"}})
    assert r.status_code == 200
    assert r.json()["status"] == "ignored"


def test_missing_message_rejected(client):
    assert post(client, {}).status_code == 422


def test_missing_type_rejected(client):
    assert post(client, {"message": {"call": {"id": "c"}}}).status_code == 422


def test_empty_type_rejected(client):
    assert post(client, {"message": {"type": ""}}).status_code == 422


def test_wrong_types_rejected(client):
    assert post(client, {"message": {"type": 123}}).status_code == 422
    assert post(client, {"message": "oops"}).status_code == 422


def test_malformed_json_rejected(client):
    r = client.post(
        "/webhooks/vapi", content="{not json", headers={"Content-Type": "application/json"}
    )
    assert r.status_code == 422


def test_error_response_does_not_echo_input(client):
    r = post(client, {"message": {"type": "", "secret_caller_note": "555-0100"}})
    assert r.status_code == 422
    assert "555-0100" not in r.text
    assert r.json()["error"] == "validation_error"


def test_repeated_delivery_returns_same_response(client):
    # NOT an idempotency test: nothing is processed yet, so this only checks that
    # the endpoint answers identically. Idempotency is still an outstanding requirement.
    body = {"message": {"type": "status-update", "call": {"id": "call-1"}}}
    assert post(client, body).json() == post(client, body).json()


def test_webhook_logs_do_not_contain_body(client, caplog):
    import logging

    with caplog.at_level(logging.INFO):
        post(client, {"message": {"type": "transcript", "transcript": "my number is 555-0100"}})
    assert "555-0100" not in caplog.text
