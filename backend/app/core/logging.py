"""Logging setup.

Rule for the whole project: never log request bodies, transcripts, phone
numbers or secrets. Log event types and outcomes only.
"""

import logging


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        force=True,
    )
