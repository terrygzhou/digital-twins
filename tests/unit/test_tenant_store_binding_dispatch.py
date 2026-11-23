"""T2 (RED → GREEN): dispatch-surface tenant-store binding (feature 026).

026 wires the 025 tenant-store gate into the three tenant-store MCP
tools — ``kb_search``, ``kb_ingest``, ``kb_ingest_folder``, and
``kb_chat`` (the 501 stub) — so that each provisioned caller's calls
land in their *own* Qdrant collection / Neo4j database instead of the
legacy config-keyed shared pair.

Contract under test (task board T2):

- **Provisioned tenant**: a caller scoped to a provisioned tenant
  (slug ``kb-pk``, collection ``kb-kb-pk``, database ``kb-pk``) has
  every tenant-store tool call resolve to that collection:

    - ``kb_search`` → ``query_points("kb-kb-pk", ...)``
    - ``kb_ingest`` → pipeline factory targets ``kb-kb-pk``
    - ``kb_ingest_folder`` → pipeline factory targets ``kb-kb-pk``
    - ``kb_chat`` → the 501 stub still *runs the gate first*, so a
      suspended tenant never even reaches the stub.

- **Install tenant** (``caller_tenant_id=None``): the gate resolves to
  tenant id 1, whose pair is ``("", "")`` — the empty string falls
  back to the legacy config-keyed collection (pinned
  ``QDRANT_COLLECTION = "personal_kb"`` when the knob is unset),
  preserving the pre-026 behavior for install-scope callers.

- **Unknown tenant** (id 9999): the gate raises ``UnknownTenant`` →
  dispatch returns ``{"ok": False, "error": {"code": "tenant_unknown"}}``
  (404-class) **before** the tool body runs — zero qdrant calls.

- **Suspended tenant**: the gate raises ``SuspendedTenant`` →
  dispatch returns ``{"ok": False, "error": {"code": "tenant_suspended"}}``
  (403-class) **before** the tool body runs — zero qdrant calls, even
  for the ``kb_chat`` 501 stub (the 501-surface must not mask a 403).

Every test uses a fresh migrated state DB (``tmp_path``) with one
provisioned tenant, so no ``DuplicateSlug`` collisions and no cross-test
pollution.  The monkeypatch seams follow the established 006/016 pattern:
the dispatch bodies read ``run_pipeline`` and the resolve helpers as
module attributes at call time, so tests patch
``digital_twins.mcp.dispatch.*``.

NFR-13: no host paths in shipped code or test fixtures — all folders
are tmp_path.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from digital_twins.ingest.pipeline import RunSummary
from digital_twins.mcp.dispatch import (
    _resolve_qdrant_client,
    _resolve_qdrant_factory,
    _resolve_embedder,
    _resolve_neo4j_driver,
    dispatch,
)
from digital_twins.mcp.registry import MCPContext
from digital_twins.state.db import connect
from digital_twins.state.migrations import migrate
from digital_twins.tenant_service import (
    provision_tenant,
    suspend_tenant,
)

# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def db(tmp_path):
    """A migrated (v6) state DB with the tenants table + install row."""
    conn = connect(tmp_path)
    migrate(conn)
    return conn


@pytest.fixture()
def tenant_id(db):
    """Provision a tenant with slug ``kb-pk`` and return its id.

    The slug is chosen to match the Wave-1 test (T1) convention:
    slug ``kb-pk`` → collection ``kb-kb-pk`` / database ``kb-pk``.
    A fresh DB per test means no DuplicateSlug collisions.
    """
    return provision_tenant(db, "kb-pk", dimension=384)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------


def _ctx(db, caller_tenant_id, config=None, role="admin"):
    """Build a minimal MCPContext for dispatching."""
    return MCPContext(
        db=db,
        caller_email="svc@example.com",
        caller_role=role,
        caller_tenant_id=caller_tenant_id,
        config=config,
    )


# ---------------------------------------------------------------------------
# kb_search
# ---------------------------------------------------------------------------


def test_kb_search_provisioned_tenant_uses_tenant_collection(
    db, tenant_id, monkeypatch
):
    """A provisioned tenant's kb_search call lands in kb-kb-pk, not
    the config-keyed collection."""
    calls: list[str] = []

    class _FakeQdrant:
        def query_points(self, collection, **_kw):
            calls.append(collection)
            # Return a bare list (no .points attr) — the body falls
            # back to the bare-list branch when the response has no
            # .points attribute.
            return []

    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._resolve_qdrant_client",
        lambda config: _FakeQdrant(),
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._embed_query",
        lambda config, text: [0.0, 1.0],
    )

    ctx = _ctx(db, tenant_id, config={"qdrant.url": "http://localhost:6333"})
    result = dispatch(ctx, "kb_search", {"query": "hello"})

    assert result["ok"] is True, result
    assert calls and calls[0] == "kb-kb-pk", (
        f"kb_search queried {calls!r}, expected the tenant "
        "collection 'kb-kb-pk'")


def test_kb_search_install_tenant_falls_back_to_config_collection(
    db, monkeypatch
):
    """The install tenant (caller_tenant_id=None → tenant 1) falls back
    to the config-keyed collection — the legacy behavior is preserved."""
    calls: list[str] = []

    class _FakeQdrant:
        def query_points(self, collection, **_kw):
            calls.append(collection)
            return []

    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._resolve_qdrant_client",
        lambda config: _FakeQdrant(),
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._embed_query",
        lambda config, text: [0.0, 1.0],
    )

    ctx = _ctx(db, caller_tenant_id=None,
               config={"qdrant.url": "http://localhost:6333"})
    result = dispatch(ctx, "kb_search", {"query": "hello"})
    assert result["ok"] is True, result
    # The install tenant's empty-string collection falls back to
    # qdrant_collection(cfg) which pins "personal_kb" when the knob is
    # unset.
    assert calls and calls[0] == "personal_kb", (
        f"install-tenant kb_search queried {calls!r}, "
        "expected the config-keyed collection 'personal_kb'")


# ---------------------------------------------------------------------------
# kb_ingest
# ---------------------------------------------------------------------------


def test_kb_ingest_provisioned_tenant_uses_tenant_collection(
    db, tenant_id, monkeypatch
):
    """A provisioned tenant's kb_ingest call wires the pipeline factory
    to kb-kb-pk, not the legacy shared collection."""
    captured: dict[str, object] = {}

    def fake_factory(config, collection=""):
        captured["collection"] = collection
        class _FakeQdrant:
            pass
        return lambda: _FakeQdrant()

    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._resolve_qdrant_factory",
        fake_factory,
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._resolve_embedder",
        lambda config: lambda text: [0.0, 1.0],
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._resolve_neo4j_driver",
        lambda config: None,
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch.run_pipeline",
        lambda *a, **kw: RunSummary(run_id="r1", status="ok",
                                    counts={}, points=0),
    )

    # config must carry at least one enabled source so source validation
    # (step 3) passes and the factory is reached.
    ctx = _ctx(
        db, tenant_id,
        config={
            "qdrant.url": "http://localhost:6333",
            "sources": {"hermes": {"enabled": True}},
        },
    )
    result = dispatch(ctx, "kb_ingest", {})

    assert result["ok"] is True, result
    assert captured.get("collection") == "kb-kb-pk", (
        f"kb_ingest factory got collection {captured.get('collection')!r}, "
        "expected 'kb-kb-pk'")


# ---------------------------------------------------------------------------
# gate: unknown tenant → 404 before body
# ---------------------------------------------------------------------------


def test_unknown_tenant_gets_404_before_qdrant(db, monkeypatch):
    """An unknown caller_tenant_id → tenant_unknown (404-class) error
    with zero qdrant calls — the gate must reject before the body runs.
    """
    calls: list[str] = []

    class _FakeQdrant:
        def query_points(self, collection, **_kw):
            calls.append(collection)
            return []
        def search(self, *a, **kw):
            return []
        def count(self, *a, **kw):
            return {"result": {"count": 0}}

    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._resolve_qdrant_client",
        lambda config: _FakeQdrant(),
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._embed_query",
        lambda config, text: [0.0, 1.0],
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._resolve_qdrant_factory",
        lambda config, collection="": (lambda: _FakeQdrant()),
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._resolve_embedder",
        lambda config: lambda text: [0.0, 1.0],
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._resolve_neo4j_driver",
        lambda config: None,
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch.run_pipeline",
        lambda *a, **kw: RunSummary(run_id="r1", status="ok",
                                    counts={}, points=0),
    )

    # 9999 is not a provisioned tenant → UnknownTenant → tenant_unknown.
    ctx = _ctx(db, 9999, config={"qdrant.url": "http://localhost:6333"})
    result = dispatch(ctx, "kb_search", {"query": "hello"})

    assert result["ok"] is False, result
    assert result["error"]["code"] == "tenant_unknown", result
    # Zero qdrant calls — the gate rejected before the body.
    assert calls == [], f"expected zero qdrant calls, got {calls!r}"


# ---------------------------------------------------------------------------
# gate: suspended tenant → 403 before body (even the 501 kb_chat stub)
# ---------------------------------------------------------------------------


def test_suspended_tenant_kb_chat_gets_403_not_501(db, tenant_id):
    """A suspended tenant's kb_chat call must surface 403, not the 501
    stub — the gate must run *before* the 501-surface."""
    suspend_tenant(db, tenant_id)
    ctx = _ctx(db, tenant_id, config={"qdrant.url": "http://localhost:6333"})
    result = dispatch(ctx, "kb_chat", {"query": "hello"})
    assert result["ok"] is False, result
    assert result["error"]["code"] == "tenant_suspended", result
    # The 501-surface stub must not mask the 403.
    assert result["error"]["code"] != "not_implemented"


# ---------------------------------------------------------------------------
# kb_ingest_folder
# ---------------------------------------------------------------------------


def test_kb_ingest_folder_provisioned_tenant_uses_tenant_collection(
    db, tenant_id, monkeypatch, tmp_path
):
    """A provisioned tenant's kb_ingest_folder call wires the pipeline
    factory to kb-kb-pk, not the legacy shared collection."""
    # Build a real folder under tmp_path (NFR-13: no host paths).
    folder = tmp_path / "ingest"
    folder.mkdir()
    (folder / "doc.md").write_text("hello")

    captured: dict[str, object] = {}

    def fake_factory(config, collection=""):
        captured["collection"] = collection
        class _FakeQdrant:
            pass
        return lambda: _FakeQdrant()

    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._resolve_qdrant_factory",
        fake_factory,
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._resolve_embedder",
        lambda config: lambda text: [0.0, 1.0],
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch._resolve_neo4j_driver",
        lambda config: None,
    )
    monkeypatch.setattr(
        "digital_twins.mcp.dispatch.run_pipeline",
        lambda *a, **kw: RunSummary(run_id="r2", status="ok",
                                    counts={"folder": 1}, points=1),
    )

    # kb_ingest_folder does not validate enabled sources the same way
    # (it uses the one-shot folder source, not a config source) — the
    # config only needs qdrant.url to exist (the factory is faked).
    ctx = _ctx(
        db, tenant_id,
        config={"qdrant.url": "http://localhost:6333"},
    )
    result = dispatch(
        ctx, "kb_ingest_folder",
        {"path": str(folder), "source_name": "folder"},
    )

    assert result["ok"] is True, result
    assert captured.get("collection") == "kb-kb-pk", (
        f"kb_ingest_folder factory got collection "
        f"{captured.get('collection')!r}, expected 'kb-kb-pk'")
