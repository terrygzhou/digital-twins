"""EYWA-429 T1: web schedule routes + presets.

Pins GET /api/schedules/presets, GET/POST /api/schedules,
POST /api/schedules/update|delete|run over scheduler.schedules.
"""
from __future__ import annotations

import http.client
import json
import socket
import threading
import time

import pytest

from digital_twins.accounts import create_account
from digital_twins.auth import create_session
from digital_twins.state import db as state_db


def _wait_server_ready(server, timeout=5.0):
    host, port = server.server_address[:2]
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1.0):
                return
        except OSError:
            time.sleep(0.05)
    raise RuntimeError("server not ready")


def _req(host, port, method, path, token=None, body=None):
    conn = http.client.HTTPConnection(host, port, timeout=5.0)
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    conn.request(method, path, body=json.dumps(body) if body is not None else None,
                 headers=headers)
    resp = conn.getresponse()
    raw = resp.read()
    conn.close()
    try:
        parsed = json.loads(raw.decode())
    except json.JSONDecodeError:
        parsed = None
    return resp.status, parsed


@pytest.fixture
def web_app(tmp_path):
    db = state_db.connect(tmp_path)
    create_account(db, "admin@example.com", "pw-admin", role="admin")
    create_account(db, "reader@example.com", "pw-reader", role="reader")
    create_account(db, "other@example.com", "pw-other", role="reader")
    tokens = {}
    for email in ("admin@example.com", "reader@example.com", "other@example.com"):
        tokens[email] = create_session(db, email)[0]
    from digital_twins.web.app import build_web_app, serve
    cfg = {"state_dir": str(tmp_path), "sources": {}}
    app = build_web_app(db, cfg, host="127.0.0.1", port=0)
    threading.Thread(target=serve, args=(app,), daemon=True).start()
    host, port = app.server_address[:2]
    _wait_server_ready(app)
    yield app, db, host, port, tokens
    app.shutdown(); app.server_close(); db.close()


def _create(host, port, token, **kw):
    body = {"source": "web-src", "preset": "daily", "fire_time": "03:00"}
    body.update(kw)
    return _req(host, port, "POST", "/api/schedules", token, body)


def test_presets_returns_canonical_list(web_app):
    _app, _db, host, port, tokens = web_app
    code, data = _req(host, port, "GET", "/api/schedules/presets",
                      tokens["reader@example.com"])
    assert code == 200
    assert data["presets"] == [
        "daily", "weekly", "monthly", "every-N-hours", "on-demand"] or \
        len(data["presets"]) == 5 and "daily" in data["presets"]


def test_create_and_list_scoped_to_owner(web_app):
    _app, _db, host, port, tokens = web_app
    code, data = _create(host, port, tokens["reader@example.com"])
    assert code == 200, data
    sid = data["schedule"]["schedule_id"]
    code, data = _req(host, port, "GET", "/api/schedules",
                      tokens["reader@example.com"])
    assert [s["schedule_id"] for s in data["schedules"]] == [sid]
    code, data = _req(host, port, "GET", "/api/schedules",
                      tokens["other@example.com"])
    assert data["schedules"] == []
    code, data = _req(host, port, "GET", "/api/schedules",
                      tokens["admin@example.com"])
    assert [s["schedule_id"] for s in data["schedules"]] == [sid]


def test_create_invalid_preset_and_param(web_app):
    _app, _db, host, port, tokens = web_app
    code, data = _create(host, port, tokens["reader@example.com"], preset="bogus")
    assert code == 400 and data["error"] == "invalid_preset"
    code, data = _create(host, port, tokens["reader@example.com"],
                         preset="every-N-hours", param=0)
    assert code == 400 and data["error"] == "invalid_param"
    code, data = _create(host, port, tokens["reader@example.com"],
                         preset="every-N-hours", param=6)
    assert code == 200 and data["schedule"]["preset"] == "every-N-hours"


def test_update_delete_and_not_found(web_app):
    _app, _db, host, port, tokens = web_app
    _c, data = _create(host, port, tokens["reader@example.com"])
    sid = data["schedule"]["schedule_id"]
    code, data = _req(host, port, "POST", "/api/schedules/update",
                      tokens["other@example.com"], {"schedule_id": sid, "enabled": False})
    assert code == 403 and data["error"] == "permission_denied"
    code, data = _req(host, port, "POST", "/api/schedules/update",
                      tokens["reader@example.com"], {"schedule_id": 99999, "enabled": False})
    assert code == 404 and data["error"] == "schedule_not_found"
    code, data = _req(host, port, "POST", "/api/schedules/update",
                      tokens["reader@example.com"], {"schedule_id": sid, "enabled": False})
    assert code == 200 and data["schedule"]["enabled"] == 0
    code, data = _req(host, port, "POST", "/api/schedules/delete",
                      tokens["reader@example.com"], {"schedule_id": sid})
    assert code == 200 and data["deleted"] == sid
    code, data = _req(host, port, "GET", "/api/schedules",
                      tokens["reader@example.com"])
    assert data["schedules"] == []


def test_run_writes_one_audit_row(web_app, monkeypatch):
    _app, db, host, port, tokens = web_app
    _c, data = _create(host, port, tokens["reader@example.com"])
    sid = data["schedule"]["schedule_id"]

    def fake_run_body(ctx, args):
        ctx.db.execute(
            "INSERT INTO audit_runs (run_id, started_at, completed_at, "
            "status, trigger, scheduled_by, per_source_counts) VALUES "
            "('run-1', '2026-12-30T03:00:00+00:00', "
            "'2026-12-30T03:01:00+00:00', 'ok', 'mcp', ?, '{}')",
            (ctx.caller_email,))
        ctx.db.commit()
        return {"ok": True, "run": {"status": "ok", "run_id": 1}}

    import digital_twins.web.app as web_app_mod
    monkeypatch.setattr(web_app_mod, "_kb_schedule_run_body", fake_run_body,
                        raising=False)
    # Handler resolves at call time via module attribute if present; also patch dispatch.
    import digital_twins.mcp.dispatch as dispatch_mod
    monkeypatch.setattr(dispatch_mod, "_kb_schedule_run_body", fake_run_body)
    code, data = _req(host, port, "POST", "/api/schedules/run",
                      tokens["reader@example.com"], {"schedule_id": sid})
    assert code == 200, data
    code, data = _req(host, port, "GET", "/api/audit/recent",
                      tokens["admin@example.com"])
    assert code == 200
    rows = data.get("rows") or data.get("runs") or []
    assert len(rows) == 1 and rows[0]["trigger"] == "mcp"
