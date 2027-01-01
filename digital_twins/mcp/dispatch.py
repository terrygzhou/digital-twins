"""MCP tool executor (feature 004, R4/R5/R9, T010).

``dispatch(ctx, tool_name, args)`` runs the per-tool pipeline:

1. **Role-gate** via ``accounts.require_capability``.
1b. **Tenant store-resolution** (feature 025) via
    ``tenant_service.resolve_caller_stores`` for the KB tools: a
    suspended tenant → ``tenant_suspended`` (403-class), a deleted
    tenant → ``tenant_unknown`` (404-class), no open DB handle →
    ``qdrant_unavailable`` (503).  The resolved
    ``(qdrant_collection, neo4j_database)`` pair is carried on
    ``ctx.tenant_stores`` for the bodies.
2. **Owner-scope** via ``can_access_schedule`` (when the tool targets a
   schedule).
3. **Tool body** — a callable from the ``tool_bodies`` dict.
4. **Audit row** — written where applicable (Phase 3/4 wires the real
   audit writes; for now the stub bodies handle their own audit).
5. **Return** the result dict.

For Phase 2 the tool bodies are stubs: each returns
``{"ok": True, "tool": <name>}``.  The real bodies land in Phase 3/4.
The role-gate and owner-scope logic is what T009/T010 test.
"""
from __future__ import annotations

import json
import logging

logger = logging.getLogger(__name__)
import os
import threading
import uuid
from typing import Any, Callable

from ..accounts import owner_tag_for, require_capability, RoleDenied
from ..config.schema import get as _cfg_get
from ..health import qdrant_collection
from ..ingest.pipeline import PrerequisiteError, run_pipeline  # noqa: F401 — monkeypatch seam
from ..tenant_service import (
    QdrantUnavailable,
    SuspendedTenant,
    UnknownTenant,
    resolve_caller_stores,
)
from .acl import can_access_schedule
from .registry import MCPContext


# ---------------------------------------------------------------------------
# tool → capability mapping (R4 role-gate)
# ---------------------------------------------------------------------------

TOOL_CAPABILITIES: dict[str, str] = {
    "kb_schedule_list": "query_status",
    "kb_search": "query_status",
    "kb_schedule_create": "schedule_crud",
    "kb_schedule_update": "schedule_crud",
    "kb_schedule_delete": "schedule_crud",
    "kb_ingest_folder": "trigger_run",
    "kb_schedule_run": "trigger_run",
    "research_run": "trigger_run",
    "kb_run_history": "view_own_history",
}

# Tools that target a specific schedule and therefore need owner-scope
# (R5).  ``kb_schedule_list`` is special: it either lists the caller's own
# schedules or (admin, all_users=True) lists all — the owner-scope check
# is applied per-row inside the body, not as a pre-gate here.
# ``kb_run_history`` targets runs, not schedules.
_SCHEDULE_TARGETING: set[str] = {
    "kb_schedule_update",
    "kb_schedule_delete",
    "kb_schedule_run",
}

# 025: the KB tools whose store access is tenant-scoped (a tenant's own
# Qdrant collection + Neo4j database, not the config-keyed shared pair).
# The dispatch tenant-store gate resolves the caller's stores up front and
# carries them on ctx.tenant_stores; scheduler tools stay tenant-agnostic
# (the schedules table is shared).
_TENANT_STORE_TOOLS: set[str] = {
    "kb_search",
    "kb_ingest",
    "kb_ingest_folder",
    "kb_extraction_heal",
    # 026: kb_chat is a 501-surface (no Qdrant work) but the gate must
    # still run so an unknown/suspended tenant gets 404/403 *before*
    # the 501 stub is returned.
    "kb_chat",
}

# ---------------------------------------------------------------------------
# tool bodies (Phase 2: the 004 scheduler bodies + kb_run_history)
# ---------------------------------------------------------------------------

def _stub_body(name: str) -> dict:
    """A stub tool body: returns ``{"ok": True, "tool": <name>}``."""
    return {"ok": True, "tool": name}


def _to_r2(schedule: dict) -> dict:
    """Map a raw schedules-row dict to the R2 MCP-facing shape.

    The raw 002/003 helper returns the DB column name ``id``; the R2
    contract (004 contracts/scheduler.md, mirroring 003) exposes it as
    ``schedule_id``.  All other field names are already R2-compatible.
    """
    result = dict(schedule)
    result["schedule_id"] = result.pop("id")
    return result


def _kb_schedule_list_body(ctx: MCPContext, args: dict) -> dict:
    """List schedules: own scope by default; all_users=True is admin-only.

    When ``all_users=True``, the caller must have ``view_all_history``
    (admin-only, R9).  The role-gate in dispatch already checked
    ``query_status``; this body adds the elevated ``view_all_history``
    check for the all-users path.
    """
    from ..scheduler.schedules import list_schedules

    all_users = args.get("all_users", False)
    if all_users:
        # Elevated role-gate: admin-only (R9).
        try:
            require_capability(
                ctx.caller_role,
                "view_all_history",
                action_label="list all users' schedules",
            )
        except RoleDenied as exc:
            return {
                "ok": False,
                "error": {
                    "code": "permission_denied",
                    "message": str(exc),
                },
            }
        schedules = list_schedules(ctx.db)
    else:
        schedules = list_schedules(ctx.db, owner=ctx.caller_email)

    # Filter by can_access_schedule (a no-op for the owner, a pass-through
    # for admin; guards against a future ACL that narrows visibility).
    schedules = [
        s for s in schedules
        if can_access_schedule(s, ctx.caller_email, ctx.caller_role)
    ]

    # R2: expose the id as schedule_id (contract field name).
    return {"ok": True, "data": {"schedules": [_to_r2(s) for s in schedules]}}


def _kb_schedule_create_body(ctx: MCPContext, args: dict) -> dict:
    """Create a schedule for the caller (owner = caller_email, R5).

    Delegates to ``scheduler.schedules.create_schedule`` (002 helper).
    The caller's email is the owner (v1: caller-scoped, R5).  The ``acl``
    argument is passed through to ``create_schedule`` (default ``"owner"``).

    R11: no audit_runs row (a CRUD mutation is not a run).
    """
    from ..scheduler.schedules import create_schedule

    source = args.get("source")
    preset = args.get("preset")
    param = args.get("param")
    fire_time = args.get("fire_time", "03:00")
    acl = args.get("acl", "owner")

    try:
        schedule = create_schedule(
            ctx.db,
            owner=ctx.caller_email,
            source=source,
            preset=preset,
            param=param,
            fire_time=fire_time,
            acl=acl,
            tenant_id=getattr(ctx, "caller_tenant_id", None),
        )
    except ValueError as exc:
        # Map the 002 preset/param validation errors to the R4 error codes.
        if "unknown preset" in str(exc):
            return {
                "ok": False,
                "error": {
                    "code": "invalid_preset",
                    "message": str(exc),
                },
            }
        return {
            "ok": False,
            "error": {
                "code": "invalid_param",
                "message": str(exc),
            },
        }

    return {"ok": True, "data": {"schedule": _to_r2(schedule)}}


def _kb_schedule_update_body(ctx: MCPContext, args: dict) -> dict:
    """Update a schedule's fields (owner-scoped via dispatch, R5/R9).

    Delegates to ``scheduler.schedules.update_schedule`` (002 helper).
    The owner-scope check was already applied by dispatch (R5).

    Args: ``schedule_id`` (int, required) + any of ``preset``, ``param``,
    ``fire_time``, ``enabled``, ``acl``.

    R11: no audit_runs row (a CRUD mutation is not a run).
    """
    from ..scheduler.schedules import update_schedule

    schedule_id = args["schedule_id"]
    fields: dict[str, Any] = {}
    for key in ("preset", "param", "fire_time", "enabled", "acl"):
        if key in args:
            fields[key] = args[key]

    try:
        schedule = update_schedule(ctx.db, schedule_id, **fields)
    except ValueError as exc:
        # Map the 002 preset/param validation errors to the R4 error codes.
        if "unknown preset" in str(exc):
            return {
                "ok": False,
                "error": {
                    "code": "invalid_preset",
                    "message": str(exc),
                },
            }
        return {
            "ok": False,
            "error": {
                "code": "invalid_param",
                "message": str(exc),
            },
        }

    return {"ok": True, "data": {"schedule": _to_r2(schedule)}}


def _kb_schedule_delete_body(ctx: MCPContext, args: dict) -> dict:
    """Delete a schedule (owner-scoped via dispatch, R5/R9).

    Delegates to ``scheduler.schedules.delete_schedule`` (002 helper).
    The owner-scope check was already applied by dispatch (R5).

    Args: ``schedule_id`` (int, required).

    R11: no audit_runs row (a CRUD mutation is not a run).
    """
    from ..scheduler.schedules import delete_schedule

    schedule_id = args["schedule_id"]
    delete_schedule(ctx.db, schedule_id)

    return {"ok": True, "data": {"deleted": schedule_id}}


# ---------------------------------------------------------------------------
# kb_schedule_run (T019/T020 — pipeline parity, research D4)
# ---------------------------------------------------------------------------

def _resolve_mcp_run_config(db):
    """Resolve the global config for an MCP-triggered run.

    Mirrors the 002/003 wiring: the tick (``serve_once_tick``) and the CLI
    ``run`` command each load the four-layer config and hand the *resolved*
    config to ``run_pipeline``.  The MCP run body does the same.

    Tests monkeypatch this hook (it is the single seam that reaches the
    process environment) so the unit tests can hand a controlled config
    without touching the real env / config files.
    """
    from ..config.loader import load
    return load()


def _resolve_qdrant_factory(config, collection: str = ""):
    """Zero-arg factory returning the configured Qdrant client (lazy).

    Mirrors ``scheduler.loop._qdrant_factory``: the client is only
    constructed after the prerequisite check passes.  Tests monkeypatch this
    to hand back an in-memory client.

    ``collection`` (025 multi-tenant, task T2) is accepted for call-site
    compatibility but no longer forwarded: qdrant-client >= 1.20 dropped
    the constructor ``collection_name`` default (passing it raised
    ``Client.__init__() got an unexpected keyword argument``), and the
    pipeline always names its collection explicitly via
    ``qdrant_collection(cfg)`` on every upsert / ensure call.
    """
    from ..config.schema import get

    url = get(config, "qdrant.url")

    def factory():
        if not url:
            from ..config.schema import SchemaError
            raise SchemaError(
                "qdrant.url is not set — run setup or set KB_QDRANT__URL")
        from qdrant_client import QdrantClient
        return QdrantClient(
            url=url, api_key=get(config, "qdrant.api_key") or None,
            timeout=120)

    return factory


def _resolve_write_channel_scope(ctx, config, extra_channels=None) -> list | None:
    """Resolve the caller's tenant channel scope for graph WRITES.

    025 T5 (EYWA-110): the write-side counterpart of the read-path
    scope resolution.  Returns ``None`` when the install declares no
    isolation posture (or no state-DB handle is available) — the write
    stays unscoped (legacy single-tenant posture).  Otherwise returns
    the tenant's resolved scope, which may be ``[]``: an empty scope
    rejects EVERY channel write (fail-closed — a provisioned tenant
    without a ``neo4j.tenant_channels`` entry must not write the
    shared Community graph at all).

    ``extra_channels`` (one-shot folder ingest): a caller-chosen
    ``source_name`` is not a config source, so glob patterns in
    ``neo4j.tenant_channels`` (e.g. ``keyva*``) would never expand to
    it.  Threading it through lets a matching tenant pattern admit
    the upload channel while non-matching tenants stay fail-closed.
    """
    from ..guard import isolation_configured
    if not isolation_configured(config) or getattr(ctx, "db", None) is None:
        return None
    from ..tenant_service import resolve_channel_scope
    channels = list((config or {}).get("sources", {}).keys())
    for ch in extra_channels or []:
        if ch and ch not in channels:
            channels.append(ch)
    return resolve_channel_scope(
        ctx.db, getattr(ctx, "caller_tenant_id", None) or 1,
        config, channels=channels)


def _resolve_neo4j_driver(config):
    """Lazy Neo4j driver resolver (S4 alignment, task 3.3).

    Mirrors ``_resolve_qdrant_factory``: a zero-arg factory so the
    driver is only constructed after the prerequisite check passes,
    and so tests can monkeypatch the module attribute.

    Returns ``None`` — never raises — when the knobs are unconfigured
    or construction fails: those cases mean the run proceeds
    Qdrant-only, matching ``run_pipeline``'s optional-neo4j semantics
    (the graph write is skipped and a warning is logged, not fatal).
    """
    import logging

    from ..config.schema import get

    url = get(config, "neo4j.url")
    user = get(config, "neo4j.user")
    password = get(config, "neo4j.password")
    if not (url and user and password):
        logger.warning(
            "ingest.qdrant_only_unconfigured: neo4j.url/user/password not fully configured "
            "— proceeding Qdrant-only (no graph writes)")
        return None

    # 025 T5 (EYWA-110): under an isolation posture the kb_ingest write
    # path is tenant-partitioned — build with tenant_install=True so the
    # FR-7 guard fires; a construction failure then propagates (misconfig,
    # not a transient Qdrant-only condition).
    from ..guard import isolation_configured
    isolated = isolation_configured(config)

    def factory():
        from ..scheduler.loop import build_neo4j_driver
        driver = build_neo4j_driver(config, tenant_install=isolated)
        return driver

    try:
        return factory()
    except Exception:
        if isolated:
            raise
        logger.error(
            "ingest.qdrant_only_driver_failed: Neo4j driver construction failed — "
            "proceeding Qdrant-only (no graph writes)", exc_info=True)
        return None


def _resolve_embedder(config):
    """Lazy embedder: the heavy model loads on first call, not at call start.

    Mirrors ``scheduler.loop._embedder``.  Tests monkeypatch this to a fixed
    384-dim stub so no model is loaded.  FR-003: endpoint-aware embedder when
    ``embedding.endpoint`` is set (additive, unchanged default).
    """
    from ..config.schema import get
    if get(config, "embedding.endpoint"):
        from ..ingest.embedding import build_endpoint_embedder
        return build_endpoint_embedder(config)

    state = {}

    def embed(texts):
        if "model" not in state:
            from ..ingest.embedding import load_embedder
            state["model"] = load_embedder(
                get(config, "embedding.model"),
                get(config, "embedding.device") or "auto")
        return state["model"].encode(list(texts)).tolist()

    return embed


def _stamp_agent_kind(db, run_id: str, agent_kind: str) -> None:
    """Record ``agent_kind`` on the run's audit row ``per_source_counts`` (D6).

    The pipeline owns the audit row (``finish_audit_run`` writes the real
    per-source counts).  This helper merges ``{"agent_kind": <kind>}`` into
    that JSON in the same transaction window so the row is queryable
    (constitution V) without a schema change.  No-op if the row is absent.
    """
    row = db.execute(
        "SELECT per_source_counts FROM audit_runs WHERE run_id=?", (run_id,)
    ).fetchone()
    if row is None:
        return
    counts_json = row[0]
    try:
        counts = json.loads(counts_json) if counts_json else {}
    except (ValueError, TypeError):
        counts = {}
    if not isinstance(counts, dict):
        counts = {}
    counts["agent_kind"] = agent_kind
    db.execute(
        "UPDATE audit_runs SET per_source_counts=? WHERE run_id=?",
        (json.dumps(counts), run_id),
    )
    db.commit()


def _bind_tenant_collection(merged_cfg: dict, ctx: MCPContext) -> None:
    """Route the pipeline's Qdrant writes to the caller's tenant store.

    The pipeline names its collection via ``qdrant_collection(cfg)``,
    not via the client's constructor default, so the 026 factory
    binding alone never moved per-tenant ingest out of the legacy
    shared collection.  Point ``qdrant.collection`` at
    ``ctx.tenant_stores[0]`` when the gate resolved a non-empty one;
    the install tenant carries ``""`` and keeps the cfg default.
    """
    stores = getattr(ctx, "tenant_stores", None)
    if stores and stores[0]:
        merged_cfg.setdefault("qdrant", {})["collection"] = stores[0]


def _caller_label(ctx: MCPContext) -> str:
    """Stable non-empty label for ``scheduled_by`` / ``owner``.

    Account callers use their email. Per-tenant service tokens mint no
    account (``caller_email is None``), so fall back to
    ``tenant-<id>`` — ``audit_runs.scheduled_by`` is NOT NULL, and a
    None here used to crash every service-token run at audit insert.
    """
    return ctx.caller_email or f"tenant-{getattr(ctx, 'caller_tenant_id', None) or 1}"



def _caller_tenant_id(ctx: MCPContext) -> int:
    """The caller's resolved tenant (PL-17): caller_tenant_id, else install."""
    return getattr(ctx, "caller_tenant_id", None) or 1


def _kb_schedule_run_body(ctx: MCPContext, args: dict) -> dict:
    """Trigger a pipeline run for the target schedule (research D4).

    Owner-scoping was already applied by dispatch (R5 → schedule_not_found).
    The body:
      1. Re-fetches the schedule (the caller may be admin running another
         user's schedule).
      2. If the schedule's source is disabled → ``source_disabled`` (nothing
         to run; no audit row).
      3. ``merged = merge_user_config(config, db, owner, source=...)`` (003).
      4. ``run_pipeline(merged, db, qdrant, embedder,
         source_names=[source], trigger="mcp",
         scheduled_by=caller_email, owner=owner)`` (001 — the SAME pipeline
         every trigger path uses; one-record-not-N holds).
      5. Stamps ``agent_kind`` onto that run's ``per_source_counts`` (D6).
      6. Returns the run record (R2 field names).

    One pipeline-owned ``audit_runs`` row: ``trigger='mcp'``,
    ``scheduled_by=<caller>``, ``status`` = pipeline outcome.
    """
    import json
    from ..ingest.pipeline import run_pipeline
    from ..user_config import merge_user_config

    schedule_id = args["schedule_id"]
    schedule = _fetch_schedule(ctx.db, schedule_id)
    if schedule is None:
        return {
            "ok": False,
            "error": {
                "code": "schedule_not_found",
                "message": f"schedule {schedule_id} not found",
            },
        }

    source = schedule["source"]
    owner = schedule["owner"]

    # Resolve the config and check the source is enabled (fail-fast, mirroring
    # the 002 tick's paused-source guard: nothing to run).
    config = _resolve_mcp_run_config(ctx.db)
    entry = (config.get("sources") or {}).get(source) or {}
    if not entry.get("enabled"):
        return {
            "ok": False,
            "error": {
                "code": "source_disabled",
                "message": (
                    f"source '{source}' is not enabled — re-enable it or "
                    f"point the schedule at an enabled source"
                ),
            },
        }

    qdrant = _resolve_qdrant_factory(config)
    embedder = _resolve_embedder(config)
    merged = merge_user_config(config, ctx.db, owner, source=source)
    _bind_tenant_collection(merged, ctx)

    # 025 T5 (EYWA-110): tenant-scoped graph writes — resolve the
    # caller's tenant channel scope (None = no isolation posture;
    # write stays unscoped).
    channel_scope = _resolve_write_channel_scope(ctx, merged)

    try:
        summary = run_pipeline(
            merged, ctx.db, qdrant, embedder,
            source_names=[source],
            trigger="mcp",
            scheduled_by=_caller_label(ctx),
            owner=owner,
            channel_scope=channel_scope,
            tenant_id=schedule.get("tenant_id") or _caller_tenant_id(ctx),
        )
    except Exception as exc:
        # The pipeline writes its own `failed` audit row on the exception
        # path (start_audit_run up front + finish on except).  Map to the
        # stable error code; the row is audited `failed` with trigger='mcp'.
        return {
            "ok": False,
            "error": {
                "code": "run_failed",
                "message": str(exc),
            },
        }

    # D4/D6: stamp agent_kind onto the run's per_source_counts JSON.
    _stamp_agent_kind(ctx.db, summary.run_id, ctx.agent_kind)

    # A pipeline that ran but came back `failed` (e.g. a source error after
    # the fail-fast prerequisite check) maps to the stable `run_failed` code.
    # The row is already audited `failed` by the pipeline (trigger='mcp').
    if summary.status not in ("ok", "partial"):
        return {
            "ok": False,
            "error": {
                "code": "run_failed",
                "message": (
                    f"pipeline run {summary.run_id} finished with status "
                    f"{summary.status!r}"
                ),
            },
        }

    # Read the final per_source_counts back from the audited row so the
    # response reflects the real counts + the stamped agent_kind.
    row = ctx.db.execute(
        "SELECT per_source_counts FROM audit_runs WHERE run_id=?",
        (summary.run_id,),
    ).fetchone()
    per_source_counts = {}
    if row is not None and row[0]:
        try:
            per_source_counts = json.loads(row[0])
        except (ValueError, TypeError):
            per_source_counts = {}

    return {
        "ok": True,
        "data": {
            "run_id": summary.run_id,
            "status": summary.status,
            "per_source_counts": per_source_counts,
            "agent_kind": ctx.agent_kind,
        },
    }


# ---------------------------------------------------------------------------
# kb_run_history (T021/T022 — R8 access-log, R13 exclusion)
# ---------------------------------------------------------------------------

def _write_history_access_log(db, admin_email: str, target_user: str,
                              agent_kind: str) -> None:
    """Write the R8 access-log row for an admin cross-user history read.

    One read = one ``audit_runs`` row (an access-log event, not a run):
    ``run_id`` = fresh ``uuid.uuid4()``, ``status='ok'``, ``trigger='mcp'``,
    ``scheduled_by=<admin>``, ``per_source_counts`` =
    ``{"mcp_history_query": {"target_user": ..., "agent_kind": ...}}``.
    """
    run_id = str(uuid.uuid4())
    db.execute(
        "INSERT INTO audit_runs (run_id, started_at, completed_at, status, "
        "trigger, scheduled_by, per_source_counts) "
        "VALUES (?, ?, ?, ?, ?, ?, ?)",
        (run_id, _now_iso(), _now_iso(), "ok", "mcp", admin_email,
         json.dumps({"mcp_history_query": {
             "target_user": target_user,
             "agent_kind": agent_kind,
         }})),
    )
    db.commit()


def _now_iso() -> str:
    """Aware-UTC ISO-8601 timestamp, matching 001's ``models._now()``."""
    from datetime import datetime, timezone
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _kb_run_history_body(ctx: MCPContext, args: dict) -> dict:
    """Query audit_runs history (004 contract, tool 6).

    Own scope (``user`` omitted or ``user == caller``): ``list_runs(db,
    user=caller_email)`` filtered by ``source``/``since``/``until``/``limit``,
    R13-excluding any ``mcp_history_query`` row, and **no** audit row.

    Admin cross-user (``user != caller``, ``caller_role='admin'``):
    ``list_runs(db, user=<target>, all_users=True)`` + **one** R8 access-log
    row.  A non-admin cross-user request → ``permission_denied``.
    """
    from ..state.models import list_runs

    target = args.get("user")
    source = args.get("source")
    since = args.get("since")
    until = args.get("until")
    limit = args.get("limit", 100)
    limit = max(0, min(int(limit), 1000))

    cross_user = target is not None and target != ctx.caller_email

    if cross_user:
        # R4/R3: cross-user history requires view_all_history (admin-only).
        try:
            require_capability(
                ctx.caller_role,
                "view_all_history",
                action_label="read another user's run history",
            )
        except RoleDenied as exc:
            return {
                "ok": False,
                "error": {
                    "code": "permission_denied",
                    "message": str(exc),
                },
            }
        # R8: write the one access-log row before returning the data.
        _write_history_access_log(ctx.db, ctx.caller_email, target,
                                  ctx.agent_kind)
        # list_runs(all_users=True) performs its own role gate on the
        # *caller's* email (the admin).  We pass the admin's email so the
        # capability check is done against the actor (the target's role is
        # irrelevant to whether the read is allowed).  The `user=` target is
        # applied by the caller-side filtering below (we query all rows and
        # filter by target's scheduled_by to keep the cross-user scope
        # explicit without relying on a `user` param the query doesn't use).
        rows = list_runs(ctx.db, user=ctx.caller_email, all_users=True)
        # Filter to the target user's runs (the cross-user scope): the target
        # is `scheduled_by` their own runs.  Keep only rows scheduled_by the
        # target.
        rows = [r for r in rows if r[5] == target]
    else:
        rows = list_runs(ctx.db, user=ctx.caller_email)

    # R2 field names on each record.
    records = []
    for row in rows:
        (run_id, started_at, completed_at, status, trigger,
         scheduled_by, per_source_counts_json) = row
        # R13: exclude access-log rows (per_source_counts carries the
        # mcp_history_query key) so they are never mistaken for a run.
        counts = _parse_counts(per_source_counts_json)
        if "mcp_history_query" in counts:
            continue
        if source is not None and source not in counts:
            continue
        if since is not None and (started_at or "") < str(since):
            continue
        if until is not None and (started_at or "") > str(until):
            continue
        records.append({
            "run_id": run_id,
            "started_at": started_at,
            "completed_at": completed_at,
            "status": status,
            "trigger": trigger,
            "scheduled_by": scheduled_by,
            "per_source_counts": counts,
        })

    records = records[:limit]
    return {"ok": True, "data": {"runs": records, "count": len(records)}}


def _parse_counts(per_source_counts_json) -> dict:
    """Parse the audit row's per_source_counts JSON into a dict ({} on
    malformed/absent)."""
    if not per_source_counts_json:
        return {}
    try:
        parsed = json.loads(per_source_counts_json)
    except (ValueError, TypeError):
        return {}
    return parsed if isinstance(parsed, dict) else {}


# ---------------------------------------------------------------------------
# 007 KB tool bodies (007-R1..R4) + shared helpers
# ---------------------------------------------------------------------------

#: The 006 503 remediation hint, verbatim (contracts/web-api.md).  ``kb_search``
#: maps any Qdrant failure (unconfigured / construction / transport) to this
#: string — never a traceback (007-R1d).
_QDRANT_UNAVAILABLE_REMEDIATION = (
    "check qdrant.url (env: KB_QDRANT__URL) points at a live Qdrant "
    "host:port, and that the collection exists")


class QdrantUnavailable(Exception):
    """Raised when the Qdrant client cannot be resolved or the call fails.

    The body maps this to the ``qdrant_unavailable`` error code + the exact
    006 remediation string (007-R1d).
    """


class EmbeddingUnavailable(Exception):
    """Raised when the embedding model cannot be loaded (007-R1e).

    The body maps this to the ``embedding_unavailable`` error code (a code
    distinct from ``qdrant_unavailable``), naming ``embedding.model``.
    """


def _fail_closed() -> dict:
    """The 007-R6e fail-closed guard: config is None → config_not_loaded."""
    return {
        "ok": False,
        "error": {
            "code": "config_not_loaded",
            "message": ("MCPContext.config is None; the transport must "
                        "load config before dispatch"),
        },
    }


# D-007-2: one client per distinct connection-param key, not one client per
# process.  A second MCPContext (or owner) with the same qdrant.url but a
# different qdrant.api_key must not silently share the first client.
_QDRANT_CLIENT_CACHE_KEY = "_qdrant_client_cache"
_qdrant_client_cache_lock = threading.Lock()


def _resolve_qdrant_client(config) -> "QdrantClient":
    """Resolve the Qdrant client from the config layer (006 ``_qdrant_client``
    pattern, web/app.py lines 383–412).

    Reads ``qdrant.url`` / ``qdrant.api_key``.  Unconfigured or a
    construction/transport failure raises :class:`QdrantUnavailable`, which
    the body maps to ``qdrant_unavailable`` + the exact 006 remediation.
    The client is cached on the module so repeated calls don't reconstruct
    it (007-R1: a pooled client, not a per-request client).

    D-007-2: the cache is keyed on the full tuple of config-derived
    connection params the constructor consumes (url + api_key — every knob
    the ``QdrantClient(...)`` call reads from config, so no silent sharing
    across configs that differ in any of them), and the check-then-set is
    guarded by ``_qdrant_client_cache_lock`` (atomic under concurrent first
    calls; the lock is the pooled-embedder pool-style module-global guard).
    """
    # NOTE: the QdrantUnavailable reference in this docstring is defined
    # below the imports (above the body that raises it).
    url = _cfg_get(config, "qdrant.url")
    if not url:
        raise QdrantUnavailable("qdrant.url is not configured")
    key = (url, _cfg_get(config, "qdrant.api_key") or None)
    cache = globals().get(_QDRANT_CLIENT_CACHE_KEY)
    if cache is None:
        cache = {}
        globals()[_QDRANT_CLIENT_CACHE_KEY] = cache
    with _qdrant_client_cache_lock:
        client = cache.get(key)
        if client is None:
            try:
                from qdrant_client import QdrantClient
                client = QdrantClient(url=url, api_key=key[1], timeout=120)
            except Exception:  # construction/transport failure
                # FR-004 secret hygiene: never echo the exception text into
                # the QdrantUnavailable message — a failing constructor can
                # carry the api_key in its error text (e.g. a transport
                # layer that logs the credential it just rejected).
                raise QdrantUnavailable(
                    "Qdrant client construction failed "
                    "(check qdrant.url and qdrant.api_key)")
            cache[key] = client
    return client


def _embed_query(config, text: str):
    """Embed a single query string with the config-pinned model.

    FR-003: when ``embedding.endpoint`` is set, use the endpoint-aware
    embedder (``build_endpoint_embedder`` — remote OpenAI-compatible
    endpoint, no local model load) instead of the local pooled
    ``load_embedder``. This mirrors ``_resolve_embedder`` (line 318):
    the endpoint path is additive and the default local path is
    unchanged when no endpoint is configured.

    Pooled: the heavy ``load_embedder`` model loads **once per process**
    (a lazy module-level cache keyed on model + device), not once per
    request (006's ``_pooled_embedder`` pattern, adapted to a module cache).
    A load failure raises :class:`EmbeddingUnavailable`, which the body maps
    to ``embedding_unavailable`` naming ``embedding.model`` (007-R1e).
    """
    # FR-003: endpoint-aware — if KB_EMBEDDING__ENDPOINT is set, use the
    # remote endpoint embedder (no local model load / no sentence-transformers
    # import). This is the same branch _resolve_embedder takes for the
    # ingest pipeline; the MCP kb_search path was missing it.
    if _cfg_get(config, "embedding.endpoint"):
        from ..ingest.embedding import build_endpoint_embedder

        embed = build_endpoint_embedder(config)
        return embed([text])

    from ..ingest.embedding import DEFAULT_MODEL

    model = _cfg_get(config, "embedding.model") or DEFAULT_MODEL
    device = _cfg_get(config, "embedding.device") or "auto"
    key = (model, device)
    pool = globals().get("_embed_pool")
    if pool is None:
        pool = {}
        globals()["_embed_pool"] = pool
    if key not in pool:
        try:
            from ..ingest.embedding import load_embedder
            pool[key] = load_embedder(model, device)
        except Exception as exc:  # load failure (download / unpinned / etc)
            raise EmbeddingUnavailable(
                f"embedding.model {model!r} failed to load: {exc}") from exc
    return pool[key].encode([text])


def _kb_search_body(ctx: MCPContext, args: dict) -> dict:
    """Owner-scoped Qdrant vector search (007-R1, mirrors 006's
    ``web/app.py::_handle_kb_search``).

    Called only through :func:`dispatch` for ``_TENANT_STORE_TOOLS``,
    so the 026 FR-1 gate has already set ``ctx.tenant_stores`` to the
    caller's ``(qdrant_collection, neo4j_database)`` pair (or
    ``("", "")`` for the install tenant).  The body reads
    ``ctx.tenant_stores[0]`` directly — a direct body call that
    bypasses the gate is a caller bug, not a supported path.

    Order of operations:
      1. Fail-closed guard (config None → ``config_not_loaded``).
      2. Validate ``query`` (blank/missing/non-str →
         ``bad_request "query must be a non-empty string"`` — 006's exact
         400 message, **before** any Qdrant/embedding work).
      3. Clamp ``limit`` (default 5, cap 100; non-int → 5).
      4. ``owner_tag = None`` for service principals
         (``ctx.caller_email is None``); otherwise
         ``owner_tag = owner_tag_for(ctx.caller_email)``.  The
         ``meta.owner_tag`` owner filter is applied only when
         ``owner_tag is not None`` — for a service principal the
         tenant collection boundary (026) is the scoping contract
         (027: no ``"None-ingest"`` dead filter).
      5. ``_resolve_qdrant_client(ctx.config)`` (006 ``_qdrant_client``
         pattern; unconfigured/construction/transport failure →
         ``qdrant_unavailable`` + the exact 006 remediation).
      6. Pooled ``_embed_query(ctx.config, text)`` (the heavy model loads
         once, not per request; load failure → ``embedding_unavailable``
         naming ``embedding.model``).
      7. ``query_points(ctx.tenant_stores[0] or qdrant_collection(ctx.config),
         query=<vec>,
         query_filter=Filter(must=[FieldCondition(key='meta.owner_tag',
         match=MatchValue(value=owner_tag))]) if owner_tag is not None
         else None,
         limit=limit,
         with_payload=True)`` — the 006 filter verbatim, applied only
         for personal callers.
      8. Map rows to ``{score, source_url, text, source, chunk_index}``,
         sort descending by score, return ``{"ok": True, "results": [...],
         "count": N}``.
    """
    if ctx.config is None:
        return _fail_closed()

    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        return {
            "ok": False,
            "error": {
                "code": "bad_request",
                "message": "query must be a non-empty string",
            },
        }

    try:
        limit = int(args.get("limit", 5))
    except (TypeError, ValueError):
        limit = 5
    limit = max(1, min(limit, 100))

    owner_tag = (
        None if ctx.caller_email is None
        else owner_tag_for(ctx.caller_email)
    )

    try:
        client = _resolve_qdrant_client(ctx.config)
    except Exception:
        # Any qdrant-resolution failure (unconfigured URL, transport down,
        # construction error) → the clean qdrant_unavailable hint, never a
        # traceback (007-R1d).
        return {
            "ok": False,
            "error": {
                "code": "qdrant_unavailable",
                "remediation": _QDRANT_UNAVAILABLE_REMEDIATION,
            },
        }

    try:
        embedding = _embed_query(ctx.config, query)
        # _embed_query returns the encode() result.  Handle three shapes:
        #   - numpy array (local load_embedder) → tolist() → [[floats]]
        #   - list-of-lists (batch)            → take [0]
        #   - flat list of floats (endpoint embedder) → use as-is
        if hasattr(embedding, "tolist"):
            vectors = embedding.tolist()
        else:
            vectors = list(embedding)
        if not vectors:
            raise QdrantUnavailable("no embedding produced for the query")
        # If vectors[0] is already a float, we have a flat vector — use it
        # directly instead of indexing into it (the endpoint embedder
        # returns [floats], not [[floats]]).
        if isinstance(vectors[0], (int, float)):
            query_vector = vectors
        else:
            query_vector = vectors[0]
    except EmbeddingUnavailable:
        return {
            "ok": False,
            "error": {
                "code": "embedding_unavailable",
                "remediation": (
                    "check embedding.model / embedding.device point at a "
                    "loadable model (embedding.model failed to load)"
                ),
            },
        }
    except Exception:
        # Any other embedding failure → the same clean code (never a
        # traceback; the distinct code from qdrant_unavailable, 007-R1e).
        return {
            "ok": False,
            "error": {
                "code": "embedding_unavailable",
                "remediation": (
                    "check embedding.model / embedding.device point at a "
                    "loadable model (embedding.model failed to load)"
                ),
            },
        }

    try:
        from qdrant_client.models import FieldCondition, Filter, MatchValue
        # 026 tenant-store binding: the gate (FR-1, _TENANT_STORE_TOOLS)
        # already resolved the caller's stores via resolve_caller_stores
        # and set ctx.tenant_stores = (qdrant_collection, neo4j_database).
        # For the install tenant that pair is ("", "") — fall back to
        # qdrant_collection(ctx.config) to preserve the legacy behavior.
        # For a provisioned tenant it is ("kb-<slug>", "<slug>") — use
        # the tenant collection verbatim.
        coll = ctx.tenant_stores[0] or qdrant_collection(ctx.config)
        results = client.query_points(
            coll,
            query=query_vector,
            query_filter=(
                Filter(must=[FieldCondition(
                    key="meta.owner_tag",
                    match=MatchValue(value=owner_tag))])
                if owner_tag is not None else None
            ),
            limit=limit,
            with_payload=True,
        )
    except Exception:
        # query_points call failure / transport down: the clean
        # qdrant_unavailable hint — never a traceback (007-R1d).
        return {
            "ok": False,
            "error": {
                "code": "qdrant_unavailable",
                "remediation": _QDRANT_UNAVAILABLE_REMEDIATION,
            },
        }

    # The real qdrant-client ``query_points`` returns a ``QueryResponse``
    # (points under ``.points``); test fakes may return a bare list.
    points = results.points if hasattr(results, "points") else results
    payload_rows = [
        {
            "score": r.score,
            "source_url": (r.payload or {}).get("source_url"),
            "text": (r.payload or {}).get("text"),
            "full_content": (r.payload or {}).get("full_content"),
            "content_snippet": (r.payload or {}).get("content_snippet"),
            "source": (r.payload or {}).get("source"),
            "chunk_index": (r.payload or {}).get("chunk_index"),
            "item_id": (r.payload or {}).get("item_id"),
            "id": r.id,
            "images": (r.payload or {}).get("images", []),
        }
        for r in points
    ]
    rows = sorted(payload_rows,
                  key=lambda row: row["score"] or 0.0, reverse=True)
    # 026/Phase-1 hybrid retrieval: BM25 + vector fusion (RRF) + entity/graph
    # hop.  The vector arm is the primary signal; BM25 over the candidate
    # pool (vector hits + graph-expanded siblings) adds the lexical arm;
    # RRF fuses the two ranks.  Rows keep their original ``score`` (the
    # vector score) and gain ``rrf_score`` + ``via``; the list is sorted by
    # ``rrf_score`` descending.  The ``expand`` opt-in attaches sibling
    # ``related`` lists (unchanged) and is also folded into the candidate
    # pool so BM25 can score graph-related content the vector arm missed.
    from ..retrieval import hybrid_search

    graph_siblings = None
    if args.get("expand"):
        rows = _attach_graph_expansion(ctx, rows)
        # Fold the graph-expanded siblings into the candidate pool so the
        # BM25 arm can score them; they carry no vector rank.
        graph_siblings = []
        for row in rows:
            for sib in (row.get("related") or []):
                if isinstance(sib, dict) and sib.get("item_id"):
                    graph_siblings.append({
                        "id": sib.get("item_id"),
                        "item_id": sib.get("item_id"),
                        "score": 0.0,
                        "text": sib.get("content_hash") or "",
                        "source_url": None,
                        "source": None,
                        "chunk_index": None,
                        "full_content": None,
                        "content_snippet": None,
                        "images": [],
                    })
        # De-duplicate siblings by id.
        seen = set()
        deduped = []
        for sib in graph_siblings:
            if sib["id"] in seen:
                continue
            seen.add(sib["id"])
            deduped.append(sib)
        graph_siblings = deduped

    rows = hybrid_search(rows, query, graph_siblings=graph_siblings)
    return {"ok": True, "results": rows, "count": len(rows)}


def _attach_graph_expansion(ctx, rows: list) -> list:
    """Attach graph-relative sibling chunks to search results.

    Only invoked when the caller opts in (``args["expand"]``).  When
    Neo4j is not configured (no ``neo4j.url`` in the config) the
    function returns the rows unchanged — the Qdrant-only path is
    unaffected.  When configured, each hit's ``id`` (the deterministic
    ``point_id``) is used to query the graph for sibling chunks under
    the same channel in the S4 ``:SourceItem`` graph; the results are
    attached as a ``"related"`` list on each row.
    """
    from ..ingest import graph_query
    from ..config.schema import get as cfg_get
    from ..guard import isolation_configured
    url = cfg_get(ctx.config, "neo4j.url")
    if not url:
        return rows  # neo4j not configured — skip graph expansion

    # 025 T5 (EYWA-110): resolve the caller's tenant channel scope at
    # call time. When the install declares an isolation posture, the
    # guard is ALWAYS-ON for tenant traffic: the driver is built with
    # tenant_install=True and every expansion query carries the tenant's
    # resolved scope (Community) or the ?db= pin (Enterprise). A
    # scope-less tenant-scoped query is rejected (ConfigError, fail-fast).
    tenant_id = getattr(ctx, "caller_tenant_id", None) or 1
    tenant_install = False
    channel_scope = None
    if isolation_configured(ctx.config):
        from ..tenant_service import resolve_channel_scope
        channels = list((ctx.config or {}).get("sources", {}).keys())
        if ctx.db is not None:
            channel_scope = resolve_channel_scope(
                ctx.db, tenant_id, ctx.config, channels=channels)
            tenant_install = channel_scope is not None

    try:
        from ..scheduler.loop import build_neo4j_driver
        driver = build_neo4j_driver(ctx.config,
                                    tenant_install=tenant_install)
    except Exception:
        return rows  # driver construction failed — Qdrant-only result

    try:
        for row in rows:
            item_id = (row.get("payload") or {}).get("item_id") or row.get("item_id")
            if not item_id:
                continue
            row["related"] = graph_query.expand_relatives(
                driver, item_id,
                tenant_install=tenant_install,
                config=ctx.config,
                channel_scope=channel_scope)
        return rows
    finally:
        driver.close()


def _kb_chat_body(ctx: MCPContext, args: dict) -> dict:
    """007-R2 + Phase 1 (EYWA-76): kb_chat — grounding via SGLang.

    Steps:
      1. Fail-closed guard (``ctx.config is None`` → ``config_not_loaded``).
      2. Validate ``query`` (blank/missing/non-str → ``bad_request``).
      3. Read ``llm.endpoint`` / ``llm.model``.  If either is unset → the
         501 surface (unchanged from 007): no LLM call, no Qdrant call,
         no embedding call, no network call.
      4. Resolve the caller's tenant stores (the 026 gate already set
         ``ctx.tenant_stores``; the body reads ``ctx.tenant_stores[0]``
         with the empty-string fallback to the install collection).
      5. Retrieve context: vector search on the tenant collection (top-5,
         owner-scoped) — the same path as ``_kb_search_body``.
      6. Build a grounding prompt (system + context + query) and call the
         SGLang OpenAI-compatible ``/chat/completions`` endpoint via
         ``build_llm_client``.
      7. Return ``{"ok": True, "answer": ..., "sources": [...]}``.

    Error mapping:
      - Qdrant unavailable → ``qdrant_unavailable`` (503)
      - Embedding unavailable → ``embedding_unavailable`` (503)
      - LLM endpoint error → ``llm_unavailable`` (503)
    """
    if ctx.config is None:
        return _fail_closed()

    query = args.get("query")
    if not isinstance(query, str) or not query.strip():
        return {
            "ok": False,
            "error": {
                "code": "bad_request",
                "message": "query must be a non-empty string",
            },
        }

    endpoint = _cfg_get(ctx.config, "llm.endpoint")
    model = _cfg_get(ctx.config, "llm.model")
    if not endpoint or not model:
        # Unset — the 007 501 surface (no LLM call, no Qdrant call).
        return {
            "ok": False,
            "error": {
                "code": "not_implemented",
                "remediation": (
                    "set llm.endpoint / llm.model to enable chat "
                    "(007 ships the surface only; follow-up slice fills "
                    "generation)"
                ),
            },
        }

    # Resolve the caller's tenant collection (026 gate set ctx.tenant_stores).
    coll = (ctx.tenant_stores[0] if ctx.tenant_stores else None) or qdrant_collection(ctx.config)

    # Owner scoping (same as _kb_search_body): service principals (email None)
    # get no owner filter; personal callers get the owner_tag filter.
    owner_tag = (
        None if ctx.caller_email is None
        else owner_tag_for(ctx.caller_email)
    )

    # Resolve the Qdrant client.
    try:
        client = _resolve_qdrant_client(ctx.config)
    except Exception:
        return {
            "ok": False,
            "error": {
                "code": "qdrant_unavailable",
                "remediation": _QDRANT_UNAVAILABLE_REMEDIATION,
            },
        }

    # Embed the query.
    try:
        embedding = _embed_query(ctx.config, query)
        if hasattr(embedding, "tolist"):
            vectors = embedding.tolist()
        else:
            vectors = list(embedding)
        if not vectors:
            raise EmbeddingUnavailable("no embedding produced for the query")
        if isinstance(vectors[0], (int, float)):
            query_vector = vectors
        else:
            query_vector = vectors[0]
    except EmbeddingUnavailable:
        return {
            "ok": False,
            "error": {
                "code": "embedding_unavailable",
                "remediation": (
                    "check embedding.model / embedding.device point at a "
                    "loadable model (embedding.model failed to load)"
                ),
            },
        }
    except Exception:
        return {
            "ok": False,
            "error": {
                "code": "embedding_unavailable",
                "remediation": (
                    "check embedding.model / embedding.device point at a "
                    "loadable model (embedding.model failed to load)"
                ),
            },
        }

    # Retrieve context (top-5, owner-scoped).
    try:
        from qdrant_client.models import FieldCondition, Filter, MatchValue
        results = client.query_points(
            coll,
            query=query_vector,
            query_filter=(
                Filter(must=[FieldCondition(
                    key="meta.owner_tag",
                    match=MatchValue(value=owner_tag))])
                if owner_tag is not None else None
            ),
            limit=5,
            with_payload=True,
        )
    except Exception:
        return {
            "ok": False,
            "error": {
                "code": "qdrant_unavailable",
                "remediation": _QDRANT_UNAVAILABLE_REMEDIATION,
            },
        }

    points = results.points if hasattr(results, "points") else results
    sources = []
    context_lines = []
    for r in points:
        payload = r.payload or {}
        text = payload.get("text") or payload.get("full_content") or ""
        if not text:
            continue
        sources.append({
            "score": r.score,
            "source_url": payload.get("source_url"),
            "source": payload.get("source"),
            "text": text,
        })
        context_lines.append(f"[{len(context_lines) + 1}] {text}")

    if not context_lines:
        context_lines = ["(no relevant context found)"]

    prompt = (
        "You are a knowledge assistant. Answer the user's question using "
        "ONLY the context below. If the context does not contain the answer, "
        "say so explicitly. Do not invent facts.\n\n"
        "Context:\n" + "\n\n".join(context_lines) +
        "\n\nQuestion: " + query
    )

    # Call the SGLang endpoint.
    try:
        from ..ingest.llm import build_llm_client, LLMClientError
        llm = build_llm_client(ctx.config)
        answer = llm.complete(prompt)
    except Exception as exc:
        return {
            "ok": False,
            "error": {
                "code": "llm_unavailable",
                "remediation": (
                    "check llm.endpoint / llm.model / llm.api_key "
                    f"({type(exc).__name__})"
                ),
            },
        }

    return {"ok": True, "answer": answer, "sources": sources}


def _kb_ingest_body(ctx: MCPContext, args: dict) -> dict:
    """Trigger a pipeline run for the caller (007-R3).

    Mirrors 006's ``web/app.py::_handle_ingest_run`` order — the 007 plan
    "kb_ingest body":

    1. Fail-closed guard (``ctx.config is None`` → ``config_not_loaded``;
       no other work).
    2. Capability gate FIRST: ``require_capability(ctx.caller_role,
       "trigger_run", "trigger a run")`` — the body's own gate, mirroring
       the ``dispatch()`` gate but at the body level so the body's tests
       can assert it in isolation.  Refusal → ``permission_denied``
       naming ``trigger_run`` (the RoleDenied message includes the
       capability id); NO ``run_pipeline`` call, NO audit row.
    3. Source validation (exact 006 messages, all ``bad_request``,
       zero pipeline calls):
         * ``source`` missing / ``"all"`` with no enabled sources →
           ``"no sources enabled"``.
         * ``source = <name>`` unknown → ``"unknown source '<name>'"``.
         * ``source = <name>`` not in ``BUILTIN_SOURCES`` →
           ``"unknown source '<name>'"``.
         * ``source = <name>`` in ``BUILTIN_SOURCES`` but disabled →
           ``"source '<name>' is not enabled"``.
       The caller's enabled-source set comes from
       ``ctx.config.get("sources", {})`` — the 006 web reads the same
       nested dict (built-in source names are known from
       ``schema.BUILTIN_SOURCES``; custom names are looked up in the
       ``sources`` dict, mirroring 006's two-branch source validation).
    4. ``merged_cfg`` = schema defaults merged over ``ctx.config``
       (006's ``_merge_defaults`` equivalent: nested dict from the flat
       dotted-key DEFAULTS, caller wins).
    5. Resolve the qdrant factory + embedder via Phase-3 helpers
       (``_resolve_qdrant_factory`` / ``_resolve_embedder`` — the same
       lazy, monkeypatchable helpers the 004 ``kb_schedule_run`` body
       uses).
    6. ``run_pipeline(merged_cfg, ctx.db, qdrant_factory, embedder,
       source_names=..., trigger="mcp", scheduled_by=caller_email,
       owner=caller_email)`` — resolved at call time via the module
       attribute (the 006 ``_pipeline_mod.run_pipeline`` monkeypatch
       seam).  **NO ``agent_kind`` kwarg** (run_pipeline's signature
       has no ``agent_kind`` parameter, ingest/pipeline.py:105).
       ``neo4j`` is left at its default (Qdrant-only).
    7. Post-call: ``_stamp_agent_kind(ctx.db, summary.run_id,
       ctx.agent_kind)`` — the 004 D6 pattern, mirroring
       ``_kb_schedule_run_body`` step 5.  This is how ``agent_kind`` is
       recorded on the audit row (007-R3d/BR-11.5.3); the pipeline
       itself does NOT write it.
    8. Error mapping:
         * ``PrerequisiteError`` (``exc.source`` + ``exc.missing``) →
           ``prerequisite_missing`` with the message
           ``"source '<name>': missing prerequisite(s): <missing>"``.
           The pipeline writes its own ``failed`` audit row; the body
           writes NO second row.
         * ``UnknownSourceError`` (``exc.args[0]`` = source name) →
           ``bad_request`` with ``"unknown source '<name>'"``.
         * Other exceptions → ``run_failed`` with ``str(exc)``; the
           pipeline writes its own ``failed`` audit row.
    9. Success → ``{"ok": True, "run_id", "status", "counts", "points"}``
       — the 006 web result shape.
    """
    from ..config.schema import BUILTIN_SOURCES
    from ..ingest import pipeline as _pipeline_mod
    from ..sources import UnknownSourceError

    # 1. Fail-closed guard (006 _fail_closed).
    if ctx.config is None:
        return _fail_closed()

    # 2. Capability gate FIRST — the body's own gate, mirroring the
    #    dispatch() gate but at the body level.  Refusal →
    #    permission_denied naming trigger_run; NO run_pipeline call,
    #    NO audit row (007-R3b).
    try:
        require_capability(
            ctx.caller_role, "trigger_run", "trigger a run")
    except RoleDenied as exc:
        return {
            "ok": False,
            "error": {
                "code": "permission_denied",
                "message": str(exc),
            },
        }

    # 3. Source validation (exact 006 messages, all bad_request).
    sources_cfg = (ctx.config or {}).get("sources") or {}
    enabled = [
        name for name, entry in sources_cfg.items()
        if isinstance(entry, dict) and entry.get("enabled")
    ]
    source = args.get("source")
    if source in (None, "", "all"):
        if not enabled:
            return {
                "ok": False,
                "error": {
                    "code": "bad_request",
                    "message": "no sources enabled",
                },
            }
        source_names = enabled
    else:
        # A specific source name.  Unknown / disabled → bad_request with
        # the exact 006 message.
        if source not in BUILTIN_SOURCES and source not in sources_cfg:
            return {
                "ok": False,
                "error": {
                    "code": "bad_request",
                    "message": f"unknown source '{source}'",
                },
            }
        entry = sources_cfg.get(source)
        if not (isinstance(entry, dict) and entry.get("enabled")):
            return {
                "ok": False,
                "error": {
                    "code": "bad_request",
                    "message": f"source '{source}' is not enabled",
                },
            }
        source_names = [source]

    # 4. merged_cfg = schema defaults merged over ctx.config (006
    #    _merge_defaults equivalent, D-007-3 fix): the nested dict
    #    built from the flat dotted-key DEFAULTS, with the caller's
    #    config deep-merged on top (caller wins per key; sibling
    #    defaults under a partially-overridden subtree are preserved
    #    — the pre-fix flat dotted-key overlay dropped them).
    merged_cfg = _deep_merge(
        _defaults_as_nested(_pipeline_mod_run_defaults()),
        ctx.config or {},
    )

    # 5. Resolve the qdrant factory + embedder (the same lazy,
    #    monkeypatchable helpers the 004 kb_schedule_run body uses).
    # 026 tenant-store binding: route the pipeline's Qdrant writes to
    # the caller's tenant collection (the install tenant carries ""
    # and keeps the cfg default).
    _bind_tenant_collection(merged_cfg, ctx)
    qdrant_factory = _resolve_qdrant_factory(
        merged_cfg, ctx.tenant_stores[0])
    embedder = _resolve_embedder(merged_cfg)

    # 6. run_pipeline hand-off — resolved at call time via the
    #    dispatch module attribute (the 006 _pipeline_mod.run_pipeline
    #    monkeypatch seam — the test monkeypatches dispatch.run_pipeline,
    #    which is what the body reads).  NO agent_kind kwarg
    #    (run_pipeline's signature has none, ingest/pipeline.py:105).
    #    S4 alignment (task 3.3): the Neo4j driver is resolved from
    #    the config and passed as ``neo4j=`` so that every ingest
    #    surface writes the graph, not just CLI/schedule.  When
    #    unconfigured or unconstructable, the resolver returns None
    #    and the run proceeds Qdrant-only (logged, not fatal).
    neo4j_driver = _resolve_neo4j_driver(merged_cfg)
    # 025 T5 (EYWA-110): tenant-scoped graph writes — the resolved
    # per-tenant channel scope rejects an out-of-scope channel (None =
    # no isolation posture configured; write stays unscoped).
    channel_scope = _resolve_write_channel_scope(ctx, merged_cfg)
    run_pipeline = globals().get("run_pipeline", _pipeline_mod.run_pipeline)
    try:
        summary = run_pipeline(
            merged_cfg, ctx.db, qdrant_factory, embedder, neo4j_driver,
            source_names=source_names,
            trigger="mcp",
            scheduled_by=_caller_label(ctx),
            owner=_caller_label(ctx),
            channel_scope=channel_scope,
            tenant_id=_caller_tenant_id(ctx),
        )
    except _pipeline_mod.PrerequisiteError as exc:
        # The pipeline writes its own `failed` audit row on the
        # exception path (start_audit_run up front + finish on except).
        # Map to the stable code; the row is audited `failed` with
        # trigger='mcp'.  The body writes NO second row.
        return {
            "ok": False,
            "error": {
                "code": "prerequisite_missing",
                "message": (
                    f"source '{exc.source}': missing prerequisite(s): "
                    f"{'; '.join(exc.missing)}"
                ),
            },
        }
    except UnknownSourceError as exc:
        # 006 web pattern: the source name is exc.args[0] (KeyError
        # subclass, the 001 pipeline raises with the source name as the
        # single arg).
        name = exc.args[0] if exc.args else str(exc)
        return {
            "ok": False,
            "error": {
                "code": "bad_request",
                "message": f"unknown source '{name}'",
            },
        }
    except Exception as exc:
        # The pipeline writes its own `failed` audit row on the
        # exception path.  Map to the stable run_failed code; the
        # row is audited `failed` with trigger='mcp'.  The body
        # writes NO second row.
        return {
            "ok": False,
            "error": {
                "code": "run_failed",
                "message": str(exc),
            },
        }

    # 7. Post-call: stamp agent_kind on the audit row's
    #    per_source_counts JSON (004 D6 pattern, mirror
    #    _kb_schedule_run_body step 5).  This is how agent_kind is
    #    recorded (007-R3d/BR-11.5.3); the pipeline does NOT write it.
    _stamp_agent_kind(ctx.db, summary.run_id, ctx.agent_kind)

    # 8/9. Success — the 006 web result shape.
    return {
        "ok": True,
        "run_id": summary.run_id,
        "status": summary.status,
        "counts": summary.counts,
        "points": summary.points,
    }


def _kb_ingest_folder_body(ctx: MCPContext, args: dict) -> dict:
    """Trigger a one-shot pipeline run over a caller-supplied folder
    (feature 016 — dynamic folder ingestion).

    The folder path arrives in the tool args, NOT in config (FR-6):
    the body builds a one-shot ``OneShotFolderSource`` instance and
    injects it into ``run_pipeline`` via the 016 ``injected_sources``
    seam (call-time config; no config entry is created or mutated).

    Steps (mirroring ``_kb_ingest_body`` where the shapes match):
      1. Fail-closed guard (``config_not_loaded`` when config is None).
      2. Capability gate FIRST — ``require_capability(caller_role,
         "trigger_run", ...)``; refusal → ``permission_denied``, no
         pipeline call, no audit row (reader role, 016 FR-2).
      3. Path validation: exists / is a directory / is readable.
         Error codes echo only the caller-supplied ``path`` value
         (NFR-13 — never an absolute host path beyond it).
      4. Merged config + resolved qdrant factory / embedder / Neo4j
         driver (same lazy, monkeypatchable helpers as ``kb_ingest``).
      5. One-shot source built with the args' ``source_name``
         (default ``"folder"``) and ``recursive`` (default true),
         passed to ``run_pipeline`` as
         ``injected_sources={source_name: source}`` with
         ``source_names=[source_name]`` — the pipeline resolves that
         name from the injection mapping first, so no config entry
         is required (FR-3/FR-4: since=None dedup via content-hash
         still applies; re-ingesting the same folder writes 0 new
         points).
      6. On ``PrerequisiteError`` → ``prerequisite_missing``; on a
         pipeline exception → ``run_failed``.
      7. Stamps ``agent_kind`` on the audit row (004 D6 pattern),
         then returns the 006-web result shape
         ``{"ok": True, "run_id", "status", "counts", "points"}``.
    """
    from pathlib import Path

    from ..ingest.onshot import OneShotFolderSource

    # 1. Fail-closed guard (006 _fail_closed).
    if ctx.config is None:
        return _fail_closed()

    # 2. Capability gate FIRST (the body's own gate, mirroring
    #    _kb_ingest_body): reader role -> permission_denied, NO
    #    pipeline call, NO audit row.
    try:
        require_capability(
            ctx.caller_role, "trigger_run", "trigger a run")
    except RoleDenied as exc:
        return {
            "ok": False,
            "error": {
                "code": "permission_denied",
                "message": str(exc),
            },
        }

    # 3. Path validation — echo only the caller-supplied value
    #    (NFR-13).  All three failure codes are bad_request-level,
    #    not audit-worthy: no run started, no audit row.
    path_raw = args.get("path")
    if not isinstance(path_raw, str) or not path_raw:
        return {
            "ok": False,
            "error": {
                "code": "bad_request",
                "message": "argument 'path' must be a non-empty string",
            },
        }
    path = Path(path_raw)
    if not path.exists():
        return {
            "ok": False,
            "error": {
                "code": "path_not_found",
                "message": f"path not found: {path_raw}",
            },
        }
    if not path.is_dir():
        return {
            "ok": False,
            "error": {
                "code": "not_a_directory",
                "message": f"not a directory: {path_raw}",
            },
        }
    if not os.access(path, os.R_OK):
        return {
            "ok": False,
            "error": {
                "code": "path_not_readable",
                "message": f"path not readable: {path_raw}",
            },
        }

    source_name = args.get("source_name") or "folder"
    recursive = bool(args.get("recursive", True))

    # 4. merged_cfg = schema defaults merged over ctx.config (same
    #    _merge_defaults equivalent as _kb_ingest_body: nested
    #    dict from the flat dotted-key DEFAULTS, caller wins).
    merged_cfg = _deep_merge(
        _defaults_as_nested(_pipeline_mod_run_defaults()),
        ctx.config or {},
    )

    # 5. Resolve the qdrant factory + embedder + Neo4j driver (the
    #    same lazy, monkeypatchable helpers the 004/006 bodies use).
    # 026 tenant-store binding: route the pipeline's Qdrant writes to
    # the caller's tenant collection (the install tenant carries ""
    # and keeps the cfg default).
    _bind_tenant_collection(merged_cfg, ctx)
    qdrant_factory = _resolve_qdrant_factory(
        merged_cfg, ctx.tenant_stores[0])
    embedder = _resolve_embedder(merged_cfg)
    neo4j_driver = _resolve_neo4j_driver(merged_cfg)

    # 6. One-shot source + run_pipeline hand-off.  The body reads
    #    the module attribute at call time (the 006 monkeypatch
    #    seam — tests patch dispatch.run_pipeline).  The
    #    OneShotFolderSource is injected under source_name: the
    #    pipeline resolves that name from the injection mapping
    #    before falling back to the config registry (feature 016
    #    seam, FR-3/FR-4).
    source = OneShotFolderSource(
        Path(path_raw), source_name=source_name, recursive=recursive,
    )
    # The body reads the module attribute at call time (the 006
    # monkeypatch seam — tests patch dispatch.run_pipeline).
    try:
        # 025 T5 (EYWA-110): tenant-scoped graph writes (see
        # _resolve_write_channel_scope).  The one-shot source_name is
        # not a config source — offer it as an extra channel so a
        # tenant glob (e.g. "keyva*") can admit it.
        channel_scope = _resolve_write_channel_scope(
            ctx, merged_cfg, extra_channels=[source_name])
        summary = run_pipeline(
            merged_cfg, ctx.db, qdrant_factory, embedder, neo4j_driver,
            source_names=[source_name],
            trigger="mcp",
            scheduled_by=_caller_label(ctx),
            owner=_caller_label(ctx),
            injected_sources={source_name: source},
            channel_scope=channel_scope,
            tenant_id=_caller_tenant_id(ctx),
        )
    except PrerequisiteError as exc:
        # The pipeline writes its own `failed` audit row on the
        # exception path; map to the stable code.  No second row.
        return {
            "ok": False,
            "error": {
                "code": "prerequisite_missing",
                "message": (
                    f"source '{exc.source}': missing prerequisite(s): "
                    f"{'; '.join(exc.missing)}"
                ),
            },
        }
    except Exception as exc:
        # The pipeline writes its own `failed` audit row on the
        # exception path.  Map to the stable run_failed code.
        return {
            "ok": False,
            "error": {
                "code": "run_failed",
                "message": str(exc),
            },
        }

    # 7. Post-call: stamp agent_kind on the audit row's
    #    per_source_counts JSON (004 D6 pattern, mirror
    #    _kb_ingest_body step 7).
    _stamp_agent_kind(ctx.db, summary.run_id, ctx.agent_kind)

    # 8. Success — the 006-web result shape.
    return {
        "ok": True,
        "run_id": summary.run_id,
        "status": summary.status,
        "counts": summary.counts,
        "points": summary.points,
    }


def _pipeline_mod_run_defaults() -> dict:
    """The flat dotted-key DEFAULTS from ``config.schema``.

    The 006 web's ``_merge_defaults`` builds a nested dict from this
    flat mapping.  This helper returns the flat mapping so the body can
    apply the same "caller wins" overlay without duplicating the
    DEFAULTS table.
    """
    from ..config.schema import DEFAULTS
    return dict(DEFAULTS)


def _defaults_as_nested(flat_defaults: dict) -> dict:
    """Expand a flat dotted-key mapping into a nested dict (006
    ``web/app.py::_merge_defaults`` expansion step, duplicated here —
    ``digital_twins/web/`` is a separate distribution layer and must
    not be imported from ``mcp/``).

    ``"chunking.max_chars": 800`` becomes ``{"chunking":
    {"max_chars": 800}}``.  ``None`` values are kept verbatim (the
    schema's "optional / unset" sentinel).  Returns a new dict tree.
    """
    nested: dict = {}
    for dotted_key, value in flat_defaults.items():
        parts = dotted_key.split(".")
        node = nested
        for part in parts[:-1]:
            if part not in node or not isinstance(node[part], dict):
                node[part] = {}
            node = node[part]
        node[parts[-1]] = value
    return nested


def _deep_merge(base: dict, override: dict) -> dict:
    """Recursive dict merge (006 ``web/app.py::_merge_defaults``
    overlay step, duplicated here): ``override`` wins per key; nested
    dicts merge recursively; any non-dict value (including ``None``)
    replaces the base value wholesale.

    Neither input is mutated — a new dict tree is built, so the
    schema defaults and the caller's config are both left untouched.
    (006's overlay is one level deep; this recurses, which matches
    006 for the schema's two-level DEFAULTS and mirrors 006's stated
    semantics — no other 006 subtlety, e.g. no None-skipping.)
    """
    merged: dict = dict(base)
    for key, value in override.items():
        if isinstance(value, dict) and isinstance(merged.get(key), dict):
            merged[key] = _deep_merge(merged[key], value)
        else:
            merged[key] = value
    return merged


def _kb_health_body(ctx: MCPContext, args: dict) -> dict:
    """Run the package's health checks (007-R4, mirrors 006's
    ``_handle_health``).

    Steps (007 plan "kb_health body"):

    1. Fail-closed guard (``ctx.config is None`` → ``config_not_loaded``;
       no other work).
    2. ``checks = _health_mod.run_health_checks(ctx.config)`` — the
       module-attribute seam (006's ``_health_mod`` pattern): the test
       monkeypatches ``digital_twins.health.run_health_checks`` so the
       body's read of ``_health_mod.run_health_checks`` sees the fake.
       No other I/O: no qdrant / embedding / network call (the
       function does all the I/O internally; the body just maps the
       results).
    3. Map each ``HealthResult`` to ``{endpoint, ok, detail,
       remediation}`` → ``{"ok": True, "checks": [...]}`` — field
       shape and order preserved (007-R4a).
    """
    # 1. Fail-closed guard (006 _fail_closed).
    if ctx.config is None:
        return _fail_closed()

    # 2. The module-attribute seam — the test monkeypatches
    #    digital_twins.health.run_health_checks so this read sees the
    #    fake.  No other I/O: no qdrant / embedding / network call
    #    (run_health_checks does all the I/O internally; the body just
    #    maps the results).
    from .. import health as _health_mod
    checks = _health_mod.run_health_checks(ctx.config)

    # 3. Map each HealthResult to the wire shape.
    return {
        "ok": True,
        "checks": [
            {
                "endpoint": r.endpoint,
                "ok": r.ok,
                "detail": r.detail,
                "remediation": r.remediation,
            }
            for r in checks
        ],
    }


def _kb_extraction_heal_body(ctx: MCPContext, args: dict) -> dict:
    """Targeted heal of failed graph extractions (019b, issue 6).

    Re-extracts only the items whose latest ``audit_items`` row is
    ``failed`` — no full re-walk (FR-3).  Steps mirror
    ``_kb_ingest_body`` where the shapes match:

    1. Fail-closed guard (``ctx.config is None`` -> ``config_not_loaded``).
    2. Capability gate FIRST: ``require_capability(ctx.caller_role,
       "trigger_run", ...)`` — the body's own gate (reader role ->
       ``permission_denied``); no heal work on refusal.
    3. Merged config + resolved Qdrant client + Neo4j driver (same lazy,
       monkeypatchable helpers as ``kb_ingest``).  Neo4j absent ->
       no-op result (heal is a graph-only operation).
    4. ``pipeline.heal_extraction(merged_cfg, ctx.db, qdrant, neo4j,
       run_id)`` under a fresh ``heal-<uuid>`` run id (FR-4: no new
       knobs, no DDL — audit rows land in the existing ledger).
    5. Errors -> ``run_failed``; success ->
       ``{"ok": True, "healed", "failed", "skipped", "run_id"}``.
    """
    import uuid

    from ..ingest import pipeline as _pipeline_mod

    # 1. Fail-closed guard.
    if ctx.config is None:
        return _fail_closed()

    # 2. Capability gate FIRST (the body's own gate; reader refusal ->
    #    permission_denied, no heal work).
    try:
        require_capability(
            ctx.caller_role, "trigger_run", "trigger a run")
    except RoleDenied as exc:
        return {
            "ok": False,
            "error": {"code": "permission_denied", "message": str(exc)},
        }

    # 3. Merged config + lazy resolvers (same helpers as kb_ingest).
    merged_cfg = _deep_merge(
        _defaults_as_nested(_pipeline_mod_run_defaults()),
        ctx.config or {},
    )
    # 026 tenant-store binding: heal is graph-only but the factory
    # must still target the tenant collection so per-tenant heal
    # converges the right store.
    qdrant_factory = _resolve_qdrant_factory(
        merged_cfg, ctx.tenant_stores[0])
    neo4j_driver = _resolve_neo4j_driver(merged_cfg)
    if neo4j_driver is None:
        # Heal is a graph-only operation: with no Neo4j driver there
        # is nothing to converge.  No-op result, not an error.
        return {
            "ok": True,
            "healed": 0,
            "failed": 0,
            "skipped": [],
            "run_id": None,
        }

    # 4. Run the targeted heal under a fresh run id.
    run_id = "heal-" + str(uuid.uuid4())
    try:
        qdrant = qdrant_factory()
        result = _pipeline_mod.heal_extraction(
            merged_cfg, ctx.db, qdrant, neo4j_driver, run_id,
            tenant_id=_caller_tenant_id(ctx))
    except Exception as exc:
        return {
            "ok": False,
            "error": {"code": "run_failed", "message": str(exc)},
        }

    # 5. Success — the FR-3 result shape.
    return {
        "ok": True,
        "healed": result["healed"],
        "failed": result["failed"],
        "skipped": result["skipped"],
        "run_id": run_id,
    }


def _research_run_body(ctx: MCPContext, args: dict) -> dict:
    """Run a deep-research topic (028): web search -> LLM synthesis.

    Mirrors ``_kb_ingest_body``'s order where the shapes match:

    1. Fail-closed guard (``ctx.config is None`` -> ``config_not_loaded``).
    2. Capability gate FIRST: ``require_capability(ctx.caller_role,
       "trigger_run", "trigger a run")`` — the body's own gate; refusal
       -> ``permission_denied`` (no research work on refusal).
    3. ``topic`` validation: missing / non-string / blank ->
       ``bad_request`` with ``"topic is required"`` (zero pipeline calls).
    4. ``merged_cfg`` = schema defaults merged over ``ctx.config``
       (the ``_deep_merge(_defaults_as_nested(...), cfg)`` equivalent).
       The research knobs (``research.web_provider`` + the credential
       knobs) live in the same config tree, so the merged config is what
       ``run_research`` reads to pick the provider.
    5. ``run_research(merged_cfg, ctx.db, topic, max_results, ingest)``
       — resolved at call time via ``_research_mod.run_research`` (the
       test monkeypatch seam).  The research pipeline persists its own
       ``research_runs`` row; the body writes NO second row.
    6. Result mapping (the pipeline returns a dict, not a summary):
          * ``status == "success"`` ->
            ``{"ok": True, "run_id", "topic", "provider", "answer",
            "ingested_point_ids"}``.
          * ``status == "disabled"`` -> ``{"ok": False,
            "error": "research_disabled"}`` (the provider knob is set to
            ``disabled``).
          * ``status == "failure"`` with a ``provider_unconfigured:``
            prefix in ``error`` -> ``{"ok": False,
            "error": "provider_unconfigured"}`` (spec-mandated shape —
            the selected provider has no resolvable credentials).
          * other ``status == "failure"`` -> ``{"ok": False,
            "error": "run_failed"}`` with the raw error in ``message``.
    """
    from ..research import pipeline as _research_mod

    # 1. Fail-closed guard.
    if ctx.config is None:
        return _fail_closed()

    # 2. Capability gate FIRST (the body's own gate; reader refusal ->
    #    permission_denied, no research work).
    try:
        require_capability(
            ctx.caller_role, "trigger_run", "trigger a run")
    except RoleDenied as exc:
        return {
            "ok": False,
            "error": {"code": "permission_denied", "message": str(exc)},
        }

    # 3. Topic validation (bad_request; zero pipeline calls).
    topic = args.get("topic")
    if not isinstance(topic, str) or not topic.strip():
        return {
            "ok": False,
            "error": {"code": "bad_request", "message": "topic is required"},
        }

    # Clamp max_results to a sane range (the pipeline defaults to 5).
    try:
        max_results = int(args.get("max_results", 5))
    except (TypeError, ValueError):
        max_results = 5
    max_results = max(1, min(max_results, 20))

    ingest = bool(args.get("ingest", False))

    # 4. Merged config = schema defaults merged over ctx.config.
    #    The research knobs live in the same config tree; run_research
    #    reads them directly from the merged dict.
    merged_cfg = _deep_merge(
        _defaults_as_nested(_pipeline_mod_run_defaults()),
        ctx.config or {},
    )

    # 5. Run the research pipeline — resolved at call time via the
    #    module attribute (the test monkeypatch seam).  The pipeline
    #    persists its own research_runs row on every branch.
    try:
        result = _research_mod.run_research(
            merged_cfg, ctx.db,
            topic=topic,
            max_results=max_results,
            ingest=ingest,
        )
    except Exception as exc:
        # An unexpected exception escaping the pipeline (it normally
        # catches its own provider/LLM errors) -> run_failed.
        return {
            "ok": False,
            "error": {"code": "run_failed", "message": str(exc)},
        }

    # 6. Result mapping.
    status = result.get("status")
    if status == "success":
        return {
            "ok": True,
            "run_id": result.get("run_id"),
            "topic": result.get("topic"),
            "provider": result.get("provider"),
            "answer": result.get("answer", ""),
            "ingested_point_ids": result.get("ingested_point_ids", []),
        }
    if status == "disabled":
        return {
            "ok": False,
            "error": "research_disabled",
            "message": result.get("error", ""),
        }
    # status == "failure" (or an unexpected status value).
    error_text = result.get("error") or ""
    if "provider_unconfigured" in error_text:
        # Spec-mandated shape: the selected provider has no resolvable
        # credentials (neither knob nor env-var fallback).
        return {
            "ok": False,
            "error": "provider_unconfigured",
        }
    return {
        "ok": False,
        "error": "run_failed",
        "message": error_text,
    }


TOOL_BODIES: dict[str, Callable[..., dict]] = {

    "kb_schedule_list": _kb_schedule_list_body,
    "kb_schedule_create": _kb_schedule_create_body,
    "kb_schedule_update": _kb_schedule_update_body,
    "kb_schedule_delete": _kb_schedule_delete_body,
    "kb_schedule_run": _kb_schedule_run_body,
    "kb_run_history": _kb_run_history_body,
    # 007 KB tool bodies (the BR-10 stubs are being replaced one by one)
    "kb_search": _kb_search_body,
    "kb_chat": _kb_chat_body,
    "kb_ingest": _kb_ingest_body,
    "kb_health": _kb_health_body,
    # 016 KB tool bodies
    "kb_ingest_folder": _kb_ingest_folder_body,
    "kb_extraction_heal": _kb_extraction_heal_body,
    # 028 deep research (web search -> LLM synthesis)
    "research_run": _research_run_body,
}


# ---------------------------------------------------------------------------
# dispatch
# ---------------------------------------------------------------------------

def dispatch(ctx: MCPContext, tool_name: str, args: dict) -> dict:
    """Execute an MCP tool call, binding log context for the call (PL-11)."""
    from ..log_setup import bind_log_context, clear_log_context
    bind_log_context(
        tenant_id=getattr(ctx, "caller_tenant_id", None),
        caller=ctx.caller_email,
        request_id=getattr(ctx, "request_id", None),
        db=getattr(ctx, "db", None))
    try:
        return _dispatch_impl(ctx, tool_name, args)
    finally:
        clear_log_context()


def _dispatch_impl(ctx: MCPContext, tool_name: str, args: dict) -> dict:
    """Execute an MCP tool call.

    Parameters
    ----------
    ctx:
        The authenticated caller context (db, caller_email, caller_role,
        agent_kind).
    tool_name:
        The tool to call (one of the tools in the registry).
    args:
        The tool's argument dict (as passed by the MCP client).

    Returns
    -------
    dict
        The tool's result.  On success: ``{"ok": True, ...}``.
        On denial: ``{"ok": False, "error": {"code": ..., "message": ...}}``.

    Order of operations (R4/R5/R9):
        1. Role-gate: ``require_capability`` (``permission_denied`` on
           denial).
        2. Owner-scope: ``can_access_schedule`` for schedule-targeting
           tools (``schedule_not_found`` on denial).
        3. Run the tool body.
        4. Return the result.
    """
    # Unknown tool → internal_error (not in the capability map, not a
    # BR-10 stub).
    if tool_name not in TOOL_CAPABILITIES and tool_name not in TOOL_BODIES:
        return {
            "ok": False,
            "error": {
                "code": "internal_error",
                "message": f"unknown tool: {tool_name}",
            },
        }

    # --- 1. Role-gate (R4) ------------------------------------------------
    if tool_name in TOOL_CAPABILITIES:
        capability = TOOL_CAPABILITIES[tool_name]
        try:
            require_capability(
                ctx.caller_role,
                capability,
                action_label=f"call {tool_name}",
            )
        except RoleDenied as exc:
            return {
                "ok": False,
                "error": {
                    "code": "permission_denied",
                    "message": str(exc),
                },
            }

    # --- 1b. Tenant store-resolution gate (025-MCP) -----------------------
    # 025: the KB tools touch tenant-owned stores (the caller's own Qdrant
    # collection + Neo4j database), not the config-keyed shared pair.
    # resolve_caller_stores binds ctx.caller_tenant_id (None → install
    # tenant 1) to its (qdrant_collection, neo4j_database) pair.  Failure
    # codes are stable + transport-shaped (never a traceback out of the
    # body):
    #   - QdrantUnavailable (ctx.db is None) → qdrant_unavailable (503)
    #   - UnknownTenant (deleted / no such binding) → tenant_unknown (404)
    #   - SuspendedTenant → tenant_suspended (403)
    if tool_name in _TENANT_STORE_TOOLS:
        try:
            ctx.tenant_stores = resolve_caller_stores(ctx)
        except QdrantUnavailable as exc:
            return {
                "ok": False,
                "error": {"code": "qdrant_unavailable", "message": str(exc)},
            }
        except UnknownTenant as exc:
            return {
                "ok": False,
                "error": {"code": "tenant_unknown", "message": str(exc)},
            }
        except SuspendedTenant as exc:
            return {
                "ok": False,
                "error": {"code": "tenant_suspended", "message": str(exc)},
            }

    # --- 2. Owner-scope (R5) for schedule-targeting tools -----------------
    if tool_name in _SCHEDULE_TARGETING:
        schedule_id = args.get("schedule_id")
        if schedule_id is not None:
            row = _fetch_schedule(ctx.db, schedule_id)
            if row is None:
                return {
                    "ok": False,
                    "error": {
                        "code": "schedule_not_found",
                        "message": f"schedule {schedule_id} not found",
                    },
                }
            if not can_access_schedule(row, ctx.caller_email,
                                       ctx.caller_role):
                return {
                    "ok": False,
                    "error": {
                        "code": "schedule_not_found",
                        "message": f"schedule {schedule_id} not found",
                    },
                }

    # --- 3. Run the tool body ---------------------------------------------
    body = TOOL_BODIES.get(tool_name)
    if body is None:
        return {
            "ok": False,
            "error": {
                "code": "internal_error",
                "message": f"no body registered for tool {tool_name}",
            },
        }
    return body(ctx, args)


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _fetch_schedule(db, schedule_id: int) -> dict | None:
    """Fetch a schedule row by id; return None if absent.

    Mirrors ``scheduler.schedules._fetch_row`` but returns None instead of
    raising KeyError, so dispatch can map both "doesn't exist" and
    "can't see it" to the same ``schedule_not_found`` code (R5).
    """
    row = db.execute(
        "SELECT * FROM schedules WHERE id = ?", (schedule_id,)
    ).fetchone()
    if row is None:
        return None
    # Map to the same column order as scheduler.schedules._COLUMNS.
    columns = ("id", "owner", "source", "preset", "param", "fire_time",
               "enabled", "next_fire_at", "acl", "created_at", "updated_at",
               "tenant_id")
    if hasattr(row, "keys"):
        return {col: row[col] for col in columns}
    return dict(zip(columns, row))
