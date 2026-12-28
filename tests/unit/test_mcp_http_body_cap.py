"""EYWA-419 / N-03: MCP HTTP transport body cap (1 MiB, mirroring web).

An over-cap ``Content-Length`` is rejected with 413 *before* the body
is read; an at/under-cap request still dispatches.
"""
from __future__ import annotations

import json
import os
import socket
import sqlite3
import threading

import pytest

from digital_twins import accounts
from digital_twins.mcp import http as mcp_http
from digital_twins.state.db import state_db_path
from digital_twins.state.migrations import migrate


@pytest.fixture()
def db(tmp_path, monkeypatch):
    path = state_db_path(tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(path))  # CLI default: check_same_thread=True
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    migrate(conn)
    # A known per-tenant service token for the authenticator (EYWA-406:
    # minted into tenant_service_tokens, verified by hash).
    from digital_twins.tenant_service import issue_service_token
    tenant_id = conn.execute(
        "SELECT id FROM tenants WHERE slug='install'").fetchone()[0]
    token = issue_service_token(conn, tenant_id)
    monkeypatch.setenv("DT_SERVICE_TOKEN", token)
    yield conn
    conn.close()


def _mint_token(db) -> str:
    """Mint a fresh per-tenant service token (EYWA-406) for this test DB."""
    from digital_twins.tenant_service import issue_service_token
    tenant_id = db.execute(
        "SELECT id FROM tenants WHERE slug='install'").fetchone()[0]
    return issue_service_token(db, tenant_id)


def _start(db):
    from http.server import ThreadingHTTPServer

    handler_cls = mcp_http.build_handler(
        db, service_account_email="system",
        dispatch=lambda ctx, tool, args: {"ok": True, "tool": tool, "args": args},
    )
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    return server, thread, server.server_address[:2]


def _read_response(sock: socket.socket) -> tuple[int, dict]:
    data = b""
    while b"\r\n\r\n" not in data:
        chunk = sock.recv(4096)
        if not chunk:
            break
        data += chunk
    head, _, rest = data.partition(b"\r\n\r\n")
    status = int(head.split()[1])
    length = 0
    for line in head.decode().splitlines()[1:]:
        if line.lower().startswith("content-length:"):
            length = int(line.split(":", 1)[1].strip())
    while len(rest) < length:
        chunk = sock.recv(4096)
        if not chunk:
            break
        rest += chunk
    return status, json.loads(rest.decode())


def test_over_cap_returns_413_without_reading_body(db):
    """Declared over-cap length: 413 with no body bytes sent at all.

    If the handler read the body first, it would block waiting for
    ``_MAX_JSON_BODY_BYTES + 1`` bytes that never arrive (socket
    timeout); getting a 413 back proves it rejected on the header.
    """
    server, thread, (host, port) = _start(db)
    try:
        with socket.create_connection((host, port), timeout=5) as sock:
            sock.settimeout(5)
            sock.sendall(
                b"POST /mcp HTTP/1.1\r\n"
                b"Host: 127.0.0.1\r\n"
                b"Authorization: Bearer test-service-token-cap\r\n"
                b"Content-Type: application/json\r\n"
                + f"Content-Length: {mcp_http._MAX_JSON_BODY_BYTES + 1}\r\n".encode()
                + b"\r\n"
            )
            status, payload = _read_response(sock)
        assert status == 413
        assert payload["ok"] is False
        assert payload["error"]["code"] == "body_too_large"
    finally:
        server.shutdown()
        server.server_close()


def test_at_cap_still_dispatches(db):
    """A body at (not over) the cap is read and dispatched normally."""
    server, thread, (host, port) = _start(db)
    try:
        import http.client
        # Pad a valid JSON object to exactly the cap with a string arg.
        request = {"tool": "noop", "args": {"pad": ""}}
        base = len(json.dumps(request).encode())
        request["args"]["pad"] = "x" * (mcp_http._MAX_JSON_BODY_BYTES - base)
        assert len(json.dumps(request).encode()) == mcp_http._MAX_JSON_BODY_BYTES
        conn = http.client.HTTPConnection(host, port, timeout=5)
        conn.request("POST", "/mcp", body=json.dumps(request),
                     headers={"Authorization": f"Bearer {_mint_token(db)}",
                              "Content-Type": "application/json"})
        resp = conn.getresponse()
        assert resp.status == 200
        assert resp.read()  # dispatch payload present
        conn.close()
    finally:
        server.shutdown()
        server.server_close()
