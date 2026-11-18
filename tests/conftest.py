import pytest
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app

# SYNTHETIC. Not a real Vapi credential; it exists only inside the test suite.
TEST_WEBHOOK_SECRET = "synthetic-test-token-not-a-real-credential"


def use_webhook_secret(monkeypatch, secret):
    """Make the webhook auth layer see `secret` (None = not configured).

    Settings are built with _env_file=None and an explicit value, so neither
    the shell environment nor a developer's real backend/.env can leak into a
    test. Call this BEFORE create_app() inside a fixture: create_app() resets
    logging handlers, which would blind caplog if it ran inside a test body.
    """
    settings = Settings(_env_file=None, vapi_webhook_secret=secret)
    monkeypatch.setattr("app.api.webhook_auth.get_settings", lambda: settings)


@pytest.fixture
def webhook_secret() -> str:
    return TEST_WEBHOOK_SECRET


@pytest.fixture
def auth_headers() -> dict[str, str]:
    return {"Authorization": f"Bearer {TEST_WEBHOOK_SECRET}"}


@pytest.fixture
def client(monkeypatch) -> TestClient:
    """App with the synthetic secret configured. Sends NO credentials itself."""
    use_webhook_secret(monkeypatch, TEST_WEBHOOK_SECRET)
    return TestClient(create_app())


@pytest.fixture
def authed_client(monkeypatch, auth_headers) -> TestClient:
    """Same app, but every request carries the correct synthetic Bearer token."""
    use_webhook_secret(monkeypatch, TEST_WEBHOOK_SECRET)
    return TestClient(create_app(), headers=auth_headers)


@pytest.fixture
def unconfigured_client(monkeypatch) -> TestClient:
    """App whose server-side webhook secret is missing."""
    use_webhook_secret(monkeypatch, None)
    return TestClient(create_app())


@pytest.fixture
def make_client(monkeypatch):
    """Factory for an app with an arbitrary server-side secret (e.g. blank).

    Do not use together with caplog assertions: it calls create_app() inside
    the test body (see use_webhook_secret). Use a fixture above for those.
    """

    def _make(secret) -> TestClient:
        use_webhook_secret(monkeypatch, secret)
        return TestClient(create_app())

    return _make

# --- check_availability fixtures (mocked Calendly; nothing touches the network) ---

import httpx  # noqa: E402
from datetime import UTC, datetime  # noqa: E402

from app.api.routes.webhooks import get_tool_dispatcher  # noqa: E402
from app.services.tool_registry import build_tool_dispatcher  # noqa: E402

# SYNTHETIC values. Not real Calendly credentials or event types.
TEST_CALENDLY_TOKEN = "synthetic-calendly-token-not-real"
TEST_EVENT_TYPE_URI = "https://api.calendly.com/event_types/SYNTHETIC-TEST-EVENT-TYPE"
TEST_TIMEZONE = "Asia/Calcutta"  # the real test account's zone, kept configurable
FIXED_NOW = datetime(2026, 11, 17, 6, 0, tzinfo=UTC)  # 11:30 IST, so tests are deterministic


def calendly_json(*start_times_utc: str, status: str = "available") -> dict:
    """A body shaped like Calendly's documented availability response."""
    return {
        "collection": [
            {
                "status": status,
                "invitees_remaining": 1,
                "start_time": t,
                "scheduling_url": "https://calendly.com/synthetic/30min",
            }
            for t in start_times_utc
        ]
    }


def make_tool_settings(**overrides) -> Settings:
    values = {
        "vapi_webhook_secret": TEST_WEBHOOK_SECRET,
        "calendly_api_token": TEST_CALENDLY_TOKEN,
        "calendly_event_type_uri": TEST_EVENT_TYPE_URI,
        "calendly_timezone": TEST_TIMEZONE,
    }
    values.update(overrides)
    return Settings(_env_file=None, **values)


def build_tool_client(monkeypatch, calendly_handler, **setting_overrides):
    """App whose Calendly calls are answered by `calendly_handler(request)`.

    Returns (authenticated TestClient, list of every request Calendly "received").
    Call this from a fixture, not a test body, if the test uses caplog (see
    use_webhook_secret).
    """
    settings = make_tool_settings(**setting_overrides)
    use_webhook_secret(monkeypatch, TEST_WEBHOOK_SECRET)
    seen: list[httpx.Request] = []

    def recording_handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return calendly_handler(request)

    transport = httpx.MockTransport(recording_handler)
    app = create_app()
    app.dependency_overrides[get_tool_dispatcher] = lambda: build_tool_dispatcher(
        settings, transport=transport, clock=lambda: FIXED_NOW
    )
    return TestClient(app, headers={"Authorization": f"Bearer {TEST_WEBHOOK_SECRET}"}), seen


@pytest.fixture
def tool_client_factory(monkeypatch):
    """Factory: tool_client_factory(handler, **settings) -> (client, requests_seen)."""
    return lambda handler, **overrides: build_tool_client(monkeypatch, handler, **overrides)


@pytest.fixture
def slots_client(monkeypatch):
    """Calendly returns three slots (09:00 and 09:30 UTC on 17 Nov, 10:00 UTC on 18 Nov)."""
    body = calendly_json(
        "2026-11-17T09:00:00.000000Z", "2026-11-17T09:30:00.000000Z", "2026-11-18T10:00:00.000000Z"
    )
    return build_tool_client(monkeypatch, lambda r: httpx.Response(200, json=body))
