"""Business-side handling of voice-provider events.

Kept free of FastAPI and Vapi specifics so the voice provider can be swapped
and this logic tested on its own. Milestone 1 only classifies events; real
handling arrives in Milestone 2. Nothing here deduplicates events or makes
processing idempotent (AC-18 is still pending).
"""

# Event type names are documented message types (system_architecture.md §5.2),
# but they have not been confirmed against a real webhook delivery. The
# architecture subscribes only to tool-calls, status-update and
# end-of-call-report. "transcript" is a Milestone 1 skeleton entry wider than
# that list. Keeping or removing it is an UNRESOLVED subscription-policy
# decision (system_architecture.md Q-16); behaviour is intentionally unchanged.
SUPPORTED_EVENT_TYPES = frozenset(
    {"status-update", "end-of-call-report", "tool-calls", "transcript"}
)


def is_supported(event_type: str) -> bool:
    return event_type in SUPPORTED_EVENT_TYPES
