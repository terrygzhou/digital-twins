"""Platform logging Phase 2 tenancy (PL-11..PL-18, PL-25, PL-30).

- ``run_pipeline(tenant_id=2)`` stamps audit_runs (and the run's log
  context) with tenant 2, never install.
- ``apply_v9`` backfills ``schedules.tenant_id`` from the owner account.
- ``create_schedule`` stamps the owner's tenant at creation.
- ``GET /api/audit/recent`` visibility is (role, accounts.tenant_id):
  a tenant admin sees only their own tenant, even with ``?tenant=1``.
"""
from __future__ import annotations

import io
import json
import logging
from typing import NamedTuple

import pytest

from digital_twins import log_setup
from digital_twins.ingest import pipeline
from digital_twins.ingest.pipeline import run_pipeline
from digital_twins.accounts import create_account
from digital_twins.auth import create_session
from digital_twins.scheduler.schedules import create_schedule, list_schedules
from digital_twins.state import db as state_db
from digital_twins.state import migrations
from digital_twins.state.models import (
    apply_v9, finish_audit_run, record_audit_item, start_audit_run,
)
from digital_twins import tenant_service as _ts
from digital_twins.web import app as web_app


class _Source:
    class capability:
        prefix = "fake://"

    def __init__(self, items):
        self._items = items

    def prerequisites(self):
        return []

    def read(self, since=None):
        for key, content in self._items:
            yield _Item(key, content)

    def close(self):
        pass


class _Item:
    def __init__(self, key, content, ts="2026-01-01T00:00:00Z"):
        self.key = key
        self.content = content
        self.ts = ts
        self.metadata = {}


class _FakeQdrant:
    def collection_exists(self, name):
        return True

    def get_collection(self, name):
        from qdrant_client import models as qm
        from types import SimpleNamespace
        return SimpleNamespace(
            config=SimpleNamespace(
                params=SimpleNamespace(
                    vectors=qm.VectorParams(
                        size=384, distance=qm.Distance.COSINE))))

    def create_payload_index(self, coll, field_name, field_schema):
        pass

    def scroll(self, coll, scroll_filter=None, limit=256, with_payload=None,
               offset=None):
        return [], None

    def upsert(self, coll, points, wait=None):
        pass


def _cfg():
    return {
        "state_dir": "/tmp/x", "config_dir": "/tmp/y",
        "embedding": {"model": "BAAI/bge-small-en-v1.5", "device": "cpu"},
        "chunking": {"max_chars": 200, "overlap": 20},
        "pipeline": {"sub_batch_size": 0},
        "extraction": {"enabled": False, "max_text_chars": 12000,
                       "prompt_version": "", "concurrency": 1},
        "sources": {"fake": {"enabled": True}},
    }


def test_run_pipeline_tenant_id_stamps_audit_and_context(
        tmp_path, monkeypatch, capsys):
    monkeypatch.setattr(pipeline, "build_source",
                        lambda name, entry: _Source([("item-1", "hello")]))
    monkeypatch.setattr(pipeline, "model_dimension", lambda model: 384)
    monkeypatch.setattr(pipeline, "preflight", lambda cfg: None)
    monkeypatch.setattr(pipeline, "_run_extraction", lambda *a, **kw: None)
    monkeypatch.setattr(pipeline, "chunk_text",
                        lambda content, mc, ov: [content])
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    conn = state_db.connect(state_dir)
    migrations.migrate(conn)
    _ts.provision_tenant(conn, "keyva", name="Keyva")
    conn.commit()
    log_setup.configure_logging({"logging": {
        "level": "INFO", "format": "json", "file": "",
        "max_bytes": 10_000_000, "backup_count": 3}})
    try:
        summary = run_pipeline(
            _cfg(), conn, _FakeQdrant(),
            embedder=lambda texts: [[0.0] * 384 for _ in texts],
            neo4j=None, tenant_id=2)
    finally:
        for handler in list(logging.getLogger().handlers):
            if getattr(handler, "_dt_managed", False):
                logging.getLogger().removeHandler(handler)
                handler.close()
    row = conn.execute(
        "SELECT tenant_id FROM audit_runs WHERE run_id = ?",
        (summary.run_id,)).fetchone()
    assert row[0] == 2
    # The run's own log lines carry tenant 2 / keyva / the run_id.
    lines = [json.loads(line) for line in capsys.readouterr().err.splitlines()
             if line.strip()]
    assert lines, "expected JSON log lines from the run"
    assert any(line["tenant_id"] == 2 and line["run_id"] == summary.run_id
               and line["tenant_slug"] == "keyva" for line in lines), lines
    assert all(line["run_id"] == summary.run_id for line in lines
               if line["run_id"] is not None)
    conn.close()


def test_record_audit_item_tenant_param(tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    conn = state_db.connect(state_dir)
    migrations.migrate(conn)
    record_audit_item(conn, "run-x", "fs", "item-1", status="failed",
                      error="boom", tenant_id=2)
    row = conn.execute(
        "SELECT tenant_id FROM audit_items WHERE run_id = 'run-x'"
        ).fetchone()
    assert row[0] == 2
    conn.close()


def test_apply_v9_backfills_schedule_tenant_from_owner(tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    conn = state_db.connect(state_dir)
    migrations.migrate(conn)
    t2 = _ts.provision_tenant(conn, "keyva", name="Keyva")
    create_account(conn, "owner@example.org", "pw-123", role="admin")
    conn.execute("UPDATE accounts SET tenant_id = ? WHERE email = ?",
                 (t2, "owner@example.org"))
    conn.commit()
    # Simulate a pre-v9 stamp (install), then re-run the backfill.
    create_schedule(conn, "owner@example.org", "fs", "daily")
    conn.execute("UPDATE schedules SET tenant_id = 1")
    conn.commit()
    apply_v9(conn)
    rows = list_schedules(conn, owner="owner@example.org")
    assert rows[0]["tenant_id"] == t2
    # Unresolved owner falls back to install.
    create_schedule(conn, "ghost@example.org", "fs", "daily")
    rows = list_schedules(conn, owner="ghost@example.org")
    assert rows[0]["tenant_id"] == 1
    conn.close()


def test_create_schedule_stamps_caller_tenant(tmp_path):
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    conn = state_db.connect(state_dir)
    migrations.migrate(conn)
    t2 = _ts.provision_tenant(conn, "keyva", name="Keyva")
    create_account(conn, "k@example.org", "pw-123", role="admin")
    conn.execute("UPDATE accounts SET tenant_id = ? WHERE email = ?",
                 (t2, "k@example.org"))
    conn.commit()
    row = create_schedule(conn, "k@example.org", "fs", "daily")
    assert row["tenant_id"] == t2
    conn.close()


# --- /api/audit/recent: (role, tenant_id) visibility ------------------------

class _Captured(NamedTuple):
    code: int
    body: dict


class _SocketFile:
    def __init__(self, data: bytes) -> None:
        self._rfile = io.BytesIO(data)
        self._wfile = io.BytesIO()

    def makefile(self, *a, **k):
        return self._rfile

    def sendall(self, data: bytes) -> None:
        self._wfile.write(data)

    def close(self):
        self._rfile.close()
        self._wfile.close()


class _DriverHandler(web_app._WebAppHandler):
    def __init__(self, server, captured):
        self._captured = captured
        super().__init__(_SocketFile(b""), ("127.0.0.1", 0), server)
        self.raw_requestline = b"GET /api/audit/recent HTTP/1.1\r\n"
        self.request_version = "HTTP/1.1"
        self.command = "GET"
        self.close_connection = True

    def _send_json(self, code, body):
        self._captured.append(_Captured(code, body))


class _Headers:
    def __init__(self, mapping):
        self._m = dict(mapping)

    def get(self, name, default=None):
        return self._m.get(name, default)

    def __contains__(self, name):
        return name in self._m

    def __getitem__(self, name):
        return self._m[name]


@pytest.fixture
def audit_web(tmp_path):
    db = state_db.connect(tmp_path)
    t2 = _ts.provision_tenant(db, "keyva", name="Keyva")
    create_account(db, "tenant-admin@example.org", "pw-123", role="admin")
    db.execute("UPDATE accounts SET tenant_id = ? WHERE email = ?",
               (t2, "tenant-admin@example.org"))
    create_account(db, "install-admin@example.org", "pw-123", role="admin")
    db.commit()
    tenant_token = create_session(db, "tenant-admin@example.org")[0]
    install_token = create_session(db, "install-admin@example.org")[0]
    for run_id, tenant_id in [("run-keyva", t2), ("run-install", 1)]:
        start_audit_run(db, run_id, "manual", "system", tenant_id=tenant_id)
        finish_audit_run(db, run_id, "ok")
    db.commit()
    server = web_app.WebApp(("127.0.0.1", 0), db, {"config_dir": None})
    return server, db, tenant_token, install_token, t2


def _get_audit(server, token, query=""):
    captured: list[_Captured] = []
    handler = _DriverHandler(server, captured)
    handler.path = "/api/audit/recent" + (
        f"?token={token}" + (f"&{query}" if query else "") if token else "")
    handler.headers = _Headers(
        {"Authorization": f"Bearer {token}"} if token else {})
    handler.command = "GET"
    handler.requestline = "GET /api/audit/recent HTTP/1.1"
    handler._route("GET")
    assert captured
    return captured[-1]


def test_tenant_admin_sees_only_own_tenant_even_with_tenant_1(audit_web):
    server, _db, tenant_token, _install_token, _t2 = audit_web
    cap = _get_audit(server, tenant_token, query="tenant=1")
    assert cap.code == 200
    ids = [r["run_id"] for r in cap.body["runs"]]
    assert ids == ["run-keyva"], ids


def test_install_admin_tenant_param_narrows_and_unscoped_sees_all(audit_web):
    server, _db, _tenant_token, install_token, t2 = audit_web
    cap = _get_audit(server, install_token, query=f"tenant={t2}")
    assert [r["run_id"] for r in cap.body["runs"]] == ["run-keyva"]
    cap = _get_audit(server, install_token)
    assert {r["run_id"] for r in cap.body["runs"]} == {
        "run-keyva", "run-install"}
