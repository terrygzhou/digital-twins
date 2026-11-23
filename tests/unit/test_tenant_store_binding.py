"""T1 (RED): tenant_service.resolve_caller_stores — caller-scoped store
binding for the MCP/Web surfaces (025 multi-tenant).

Contract (task board T1):

- Takes an ``MCPContext`` (or a minimal stand-in exposing ``.db`` and
  ``.caller_tenant_id``).
- Computes ``tenant_id = ctx.caller_tenant_id or 1`` — a ``None``
  caller_tenant_id means the install tenant (id 1), which carries the
  legacy shared collection + default DB pair.
- Delegates to :func:`digital_twins.tenant_service.resolve_stores` and
  returns its ``(qdrant_collection, neo4j_database)`` tuple.
- Propagates :class:`UnknownTenant` (→ 404) and
  :class:`SuspendedTenant` (→ 403) from ``resolve_stores``.
- ``ctx.db is None`` → raises ``QdrantUnavailable`` (the 503 contract
  the dispatch bodies use for "no Qdrant handle").

Wave 1 cases (five):
  1. Provisioned tenant (id 2, slug ``kb-pk``, status ``active``)
     → ``("kb-kb-pk", "kb-pk")``.
  2. Install tenant (id 1, ``("", "")`` row) → ``("", "")``.
  3. Unknown tenant id → ``UnknownTenant`` raised.
  4. Suspended tenant id → ``SuspendedTenant`` raised.
  5. ``ctx.db is None`` → ``QdrantUnavailable`` raised.
"""

import pytest

from digital_twins.state.db import connect
from digital_twins.state.migrations import migrate

# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------


@pytest.fixture()
def db(tmp_path):
    """A migrated (v6) state DB with the tenants table + install row."""
    conn = connect(tmp_path)
    migrate(conn)
    yield conn
    conn.close()


@pytest.fixture()
def tenant_service():
    """Import the module under test inside the test function so a missing
    helper is a clean AttributeError (RED) instead of a collection error.
    """
    from digital_twins import tenant_service
    return tenant_service


class _Ctx:
    """Minimal MCPContext stand-in: only ``.db`` + ``.caller_tenant_id``
    (the two attributes the helper contract requires)."""

    def __init__(self, db, caller_tenant_id):
        self.db = db
        self.caller_tenant_id = caller_tenant_id


# ---------------------------------------------------------------------------
# T1: resolve_caller_stores — caller-scoped binding contract
# ---------------------------------------------------------------------------


def test_provisioned_tenant_resolves_to_kb_prefixed_collection(
        db, tenant_service):
    """A provisioned tenant (slug ``kb-pk``) bound via its id resolves to
    the ``kb-<slug>`` collection + ``<slug>`` Neo4j database (T1 hard
    boundary)."""
    tenant_id = tenant_service.provision_tenant(db, "kb-pk", dimension=384)
    ctx = _Ctx(db, caller_tenant_id=tenant_id)
    assert tenant_service.resolve_caller_stores(ctx) == ("kb-kb-pk", "kb-pk")


def test_install_tenant_none_caller_resolves_to_legacy_pair(db, tenant_service):
    """A ``None`` caller_tenant_id binds to the install tenant (id 1),
    which carries the legacy shared collection + default DB until the T2
    backfill retires them: ``("", "")``."""
    ctx = _Ctx(db, caller_tenant_id=None)
    assert tenant_service.resolve_caller_stores(ctx) == ("", "")


def test_unknown_tenant_id_raises(db, tenant_service):
    """An unknown tenant id propagates ``UnknownTenant`` from
    ``resolve_stores`` — the MCP auth path maps this to 404 (task T1),
    distinct from the 401-class cross-tenant denial of an unknown
    credential."""
    ctx = _Ctx(db, caller_tenant_id=9999)
    with pytest.raises(tenant_service.UnknownTenant):
        tenant_service.resolve_caller_stores(ctx)


def test_suspended_tenant_id_raises(db, tenant_service):
    """A suspended tenant id propagates ``SuspendedTenant`` — the auth
    path maps this to 403 ("tenant suspended")."""
    tenant_id = tenant_service.provision_tenant(db, "kb-pk", dimension=384)
    tenant_service.suspend_tenant(db, tenant_id)
    ctx = _Ctx(db, caller_tenant_id=tenant_id)
    with pytest.raises(tenant_service.SuspendedTenant):
        tenant_service.resolve_caller_stores(ctx)


def test_none_db_raises_qdrant_unavailable(tenant_service):
    """``ctx.db is None`` → ``QdrantUnavailable`` (503 contract, matching
    the dispatch bodies).  The helper must check the handle *before*
    delegating to ``resolve_stores`` (a None db would otherwise raise
    AttributeError from ``conn.execute``)."""
    from digital_twins.tenant_service import QdrantUnavailable
    ctx = _Ctx(None, caller_tenant_id=None)
    with pytest.raises(QdrantUnavailable):
        tenant_service.resolve_caller_stores(ctx)
