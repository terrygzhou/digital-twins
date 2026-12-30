"""025 T5 (EYWA-110): Community channel-scope ENFORCEMENT tests.

QA acceptance requirement (2026-12-08T00:34Z NO-GO): the Community
branch must *enforce*, not just check — thread the tenant scope into
the read Cypher, reject a tenant-scoped query that carries no scope,
and prove a cross-tenant ``item_id`` is not returned.

Coverage:

1. Cross-tenant read rejection — a ``ScopedGraphStub`` simulates the
   server-side ``WHERE ... IN $channels`` filtering: an out-of-scope
   ``item_id`` matches nothing (provenance -> None, expand -> []).
2. Scope-less tenant-scoped queries are rejected (``ConfigError``).
3. Enterprise posture — ``?db=`` pin required; unscoped templates run
   (the database IS the boundary).
4. ``tenant_service.resolve_channel_scope`` — per-tenant resolution at
   call time (mapping, wildcards, fail-closed empty scope, unknown).
5. Write-side enforcement — ``_upsert_graph`` rejects an out-of-scope
   channel (``ConfigError``) under a tenant scope.
6. Call-site wiring — the scheduler factory builds with
   ``tenant_install=True`` under an isolation posture.
"""

import pytest

from digital_twins.config import ConfigError
from digital_twins.ingest import graph_query
from digital_twins.ingest import pipeline as pipeline_mod


# ---------------------------------------------------------------------------
# stub: a Community graph with server-side channel filtering
# ---------------------------------------------------------------------------

class ScopedGraphStub:
    """Minimal Neo4j stand-in that simulates ``IN $channels`` filtering.

    ``nodes`` maps ``item_id -> channel``.  Scoped query templates (the
    ones carrying ``IN $channels``) filter their rows by the ``channels``
    param exactly like the real Cypher WHERE clause; unscoped templates
    return everything.  This is what makes the cross-tenant assertions
    below meaningful: the stub CANNOT return an out-of-scope row because
    the scoped template's filter excludes it.
    """

    def __init__(self, nodes: dict):
        self.nodes = dict(nodes)          # item_id -> channel
        self.calls: list[tuple] = []      # (query, params)

    def session(self, **kwargs):          # interface parity
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def run(self, query, **params):
        self.calls.append((query, params))
        rows = []
        if "IN $channels" in query:
            channels = params.get("channels") or []
            hit = params.get("hit")
            hit_channel = self.nodes.get(hit)
            if hit_channel is not None and hit_channel in channels:
                # hit is in scope
                if "sib:SourceItem" in query:
                    # EXPAND_RELATIVES_SCOPED: same-channel siblings,
                    # all within the tenant scope.
                    for item_id, ch in self.nodes.items():
                        if (item_id != hit and ch == hit_channel
                                and ch in channels):
                            rows.append({"item_id": item_id,
                                         "content_hash": f"h-{item_id}"})
                else:
                    # PROVENANCE_SCOPED: the hit record itself.
                    rows.append({"item_id": hit, "channel": hit_channel,
                                 "content_hash": f"h-{hit}"})
            # else: out-of-scope hit -> matches nothing (cross-tenant
            # item_id is NOT returned).
        else:
            # Unscoped templates: return every node (Enterprise posture —
            # the ?db= database is the boundary).
            for item_id, ch in self.nodes.items():
                if params.get("hit") in (None, item_id):
                    rows.append({"item_id": item_id, "channel": ch,
                                 "content_hash": f"h-{item_id}"})

        class _Result:
            def __init__(self, rows):
                self._rows = rows

            def data(self):
                return self._rows

            def single(self):
                return self._rows[0] if self._rows else None

        return _Result(rows)

    def close(self):
        pass


NODES = {
    # kb-pk tenant channels
    "kb-1": "personal",
    "kb-2": "personal",
    "kb-3": "fs",
    # keyva tenant channels
    "keyva-1": "keyva-notes",
    "keyva-2": "keyva-notes",
}

KBPK_SCOPE = ["personal", "fs"]
KEYVA_SCOPE = ["keyva-notes"]


# ---------------------------------------------------------------------------
# 1. cross-tenant reads are NOT returned (the QA requirement)
# ---------------------------------------------------------------------------

def test_provenance_cross_tenant_item_id_not_returned():
    """A keyva item_id read under the kb-pk scope returns None."""
    g = ScopedGraphStub(NODES)
    result = graph_query.provenance(
        g, "keyva-1", tenant_install=True, channel_scope=KBPK_SCOPE)
    assert result is None
    # the scoped template ran with the kb-pk channels
    query, params = g.calls[-1]
    assert "IN $channels" in query
    assert params["channels"] == KBPK_SCOPE


def test_provenance_in_scope_item_returned():
    g = ScopedGraphStub(NODES)
    result = graph_query.provenance(
        g, "kb-1", tenant_install=True, channel_scope=KBPK_SCOPE)
    assert result == {"item_id": "kb-1", "channel": "personal",
                      "content_hash": "h-kb-1"}


def test_expand_relatives_cross_tenant_item_id_not_returned():
    """Expanding a keyva item_id under the kb-pk scope returns no rows."""
    g = ScopedGraphStub(NODES)
    rows = graph_query.expand_relatives(
        g, "keyva-1", tenant_install=True, channel_scope=KBPK_SCOPE)
    assert rows == []
    query, params = g.calls[-1]
    assert "IN $channels" in query
    assert params["channels"] == KBPK_SCOPE


def test_expand_relatives_in_scope_returns_only_in_scope_siblings():
    g = ScopedGraphStub(NODES)
    rows = graph_query.expand_relatives(
        g, "kb-1", tenant_install=True, channel_scope=KBPK_SCOPE)
    item_ids = {r["item_id"] for r in rows}
    assert item_ids == {"kb-2"}  # same-channel sibling only; no keyva rows


def test_each_tenant_scope_is_isolated():
    """The same graph under two tenant scopes returns disjoint views."""
    g = ScopedGraphStub(NODES)
    kb_rows = graph_query.expand_relatives(
        g, "kb-2", tenant_install=True, channel_scope=KBPK_SCOPE)
    keyva_rows = graph_query.expand_relatives(
        g, "keyva-2", tenant_install=True, channel_scope=KEYVA_SCOPE)
    kb_ids = {r["item_id"] for r in kb_rows}
    keyva_ids = {r["item_id"] for r in keyva_rows}
    assert kb_ids == {"kb-1"}
    assert keyva_ids == {"keyva-1"}
    assert not (kb_ids & keyva_ids)


# ---------------------------------------------------------------------------
# 2. a tenant-scoped query WITHOUT scope is rejected (spec 025 T5)
# ---------------------------------------------------------------------------

def test_provenance_scopeless_tenant_query_rejected():
    g = ScopedGraphStub(NODES)
    with pytest.raises(ConfigError):
        graph_query.provenance(g, "kb-1", tenant_install=True)
    assert g.calls == []  # rejected BEFORE any query ran


def test_expand_relatives_scopeless_tenant_query_rejected():
    g = ScopedGraphStub(NODES)
    with pytest.raises(ConfigError):
        graph_query.expand_relatives(g, "kb-1", tenant_install=True)
    assert g.calls == []


def test_empty_scope_list_rejected():
    """A resolved EMPTY scope (tenant without a mapping entry) is rejected
    — fail-closed, never silently unscoped."""
    g = ScopedGraphStub(NODES)
    with pytest.raises(ConfigError):
        graph_query.provenance(g, "kb-1", tenant_install=True,
                               channel_scope=[])


def test_config_install_wide_scope_accepted():
    """The install-wide neo4j.channel_scope knob satisfies the guard when
    no explicit param is passed."""
    g = ScopedGraphStub(NODES)
    config = {"neo4j": {"channel_scope": "personal"}}
    result = graph_query.provenance(
        g, "kb-1", tenant_install=True, config=config)
    assert result is not None
    _, params = g.calls[-1]
    assert params["channels"] == ["personal"]


def test_unguarded_read_unchanged():
    """tenant_install=False keeps the legacy unguarded behaviour."""
    g = ScopedGraphStub(NODES)
    result = graph_query.provenance(g, "keyva-1")
    assert result is not None
    query, _ = g.calls[-1]
    assert "IN $channels" not in query


# ---------------------------------------------------------------------------
# 3. Enterprise posture: ?db= pin required, unscoped templates run
# ---------------------------------------------------------------------------

def test_enterprise_requires_db_pin():
    g = ScopedGraphStub(NODES)
    config = {"neo4j": {"edition": "enterprise",
                        "url": "bolt://n:7687"}}
    with pytest.raises(ConfigError):
        graph_query.provenance(g, "kb-1", tenant_install=True,
                               config=config)
    assert g.calls == []


def test_enterprise_with_db_pin_runs_unscoped():
    g = ScopedGraphStub(NODES)
    config = {"neo4j": {"edition": "enterprise",
                        "url": "bolt://n:7687?db=kb-pk"}}
    result = graph_query.provenance(g, "kb-1", tenant_install=True,
                                    config=config)
    assert result is not None
    query, _ = g.calls[-1]
    # the database IS the boundary: the unscoped template runs
    assert "IN $channels" not in query


def test_edition_detected_from_url_db_pin():
    """No explicit edition knob: a ?db= URL resolves to enterprise."""
    g = ScopedGraphStub(NODES)
    config = {"neo4j": {"url": "bolt://n:7687?db=keyva"}}
    result = graph_query.provenance(g, "keyva-1", tenant_install=True,
                                    config=config)
    assert result is not None
    query, _ = g.calls[-1]
    assert "IN $channels" not in query


# ---------------------------------------------------------------------------
# 4. per-tenant scope resolution at call time (tenant_service)
# ---------------------------------------------------------------------------

@pytest.fixture()
def db(tmp_path):
    from digital_twins.state.db import connect
    from digital_twins.state.migrations import migrate
    conn = connect(tmp_path)
    migrate(conn)
    yield conn
    conn.close()


def _provision(db, slug):
    from digital_twins import tenant_service
    return tenant_service.provision_tenant(db, slug, name=slug.title())


def test_resolve_channel_scope_mapping(db):
    from digital_twins import tenant_service
    kbpk_id = _provision(db, "kb-pk")
    keyva_id = _provision(db, "keyva")
    config = {"neo4j": {"tenant_channels": (
        '{"kb-pk": ["personal", "fs"], "keyva": ["keyva-notes"]}')},
        "sources": {"personal": {}, "fs": {}, "keyva-notes": {}}}
    assert tenant_service.resolve_channel_scope(
        db, kbpk_id, config, channels=["personal", "fs", "keyva-notes"]
    ) == ["personal", "fs"]
    assert tenant_service.resolve_channel_scope(
        db, keyva_id, config, channels=["personal", "fs", "keyva-notes"]
    ) == ["keyva-notes"]


def test_resolve_channel_scope_wildcard_expansion(db):
    from digital_twins import tenant_service
    keyva_id = _provision(db, "keyva")
    config = {
        "neo4j": {"tenant_channels": '{"keyva": ["keyva*"]}'},
        "sources": {},
    }
    channels = ["keyva-notes", "keyva-daily", "personal"]
    assert tenant_service.resolve_channel_scope(
        db, keyva_id, config, channels=channels
    ) == ["keyva-notes", "keyva-daily"]


def test_resolve_channel_scope_no_mapping_entry_fail_closed(db):
    """A provisioned tenant WITHOUT a mapping entry resolves to [] —
    the guard rejects its unscoped queries (fail-closed)."""
    from digital_twins import tenant_service
    tid = _provision(db, "orphan")
    config = {"neo4j": {"tenant_channels": '{"kb-pk": ["personal"]}'}}
    assert tenant_service.resolve_channel_scope(db, tid, config) == []


def test_resolve_channel_scope_unknown_tenant(db):
    from digital_twins import tenant_service
    assert tenant_service.resolve_channel_scope(db, 9999) is None


def test_resolve_channel_scope_malformed_mapping_fail_closed(db):
    """Broken JSON in the knob parses to {} -> every tenant [] (fail-closed,
    never silently unscoped)."""
    from digital_twins import tenant_service
    tid = _provision(db, "kb-pk")
    config = {"neo4j": {"tenant_channels": "{not json"}}
    assert tenant_service.resolve_channel_scope(db, tid, config) == []


def test_resolve_channel_scope_install_tenant_with_mapping(db):
    """The install tenant can carry its own scope entry (shared-box
    keyva posture: install = keyva channels)."""
    from digital_twins import tenant_service
    config = {
        "neo4j": {"tenant_channels": '{"install": ["keyva*", "fs"]}'},
        "sources": {},
    }
    channels = ["keyva-notes", "fs", "personal"]
    assert tenant_service.resolve_channel_scope(
        db, 1, config, channels=channels
    ) == ["keyva-notes", "fs"]


# ---------------------------------------------------------------------------
# 5. write-side enforcement: _upsert_graph rejects out-of-scope channels
# ---------------------------------------------------------------------------

class _WriteStub(ScopedGraphStub):
    """Records MERGE writes instead of simulating reads."""

    def __init__(self):
        super().__init__({})
        self.writes: list[tuple] = []

    def run(self, query, **params):
        if "MERGE (si:SourceItem" in query:
            self.writes.append((query, params))
            class _R:
                def data(self):
                    return []
                def single(self):
                    return None
            return _R()
        return super().run(query, **params)


class _Item:
    def __init__(self, key):
        self.key = key


def test_upsert_graph_out_of_scope_channel_rejected():
    """A write stamping another tenant's channel is rejected BEFORE any
    node is touched (fail-fast)."""
    stub = _WriteStub()
    items = [_Item("x-1")]
    hashes = {"x-1": "h-x1"}
    with pytest.raises(ConfigError):
        pipeline_mod._upsert_graph(stub, "keyva-notes", items, hashes,
                                   channel_scope=KBPK_SCOPE)
    assert stub.writes == []


def test_upsert_graph_in_scope_channel_written():
    stub = _WriteStub()
    items = [_Item("x-1")]
    hashes = {"x-1": "h-x1"}
    pipeline_mod._upsert_graph(stub, "personal", items, hashes,
                               channel_scope=KBPK_SCOPE)
    assert len(stub.writes) == 1
    assert stub.writes[0][1]["ch"] == "personal"


def test_upsert_graph_no_scope_legacy_write_unchanged():
    """channel_scope=None keeps the legacy unscoped write."""
    stub = _WriteStub()
    items = [_Item("x-1")]
    hashes = {"x-1": "h-x1"}
    pipeline_mod._upsert_graph(stub, "anything", items, hashes)
    assert len(stub.writes) == 1


def test_upsert_graph_empty_scope_rejects_all():
    """An empty resolved scope (fail-closed tenant) rejects every write."""
    stub = _WriteStub()
    with pytest.raises(ConfigError):
        pipeline_mod._upsert_graph(stub, "personal", [_Item("x-1")],
                                   {"x-1": "h"}, channel_scope=[])


# ---------------------------------------------------------------------------
# 6. call-site wiring: the guard is now LIVE, not inert
# ---------------------------------------------------------------------------

def test_scheduler_factory_tenant_install_under_isolation(monkeypatch):
    """_resolve_neo4j_driver builds with tenant_install=True when the
    install declares an isolation posture (the QA finding: no production
    call site enabled the guard)."""
    from digital_twins.scheduler import loop as loop_mod

    captured = {}

    def fake_build(cfg, tenant_install=False):
        captured["tenant_install"] = tenant_install
        return "driver-sentinel"

    monkeypatch.setattr(loop_mod, "build_neo4j_driver", fake_build)
    config = {
        "neo4j": {"url": "bolt://n:7687", "user": "u", "password": "p",
                  "tenant_channels": '{"kb-pk": ["personal"]}'},
    }
    driver = loop_mod._resolve_neo4j_driver(config)
    assert driver == "driver-sentinel"
    assert captured["tenant_install"] is True


def test_scheduler_factory_no_isolation_stays_unguarded(monkeypatch):
    """Legacy single-tenant posture: tenant_install stays False."""
    from digital_twins.scheduler import loop as loop_mod

    captured = {}

    def fake_build(cfg, tenant_install=False):
        captured["tenant_install"] = tenant_install
        return "driver-sentinel"

    monkeypatch.setattr(loop_mod, "build_neo4j_driver", fake_build)
    config = {"neo4j": {"url": "bolt://n:7687", "user": "u",
                        "password": "p"}}
    driver = loop_mod._resolve_neo4j_driver(config)
    assert driver == "driver-sentinel"
    assert captured["tenant_install"] is False


def test_resolve_write_channel_scope_dispatch():
    """dispatch._resolve_write_channel_scope resolves the per-tenant scope
    (None = no isolation posture; [] = fail-closed tenant)."""
    from digital_twins.mcp import dispatch as dispatch_mod
    from digital_twins.state.db import connect
    from digital_twins.state.migrations import migrate
    import tempfile, pathlib

    with tempfile.TemporaryDirectory() as td:
        conn = connect(pathlib.Path(td))
        migrate(conn)
        from digital_twins import tenant_service
        tid = tenant_service.provision_tenant(conn, "kb-pk", name="Kb-pk")

        class _Ctx:
            db = conn
            caller_tenant_id = tid

        config = {
            "neo4j": {"tenant_channels": '{"kb-pk": ["personal"]}'},
            "sources": {"personal": {}},
        }
        scope = dispatch_mod._resolve_write_channel_scope(_Ctx(), config)
        assert scope == ["personal"]

        # no isolation posture -> None (write stays unscoped)
        assert dispatch_mod._resolve_write_channel_scope(
            _Ctx(), {"sources": {}}) is None
        conn.close()


def test_resolve_write_channel_scope_extra_channels_glob():
    """One-shot folder ingest: a caller-chosen source_name is not a
    config source, so tenant globs (e.g. "keyva*") only admit it when
    the body threads it through as an extra channel."""
    from digital_twins.mcp import dispatch as dispatch_mod
    from digital_twins.state.db import connect
    from digital_twins.state.migrations import migrate
    import tempfile, pathlib

    with tempfile.TemporaryDirectory() as td:
        conn = connect(pathlib.Path(td))
        migrate(conn)
        from digital_twins import tenant_service
        tid = tenant_service.provision_tenant(conn, "keyva", name="Keyva")

        class _Ctx:
            db = conn
            caller_tenant_id = tid

        config = {
            "neo4j": {"tenant_channels": '{"keyva": ["keyva*", "fs"]}'},
            "sources": {"fs": {}},
        }
        # Without the extra channel, "keyva-upload" is invisible to
        # the glob and only the literal "fs" is in scope.
        assert dispatch_mod._resolve_write_channel_scope(
            _Ctx(), config) == ["fs"]
        # With it, the glob admits the upload channel.
        assert dispatch_mod._resolve_write_channel_scope(
            _Ctx(), config, extra_channels=["keyva-upload"]) == [
            "keyva-upload", "fs"]
        # A non-matching name stays out (fail-closed).
        assert dispatch_mod._resolve_write_channel_scope(
            _Ctx(), config, extra_channels=["upload"]) == ["fs"]
        conn.close()

# ---------------------------------------------------------------------------
# 7. dispatch read-path wiring: the guard is LIVE on kb_search expansion
# ---------------------------------------------------------------------------

def test_dispatch_attach_graph_expansion_guard_is_live(monkeypatch):
    """Under an isolation posture, dispatch._attach_graph_expansion builds
    the driver with tenant_install=True and threads the tenant's resolved
    channel scope into expand_relatives (QA finding: no production call
    site enabled the guard)."""
    from digital_twins.mcp import dispatch as dispatch_mod
    from digital_twins.mcp.registry import MCPContext
    from digital_twins.ingest import graph_query as graph_query_mod
    from digital_twins.state.db import connect
    from digital_twins.state.migrations import migrate
    from digital_twins import tenant_service
    import tempfile, pathlib

    with tempfile.TemporaryDirectory() as td:
        conn = connect(pathlib.Path(td))
        migrate(conn)
        tid = tenant_service.provision_tenant(conn, "kb-pk", name="Kb-pk")

        captured = {}

        class _FakeDriver:
            def close(self):
                pass

        def fake_build(cfg, tenant_install=False):
            captured["tenant_install"] = tenant_install
            return _FakeDriver()

        def fake_expand(neo4j, hit, config=None, tenant_install=False,
                        channel_scope=None):
            captured["expand"] = {
                "neo4j": neo4j, "hit": hit,
                "tenant_install": tenant_install,
                "channel_scope": channel_scope,
            }
            return [{"item_id": "sib", "content_hash": "h"}]

        from digital_twins.scheduler import loop as loop_mod
        monkeypatch.setattr(loop_mod, "build_neo4j_driver", fake_build)
        monkeypatch.setattr(graph_query_mod, "expand_relatives",
                            fake_expand)

        ctx = MCPContext(db=conn, caller_email="a@b", caller_role="admin",
                         agent_kind="hermes", caller_tenant_id=tid,
                         config={
                             "neo4j": {
                                 "url": "bolt://n:7687", "user": "u",
                                 "password": "p",
                                 "tenant_channels":
                                     '{"kb-pk": ["personal", "fs"]}'},
                             "sources": {"personal": {}, "fs": {}},
                         })
        rows = [{"item_id": "kb-1"}]
        out = dispatch_mod._attach_graph_expansion(ctx, rows)
        assert captured["tenant_install"] is True
        assert captured["expand"]["tenant_install"] is True
        assert captured["expand"]["channel_scope"] == ["personal", "fs"]
        assert out[0]["related"] == [
            {"item_id": "sib", "content_hash": "h"}]
        conn.close()


def test_dispatch_attach_graph_expansion_dormant_without_isolation(
        monkeypatch):
    """No isolation posture -> the guard stays off (legacy single-tenant
    Qdrant-only boundary, ADR-010 soft-guard caveat)."""
    from digital_twins.mcp import dispatch as dispatch_mod
    from digital_twins.mcp.registry import MCPContext
    from digital_twins.ingest import graph_query as graph_query_mod
    import tempfile, pathlib
    from digital_twins.state.db import connect
    from digital_twins.state.migrations import migrate

    captured = {}

    def fake_expand(neo4j, hit, config=None, tenant_install=False,
                    channel_scope=None):
        captured["tenant_install"] = tenant_install
        return []

    monkeypatch.setattr(graph_query_mod, "expand_relatives", fake_expand)

    with tempfile.TemporaryDirectory() as td:
        conn = connect(pathlib.Path(td))
        migrate(conn)
        ctx = MCPContext(db=conn, caller_email="a@b", caller_role="admin",
                         agent_kind="hermes",
                         config={"neo4j": {"url": "bolt://n:7687",
                                           "user": "u", "password": "p"},
                                 "sources": {}})
        rows = [{"item_id": "kb-1"}]
        dispatch_mod._attach_graph_expansion(ctx, rows)
        assert captured["tenant_install"] is False
        conn.close()
