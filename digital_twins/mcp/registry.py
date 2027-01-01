"""MCP tool registry (feature 004, R2/R10, T006; 007 Phase 2, 007-R5;
feature 016 adds ``kb_ingest_folder``).

``build_tool_registry()`` returns the twelve MCP tools as a list of
dicts, each with ``name``, ``description``, and ``inputSchema``.  The
six scheduler tools mirror 003 ``contracts/scheduler.md`` field names
exactly (R2); the six KB tools carry full ``inputSchema``s with
real-behavior descriptions and error codes (007-R5a/R5b), replacing
the 004 BR-10 minimal declarations.

The 6 scheduler tools:
    kb_schedule_list, kb_schedule_create, kb_schedule_update,
    kb_schedule_delete, kb_schedule_run, kb_run_history

The 6 KB tools:
    kb_search, kb_chat, kb_ingest, kb_health, kb_ingest_folder,
    kb_extraction_heal (019b, issue 6)
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class MCPContext:
    """The per-call context passed to every tool body and the dispatch
    executor.

    Attributes
    ----------
    db:
        Open state connection (accounts, schedules, audit_runs tables).
    caller_email:
        The authenticated caller's account email.  ``None`` for
        service-token principals (a service token mints no account).
    caller_role:
        The caller's role (``admin`` / ``scheduler`` / ``reader`` /
        ``install-admin`` / ``tenant-admin``).
    caller_tenant_id:
        The tenant id the caller is scoped to (feature 025).  Set for
        service-token principals (per-tenant token → issuing tenant;
        install shared token → tenant 1).  ``None`` for personal-token
        and session-token principals, which are scoped to the install
        tenant (id 1) by default.
    agent_kind:
        The client's declared kind (e.g. ``"hermes"``,
        ``"claude-desktop"``) or ``"unknown"`` when absent.
    config:
        The loaded config dict (feature 007, 007-R6). Both transports
        (stdio + http) must populate it — ``stdio.main``/``http`` load it
        via the config layer when the caller omits it. ``None`` is
        allowed for callers that construct an ``MCPContext`` directly
        (e.g. pre-007 tests); the KB tool bodies fail closed with
        ``config_not_loaded`` when it is ``None`` (007-R6e).
    tenant_stores:
        025-MCP: the ``(qdrant_collection, neo4j_database)`` pair
        resolved for ``caller_tenant_id`` (``None`` → install tenant 1),
        populated by the dispatch tenant-store gate
        (``tenant_service.resolve_caller_stores``) before a body runs.
        The bodies consume this instead of the config-keyed
        ``qdrant_collection(cfg)`` / ``neo4j.database`` knobs.  The
        field defaults to ``None`` (absent on contexts built before the
        gate runs, e.g. unit tests); the gate always sets it for the
        tenant-store tools before the body reads it.
    """
    db: Any
    caller_email: str | None
    caller_role: str
    caller_tenant_id: int | None = None
    agent_kind: str = ""
    config: Any = None
    # EYWA-439 FR-3: request correlation id forwarded by keyva as
    # X-Request-Id; None for stdio / unbound calls. Placed before
    # tenant_stores so that field stays last (026 invariant).
    request_id: str | None = None
    tenant_stores: tuple[str, str] | None = None


# ---------------------------------------------------------------------------
# inputSchema builders (one per tool, mirroring 003 contracts)
# ---------------------------------------------------------------------------

def _agent_kind_prop() -> dict:
    return {
        "type": "string",
        "description":
            "The client's declared kind (e.g. 'hermes', 'claude-desktop'). "
            "Recorded on the audit row.",
    }


def _kb_schedule_list_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "all_users": {
                "type": "boolean",
                "default": False,
                "description":
                    "When true, list all users' schedules. Honored only "
                    "for an admin caller; a non-admin requesting it gets "
                    "permission_denied.",
            },
            "agent_kind": _agent_kind_prop(),
        },
        "required": [],
    }


def _kb_schedule_create_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "source": {
                "type": "string",
                "description": "A 001 source name (e.g. 'hermes').",
            },
            "preset": {
                "type": "string",
                "enum": ["daily", "hourly", "weekly", "monthly",
                         "every-N-hours"],
                "description": "One of the five presets.",
            },
            "param": {
                "type": "integer",
                "description":
                    "Required iff preset='every-N-hours' (N >= 1). "
                    "Forbidden for all other presets.",
            },
            "fire_time": {
                "type": "string",
                "default": "03:00",
                "description": "HH:MM local time.",
            },
            "enabled": {
                "type": "boolean",
                "default": True,
                "description": "Whether the schedule is active.",
            },
            "acl": {
                "type": "string",
                "default": "owner",
                "description":
                    "Reserved ACL value; accepted and stored but not "
                    "enforced in v1.",
            },
            "agent_kind": _agent_kind_prop(),
        },
        "required": ["source", "preset"],
    }


def _kb_schedule_update_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "schedule_id": {
                "type": "integer",
                "description": "The target schedule's id.",
            },
            "preset": {
                "type": "string",
                "enum": ["daily", "hourly", "weekly", "monthly",
                         "every-N-hours"],
                "description": "New preset (optional).",
            },
            "param": {
                "type": "integer",
                "description": "New param (optional).",
            },
            "fire_time": {
                "type": "string",
                "description": "New HH:MM fire time (optional).",
            },
            "enabled": {
                "type": "boolean",
                "description": "New enabled flag (optional).",
            },
            "acl": {
                "type": "string",
                "description": "New ACL value (optional).",
            },
            "agent_kind": _agent_kind_prop(),
        },
        "required": ["schedule_id"],
    }


def _kb_schedule_delete_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "schedule_id": {
                "type": "integer",
                "description": "The target schedule's id.",
            },
            "agent_kind": _agent_kind_prop(),
        },
        "required": ["schedule_id"],
    }


def _kb_schedule_run_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "schedule_id": {
                "type": "integer",
                "description": "The target schedule's id.",
            },
            "agent_kind": _agent_kind_prop(),
        },
        "required": ["schedule_id"],
    }


def _research_run_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "topic": {
                "type": "string",
                "description":
                    "The research topic/question to investigate (required).",
            },
            "max_results": {
                "type": "integer",
                "description":
                    "Max web-search results to retrieve (1-20). "
                    "Default 5.",
            },
            "ingest": {
                "type": "boolean",
                "description":
                    "Whether to ingest the answer into the KB as a point "
                    "(default false).",
            },
            "agent_kind": {
                "type": "string",
                "description": "Optional agent kind identifier.",
            },
        },
        "required": ["topic"],
    }


def _kb_run_history_schema() -> dict:
    return {
        "type": "object",
        "properties": {
            "user": {
                "type": "string",
                "description":
                    "Target account email. Omitted means the caller's own "
                    "runs. Set to another user's email for a cross-user "
                    "read (admin-only).",
            },
            "source": {
                "type": "string",
                "description": "Optional filter on the run's source.",
            },
            "since": {
                "type": "string",
                "description":
                    "Optional lower bound on started_at (UTC ISO-8601).",
            },
            "until": {
                "type": "string",
                "description":
                    "Optional upper bound on started_at (UTC ISO-8601).",
            },
            "limit": {
                "type": "integer",
                "default": 100,
                "description": "Max rows to return (default 100, max 1000).",
            },
            "agent_kind": _agent_kind_prop(),
        },
        "required": [],
    }


def _kb_search_schema() -> dict:
    """kb_search inputSchema (007-R1a).

    ``query`` (string, required) — the search text to embed and query.
    ``limit`` (integer, default 5, max 100) — max results to return.
    ``agent_kind`` — the shared client-kind property.
    """
    return {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description":
                    "The search text. Embedded with the config-pinned "
                    "model and run as an owner-scoped Qdrant query.",
            },
            "limit": {
                "type": "integer",
                "default": 5,
                "description": "Max results to return (default 5, max 100).",
            },
            "expand": {
                "type": "boolean",
                "default": False,
                "description": (
                    "Also return S4 graph neighbours (sibling SourceItems "
                    "in the same channel) for each hit, keyed on the "
                    "payload item_id (requires neo4j.url configured; "
                    "silently skipped otherwise)."
                ),
            },
            "agent_kind": _agent_kind_prop(),
        },
        "required": ["query"],
    }


def _kb_chat_schema() -> dict:
    """kb_chat inputSchema (007-R2a).

    ``query`` (string, required) — the chat prompt text.
    ``agent_kind`` — the shared client-kind property.
    """
    return {
        "type": "object",
        "properties": {
            "query": {
                "type": "string",
                "description":
                    "The chat prompt text. Validated before any config "
                    "read; the surface reads llm.endpoint/llm.model only.",
            },
            "agent_kind": _agent_kind_prop(),
        },
        "required": ["query"],
    }


def _kb_ingest_schema() -> dict:
    """kb_ingest inputSchema (007-R3a).

    ``source`` (string, optional) — a single source name; omitted or
    ``"all"`` runs all enabled sources (mirrors 006 web + ``run --once``).
    ``agent_kind`` — the shared client-kind property.
    """
    return {
        "type": "object",
        "properties": {
            "source": {
                "type": "string",
                "description":
                    "Optional source name; omitted or 'all' runs all "
                    "enabled sources (mirrors 006 web + run --once).",
            },
            "agent_kind": _agent_kind_prop(),
        },
        "required": [],
    }


def _kb_health_schema() -> dict:
    """kb_health inputSchema (007-R4a).

    ``agent_kind`` — the shared client-kind property. No other arguments;
    the body wraps ``health.run_health_checks`` and takes its config from
    the context.
    """
    return {
        "type": "object",
        "properties": {
            "agent_kind": _agent_kind_prop(),
        },
        "required": [],
    }


def _kb_ingest_folder_schema() -> dict:
    """kb_ingest_folder inputSchema (feature 016, FR-1).

    ``path`` (string, required) — the caller-supplied folder to ingest
    at call time; no config entry is involved (FR-6).
    ``source_name`` (string, optional, default ``"folder"``) — the tag
    stamped on the ingested points.
    ``recursive`` (boolean, optional, default true) — walk subdirs.
    ``agent_kind`` — the shared client-kind property.
    """
    return {
        "type": "object",
        "properties": {
            "path": {
                "type": "string",
                "description":
                    "The folder to ingest (caller-supplied at call time, "
                    "never read from config). Errors: "
                    "`path_not_found` (no such path), "
                    "`not_a_directory` (the path is a file), "
                    "`path_not_readable` (permission denied on the path).",
            },
            "source_name": {
                "type": "string",
                "default": "folder",
                "description":
                    "Tag stamped on the ingested points (default "
                    "'folder').",
            },
            "recursive": {
                "type": "boolean",
                "default": True,
                "description":
                    "Walk subdirectories (default true; false ingests "
                    "the top level only).",
            },
            "agent_kind": _agent_kind_prop(),
        },
        "required": ["path"],
    }


# ---------------------------------------------------------------------------
# build_tool_registry
# ---------------------------------------------------------------------------


def _kb_extraction_heal_schema() -> dict:
    """kb_extraction_heal inputSchema (019b, issue 6).

    No arguments: the heal operates on the audit_items ledger
    (latest-per-item failed rows) and the caller's resolved config.
    ``agent_kind`` — the shared client-kind property, recorded on the
    heal's audit rows.
    """
    return {
        "type": "object",
        "properties": {
            "agent_kind": _agent_kind_prop(),
        },
        "required": [],
    }

def build_tool_registry() -> list[dict]:
    """Return the MCP tool list as a list of dicts.

    Each dict has:
    - ``name``: the tool name (stable, agent-facing).
    - ``description``: a human-readable summary.
    - ``inputSchema``: a JSON-Schema object describing the arguments.

    The scheduler tools mirror 003 ``contracts/scheduler.md`` field
    names exactly (R2).  The KB tools carry full inputSchemas with
    real-behavior descriptions and error codes (007-R5a/R5b; 016 adds
    kb_ingest_folder; 019b adds kb_extraction_heal; 028 adds
    research_run).
    """
    return [
        {
            "name": "kb_schedule_list",
            "description":
                "List schedules. Own scope by default; all_users=true is "
                "admin-only and returns every owner's schedules.",
            "inputSchema": _kb_schedule_list_schema(),
        },
        {
            "name": "kb_schedule_create",
            "description":
                "Create a schedule for the caller. owner is always the "
                "caller in v1 (caller-scoped, R5).",
            "inputSchema": _kb_schedule_create_schema(),
        },
        {
            "name": "kb_schedule_update",
            "description":
                "Update a schedule's cadence fields (preset, param, "
                "fire_time, enabled, acl). Owner-scoped.",
            "inputSchema": _kb_schedule_update_schema(),
        },
        {
            "name": "kb_schedule_delete",
            "description":
                "Delete a schedule. Owner-scoped.",
            "inputSchema": _kb_schedule_delete_schema(),
        },
        {
            "name": "kb_schedule_run",
            "description":
                "Trigger a pipeline run for the given schedule. The run is "
                "audited with trigger='mcp' and the caller's email as "
                "scheduled_by.",
            "inputSchema": _kb_schedule_run_schema(),
        },
        {
            "name": "kb_run_history",
            "description":
                "Query audit_runs history. Own scope by default; cross-user "
                "reads require the view_all_history capability (admin). "
                "Admin cross-user reads write one access-log row.",
            "inputSchema": _kb_run_history_schema(),
        },
        # --- KB tools (007-R5a/R5b: real schemas + real-behavior
        #      descriptions; the 004 BR-10 stubs are replaced) ---
        {
            "name": "kb_search",
            "description":
                "Owner-scoped knowledge-base search on the `personal_kb` "
                "Qdrant collection. Returns top-N results (default 5, max "
                "100) with score, source_url, text, source, chunk_index. "
                "Each hit also carries an `images[]` array (020, FR-6): "
                "always present (empty array when no images); each entry "
                "is {caption, mime, url, source, image_store, image_path} "
                "where `url` is a base64 data-URI in payload-store mode "
                "and `image_path` is a relative filesystem path in "
                "filesystem-store mode. "
                "Errors: `bad_request` (blank/missing query), "
                "`qdrant_unavailable` (Qdrant not reachable), "
                "`embedding_unavailable` (embedding model load failed).",
            "inputSchema": _kb_search_schema(),
        },
        {
            "name": "kb_chat",
            "description":
                "Knowledge-base chat surface. Returns `not_implemented` "
                "with a remediation hint until `llm.endpoint`/`llm.model` "
                "are configured (007 ships the surface only; a follow-up "
                "slice fills generation).",
            "inputSchema": _kb_chat_schema(),
        },
        {
            "name": "kb_ingest",
            "description":
                "Trigger a KB ingestion run via `run_pipeline` with "
                "`trigger='mcp'`. Accepts an optional `source` (omitted/"
                "all runs all enabled). Audited with the caller's identity "
                "+ `agent_kind`. Errors: `permission_denied` (reader role), "
                "`bad_request` (unknown/disabled source / none enabled), "
                "`run_failed` (pipeline exception), `config_not_loaded` "
                "(config is None).",
            "inputSchema": _kb_ingest_schema(),
        },
        {
            "name": "kb_health",
            "description":
                "Run endpoint health checks (Qdrant, Neo4j, LLM) and "
                "return per-endpoint results. No I/O beyond the checks "
                "themselves.",
            "inputSchema": _kb_health_schema(),
        },
        {
            "name": "kb_ingest_folder",
            "description":
                "Ingest a caller-supplied folder at call time (feature "
                "016): the folder arrives in the tool args, never from "
                "config. One-shot pipeline run with trigger='mcp' and "
                "the caller's email as scheduled_by. Audited; re-ingest "
                "dedupes via content hash (NFR-1). Errors: "
                "`permission_denied` (reader role), "
                "`path_not_found` / `not_a_directory` / "
                "`path_not_readable` (bad path), `run_failed` (pipeline "
                "exception), `config_not_loaded` (config is None).",
            "inputSchema": _kb_ingest_folder_schema(),
        },
        {
            "name": "kb_extraction_heal",
            "description":
                "Targeted heal of failed graph extractions (019b, issue "
                "6): re-extracts only items whose latest `audit_items` "
                "row is `failed` (no full re-walk), superseding and "
                "materializing only on success. Sources locked by a "
                "running pipeline are skipped. No arguments; gated on "
                "the `trigger_run` capability. Errors: "
                "`permission_denied` (reader role), `run_failed` "
                "(pipeline/heal exception), `config_not_loaded` (config "
                "is None). No-op when `extraction.enabled` is false or "
                "no Neo4j driver is configured.",
            "inputSchema": _kb_extraction_heal_schema(),
        },
        {
            "name": "research_run",
            "description":
                "Run a deep-research topic (028): web search (Brave or "
                "Bing, via `research.web_provider`) then LLM synthesis. "
                "Accepts `topic` (required), optional `max_results` "
                "(default 5) and `ingest` (default false). Errors: "
                "`permission_denied` (reader role), `bad_request` "
                "(missing topic), `research_disabled` (provider is "
                "'disabled'), `provider_unconfigured` (no resolvable "
                "credentials), `run_failed` (LLM/other exception), "
                "`config_not_loaded` (config is None).",
            "inputSchema": _research_run_schema(),
        },
    ]
