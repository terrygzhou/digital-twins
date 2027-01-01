"""025 FR-7: Edition-conditional tenant isolation guard.

Implements the FR-7 guard per spec 025 T5 (ADR-010):

- **Enterprise**: verifies the driver URL carries ``?db=<slug>`` pin.
- **Community**: verifies channel scope is present in tenant-scoped
  queries (Community has no multi-DB support; ``?db=`` is Enterprise-only).

The guard is **fail-fast**: raises :class:`ConfigError` when the tenant
install lacks the required isolation mechanism.

Usage:
    from digital_twins.guard import guard_tenant_isolation

    # On a tenant-scoped read/write path:
    guard_tenant_isolation(driver, caller="expand_relatives",
                           config=config, channel_scope=tenant_channel)
"""

from __future__ import annotations

import logging
from urllib.parse import urlparse, parse_qs
from typing import Any

from digital_twins.config import ConfigError

logger = logging.getLogger(__name__)


def edition_from_url(url: str | None) -> str:
    """Deterministic edition resolution from the driver URL.

    ``?db=`` pinning is an Enterprise-only feature, so a URL carrying a
    ``?db=`` query parameter can only be an Enterprise install; any other
    URL (or no URL) resolves to ``"community"`` — the safe default, since
    the channel-scope guard is stricter than the ``?db=`` guard.
    """
    if url and "?db=" in url:
        return "enterprise"
    return "community"


def isolation_configured(config: dict | None) -> bool:
    """True when tenant isolation is configured on this install.

    The FR-7 guard is wired into production call sites, but it only
    activates when the install declares an isolation posture — one of:

    - ``neo4j.edition`` set explicitly (``community`` / ``enterprise``),
    - ``neo4j.channel_scope`` set (Community install-wide scope), or
    - ``neo4j.tenant_channels`` set (per-tenant scope mapping).

    When none is set, the install is the legacy single-tenant posture and
    the guard stays dormant (the Qdrant collection boundary is the only
    isolation — the ADR-010 soft-guard caveat).
    """
    if not config:
        return False
    from digital_twins.config.schema import get
    if get(config, "neo4j.edition"):
        return True
    if get(config, "neo4j.channel_scope"):
        return True
    if get(config, "neo4j.tenant_channels"):
        return True
    return False


def normalize_scope(channel_scope) -> list:
    """Normalize a channel scope (str / list / None) to a list of channels.

    A bare string is treated as a single channel; ``None`` normalizes to
    an empty list (which the Community guard rejects on a tenant install).
    """
    if channel_scope is None:
        return []
    if isinstance(channel_scope, str):
        return [channel_scope] if channel_scope else []
    if isinstance(channel_scope, (list, tuple)):
        return [str(c) for c in channel_scope if c]
    return [str(channel_scope)]


def require_channel_scope(caller: str, channel_scope) -> list:
    """Community enforcement helper: reject a tenant-scoped query without scope.

    Returns the normalized scope list when a non-empty scope is present;
    raises :class:`ConfigError` when the scope is missing or empty — a
    tenant-scoped query that carries no channel scope cannot be isolated
    on Community edition (spec 025 T5: reject).
    """
    scope = normalize_scope(channel_scope)
    if not scope:
        raise ConfigError(
            f"FR-7 guard ({caller}): tenant-scoped query carries no "
            f"channel scope. On Community edition, ?db= pinning is not "
            f"available; isolation is achieved via channel partitioning, "
            f"so every tenant-scoped graph query must carry a resolved "
            f"channel scope (neo4j.tenant_channels mapping or "
            f"neo4j.channel_scope). Rejecting the unscoped query.")
    return scope


def detect_edition(driver: Any) -> str:
    """Detect the Neo4j edition from the driver.

    Returns ``"enterprise"`` or ``"community"``. Defaults to
    ``"community"`` when detection fails (fail-safe: the channel-scope
    guard is stricter than the ``?db=`` guard, so defaulting to
    community is safe).

    Tries multiple detection methods:
    1. ``CALL dbms.components()`` — the authoritative method
    2. Driver configuration inspection
    3. Fallback to "community" (safe default)
    """
    if driver is None:
        return "community"

    # Method 1: Query the server for edition info
    try:
        with driver.session() as session:
            result = session.run(
                "CALL dbms.components() YIELD name, version, edition "
                "WHERE name = 'neo4j' RETURN edition"
            )
            row = result.single()
            if row:
                edition = (row["edition"] or "").lower()
                if "enterprise" in edition:
                    return "enterprise"
                return "community"
    except Exception as exc:
        logger.debug(
            "guard.edition_detection_failed: edition detection via dbms.components() failed: %s", exc)

    # Method 2: Check if ?db= is in the driver URL (Enterprise-only feature)
    url = _extract_driver_url(driver)
    if url and "?db=" in url:
        # The URL has a ?db= pin, which only works on Enterprise
        return "enterprise"

    # Method 3: Safe default
    return "community"


def guard_tenant_isolation(
    driver: Any,
    caller: str,
    config: dict | None = None,
    channel_scope: str | None = None,
    edition: str | None = None,
    url: str | None = None,
) -> None:
    """FR-7 guard: verify tenant isolation mechanism is present.

    Raises :class:`ConfigError` when:
    - On Enterprise: the driver URL lacks ``?db=<slug>`` pin
    - On Community: the channel_scope is missing or empty

    Args:
        driver: The Neo4j driver (or driver-shaped object). May be None
            when called from a factory before the driver is constructed.
        caller: Name of the calling function (for error messages)
        config: Optional config dict to read edition/channel_scope/url from
        channel_scope: Optional explicit channel scope (overrides config)
        edition: Optional explicit edition (overrides detection)
        url: Optional explicit URL (overrides driver extraction). Used
            when called from a factory before the driver is constructed.
    """
    # Resolve edition: explicit param > config > auto-detect
    resolved_edition = edition
    if resolved_edition is None and config:
        from digital_twins.config.schema import get
        resolved_edition = get(config, "neo4j.edition")

    if resolved_edition is None:
        resolved_edition = detect_edition(driver)

    if resolved_edition == "enterprise":
        _guard_enterprise_db_pin(driver, caller, url=url, config=config)
    else:
        _guard_community_channel_scope(
            driver, caller, config, channel_scope)


def _guard_enterprise_db_pin(
    driver: Any,
    caller: str,
    url: str | None = None,
    config: dict | None = None,
) -> None:
    """Enterprise guard: verify driver URL carries ``?db=`` pin.

    Raises ConfigError if the URL is missing or lacks ``?db=``.

    Args:
        driver: The Neo4j driver (may be None)
        caller: Name of the calling function (for error messages)
        url: Optional explicit URL (used when driver is None)
        config: Optional config dict to read neo4j.url from
    """
    # Resolve URL: explicit param > config > driver extraction
    resolved_url = url
    if resolved_url is None and config:
        from digital_twins.config.schema import get
        resolved_url = get(config, "neo4j.url")
    if resolved_url is None:
        resolved_url = _extract_driver_url(driver)

    if not resolved_url:
        raise ConfigError(
            f"FR-7 guard ({caller}): driver URL not accessible; "
            f"cannot verify ?db= pin on a tenant install. Rebuild the "
            f"driver via build_neo4j_driver() which carries the pin "
            f"from config.")

    parsed = urlparse(resolved_url)
    qs = parse_qs(parsed.query)
    if not qs.get("db"):
        raise ConfigError(
            f"FR-7 guard ({caller}): driver URL {resolved_url!r} has no ?db= "
            f"query parameter. On a tenant install (Enterprise), "
            f"KB_NEO4J__URL must carry the ?db=<tenant> pin, or the "
            f"query will silently fall through to the server default. "
            f"Rebuild the driver via build_neo4j_driver() which "
            f"carries the pin from config.")


def _guard_community_channel_scope(
    driver: Any,
    caller: str,
    config: dict | None = None,
    channel_scope: str | None = None,
) -> None:
    """Community guard: verify channel scope is present.

    On Community edition, tenant isolation is achieved via channel
    partitioning within the default ``neo4j`` database. This guard
    verifies that a channel scope is configured for the tenant.

    Raises ConfigError if:
    - channel_scope is not provided (neither param nor config)
    - channel_scope is empty or None
    """
    # Resolve channel_scope: explicit param > config install-wide scope.
    # A configured per-tenant mapping (neo4j.tenant_channels) also counts
    # as "scope configured" at driver-construction time — the concrete
    # per-tenant scope is resolved at call time by
    # tenant_service.resolve_channel_scope and enforced on the queries.
    resolved_scope = channel_scope
    if not resolved_scope and config:
        from digital_twins.config.schema import get
        resolved_scope = get(config, "neo4j.channel_scope")
    if not resolved_scope and config:
        from digital_twins.config.schema import get
        resolved_scope = get(config, "neo4j.tenant_channels")

    if not resolved_scope:
        raise ConfigError(
            f"FR-7 guard ({caller}): Community edition requires "
            f"channel scope for tenant isolation. Set "
            f"KB_NEO4J__CHANNEL_SCOPE or KB_NEO4J__TENANT_CHANNELS (the "
            f"per-tenant mapping) or pass channel_scope= to the guard. "
            f"On Community, ?db= pinning is not available; isolation is "
            f"achieved via channel partitioning within the default neo4j "
            f"database.")

    # Log the scope being enforced (useful for debugging)
    logger.debug(
        "guard.fr7_community: FR-7 guard (%s): Community edition, channel_scope=%r enforced",
        caller, resolved_scope)


def _extract_driver_url(driver: Any) -> str | None:
    """Extract the driver URL from various driver representations.

    Tries multiple methods to get the URL:
    1. ``driver._address`` (string or tuple)
    2. ``driver._config`` (dataclass or dict)
    3. Returns None if URL cannot be extracted
    """
    url: str | None = None

    # Method 1: _address attribute
    addr = getattr(driver, "_address", None)
    if addr:
        if isinstance(addr, str):
            url = addr
        elif isinstance(addr, (tuple, list)) and len(addr) >= 2:
            host, port = addr[0], addr[1]
            url = f"bolt://{host}:{port}"

    # Method 2: _config attribute (dataclass or dict)
    if not url:
        config = getattr(driver, "_config", None)
        if config is not None:
            try:
                import dataclasses
                if dataclasses.is_dataclass(config):
                    fields = {f.name: getattr(config, f.name)
                              for f in dataclasses.fields(config)}
                    host = fields.get("address", ("localhost", 7687))
                    if isinstance(host, (tuple, list)):
                        host, port = host[0], host[1]
                        url = f"bolt://{host}:{port}"
                    else:
                        url = str(host)
                elif isinstance(config, dict):
                    addr = config.get("address") or config.get("url")
                    if isinstance(addr, str):
                        url = addr
            except Exception:
                pass

    return url


def build_tenant_driver_url(
    base_url: str,
    tenant_slug: str,
    edition: str = "enterprise",
    channel_scope: str | None = None,
) -> str:
    """Build the tenant-scoped Neo4j URL.

    On Enterprise: appends ``?db=<slug>`` to the base URL.
    On Community: returns the base URL unchanged (channel scope is
    enforced at query time, not URL time).

    Args:
        base_url: The base Neo4j URL (e.g., ``bolt://host:7687``)
        tenant_slug: The tenant slug (used as DB name on Enterprise)
        edition: "enterprise" or "community"
        channel_scope: Optional channel scope (logged on Community)

    Returns:
        The tenant-scoped URL
    """
    if edition == "enterprise":
        # Append ?db=<slug> pin
        separator = "&" if "?" in base_url else "?"
        return f"{base_url}{separator}db={tenant_slug}"
    else:
        # Community: URL unchanged, channel scope enforced at query time
        if channel_scope:
            logger.debug(
                "guard.community_scope: Community edition: channel_scope=%r enforced at query time",
                channel_scope)
        return base_url