"""MCP stdio transport (feature 004, R7, T026).

``serve(in_stream, out_stream, db, service_account_email)`` reads
newline-delimited JSON (NDJSON) requests from ``in_stream`` and writes one
JSON object per line to ``out_stream``. Each request is of the form::

    {"tool": "<tool_name>", "args": {...}}

and the corresponding response is the exact dict returned by
:func:`digital_twins.mcp.dispatch.dispatch`.

The transport is *thin*: all logic (role-gate, owner-scope, tool bodies,
audit) lives in ``dispatch`` — this module only handles framing, I/O, and
authentication. R7 parity with the HTTP transport (T027) holds by
construction: both delegate to the same ``dispatch``.

Authentication
--------------
The stdio transport authenticates the *process owner* — the human who
launched ``digital-twins serve-mcp --transport stdio`` — using the same
credential order as 003's ``cli._auth_checker``:

1. ``DT_SERVICE_TOKEN`` — a per-tenant service token minted via
   ``digital-twins tenant service-token create --slug <tenant>`` and
   stored in the environment by the operator (no shared install-wide
   token since EYWA-406).  On a match the caller is the issuing
   tenant, not an account.
2. ``DT_PERSONAL_TOKEN`` env var (003 personal token) → its account email;
3. ``DT_USER_PASSWORD`` + a caller-supplied ``--as``-style env (not
   supported on the stdio path in v1; stdio assumes the process owner is
   the actor).

When no credential is present, the stdio transport is fail-closed: the
process owner is assumed to be the configured service account only if
that account exists; otherwise every request returns ``internal_error``
(see ``_resolve_caller``).

The per-request JSON does NOT carry credentials in v1: the stdio transport
is a local, single-user channel (one process, one operator), so the
process-owner credential is the caller's identity for every request.
"""
from __future__ import annotations

import json
import os
import sys
from typing import IO, Any

from .. import accounts as _accounts
from .. import auth as _auth
from . import dispatch as _dispatch
from .registry import MCPContext
from ..config import loader as _loader


def _resolve_caller(db, service_account_email: str) -> tuple[str | None, str | None, int | None]:
    """Resolve the process-owner caller for the stdio transport.

    Returns ``(caller_email, caller_role, caller_tenant_id)``.
    ``caller_role`` is ``None`` when the resolved email has no account
    row (fail closed).  A per-tenant service token yields
    ``caller_email=None`` and ``caller_tenant_id`` = the issuing
    tenant (role ``tenant-admin`` / ``install-admin`` for tenant 1,
    matching the HTTP transport).
    """
    # 1) per-tenant service token (EYWA-406: the shared DT_SERVICE_TOKEN
    #    env var is retired; DT_SERVICE_TOKEN now carries a per-tenant
    #    token minted via `tenant service-token create`).  Verified
    #    against the state DB, never against a plaintext env value.
    token = os.environ.get("DT_SERVICE_TOKEN")
    if token:
        from .. import tenant_service as _tenant_service
        verified = _tenant_service.verify_service_token(db, token)
        if verified is not None:
            tenant_id, _ = verified
            row = db.execute(
                "SELECT status FROM tenants WHERE id=?",
                (tenant_id,)).fetchone()
            if row is not None and row[0] == "active":
                role = "install-admin" if tenant_id == 1 else "tenant-admin"
                return None, role, tenant_id
            return None, None, None  # dead/suspended tenant → fail closed

    # 2) personal token (003) → its account email.
    token = os.environ.get("DT_PERSONAL_TOKEN")
    if token:
        email = _auth.verify_personal_token(db, token)
        if email is not None:
            return email, _accounts.get_role(db, email), 1

    # 3) no credential: run as the service account (the process owner is
    #    assumed to be the configured service account; fail closed if that
    #    account does not exist).
    return service_account_email, _accounts.get_role(db, service_account_email), 1


def handle_request(
    request: dict,
    ctx: MCPContext,
    dispatch: Any = None,
) -> dict:
    """Process one stdio request; return the response dict.

    ``request`` is ``{"tool": <name>, "args": {..}}``. ``dispatch`` is
    injectable for tests; defaults to :func:`digital_twins.mcp.dispatch.
    dispatch`.
    """
    if dispatch is None:
        dispatch = _dispatch.dispatch
    tool = request.get("tool")
    args = request.get("args") or {}
    if not isinstance(tool, str) or not tool:
        return {
            "ok": False,
            "error": {
                "code": "internal_error",
                "message": "request missing 'tool' string field",
            },
        }
    return dispatch(ctx, tool, args)


def serve(
    in_stream: IO[str],
    out_stream: IO[str],
    db,
    service_account_email: str = "system",
    dispatch: Any = None,
    config: Any = None,
) -> None:
    """Run the stdio transport until ``in_stream`` is exhausted.

    Reads NDJSON lines from ``in_stream``, dispatches each via
    :func:`handle_request`, and writes one JSON object per line to
    ``out_stream``. The transport exits cleanly when the input is closed.

    Parameters
    ----------
    in_stream:
        Text stream to read requests from (typically ``sys.stdin``).
    out_stream:
        Text stream to write responses to (typically ``sys.stdout``).
    db:
        Migrated state connection (accounts, schedules, audit_runs).
    service_account_email:
        The account the service token resolves to (the
        ``mcp.service_account_email`` knob, default ``"system"``).
    dispatch:
        Optional dispatch callable (injectable for tests); defaults to
        :func:`digital_twins.mcp.dispatch.dispatch`.
    config:
        The loaded config dict (feature 007, 007-R6b), threaded into
        ``MCPContext.config`` so the KB tool bodies can read it. The
        programmatic ``serve`` seam defaults to ``None``; the CLI entry
        point (:func:`main`) always loads it via the config layer first
        (007-R6b) so a live transport never dispatches with a ``None``
        config.
    """
    caller_email, caller_role, caller_tenant_id = _resolve_caller(db, service_account_email)

    if caller_role is None:
        # Fail closed: the process-owner credential resolves to no account.
        for line in in_stream:
            line = line.strip()
            if not line:
                continue
            out_stream.write(json.dumps({
                "ok": False,
                "error": {
                    "code": "internal_error",
                    "message": (
                        "stdio transport: no valid credential "
                        f"(account {caller_email!r} does not exist)"
                    ),
                },
            }) + "\n")
            out_stream.flush()
        return

    # 007-R6b: thread the loaded config into MCPContext so the KB tool
    # bodies (kb_search / kb_chat / kb_ingest / kb_health) can read it.
    # The programmatic ``serve`` seam does not load config itself — that's
    # the CLI entry point's job (:func:`main`, 007-R6b). When the caller
    # omits ``config`` (the 004 call shape), MCPContext.config is None.
    ctx = MCPContext(
        db=db,
        caller_email=caller_email,
        caller_role=caller_role,
        caller_tenant_id=caller_tenant_id,
        agent_kind="stdio",
        config=config,
    )

    for line in in_stream:
        line = line.strip()
        if not line:
            continue
        try:
            request = json.loads(line)
        except json.JSONDecodeError as exc:
            response = {
                "ok": False,
                "error": {
                    "code": "internal_error",
                    "message": f"malformed JSON request: {exc}",
                },
            }
        else:
            if not isinstance(request, dict):
                response = {
                    "ok": False,
                    "error": {
                        "code": "internal_error",
                        "message": "request must be a JSON object",
                    },
                }
            else:
                response = handle_request(request, ctx, dispatch=dispatch)
        out_stream.write(json.dumps(response) + "\n")
        out_stream.flush()


def main(db, service_account_email: str = "system",
         config: Any = None) -> None:
    """Run the stdio transport on ``sys.stdin`` / ``sys.stdout``.

    ``config`` (feature 007, 007-R6b): the loaded config dict. When
    omitted, ``main`` loads it via the config layer
    (:func:`digital_twins.config.loader.load`) and threads it into
    :func:`serve` → ``MCPContext.config`` so the KB tool bodies can
    read it.
    """
    if config is None:
        config = _loader.load()
    serve(sys.stdin, sys.stdout, db,
          service_account_email=service_account_email, config=config)
