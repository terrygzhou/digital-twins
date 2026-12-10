"""Unit tests for digital_twins.guard (025 FR-7 edition-conditional guard).

Tests the shared guard module that implements the Community channel-scope
guard per spec 025 T5 (ADR-010).
"""
from __future__ import annotations

import pytest

from digital_twins.config import ConfigError
from digital_twins.guard import (
    detect_edition,
    guard_tenant_isolation,
    build_tenant_driver_url,
    _extract_driver_url,
    _guard_enterprise_db_pin,
    _guard_community_channel_scope,
)


class TestExtractDriverUrl:
    """Tests for URL extraction from driver objects."""

    def test_extract_from_string_address(self):
        """URL extracted from string _address."""
        class FakeDriver:
            _address = "bolt://host:7687?db=kb-pk"
        assert _extract_driver_url(FakeDriver()) == "bolt://host:7687?db=kb-pk"

    def test_extract_from_tuple_address(self):
        """URL reconstructed from tuple _address."""
        class FakeDriver:
            _address = ("host", 7687)
        assert _extract_driver_url(FakeDriver()) == "bolt://host:7687"

    def test_extract_from_none_address(self):
        """Returns None when _address is None."""
        class FakeDriver:
            _address = None
        assert _extract_driver_url(FakeDriver()) is None

    def test_extract_from_missing_address(self):
        """Returns None when _address attribute missing."""
        class FakeDriver:
            pass
        assert _extract_driver_url(FakeDriver()) is None


class TestGuardEnterpriseDbPin:
    """Tests for the Enterprise ?db= pin guard."""

    def test_url_with_db_pin_passes(self):
        """URL with ?db= pin passes."""
        class FakeDriver:
            _address = "bolt://host:7687?db=kb-pk"
        # Should not raise
        _guard_enterprise_db_pin(FakeDriver(), "test_caller")

    def test_url_without_db_pin_fails(self):
        """URL without ?db= pin raises ConfigError."""
        class FakeDriver:
            _address = "bolt://host:7687"
        with pytest.raises(ConfigError, match="\\?db=|db="):
            _guard_enterprise_db_pin(FakeDriver(), "test_caller")

    def test_no_url_fails(self):
        """Missing URL raises ConfigError."""
        class FakeDriver:
            _address = None
        with pytest.raises(ConfigError, match="URL not accessible"):
            _guard_enterprise_db_pin(FakeDriver(), "test_caller")


class TestGuardCommunityChannelScope:
    """Tests for the Community channel-scope guard."""

    def test_channel_scope_from_param_passes(self):
        """Explicit channel_scope param passes."""
        class FakeDriver:
            _address = "bolt://host:7687"
        # Should not raise
        _guard_community_channel_scope(
            FakeDriver(), "test_caller",
            channel_scope="kb-pk")

    def test_channel_scope_from_config_passes(self):
        """channel_scope from config passes."""
        class FakeDriver:
            _address = "bolt://host:7687"
        config = {"neo4j": {"channel_scope": "kb-pk"}}
        # Should not raise
        _guard_community_channel_scope(
            FakeDriver(), "test_caller", config=config)

    def test_missing_channel_scope_fails(self):
        """Missing channel_scope raises ConfigError."""
        class FakeDriver:
            _address = "bolt://host:7687"
        with pytest.raises(ConfigError, match="channel_scope|channel"):
            _guard_community_channel_scope(
                FakeDriver(), "test_caller")

    def test_empty_channel_scope_fails(self):
        """Empty channel_scope raises ConfigError."""
        class FakeDriver:
            _address = "bolt://host:7687"
        with pytest.raises(ConfigError, match="channel_scope|channel"):
            _guard_community_channel_scope(
                FakeDriver(), "test_caller", channel_scope="")


class TestGuardTenantIsolation:
    """Tests for the main guard_tenant_isolation function."""

    def test_enterprise_edition_checks_db_pin(self):
        """Enterprise edition triggers ?db= check."""
        class FakeDriver:
            _address = "bolt://host:7687?db=kb-pk"
        # Should not raise
        guard_tenant_isolation(
            FakeDriver(), "test_caller", edition="enterprise")

    def test_enterprise_edition_without_pin_fails(self):
        """Enterprise edition without ?db= fails."""
        class FakeDriver:
            _address = "bolt://host:7687"
        with pytest.raises(ConfigError, match="\\?db=|db="):
            guard_tenant_isolation(
                FakeDriver(), "test_caller", edition="enterprise")

    def test_community_edition_checks_channel_scope(self):
        """Community edition triggers channel_scope check."""
        class FakeDriver:
            _address = "bolt://host:7687"
        # Should not raise
        guard_tenant_isolation(
            FakeDriver(), "test_caller", edition="community",
            channel_scope="kb-pk")

    def test_community_edition_without_scope_fails(self):
        """Community edition without channel_scope fails."""
        class FakeDriver:
            _address = "bolt://host:7687"
        with pytest.raises(ConfigError, match="channel_scope|channel"):
            guard_tenant_isolation(
                FakeDriver(), "test_caller", edition="community")

    def test_edition_from_config(self):
        """Edition resolved from config."""
        class FakeDriver:
            _address = "bolt://host:7687"
        config = {"neo4j": {"edition": "community",
                            "channel_scope": "kb-pk"}}
        # Should not raise
        guard_tenant_isolation(FakeDriver(), "test_caller", config=config)

    def test_explicit_edition_overrides_config(self):
        """Explicit edition param overrides config."""
        class FakeDriver:
            _address = "bolt://host:7687?db=kb-pk"
        config = {"neo4j": {"edition": "community"}}
        # Explicit enterprise overrides config's community
        guard_tenant_isolation(
            FakeDriver(), "test_caller",
            config=config, edition="enterprise")


class TestBuildTenantDriverUrl:
    """Tests for URL building helper."""

    def test_enterprise_appends_db_pin(self):
        """Enterprise: appends ?db=<slug> to URL."""
        url = build_tenant_driver_url(
            "bolt://host:7687", "kb-pk", edition="enterprise")
        assert url == "bolt://host:7687?db=kb-pk"

    def test_enterprise_appends_db_pin_to_existing_query(self):
        """Enterprise: appends &db=<slug> when URL already has query."""
        url = build_tenant_driver_url(
            "bolt://host:7687?param=1", "kb-pk", edition="enterprise")
        assert url == "bolt://host:7687?param=1&db=kb-pk"

    def test_community_returns_base_url(self):
        """Community: returns base URL unchanged."""
        url = build_tenant_driver_url(
            "bolt://host:7687", "kb-pk", edition="community")
        assert url == "bolt://host:7687"

    def test_community_with_channel_scope_logs(self):
        """Community: channel_scope is logged (not in URL)."""
        # Should not raise; channel_scope is for logging/debugging
        url = build_tenant_driver_url(
            "bolt://host:7687", "kb-pk", edition="community",
            channel_scope="kb-pk")
        assert url == "bolt://host:7687"

class TestEditionFromUrl:
    """Deterministic edition resolution from the driver URL (EYWA-110)."""

    def test_db_pin_is_enterprise(self):
        from digital_twins.guard import edition_from_url
        assert edition_from_url("bolt://host:7687?db=kb-pk") == "enterprise"

    def test_plain_url_is_community(self):
        from digital_twins.guard import edition_from_url
        assert edition_from_url("bolt://host:7687") == "community"

    def test_none_url_is_community(self):
        from digital_twins.guard import edition_from_url
        assert edition_from_url(None) == "community"


class TestIsolationConfigured:
    """The guard activates only under a declared isolation posture."""

    def test_no_config(self):
        from digital_twins.guard import isolation_configured
        assert isolation_configured(None) is False
        assert isolation_configured({}) is False

    def test_edition_knob(self):
        from digital_twins.guard import isolation_configured
        assert isolation_configured(
            {"neo4j": {"edition": "community"}}) is True

    def test_channel_scope_knob(self):
        from digital_twins.guard import isolation_configured
        assert isolation_configured(
            {"neo4j": {"channel_scope": "kb-pk"}}) is True

    def test_tenant_channels_knob(self):
        from digital_twins.guard import isolation_configured
        assert isolation_configured(
            {"neo4j": {"tenant_channels": '{"kb-pk": ["personal"]}'}}) is True


class TestNormalizeAndRequireScope:
    """Scope normalization + the Community reject-without-scope rule."""

    def test_normalize_str(self):
        from digital_twins.guard import normalize_scope
        assert normalize_scope("kb-pk") == ["kb-pk"]

    def test_normalize_list(self):
        from digital_twins.guard import normalize_scope
        assert normalize_scope(["a", "b"]) == ["a", "b"]

    def test_normalize_none(self):
        from digital_twins.guard import normalize_scope
        assert normalize_scope(None) == []

    def test_require_returns_scope(self):
        from digital_twins.guard import require_channel_scope
        assert require_channel_scope("t", "kb-pk") == ["kb-pk"]

    def test_require_rejects_none(self):
        from digital_twins.guard import require_channel_scope
        with pytest.raises(ConfigError):
            require_channel_scope("t", None)

    def test_require_rejects_empty_list(self):
        from digital_twins.guard import require_channel_scope
        with pytest.raises(ConfigError):
            require_channel_scope("t", [])


class TestCommunityGuardAcceptsTenantChannels:
    """The Community driver-construction guard accepts the per-tenant
    mapping (neo4j.tenant_channels) as a configured scope (EYWA-110)."""

    def test_tenant_channels_satisfies_community_guard(self):
        _guard_community_channel_scope(
            None, "factory",
            config={"neo4j": {"tenant_channels": '{"kb-pk": ["personal"]}'}})

    def test_channel_scope_satisfies_community_guard(self):
        _guard_community_channel_scope(
            None, "factory", config={"neo4j": {"channel_scope": "kb-pk"}})

    def test_neither_raises(self):
        with pytest.raises(ConfigError):
            _guard_community_channel_scope(None, "factory", config={})
