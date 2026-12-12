"""Structured logging and request tracing for Discovery Core."""

from __future__ import annotations

import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from datetime import UTC, datetime
from typing import Any

from fastapi import Request, Response

_trace_id_var: ContextVar[str] = ContextVar("discovery_trace_id", default="")


def get_trace_id() -> str:
    """Return the active trace ID or generate a new one."""
    trace_id = _trace_id_var.get()
    return trace_id or str(uuid.uuid4())


class JsonLogFormatter(logging.Formatter):
    """Structured JSON formatter that attaches trace_id and UTC timestamp."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "timestamp": datetime.now(UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        trace_id = _trace_id_var.get()
        if trace_id:
            payload["trace_id"] = trace_id
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


def configure_logging(level: str = "INFO") -> logging.Logger:
    """Configure structured logging for the Discovery Core service."""
    logger = logging.getLogger("discovery_core")
    logger.setLevel(getattr(logging, level.upper(), logging.INFO))
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(JsonLogFormatter())
        logger.addHandler(handler)
    logger.propagate = False
    return logger


async def tracing_middleware(
    request: Request,
    call_next: Callable[[Request], Awaitable[Response]],
) -> Response:
    """Propagate or generate X-Trace-Id and emit structured request timing logs."""
    trace_id = (
        request.headers.get("X-Trace-Id")
        or request.headers.get("X-Request-Id")
        or str(uuid.uuid4())
    )
    token = _trace_id_var.set(trace_id)
    start = time.perf_counter()
    logger = logging.getLogger("discovery_core")
    try:
        response = await call_next(request)
        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers["X-Trace-Id"] = trace_id
        logger.info(
            "http_request method=%s path=%s status=%s duration_ms=%s",
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response
    finally:
        _trace_id_var.reset(token)
