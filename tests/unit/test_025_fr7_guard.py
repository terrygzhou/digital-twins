"""Unit tests for the 025 FR-7 fail-fast guard (task-9, C2 + EYWA-110).

Contract (spec §5.3, FR-7, T5 edition-conditional):

**Enterprise edition:**
- A driver built from a resolved ``KB_NEO4J__URL`` that carries
  ``?db=<slug>`` passes the guard.
- A URL lacking ``?db=`` on a tenant-partitioned **write** path fails
  fast — construction raises, it does not silently fall through to the
  server-default ``neo4j`` database.
- A read path without ``?db=`` does NOT raise: reads silently fall
  through to the default. The asymmetry is the contract.

**Community edition (T5):**
- ``?db=`` pinning is not available (Enterprise-only feature).
- Tenant isolation is achieved via channel partitioning.
- The guard verifies channel scope is present (``neo4j.channel_scope``).
- A tenant install without channel scope fails fast.

The guard MUST fire on every driver-construction path: scheduler
bootstrap, ``run --once``, migration CLI, MCP server startup — all of
which funnel through ``build_neo4j_driver`` /
``_neo4j_driver_factory`` in ``scheduler.loop``.
"""

import pytest

from digital_twins.scheduler.loop import build_neo4j_driver


def _config(url, user="neo4j", password="pw", edition=None, channel_scope=None):
    """Nested-dict config, the shape ``digital_twins.config.schema.get``
    walks (``get(cfg, "neo4j.url")`` -> ``cfg["neo4j"]["url"]``)."""
    cfg = {
        "neo4j": {"url": url, "user": user, "password": password},
    }
    if edition is not None:
        cfg["neo4j"]["edition"] = edition
    if channel_scope is not None:
        cfg["neo4j"]["channel_scope"] = channel_scope
    return cfg


class TestFr7GuardEnterprise:
    """Enterprise edition: ?db= pin required on tenant write paths."""

    def test_url_with_db_pin_passes(self):
        """A URL carrying ?db=<slug> passes the guard on a tenant
        write path — the expected A1-hard posture."""
        driver = build_neo4j_driver(
            _config("bolt://host:7687?db=kb-pk", edition="enterprise"),
            tenant_install=True
        )
        assert driver is not None

    def test_missing_db_pin_fails_fast_on_write(self):
        """A URL lacking ?db= on a tenant-partitioned write path MUST
        raise at construction — never silently target the server
        default."""
        with pytest.raises(Exception, match="\\?db=|db="):
            build_neo4j_driver(
                _config("bolt://host:7687", edition="enterprise"),
                tenant_install=True
            )

    def test_read_path_without_pin_does_not_raise(self):
        """The asymmetry: reads without ?db= are allowed (silent
        fall-through to the default DB). Only the write path is guarded."""
        driver = build_neo4j_driver(
            _config("bolt://host:7687", edition="enterprise"))
        assert driver is not None


class TestFr7GuardCommunity:
    """Community edition: channel scope required on tenant write paths."""

    def test_community_with_channel_scope_passes(self):
        """A Community install with channel_scope configured passes
        the guard on a tenant write path."""
        driver = build_neo4j_driver(
            _config("bolt://host:7687", edition="community",
                    channel_scope="kb-pk"),
            tenant_install=True
        )
        assert driver is not None

    def test_community_without_channel_scope_fails_fast(self):
        """A Community install without channel_scope on a tenant
        write path MUST raise at construction — channel scope is
        the isolation mechanism on Community."""
        with pytest.raises(Exception, match="channel_scope|channel"):
            build_neo4j_driver(
                _config("bolt://host:7687", edition="community"),
                tenant_install=True
            )

    def test_community_read_path_without_scope_does_not_raise(self):
        """The asymmetry: reads without channel_scope are allowed.
        Only the write path is guarded."""
        driver = build_neo4j_driver(
            _config("bolt://host:7687", edition="community"))
        assert driver is not None

    def test_community_db_pin_not_required(self):
        """On Community, ?db= pin is NOT required (it's Enterprise-only).
        The guard checks channel_scope instead."""
        # No ?db= in URL, but channel_scope is set — should pass
        driver = build_neo4j_driver(
            _config("bolt://host:7687", edition="community",
                    channel_scope="kb-pk"),
            tenant_install=True
        )
        assert driver is not None


class TestFr7GuardAutoDetect:
    """Auto-detection: edition determined from config or runtime."""

    def test_explicit_edition_overrides_detection(self):
        """Explicit edition in config is used without runtime detection."""
        driver = build_neo4j_driver(
            _config("bolt://host:7687?db=kb-pk", edition="enterprise"),
            tenant_install=True
        )
        assert driver is not None

    def test_community_explicit_no_db_pin(self):
        """Community edition explicit: ?db= pin not needed, channel_scope is."""
        driver = build_neo4j_driver(
            _config("bolt://host:7687", edition="community",
                    channel_scope="my-channel"),
            tenant_install=True
        )
        assert driver is not None