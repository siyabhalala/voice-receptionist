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
