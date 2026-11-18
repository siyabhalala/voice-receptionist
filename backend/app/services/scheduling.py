"""Scheduling abstractions shared by the application and its adapters.

This is the "port" the availability service depends on. Concrete providers
(today only app/integrations/scheduling/calendly.py) implement it, so the
dependency points from the adapter INTO the application, never the other way:

    availability service  ->  app.services.scheduling  <-  CalendlyClient

Nothing here may import FastAPI, httpx, a provider client or Vapi schemas.
"""

from datetime import datetime
from enum import Enum
from typing import Protocol


class SchedulingFailure(Enum):
    """Why availability could not be obtained. Values are safe to log."""

    NOT_CONFIGURED = "not_configured"
    AUTH_FAILED = "auth_failed"
    RATE_LIMITED = "rate_limited"
    TIMEOUT = "timeout"
    NETWORK = "network_error"
    UPSTREAM_ERROR = "upstream_error"
    BAD_RESPONSE = "bad_response"


class SchedulingUnavailable(Exception):
    """Availability could not be obtained.

    Carries only the failure category, never a response body or credential.
    """

    def __init__(self, failure: SchedulingFailure) -> None:
        super().__init__(failure.value)
        self.failure = failure


class SchedulingProvider(Protocol):
    """Anything that can list open slot start times inside a window.

    ``start`` and ``end`` are timezone-aware (UTC). Implementations return
    timezone-aware datetimes and raise SchedulingUnavailable on failure.
    The service still validates what comes back (see availability.py).
    """

    def get_available_times(self, start: datetime, end: datetime) -> list[datetime]: ...
