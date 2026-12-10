"""Unit tests for digital_twins.ingest.graph_query (S4 graph read path).

Hermetic: uses the StubNeo4j fixture from conftest.py (driver-shaped
object with .run() and .session() support) and recording fakes — no
network, no host values (portability-safe, NFR-13).
"""
from __future__ import annotations

import pytest

from digital_twins.ingest import graph_query
from digital_twins.config import ConfigError
from tests.conftest import StubNeo4j


# --- graph_query.expand_relatives (S4: channel-sibling items) --------------

def test_expand_relatives_queries_correct_cypher():
    """expand_relatives issues the pinned S4 sibling-item Cypher with the
    item_id and limit params."""
    fake = StubNeo4j()
    graph_query.expand_relatives(fake, "a", limit=3)
    queries = [q for q, _ in fake.run_calls]
    assert any(graph_query.EXPAND_RELATIVES in q for q in queries), (
        f"expected {graph_query.EXPAND_RELATIVES!r} in queries: {queries}")
    params_list = [p for q, p in fake.run_calls if "OPTIONAL MATCH" in q]
    assert params_list and params_list[0].get("limit") == 3
    assert params_list[0].get("hit") == "a"


def test_expand_relatives_returns_dicts_from_stub_rows():
    """When the stub has stub_rows set, expand_relatives returns them
    as plain dicts."""
    fake = StubNeo4j()
    fake.stub_rows = [
        {"item_id": "b", "content_hash": "h-b"}]
    rows = graph_query.expand_relatives(fake, "a")
    assert rows == [{"item_id": "b", "content_hash": "h-b"}]


# --- graph_query.provenance -------------------------------------------------

def test_provenance_returns_item_metadata():
    fake = StubNeo4j()
    fake.stub_rows = [
        {"item_id": "a", "channel": "fs", "content_hash": "h-a"}
    ]
    result = graph_query.provenance(fake, "a")
    assert result["channel"] == "fs"
    assert result["content_hash"] == "h-a"


def test_provenance_returns_none_on_empty():
    fake = StubNeo4j()
    fake.stub_rows = []
    assert graph_query.provenance(fake, "a") is None


# --- FR-7 guard tests (EYWA-110: Community channel-scope guard) --------------

class TestFr7GuardGraphQuery:
    """Tests for the edition-conditional FR-7 guard in graph_query."""

    def test_expand_relatives_enterprise_with_db_pin_passes(self):
        """Enterprise: driver with ?db= pin passes the guard."""
        fake = StubNeo4j()
        fake._address = "bolt://host:7687?db=kb-pk"
        # Should not raise
        graph_query.expand_relatives(
            fake, "a", tenant_install=True,
            config={"neo4j": {"edition": "enterprise"}})

    def test_expand_relatives_enterprise_without_db_pin_fails(self):
        """Enterprise: driver without ?db= pin fails the guard."""
        fake = StubNeo4j()
        fake._address = "bolt://host:7687"
        with pytest.raises(ConfigError, match="\\?db=|db="):
            graph_query.expand_relatives(
                fake, "a", tenant_install=True,
                config={"neo4j": {"edition": "enterprise"}})

    def test_expand_relatives_community_with_channel_scope_passes(self):
        """Community: with channel_scope configured, guard passes."""
        fake = StubNeo4j()
        fake._address = "bolt://host:7687"
        # Should not raise
        graph_query.expand_relatives(
            fake, "a", tenant_install=True,
            config={"neo4j": {"edition": "community",
                              "channel_scope": "kb-pk"}})

    def test_expand_relatives_community_without_channel_scope_fails(self):
        """Community: without channel_scope, guard fails."""
        fake = StubNeo4j()
        fake._address = "bolt://host:7687"
        with pytest.raises(ConfigError, match="channel_scope|channel"):
            graph_query.expand_relatives(
                fake, "a", tenant_install=True,
                config={"neo4j": {"edition": "community"}})

    def test_provenance_enterprise_with_db_pin_passes(self):
        """Enterprise: driver with ?db= pin passes the guard."""
        fake = StubNeo4j()
        fake._address = "bolt://host:7687?db=kb-pk"
        fake.stub_rows = [{"item_id": "a", "channel": "fs", "content_hash": "h"}]
        # Should not raise
        result = graph_query.provenance(
            fake, "a", tenant_install=True,
            config={"neo4j": {"edition": "enterprise"}})
        assert result is not None

    def test_provenance_community_with_channel_scope_passes(self):
        """Community: with channel_scope configured, guard passes."""
        fake = StubNeo4j()
        fake._address = "bolt://host:7687"
        fake.stub_rows = [{"item_id": "a", "channel": "fs", "content_hash": "h"}]
        # Should not raise
        result = graph_query.provenance(
            fake, "a", tenant_install=True,
            config={"neo4j": {"edition": "community",
                              "channel_scope": "kb-pk"}})
        assert result is not None

    def test_provenance_community_without_channel_scope_fails(self):
        """Community: without channel_scope, guard fails."""
        fake = StubNeo4j()
        fake._address = "bolt://host:7687"
        with pytest.raises(ConfigError, match="channel_scope|channel"):
            graph_query.provenance(
                fake, "a", tenant_install=True,
                config={"neo4j": {"edition": "community"}})

    def test_guard_not_triggered_when_tenant_install_false(self):
        """When tenant_install=False, the guard is not invoked."""
        fake = StubNeo4j()
        fake._address = "bolt://host:7687"  # No ?db= pin
        fake.stub_rows = []
        # Should not raise even without edition/channel_scope config
        result = graph_query.provenance(
            fake, "a", tenant_install=False,
            config={"neo4j": {"edition": "community"}})
        assert result is None