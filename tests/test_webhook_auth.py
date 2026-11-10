"""Stage 1 Bearer authentication of POST /webhooks/vapi.

Every credential in this file is SYNTHETIC. No real Vapi credential is used,
and nothing here talks to Vapi.
"""

import logging
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.api.webhook_auth import BearerAuthRoute
from app.core.config import get_settings
from app.main import create_app
from app.services.webhook_events import is_supported

URL = "/webhooks/vapi"
VALID_BODY = {"message": {"type": "status-update", "call": {"id": "call-1"}}}
GENERIC_401 = {"error": "unauthorized", "service": "anderson-voice-receptionist"}
WRONG = {"Authorization": "Bearer incorrect-test-token"}


def assert_generic_401(response):
    assert response.status_code == 401
    assert response.json() == GENERIC_401
    assert response.headers["www-authenticate"] == "Bearer"


# --- Test 1: missing Authorization header ---------------------------------


def test_missing_authorization_header_rejected(client):
    assert_generic_401(client.post(URL, json=VALID_BODY))


# --- Test 2: incorrect Bearer token ---------------------------------------


def test_incorrect_bearer_token_rejected(client):
    assert_generic_401(client.post(URL, json=VALID_BODY, headers=WRONG))


def test_token_that_is_a_prefix_or_extension_of_the_secret_is_rejected(
    client, webhook_secret
):
    for guess in (webhook_secret[:-1], webhook_secret + "x", webhook_secret.upper()):
        r = client.post(URL, json=VALID_BODY, headers={"Authorization": f"Bearer {guess}"})
        assert_generic_401(r)


# --- Test 3: correct Bearer token -----------------------------------------


def test_correct_bearer_token_reaches_existing_handler(client, auth_headers):
    r = client.post(URL, json=VALID_BODY, headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == {"status": "received", "event_type": "status-update"}


def test_unsupported_event_still_ignored_after_authentication(client, auth_headers):
    r = client.post(URL, json={"message": {"type": "something-new"}}, headers=auth_headers)
    assert r.status_code == 200
    assert r.json() == {"status": "ignored", "event_type": "something-new"}


def test_scheme_name_is_case_insensitive(client, webhook_secret):
    # RFC 9110: the authentication scheme name is case-insensitive.
    r = client.post(URL, json=VALID_BODY, headers={"Authorization": f"bearer {webhook_secret}"})
    assert r.status_code == 200


# --- Test 4: missing server-side secret -> fail closed --------------------

NO_SECRET = pytest.mark.parametrize("secret", [None, "", "   "], ids=["unset", "empty", "blank"])


@NO_SECRET
@pytest.mark.parametrize(
    "authorization",
    [None, "", "Bearer", "Bearer ", "Bearer   ", "Bearer x", "Bearer changeme", "Bearer None"],
)
def test_missing_server_secret_rejects_every_request(make_client, secret, authorization):
    # The dangerous case is secret "" with header "Bearer ": an empty value
    # compared with an empty value would match if blank were not "unconfigured".
    headers = {} if authorization is None else {"Authorization": authorization}
    r = make_client(secret).post(URL, json=VALID_BODY, headers=headers)
    assert_generic_401(r)


def test_unconfigured_server_rejects_a_well_formed_token(unconfigured_client):
    r = unconfigured_client.post(URL, json=VALID_BODY, headers=WRONG)
    assert_generic_401(r)


def test_unconfigured_response_is_indistinguishable_from_wrong_token(make_client, webhook_secret):
    unconfigured = make_client(None).post(URL, json=VALID_BODY, headers=WRONG)
    configured = make_client(webhook_secret).post(URL, json=VALID_BODY, headers=WRONG)
    assert unconfigured.status_code == configured.status_code == 401
    assert unconfigured.content == configured.content
    assert unconfigured.headers["www-authenticate"] == configured.headers["www-authenticate"]


def test_unconfigured_server_logs_a_server_side_error(unconfigured_client, caplog):
    with caplog.at_level(logging.INFO):
        unconfigured_client.post(URL, json=VALID_BODY, headers=WRONG)
    errors = [r for r in caplog.records if r.levelno == logging.ERROR]
    assert any("not configured" in r.getMessage() for r in errors)


# --- Test 5: malformed Authorization header -------------------------------


@pytest.mark.parametrize(
    "template",
    [
        "Bearer",  # no token at all
        "Bearer ",  # empty token
        "Basic dXNlcjpwYXNz",  # unsupported scheme
        "Token {secret}",  # unsupported scheme, right secret
        "{secret}",  # token without any scheme
        "Bearer{secret}",  # no separator
        "BearerX {secret}",  # scheme only resembles Bearer
        "Bearer  {secret}",  # two spaces
        "Bearer {secret} extra",  # trailing junk
        "Bearer a b",  # whitespace inside the token
        "",  # empty header
    ],
)
def test_malformed_authorization_header_rejected(client, webhook_secret, template):
    headers = {"Authorization": template.format(secret=webhook_secret)}
    assert_generic_401(client.post(URL, json=VALID_BODY, headers=headers))


def test_duplicate_authorization_headers_rejected(client, auth_headers):
    # Ambiguous: even two correct headers are refused.
    both = [("Authorization", auth_headers["Authorization"])] * 2
    assert_generic_401(client.post(URL, json=VALID_BODY, headers=both))


def test_non_ascii_token_gets_401_not_a_crash(client):
    # str compare_digest() raises TypeError on non-ASCII; we compare bytes.
    headers = {"Authorization": "Bearer caf\u00e9".encode("latin-1")}
    assert_generic_401(client.post(URL, json=VALID_BODY, headers=headers))


@pytest.mark.parametrize(
    "request_kwargs",
    [
        {"params": {"token": "{secret}", "access_token": "{secret}"}},
        {"json": {**VALID_BODY, "token": "{secret}", "authorization": "Bearer {secret}"}},
        {"headers": {"X-Vapi-Secret": "{secret}"}},
    ],
    ids=["query-string", "request-body", "other-header"],
)
def test_credentials_outside_the_authorization_header_are_ignored(
    client, webhook_secret, request_kwargs
):
    def fill(value):
        if isinstance(value, dict):
            return {k: fill(v) for k, v in value.items()}
        return value.format(secret=webhook_secret) if isinstance(value, str) else value

    kwargs = {"json": VALID_BODY, **fill(request_kwargs)}
    assert_generic_401(client.post(URL, **kwargs))


# --- Test 6: rejected requests have no processing side effects ------------


@pytest.fixture
def processing_spy(monkeypatch):
    """Wraps the handler's event classifier so calls can be counted."""
    spy = MagicMock(wraps=is_supported)
    monkeypatch.setattr("app.api.routes.webhooks.is_supported", spy)
    return spy


def test_spy_is_wired_to_the_real_handler(client, auth_headers, processing_spy):
    # Control: without this, the "not called" assertions below prove nothing.
    client.post(URL, json=VALID_BODY, headers=auth_headers)
    processing_spy.assert_called_once_with("status-update")


@pytest.mark.parametrize(
    "headers",
    [{}, WRONG, {"Authorization": "Bearer"}, {"Authorization": "Basic abc"}],
    ids=["missing", "wrong-token", "malformed", "wrong-scheme"],
)
def test_rejected_request_does_not_reach_event_processing(
    client, processing_spy, caplog, headers
):
    with caplog.at_level(logging.INFO):
        r = client.post(URL, json=VALID_BODY, headers=headers)
    assert r.status_code == 401
    processing_spy.assert_not_called()
    assert "Received event type" not in caplog.text


def test_unconfigured_server_does_not_reach_event_processing(unconfigured_client, processing_spy):
    r = unconfigured_client.post(URL, json=VALID_BODY, headers=WRONG)
    assert r.status_code == 401
    processing_spy.assert_not_called()


def test_authentication_runs_before_the_body_is_parsed(client, auth_headers):
    # Unauthenticated callers get 401 whatever the body is, so they can never
    # probe schema validation. FastAPI would otherwise answer malformed JSON
    # with 422 before running a dependency.
    json_header = {"Content-Type": "application/json"}
    bad = {**json_header, **WRONG}
    assert_generic_401(client.post(URL, content="{not json", headers=bad))
    assert_generic_401(client.post(URL, json={}, headers=WRONG))
    assert_generic_401(client.post(URL, content="x", headers=WRONG))
    # Control: the same bodies DO reach validation once authentication succeeds.
    good = {**json_header, **auth_headers}
    assert client.post(URL, content="{not json", headers=good).status_code == 422
    assert client.post(URL, json={}, headers=auth_headers).status_code == 422


# --- Test 8: health endpoint is unaffected --------------------------------


def test_health_needs_no_credentials(client):
    r = client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "service": "anderson-voice-receptionist"}


def test_health_works_when_server_secret_is_missing(unconfigured_client):
    r = unconfigured_client.get("/health")
    assert r.status_code == 200
    assert r.json() == {"status": "ok", "service": "anderson-voice-receptionist"}


# --- Test 9: privacy -------------------------------------------------------


def _everything_visible(responses, caplog):
    parts = [caplog.text]
    for r in responses:
        parts += [r.text, str(dict(r.headers))]
    return "\n".join(parts)


def test_credentials_never_appear_in_logs_or_responses(
    client, caplog, auth_headers, webhook_secret
):
    marker = "wrong-token-marker-7f3a91"
    json_header = {"Content-Type": "application/json"}
    with caplog.at_level(logging.DEBUG):
        responses = [
            client.post(URL, json=VALID_BODY, headers=auth_headers),  # accepted
            client.post(URL, json=VALID_BODY, headers={"Authorization": f"Bearer {marker}"}),
            client.post(URL, json=VALID_BODY),
            client.post(URL, json=VALID_BODY, headers={"Authorization": f"Basic {marker}"}),
            client.post(
                URL,
                content="{not json",
                headers={**json_header, "Authorization": f"Bearer {marker}"},
            ),
        ]
    # Controls: logging really was captured, for both outcomes.
    assert "Webhook authentication failed" in caplog.text
    assert "Received event type" in caplog.text

    visible = _everything_visible(responses, caplog)
    for secret in (webhook_secret, marker):
        assert secret not in visible
    assert "Bearer " + marker not in visible


def test_credentials_never_appear_when_server_secret_is_missing(unconfigured_client, caplog):
    marker = "unconfigured-marker-5c2d08"
    with caplog.at_level(logging.DEBUG):
        r = unconfigured_client.post(
            URL, json=VALID_BODY, headers={"Authorization": f"Bearer {marker}"}
        )
    assert "not configured" in caplog.text  # control
    assert marker not in _everything_visible([r], caplog)


# --- Scope: only the webhook is protected, and all of it -------------------


def test_every_route_except_health_rejects_unauthenticated_requests(client):
    # Behavioural sweep over the public OpenAPI spec, so it does not depend on
    # FastAPI internals. A route added later without authentication fails here
    # and forces a conscious decision (add it to `public` only if it is meant
    # to be open, like /health).
    public = {("get", "/health")}
    checked = []
    for path, methods in client.app.openapi()["paths"].items():
        for method in methods:
            if (method, path) in public:
                continue
            r = client.request(method.upper(), path, json=VALID_BODY)
            assert r.status_code == 401, f"{method.upper()} {path} is not authenticated"
            checked.append((method, path))
    assert ("post", URL) in checked


def test_webhook_router_uses_the_bearer_route_class():
    from app.api.routes import webhooks

    assert webhooks.router.route_class is BearerAuthRoute
    assert webhooks.router.routes
    assert all(isinstance(r, BearerAuthRoute) for r in webhooks.router.routes)


def test_other_methods_on_the_webhook_path_do_not_process_anything(client):
    assert client.get(URL).status_code == 405


# --- Real configuration path (no patching of settings) --------------------


@pytest.fixture
def env_secret_client(monkeypatch):
    """Secret supplied only via the real environment variable."""
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "synthetic-env-token-9d41")
    get_settings.cache_clear()
    yield TestClient(create_app())
    get_settings.cache_clear()


def test_secret_is_read_from_vapi_webhook_secret_env_var(env_secret_client):
    ok = {"Authorization": "Bearer synthetic-env-token-9d41"}
    assert env_secret_client.post(URL, json=VALID_BODY, headers=ok).status_code == 200
    assert_generic_401(env_secret_client.post(URL, json=VALID_BODY, headers=WRONG))
