"""Seed script (scripts/seed_mike_keyva.py): Mike / Keyva test fixtures.

State-only seed into a fresh tmp state DB, plus Qdrant seed points in an
in-memory client. Covers the data the 025/029 test cases need: tenant
rows, tenant-bound accounts, service tokens, tenant-scoped highwater /
audit rows, and disjoint seed points per tenant collection.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest
from qdrant_client import QdrantClient

from digital_twins.state.db import connect
from digital_twins.tenant_service import resolve_stores, verify_service_token

_SEED = Path(__file__).resolve().parents[2] / "scripts" / "seed_mike_keyva.py"
_spec = importlib.util.spec_from_file_location("seed_mike_keyva", _SEED)
seed = importlib.util.module_from_spec(_spec)
sys.modules["seed_mike_keyva"] = seed
_spec.loader.exec_module(seed)


@pytest.fixture()
def db(tmp_path):
    return connect(tmp_path)


def _run_state_seed(db, monkeypatch):
    """State-only run: no Qdrant, no Neo4j, no config load."""
    monkeypatch.setattr(seed, "main", seed.main)  # no-op, clarity
    # Drive the internals directly (main() would load config / env).
    tenant_ids = {}
    for slug in seed.TENANTS:
        tenant_ids[slug] = seed._ensure_tenant(db, slug, None)
    for email, role, slug in seed.ACCOUNTS:
        seed._ensure_account(db, email, role, tenant_ids[slug])
    for slug, tid in tenant_ids.items():
        seed._ensure_service_token(db, slug, tid)
    seed._ensure_personal_token(db, "mike@keyva.example")
    seed._seed_state(db, tenant_ids)
    return tenant_ids


def test_state_seed_creates_tenants_and_bound_accounts(db, monkeypatch, capsys):
    tenant_ids = _run_state_seed(db, monkeypatch)
    assert resolve_stores(db, tenant_ids["keyva"]) == ("kb-keyva", "keyva")
    # personal-kb on a fresh DB provisions kb-personal-kb (live keeps
    # personal_kb — the stored collection is preserved, see report).
    assert resolve_stores(db, tenant_ids["personal-kb"])[0] == "kb-personal-kb"
    rows = {r[0]: (r[1], r[2]) for r in db.execute(
        "SELECT email, role, tenant_id FROM accounts")}
    assert rows["mike@keyva.example"] == ("reader", tenant_ids["keyva"])
    assert rows["alice@keyva.example"] == ("admin", tenant_ids["keyva"])
    assert rows["sam@keyva.example"] == ("scheduler", tenant_ids["keyva"])
    assert rows["carol@personal-kb.example"] == (
        "reader", tenant_ids["personal-kb"])
    # Install tenant untouched by the seed.
    assert db.execute("SELECT count(*) FROM accounts "
                      "WHERE tenant_id=1").fetchone()[0] == 0


def test_state_seed_is_idempotent_and_tokens_verify(db, monkeypatch, capsys):
    tenant_ids = _run_state_seed(db, monkeypatch)
    out1 = capsys.readouterr().out
    assert "service token (shown once)" in out1
    _run_state_seed(db, monkeypatch)
    out2 = capsys.readouterr().out
    assert "service token (shown once)" not in out2  # reused, not re-minted
    assert db.execute("SELECT count(*) FROM tenants").fetchone()[0] == 3
    token = None
    # Re-issue check: verify_service_token round-trips a fresh token.
    from digital_twins.tenant_service import issue_service_token
    token = issue_service_token(db, tenant_ids["keyva"])
    assert verify_service_token(db, token) == (tenant_ids["keyva"], None)


def test_state_seed_highwater_and_audit_are_tenant_scoped(db, monkeypatch):
    tenant_ids = _run_state_seed(db, monkeypatch)
    for slug, tid in tenant_ids.items():
        rows = db.execute(
            "SELECT item_key FROM highwater WHERE tenant_id=?",
            (tid,)).fetchall()
        assert {r[0] for r in rows} == {
            it[3] for it in seed.SEED_ITEMS if it[0] == slug}
        run = db.execute(
            "SELECT status, trigger, scheduled_by FROM audit_runs "
            "WHERE run_id=?", (f"seed-mike-keyva-{slug}",)).fetchone()
        assert run == ("ok", "seed", "seed-mike-keyva")


def test_qdrant_seed_points_are_disjoint_per_collection():
    client = QdrantClient(":memory:")
    for slug in seed.TENANTS:
        seed._seed_qdrant(client, 0, f"kb-{slug}",
                          [it for it in seed.SEED_ITEMS if it[0] == slug],
                          endpoint=None, model=None)
    keyva_ids = {p.id for p in client.scroll(
        "kb-keyva", limit=10, with_payload=True)[0]}
    personal_ids = {p.id for p in client.scroll(
        "kb-personal-kb", limit=10, with_payload=True)[0]}
    assert keyva_ids.isdisjoint(personal_ids)
    assert len(keyva_ids) == 3 and len(personal_ids) == 2
    # Payloads carry the owner filter + channel the search path uses.
    for p in client.scroll("kb-keyva", limit=10, with_payload=True)[0]:
        assert p.payload["meta"]["owner_tag"].endswith("-ingest")
        assert p.payload["source"] == "keyva"
        assert "KEYVA-SEED" in p.payload["text"]


def test_dry_run_touches_nothing(capsys, tmp_path):
    assert seed.main(["--state-dir", str(tmp_path), "--dry-run"]) == 0
    assert not (tmp_path / "state.db").exists()
    assert "mike@keyva.example" in capsys.readouterr().out
