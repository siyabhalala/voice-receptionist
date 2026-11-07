"""Business-side handling of voice-provider events.

Kept free of FastAPI and Vapi specifics so the voice provider can be swapped
and this logic tested on its own. Milestone 1 only classifies events; real
handling arrives in Milestone 2.
"""

# ASSUMPTION (unverified, spike V-01): event type names to be confirmed
# against official Vapi documentation.
SUPPORTED_EVENT_TYPES = frozenset(
    {"status-update", "end-of-call-report", "tool-calls", "transcript"}
)


def is_supported(event_type: str) -> bool:
    return event_type in SUPPORTED_EVENT_TYPES
