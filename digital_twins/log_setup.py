"""One logging definition for every entry point (platform-logging PL-01..PL-15).

``configure_logging(cfg)`` reads only the ``logging.*`` knobs from the
resolved config (no ``os.environ`` reads of its own), validates them
fail-fast, and installs handlers on the root logger: always stderr
(stdout stays free for the MCP stdio protocol and ``click.echo``
output), plus a ``RotatingFileHandler`` when ``logging.file`` is set.
The file sink is *in addition to* stderr, so the stream survives in
both places: ``docker logs`` for live watching and a persistent file
(e.g. ``/data/logs/app.jsonl`` in the state volume) that outlives a
container recreate.

Context (tenant / caller / run) is carried in ``contextvars`` and injected
into every record by a ``logging.Filter``, so every module logger shares
the level, destination, and schema without per-module setup.  ``bind_log_context``
/ ``clear_log_context`` are the only writers; boundaries (MCP auth, web
auth, scheduler tick, CLI ``--as``, ``run_pipeline``) bind on entry and
clear in ``try/finally`` so a tenant never leaks into the next request.
``contextvars`` propagate into ``ThreadPoolExecutor`` workers only when
the pool is run inside ``copy_context()`` — ``run_pipeline``'s extraction
fan-out does that.

Noisy third-party libraries (``httpx``, ``qdrant_client``, ``httpcore``,
``urllib3``) log one INFO line per HTTP call; left at the root level they
would crowd out the platform's own events and burn the rotation budget.
They get a floor of ``WARNING`` unless the root level is ``DEBUG``, in
which case their detail is wanted too.

Event discipline (PL-08/PL-10): call sites log a dotted event name first
(``ingest.chunk_dedup_failed: ...``); the JSON formatter lifts the event
token out of the message, and ``extra={"event": ...}`` wins when present.
"""
from __future__ import annotations

import contextvars
import json
import logging
import logging.handlers
import sys
from datetime import datetime, timezone
from pathlib import Path

from .config.schema import get

_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")
_FORMATS = ("json", "console")
_CONTEXT_FIELDS = ("tenant_id", "tenant_slug", "run_id", "trigger",
                   "source", "caller", "request_id")
# Third-party loggers that emit one INFO line per HTTP call.
_NOISY_LIBRARIES = ("httpx", "qdrant_client", "httpcore", "urllib3")

_tenant_id: contextvars.ContextVar = contextvars.ContextVar(
    "dt_log_tenant_id", default=None)
_tenant_slug: contextvars.ContextVar = contextvars.ContextVar(
    "dt_log_tenant_slug", default=None)
_run_id: contextvars.ContextVar = contextvars.ContextVar(
    "dt_log_run_id", default=None)
_trigger: contextvars.ContextVar = contextvars.ContextVar(
    "dt_log_trigger", default=None)
_source: contextvars.ContextVar = contextvars.ContextVar(
    "dt_log_source", default=None)
_caller: contextvars.ContextVar = contextvars.ContextVar(
    "dt_log_caller", default=None)
_request_id: contextvars.ContextVar = contextvars.ContextVar(
    "dt_log_request_id", default=None)

_VARS = {
    "tenant_id": _tenant_id,
    "tenant_slug": _tenant_slug,
    "run_id": _run_id,
    "trigger": _trigger,
    "source": _source,
    "caller": _caller,
    "request_id": _request_id,
}


def tenant_slug_for(db, tenant_id) -> str | None:
    """Resolve a tenant slug from the ``tenants`` table, or ``None``.

    Never guesses: an unknown / unbound tenant binds ``null`` (PL-12),
    not the install tenant.
    """
    if db is None or tenant_id is None:
        return None
    try:
        row = db.execute(
            "SELECT slug FROM tenants WHERE id = ?", (tenant_id,)).fetchone()
    except Exception:
        return None
    return row[0] if row else None


def bind_log_context(*, tenant_id=None, tenant_slug=None, run_id=None,
                     trigger=None, source=None, caller=None,
                     request_id=None, db=None) -> None:
    """Bind context fields for the current execution.

    Only explicitly passed (non-``None``) values are set, so a boundary
    can bind just what it resolved.  When ``tenant_id`` is given without
    a slug and ``db`` is supplied, the slug is resolved from ``tenants``.
    """
    if tenant_id is not None and tenant_slug is None and db is not None:
        tenant_slug = tenant_slug_for(db, tenant_id)
    values = {
        "tenant_id": tenant_id,
        "tenant_slug": tenant_slug,
        "run_id": run_id,
        "trigger": trigger,
        "source": source,
        "caller": caller,
        "request_id": request_id,
    }
    for name, value in values.items():
        if value is not None:
            _VARS[name].set(value)


def clear_log_context() -> None:
    """Reset every bound field to ``None`` (call in ``try/finally``)."""
    for var in _VARS.values():
        var.set(None)


def _event_from(record: logging.LogRecord) -> str:
    """The stable dotted event name for a record (PL-08/PL-10)."""
    explicit = getattr(record, "event", None)
    if isinstance(explicit, str) and explicit:
        return explicit
    message = record.getMessage()
    first = message.split(":", 1)[0].strip()
    if "." in first and " " not in first:
        return first
    return message


class _ContextFilter(logging.Filter):
    """Inject bound contextvars into every record (explicit extras win)."""

    def filter(self, record: logging.LogRecord) -> bool:
        for name in _CONTEXT_FIELDS:
            if not hasattr(record, name):
                setattr(record, name, _VARS[name].get())
        return True


# EYWA-438 T-7 (FR-7 / AC-7.1): formatter-level truncation guard. The cap
# bounds message length; sentinel absence additionally rests on the named
# high-risk call sites logging paths/ids/counts only (design §2.6).
_MESSAGE_CAP = 200
_TRUNCATED_MARKER = "…[truncated]"


def _truncate_message(message: str) -> str:
    """Cap ``message`` at 200 characters total, marking truncation."""
    if len(message) <= _MESSAGE_CAP:
        return message
    keep = _MESSAGE_CAP - len(_TRUNCATED_MARKER)
    return message[:keep] + _TRUNCATED_MARKER


class _JsonFormatter(logging.Formatter):
    """One JSON object per line: schema + context + message (PL-10)."""

    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "timestamp": datetime.fromtimestamp(
                record.created, tz=timezone.utc
            ).isoformat(timespec="seconds").replace("+00:00", "Z"),
            "level": record.levelname,
            "logger": record.name,
            "event": _event_from(record),
            "service": "digital-twins",
            "message": _truncate_message(record.getMessage()),
        }
        for name in _CONTEXT_FIELDS:
            payload[name] = getattr(record, name, None)
        for name in ("method", "path", "status", "duration_ms"):
            if hasattr(record, name):
                payload[name] = getattr(record, name)
        if record.exc_info:
            payload["traceback"] = self.formatException(record.exc_info)
        return json.dumps(payload, ensure_ascii=False, default=str)


class _ConsoleFormatter(logging.Formatter):
    """Human-readable debugging override (PL-04, ``format: console``)."""

    def format(self, record: logging.LogRecord) -> str:
        context = " ".join(
            f"{name}={getattr(record, name, None)}"
            for name in _CONTEXT_FIELDS
            if getattr(record, name, None) is not None)
        stamp = datetime.fromtimestamp(
            record.created, tz=timezone.utc).isoformat(timespec="seconds")
        base = (
            f"{stamp} {record.levelname} {record.name} "
            f"{_event_from(record)}"
            + (f" [{context}]" if context else "")
            + f": {_truncate_message(record.getMessage())}"
        )
        if record.exc_info:
            base += "\n" + self.formatException(record.exc_info)
        return base


def _as_int(name: str, value) -> int:
    try:
        return int(value)
    except (TypeError, ValueError):
        raise ValueError(
            f"logging.{name}: must be an integer, got {value!r}") from None


def configure_logging(cfg: dict | None = None) -> list[logging.Handler]:
    """Install the root handlers for ``cfg``'s ``logging.*`` knobs.

    Idempotent: previously installed managed handlers are removed (and
    closed) before the new one is added, so a second call replaces rather
    than duplicates.  Handlers owned by pytest's ``caplog`` or third
    parties are left alone.  Invalid ``level`` / ``format`` raise
    ``ValueError`` naming the knob.  Returns the installed handlers
    (stderr first, then the file handler when ``logging.file`` is set).
    """
    cfg = cfg or {}
    level_raw = get(cfg, "logging.level") or "INFO"
    level = str(level_raw).strip().upper()
    if level not in _LEVELS:
        raise ValueError(
            f"logging.level: invalid value {level_raw!r} "
            f"(expected one of {', '.join(_LEVELS)})")
    format_raw = get(cfg, "logging.format") or "json"
    fmt = str(format_raw).strip().lower()
    if fmt not in _FORMATS:
        raise ValueError(
            f"logging.format: invalid value {format_raw!r} "
            f"(expected one of {', '.join(_FORMATS)})")
    log_file = get(cfg, "logging.file") or ""
    max_bytes = _as_int("max_bytes", get(cfg, "logging.max_bytes") or 10_000_000)
    backup_count = _as_int(
        "backup_count", get(cfg, "logging.backup_count") or 3)

    root = logging.getLogger()
    for handler in list(root.handlers):
        if getattr(handler, "_dt_managed", False):
            root.removeHandler(handler)
            handler.close()

    formatter = (_JsonFormatter() if fmt == "json"
                 else _ConsoleFormatter())
    handlers: list[logging.Handler] = [logging.StreamHandler(sys.stderr)]
    if log_file:
        path = Path(str(log_file)).expanduser()
        if path.parent and str(path.parent) not in ("", "."):
            path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(logging.handlers.RotatingFileHandler(
            path, mode="a", maxBytes=max_bytes, backupCount=backup_count,
            encoding="utf-8"))
    for handler in handlers:
        handler.setLevel(level)
        handler.setFormatter(formatter)
        handler.addFilter(_ContextFilter())
        handler._dt_managed = True  # type: ignore[attr-defined]
        root.addHandler(handler)
    root.setLevel(level)
    # Noisy per-call libraries: WARNING floor, except at DEBUG where
    # their detail is wanted.  Re-set every call so a level change
    # (INFO -> DEBUG) takes effect without a restart.
    noisy_level = logging.DEBUG if level == "DEBUG" else logging.WARNING
    for name in _NOISY_LIBRARIES:
        logging.getLogger(name).setLevel(noisy_level)
    return handlers
