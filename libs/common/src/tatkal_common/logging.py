"""Structured JSON logging (plan §5.6).

Every line is one JSON object with ``@timestamp``, ``service``, ``version``, ``pod``, ``level``
and ``event``. Output goes to stdout and, when ``LOG_FILE`` is set (compose, plan D19), also to
a rotating file (50 MB x 3). Standard-library loggers (uvicorn, asyncio) are rendered as JSON too.
"""

from __future__ import annotations

import logging
import logging.handlers
import os
import socket
import sys
from collections.abc import MutableMapping
from pathlib import Path
from typing import Any

import structlog

_REDACT_EXACT = frozenset({"authorization", "admission_token", "password", "token"})
_REDACT_PREFIX = ("secret",)
_TRUNCATE_KEYS = frozenset({"idempotency_key"})
_TRUNCATE_LEN = 8
_FILE_MAX_BYTES = 50 * 1024 * 1024
_FILE_BACKUPS = 3


def redact(_: Any, __: str, event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
    """Drop secret-bearing keys and truncate idempotency keys to their first 8 characters."""
    for key in list(event_dict):
        lowered = key.lower()
        if lowered in _REDACT_EXACT or lowered.startswith(_REDACT_PREFIX):
            del event_dict[key]
        elif lowered in _TRUNCATE_KEYS and isinstance(event_dict[key], str):
            event_dict[key] = event_dict[key][:_TRUNCATE_LEN]
    return event_dict


def _static_fields(service: str, version: str, pod: str) -> structlog.types.Processor:
    def add(_: Any, __: str, event_dict: MutableMapping[str, Any]) -> MutableMapping[str, Any]:
        event_dict.setdefault("service", service)
        event_dict.setdefault("version", version)
        event_dict.setdefault("pod", pod)
        return event_dict

    return add


def _shared_processors(service: str, version: str, pod: str) -> list[structlog.types.Processor]:
    return [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True, key="@timestamp"),
        _static_fields(service, version, pod),
        redact,
    ]


def per_process_path(log_file: str) -> Path:
    """``/var/log/x/booking-api.log`` -> ``/var/log/x/booking-api-<pid>.log``.

    Every uvicorn worker is a separate process; one file each avoids interleaved writes and
    rotation races. Filebeat picks up ``*.log`` in the directory.
    """
    path = Path(log_file)
    return path.with_name(f"{path.stem}-{os.getpid()}{path.suffix or '.log'}")


def configure_logging(
    service: str,
    version: str,
    pod: str | None,
    level: str = "INFO",
    log_file: str | None = None,
) -> None:
    """Configure structlog + stdlib logging. Safe to call more than once (last call wins)."""
    pod_name = pod or socket.gethostname()
    shared = _shared_processors(service, version, pod_name)
    formatter = structlog.stdlib.ProcessorFormatter(
        foreign_pre_chain=shared,
        processors=[
            structlog.stdlib.ProcessorFormatter.remove_processors_meta,
            structlog.processors.format_exc_info,
            structlog.processors.JSONRenderer(),
        ],
    )
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stdout)]
    if log_file:
        path = per_process_path(log_file)
        path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(
            logging.handlers.RotatingFileHandler(
                path, maxBytes=_FILE_MAX_BYTES, backupCount=_FILE_BACKUPS, encoding="utf-8"
            )
        )
    root = logging.getLogger()
    for old in list(root.handlers):
        root.removeHandler(old)
        old.close()
    for handler in handlers:
        handler.setFormatter(formatter)
        root.addHandler(handler)
    root.setLevel(level.upper())
    # Our AccessLogMiddleware replaces uvicorn's access log.
    logging.getLogger("uvicorn.access").disabled = True
    for name in ("uvicorn", "uvicorn.error"):
        logging.getLogger(name).handlers.clear()
        logging.getLogger(name).propagate = True

    structlog.configure(
        processors=[
            *shared,
            structlog.processors.StackInfoRenderer(),
            structlog.stdlib.ProcessorFormatter.wrap_for_formatter,
        ],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.make_filtering_bound_logger(
            logging.getLevelNamesMapping()[level.upper()]
        ),
        cache_logger_on_first_use=False,
    )


def get_logger(**bound: object) -> Any:
    """Return a structlog logger; ``log.info("event_name", key=value)`` emits event=event_name."""
    return structlog.get_logger().bind(**bound)
