import pytest
from pydantic import ValidationError

from app.core.config import Settings


def test_defaults(monkeypatch):
    monkeypatch.delenv("APP_ENV", raising=False)
    monkeypatch.delenv("LOG_LEVEL", raising=False)
    s = Settings(_env_file=None)
    assert s.app_env == "development"
    assert s.log_level == "INFO"


def test_env_vars_loaded(monkeypatch):
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("LOG_LEVEL", "debug")
    s = Settings(_env_file=None)
    assert s.app_env == "test"
    assert s.log_level == "DEBUG"


def test_invalid_env_rejected(monkeypatch):
    monkeypatch.setenv("APP_ENV", "staging")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_invalid_log_level_rejected(monkeypatch):
    monkeypatch.setenv("LOG_LEVEL", "LOUD")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


# --- Vapi webhook secret (SYNTHETIC values only) ---------------------------

SYNTHETIC_SECRET = "synthetic-config-secret-4e8b17"


def test_webhook_secret_defaults_to_none(monkeypatch):
    monkeypatch.delenv("VAPI_WEBHOOK_SECRET", raising=False)
    assert Settings(_env_file=None).vapi_webhook_secret is None


def test_webhook_secret_loaded_from_env_as_secretstr(monkeypatch):
    from pydantic import SecretStr

    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", SYNTHETIC_SECRET)
    s = Settings(_env_file=None)
    assert isinstance(s.vapi_webhook_secret, SecretStr)
    assert s.vapi_webhook_secret.get_secret_value() == SYNTHETIC_SECRET


def test_webhook_secret_not_exposed_by_representations(monkeypatch):
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", SYNTHETIC_SECRET)
    s = Settings(_env_file=None)
    for text in (
        repr(s),
        str(s),
        str(s.model_dump()),
        s.model_dump_json(),
        repr(s.vapi_webhook_secret),
        str(s.vapi_webhook_secret),
    ):
        assert SYNTHETIC_SECRET not in text
    assert "**********" in repr(s)


def test_webhook_secret_not_leaked_by_validation_errors(monkeypatch):
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", SYNTHETIC_SECRET)
    monkeypatch.setenv("APP_ENV", "staging")  # invalid on purpose
    with pytest.raises(ValidationError) as excinfo:
        Settings(_env_file=None)
    assert SYNTHETIC_SECRET not in str(excinfo.value)


def test_blank_webhook_secret_still_loads(monkeypatch):
    # Startup must not fail. A blank secret is rejected at request time
    # instead (fail closed); see tests/test_webhook_auth.py.
    monkeypatch.setenv("VAPI_WEBHOOK_SECRET", "")
    assert Settings(_env_file=None).vapi_webhook_secret.get_secret_value() == ""
