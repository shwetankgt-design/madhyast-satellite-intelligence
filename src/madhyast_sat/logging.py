"""Structured JSON logs. Cloud Logging parses `severity` and `message` from stdout."""

import logging
import sys

import structlog


def _gcp_severity(_, method_name: str, event_dict: dict) -> dict:
    event_dict["severity"] = method_name.upper()
    event_dict["message"] = event_dict.pop("event", "")
    return event_dict


def configure_logging(level: str = "INFO") -> None:
    logging.basicConfig(stream=sys.stdout, level=level, format="%(message)s")
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            _gcp_severity,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.getLevelName(level)),
        cache_logger_on_first_use=True,
    )


log = structlog.get_logger()
