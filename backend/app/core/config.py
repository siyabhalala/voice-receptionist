"""Centralized application settings, loaded from environment variables."""

from functools import lru_cache
from typing import Literal
from pathlib import Path

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

SERVICE_NAME = "anderson-voice-receptionist"
BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Runtime configuration.

    Third-party credentials belong here as SecretStr so every setting is
    validated in one place and secrets stay masked in repr() and logs. Only
    the Vapi webhook secret and the Calendly availability settings exist so
    far; HubSpot secrets are added later.
    """

    model_config = SettingsConfigDict(
        env_file=BACKEND_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
        )

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"

    # Shared secret for Stage 1 Bearer authentication of POST /webhooks/vapi
    # (env var VAPI_WEBHOOK_SECRET). There is deliberately NO default. When it
    # is unset or blank the webhook rejects every request (fail closed); see
    # app/core/security.py. It is optional here so the app, /health and the
    # docs still start without it.
    vapi_webhook_secret: SecretStr | None = None

    # Calendly (availability lookup only). All three have deliberately NO
    # default and are optional so the app, /health and the webhook still start
    # without them. When any is unset or blank, check_availability answers
    # "scheduling_unavailable" instead of calling Calendly (fail closed); see
    # app/integrations/scheduling/calendly.py.
    #   CALENDLY_API_TOKEN       personal access token (secret)
    #   CALENDLY_EVENT_TYPE_URI  the one event type we offer; comes ONLY from
    #                            here, never from the caller or the AI model
    #   CALENDLY_TIMEZONE        IANA zone used to interpret the caller's dates
    #                            and to speak times (e.g. Asia/Calcutta for the
    #                            test account). No default on purpose.
    calendly_api_token: SecretStr | None = None
    calendly_event_type_uri: str | None = None
    calendly_timezone: str | None = None

    @field_validator("log_level")
    @classmethod
    def _validate_log_level(cls, value: str) -> str:
        level = value.upper()
        if level not in {"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("log_level must be DEBUG, INFO, WARNING, ERROR or CRITICAL")
        return level


@lru_cache
def get_settings() -> Settings:
    return Settings()
