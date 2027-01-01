"""EYWA-439 FR-3: digital-twins binds the X-Request-Id header.

Handler-level tests (no socket I/O), mirroring test_mcp_http_tenant.py:
a fake dispatch captures the MCPContext, and the authenticator is
mocked to the int (per-tenant service token) branch so auth resolves.
"""
from __future__ import annotations

import io
import sqlite3
from typing import Any
from unittest import mock

import pytest

from digital_twins.mcp import http as mcp_http
from digital_twins.mcp.registry import MCPContext
from digital_twins.state import db as state_db


@pytest.fixture
def state_db_conn(tmp_path: Any) -> sqlite3.Connection:
    db = state_db.connect(tmp_path)
    yield db
    db.close()


def _run_request(db, headers, body=None, captured=None, sent=None):
    if captured is None:
        captured = []
    if sent is None:
        sent = []

    def capture_dispatch(ctx: MCPContext, tool: str, args: dict):
        captured.append(ctx)
        return {"ok": True, "tool": tool}

    handler_cls = mcp_http.build_handler(db, dispatch=capture_dispatch)
    inst = object.__new__(handler_cls)
    inst.path = "/mcp"
    hdrs = dict(headers)
    if body is not None:
        hdrs["Content-Length"] = str(len(body))
    inst.headers = hdrs
    inst.rfile = io.BytesIO(body if body is not None else b"")
    inst._send = lambda status, payload: sent.append((status, payload))
    inst.do_POST()
    return captured, sent


@pytest.fixture
def authed(state_db_conn):
    with mock.patch.object(
        mcp_http, "mcp_authenticator",
        return_value=lambda headers: (True, 7, None),
    ):
        yield state_db_conn


_BODY = b'{"tool": "kb_health", "args": {}}'
_VALID = "01ARZ3NDEKTSV4RRFFQ69G5FAV"


def test_valid_header_bound_to_context(authed):
    captured, sent = _run_request(authed, {"X-Request-Id": _VALID}, body=_BODY)
    assert sent[0][0] == 200
    assert captured[0].request_id == _VALID
    assert captured[0].caller_tenant_id == 7


@pytest.mark.parametrize("header", [None, "not-a-ulid", "01ARZ3NDEKTSV4RRFFQ69G5FA", "01ARZ3NDEKTSV4RRFFQ69G5FAVI", ""])
def test_absent_or_malformed_header_binds_fresh(authed, header):
    headers = {} if header is None else {"X-Request-Id": header}
    captured, sent = _run_request(authed, headers, body=_BODY)
    assert sent[0][0] == 200
    assert captured[0].request_id is None


def test_following_call_does_not_inherit_previous_id(authed):
    _run_request(authed, {"X-Request-Id": _VALID}, body=_BODY)
    captured, _ = _run_request(authed, {}, body=_BODY)
    assert captured[0].request_id is None


def test_unauthenticated_call_binds_nothing(state_db_conn):
    with mock.patch.object(
        mcp_http, "mcp_authenticator",
        return_value=lambda headers: (False, None, None),
    ):
        captured, sent = _run_request(state_db_conn, {"X-Request-Id": _VALID}, body=_BODY)
    assert sent[0][0] == 401
    assert captured == []


def test_is_valid_ulid_shape():
    from digital_twins.mcp.http import _is_valid_ulid_shape

    assert _is_valid_ulid_shape(_VALID)
    assert not _is_valid_ulid_shape("01ARZ3NDEKTSV4RRFFQ69G5FA")
    assert not _is_valid_ulid_shape(_VALID + "X")
    assert not _is_valid_ulid_shape("01ARZ3NDEKTSV4RRFFQ69G5FAI")
    assert not _is_valid_ulid_shape("01ARZ3NDEKTSV4RRFFQ69G5FAL")
    assert not _is_valid_ulid_shape("01ARZ3NDEKTSV4RRFFQ69G5FAO")
    assert not _is_valid_ulid_shape("01ARZ3NDEKTSV4RRFFQ69G5FAU")
    assert not _is_valid_ulid_shape(None)
    assert not _is_valid_ulid_shape("")
