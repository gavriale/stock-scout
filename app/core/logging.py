import logging
import sys


def configure_logging(log_level: str) -> None:
    """Configure the root logger once, at app startup.

    Deliberately plain for Slice 0: one text format, stdout only. We'll
    revisit this (structured/JSON fields, request correlation ids) once
    there's a real request-handling flow worth correlating -- see
    docs/LEARNING.md.
    """
    logging.basicConfig(
        level=log_level,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
        stream=sys.stdout,
    )
