"""Graph read path: Cypher queries over the S4 ``:SourceItem`` shape the
pipeline writes via :mod:`digital_twins.ingest.pipeline`
(openspec change s4-graph-alignment).

S4 graph shape (one node per source item, no chunk nodes):

    (:SourceItem {item_id, channel, content_hash})

The join key is the ``item_id`` property — the source's ``item.key``,
the same value written as the Qdrant payload ``item_id`` field — so a
retrieval flow can seed from Qdrant (vector hits on ``item_id``) and
expand into the graph for structurally-related content.

Chunk text does NOT live in the graph (S4 decision: Neo4j is the
entity/relation graph; Qdrant is the vector + payload store — chunk
content is in the Qdrant payload ``full_content``). Read functions
here therefore return item-level rows only.

All query functions accept a driver-shaped object exposing
``.session()`` returning a session that supports the context-manager
protocol and ``.run(query, **params)`` — the same minimal surface the
``neo4j`` package's ``GraphDatabase.driver(...)`` exposes, so these
functions work with a real driver or the recording test fakes in
``tests/conftest.py`` / ``tests/integration/test_neo4j_query.py``
without coupling to the concrete driver type.

This module is deliberately **additive**: it is only invoked when a
caller explicitly threads a Neo4j driver into the retrieval path.
Callers that leave ``neo4j`` at its default (``None``) skip every
function here entirely — the Qdrant-only retrieval path is unchanged.

025 FR-7 guard (T5 edition-conditional, EYWA-110): the ``tenant_install``
keyword argument on :func:`expand_relatives` and :func:`provenance`
makes tenant isolation *runtime*-enforced:

- **Enterprise** (URL carries ``?db=``): the driver URL MUST carry the
  ``?db=<slug>`` pin or the reads silently fall through to the server
  default — :class:`~digital_twins.config.schema.ConfigError`. The
  database is the boundary, so the unscoped query templates run.
- **Community**: a resolved channel scope is REQUIRED — a tenant-scoped
  query without scope is rejected (``ConfigError``, spec 025 T5) — and
  the channel-scoped query templates run (``WHERE ... IN $channels``),
  so a cross-tenant ``item_id`` matches nothing. The per-tenant scope is
  resolved at call time by
  :func:`~digital_twins.tenant_service.resolve_channel_scope`.
"""

from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

# --- query templates ----------------------------------------------------------
# Pinned as module constants (not inline strings at call sites) so the
# retrieval Cypher has a single, testable source of truth — mirrors the
# write-side Cypher being pinned in tests/integration/test_neo4j_query.py.

# Neighbours: sibling SourceItems in the same channel (the "relatives"
# of a hit item, at item granularity — the S4 graph has no chunk nodes).
EXPAND_RELATIVES = (
    "MATCH (hit:SourceItem {item_id: $hit}) "
    "OPTIONAL MATCH (sib:SourceItem) "
    "WHERE sib.channel = hit.channel AND sib.item_id <> $hit "
    "RETURN sib.item_id AS item_id, sib.content_hash AS content_hash "
    "LIMIT $limit"
)

# Provenance: the SourceItem record for one item_id.
PROVENANCE = (
    "MATCH (si:SourceItem {item_id: $hit}) "
    "RETURN si.item_id AS item_id, si.channel AS channel, "
    "si.content_hash AS content_hash"
)

# --- 025 T5 (EYWA-110): Community channel-scoped read queries -----------------
# On Community edition there is no ?db= multi-DB boundary, so tenant
# isolation is enforced IN the query: both the hit and any returned
# relatives must carry a channel inside the tenant's resolved scope.
# A cross-tenant item_id therefore matches nothing (the WHERE on the hit
# fails) — the read cannot cross the tenant boundary.

EXPAND_RELATIVES_SCOPED = (
    "MATCH (hit:SourceItem {item_id: $hit}) "
    "WHERE hit.channel IN $channels "
    "OPTIONAL MATCH (sib:SourceItem) "
    "WHERE sib.channel IN $channels AND sib.channel = hit.channel "
    "AND sib.item_id <> $hit "
    "RETURN sib.item_id AS item_id, sib.content_hash AS content_hash "
    "LIMIT $limit"
)

PROVENANCE_SCOPED = (
    "MATCH (si:SourceItem {item_id: $hit}) "
    "WHERE si.channel IN $channels "
    "RETURN si.item_id AS item_id, si.channel AS channel, "
    "si.content_hash AS content_hash"
)

# --- EYWA-405: Entity expansion (MENTIONED from a SourceItem hit) -----------
# Entities carry channel provenance (``e.channels`` = sorted distinct
# channels of their MENTIONED-by SourceItems; ``e.channel`` = scalar only
# when single-channel — see entities.backfill_channels /
# ENTITY_CHANNEL_STAMP). The unscoped expansion returns every entity the
# hit mentions; the scoped one requires the hit itself AND the entity
# (via its channel set, falling back to a legacy scalar-only stamp) to
# intersect the caller's channel scope, so a multi-channel entity is
# visible to every tenant whose scope touches one of its channels.
EXPAND_ENTITIES = (
    "MATCH (hit:SourceItem {item_id: $hit})-[m:MENTIONED]->(e:Entity) "
    "RETURN e.name AS name, e.type AS type, e.channel AS channel, "
    "e.channels AS channels, e.desc AS desc LIMIT $limit"
)

EXPAND_ENTITIES_SCOPED = (
    "MATCH (hit:SourceItem {item_id: $hit})-[m:MENTIONED]->(e:Entity) "
    "WHERE hit.channel IN $channels AND any(x IN coalesce(e.channels, "
    "CASE WHEN e.channel IS NOT NULL THEN [e.channel] ELSE [] END) "
    "WHERE x IN $channels) "
    "RETURN e.name AS name, e.type AS type, e.channel AS channel, "
    "e.channels AS channels, e.desc AS desc LIMIT $limit"
)


def _resolve_tenant_read(neo4j, caller: str,
                         config: dict | None,
                         channel_scope) -> tuple[bool, list]:
    """FR-7 guard for a tenant-scoped READ (025 T5 edition-conditional).

    Returns ``(scoped, channels)``:

    - **Enterprise** (URL carries ``?db=``, or ``neo4j.edition`` set to
      ``enterprise``): verifies the ``?db=`` pin via the shared guard and
      returns ``(False, [])`` — the database IS the tenant boundary, so
      the unscoped query templates run.
    - **Community**: requires a resolved channel scope — a tenant-scoped
      query without scope is REJECTED (``ConfigError``, spec 025 T5) —
      and returns ``(True, channels)`` so the caller runs the channel-
      scoped query templates.
    """
    from digital_twins.guard import (
        edition_from_url, guard_tenant_isolation, require_channel_scope,
    )
    from digital_twins.config.schema import get

    url = None
    if config is not None:
        url = get(config, "neo4j.url")
    if not url:
        from digital_twins.guard import _extract_driver_url
        url = _extract_driver_url(neo4j)

    edition = None
    if config is not None:
        edition = get(config, "neo4j.edition")
    if edition is None:
        edition = edition_from_url(url)

    if edition == "enterprise":
        # Enterprise: the ?db= pin IS the isolation boundary.
        guard_tenant_isolation(
            neo4j, caller=caller, config=config, edition="enterprise",
            url=url)
        return False, []

    # Community: resolve the scope — param first, then the install-wide
    # config knob. require_channel_scope rejects an empty scope.
    scope = channel_scope
    if not scope and config is not None:
        scope = get(config, "neo4j.channel_scope")
    channels = require_channel_scope(caller, scope)
    return True, channels


def expand_relatives(neo4j, item_id: str, limit: int = 5,
                     tenant_install: bool = False,
                     config: dict | None = None,
                     channel_scope=None) -> list[dict]:
    """Return sibling ``SourceItem`` rows in the same channel as the
    given ``item_id`` (excluding the hit itself).

    ``item_id`` must be the join key — the Qdrant payload ``item_id``
    (= the source's ``item.key``).  Returns a list of
    ``{"item_id", "content_hash"}`` dicts, empty when there are no
    siblings, the graph has no entry for that ``item_id`` yet, or (on a
    Community tenant install) the item sits OUTSIDE the caller's channel
    scope — a cross-tenant ``item_id`` simply matches nothing.

    *tenant_install*: when True, the FR-7 guard enforces tenant
    isolation (edition-conditional per 025 T5):
    - Enterprise: driver URL must carry ``?db=<slug>`` pin; the unscoped
      query runs (the database is the boundary).
    - Community: a resolved channel scope is REQUIRED — a scope-less
      tenant-scoped query is rejected with ``ConfigError`` — and the
      channel-scoped query template runs (``WHERE ... IN $channels``).
    Raises :class:`~digital_twins.config.schema.ConfigError` if the
    required isolation mechanism is missing.
    """
    scoped = False
    channels: list = []
    if tenant_install:
        scoped, channels = _resolve_tenant_read(
            neo4j, "expand_relatives", config, channel_scope)
    if scoped:
        with neo4j.session() as session:
            rows = session.run(
                EXPAND_RELATIVES_SCOPED,
                hit=item_id, limit=limit, channels=channels).data()
    else:
        with neo4j.session() as session:
            rows = session.run(EXPAND_RELATIVES, hit=item_id,
                               limit=limit).data()
    return [dict(r) for r in rows]


def provenance(neo4j, item_id: str, tenant_install: bool = False,
               config: dict | None = None,
               channel_scope=None) -> dict | None:
    """Return the ``SourceItem`` record for one ``item_id`` (or None).

    *tenant_install*: when True, the FR-7 guard enforces tenant
    isolation (edition-conditional per 025 T5):
    - Enterprise: driver URL must carry ``?db=<slug>`` pin; the unscoped
      query runs (the database is the boundary).
    - Community: a resolved channel scope is REQUIRED — a scope-less
      tenant-scoped query is rejected with ``ConfigError`` — and the
      channel-scoped query template runs, so an out-of-scope ``item_id``
      returns ``None`` instead of the other tenant's record.
    Raises :class:`~digital_twins.config.schema.ConfigError` if the
    required isolation mechanism is missing.
    """
    scoped = False
    channels: list = []
    if tenant_install:
        scoped, channels = _resolve_tenant_read(
            neo4j, "provenance", config, channel_scope)
    if scoped:
        with neo4j.session() as session:
            rows = session.run(
                PROVENANCE_SCOPED, hit=item_id, channels=channels).data()
    else:
        with neo4j.session() as session:
            rows = session.run(PROVENANCE, hit=item_id).data()
    return dict(rows[0]) if rows else None


def expand_entities(neo4j, item_id: str, limit: int = 5,
                    tenant_install: bool = False,
                    config: dict | None = None,
                    channel_scope=None) -> list[dict]:
    """Return entities MENTIONED by one ``SourceItem`` (EYWA-405).

    Rows carry ``{"name", "type", "channel", "channels", "desc"}`` —
    ``channel`` is the scalar only for single-channel entities,
    ``channels`` is the full provenance set (``[]`` when unattributable).

    *tenant_install* mirrors :func:`expand_relatives`: Enterprise runs
    the unscoped query behind the ``?db=`` pin (the database is the
    boundary); Community requires a resolved channel scope and runs
    ``EXPAND_ENTITIES_SCOPED``, so a hit outside the scope — or an
    entity whose channel set does not intersect the scope — returns
    nothing. Without ``tenant_install`` every MENTIONED entity is
    returned. Raises :class:`~digital_twins.config.schema.ConfigError`
    when the required isolation mechanism is missing.
    """
    scoped = False
    channels: list = []
    if tenant_install:
        scoped, channels = _resolve_tenant_read(
            neo4j, "expand_entities", config, channel_scope)
    if scoped:
        with neo4j.session() as session:
            rows = session.run(
                EXPAND_ENTITIES_SCOPED,
                hit=item_id, limit=limit, channels=channels).data()
    else:
        with neo4j.session() as session:
            rows = session.run(
                EXPAND_ENTITIES, hit=item_id, limit=limit).data()
    return [dict(r) for r in rows]



