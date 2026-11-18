"""Builds the ToolDispatcher with the tools this milestone supports.

Only ``check_availability`` exists. Booking, cancelling and HubSpot tools are
later milestones. This is the one place that connects a tool name to its
handler, the trusted configuration and the Calendly client.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime

import httpx

from app.core.config import Settings
from app.integrations.scheduling.calendly import CalendlyClient
from app.services.availability import check_availability
from app.services.scheduling import SchedulingUnavailable
from app.services.tool_dispatch import ToolDispatcher

logger = logging.getLogger(__name__)

CHECK_AVAILABILITY = "check_availability"


def build_tool_dispatcher(
    settings: Settings,
    *,
    transport: httpx.BaseTransport | None = None,
    clock: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> ToolDispatcher:
    """``transport`` and ``clock`` exist so tests can use mocked HTTP and fixed time."""
    calendly = CalendlyClient(
        api_token=settings.calendly_api_token,
        event_type_uri=settings.calendly_event_type_uri,
        transport=transport,
    )

    def handle_check_availability(arguments: dict) -> dict:
        try:
            return check_availability(
                arguments,
                provider=calendly,
                timezone_name=settings.calendly_timezone,
                now=clock(),
            )
        except SchedulingUnavailable:
            # The reason (auth, rate limit, timeout...) is already logged. The
            # model gets one neutral status and no detail to repeat to a caller.
            return {"status": "scheduling_unavailable"}

    return ToolDispatcher({CHECK_AVAILABILITY: handle_check_availability})
