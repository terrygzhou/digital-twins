"""Machine-readable knob registry (single source of truth for the config surface).

Every knob the package understands is listed here with its type, built-in
default, env-var mapping (if any), and documentation group. The knob-doc
sync guard (tests/unit/test_knob_docs.py) verifies this registry stays in
lock-step with the shipped example files (config.example.yml, .env.example).
"""

from __future__ import annotations

from .schema import BUILTIN_SOURCES

# --- groups ------------------------------------------------------------------

GROUP_GLOBAL = "Global"
GROUP_ENDPOINTS = "Endpoints"
GROUP_EMBEDDING = "Embedding"
GROUP_CHUNKING = "Chunking"
GROUP_SCHEDULER = "Scheduler"
GROUP_SOURCES = "Sources"
GROUP_MCP = "MCP"
GROUP_WEB = "Web"
GROUP_EXTRACTION = "Extraction"
GROUP_PIPELINE = "Pipeline"
GROUP_INSIGHTS = "Insights"
GROUP_RESEARCH = "Deep Research"
GROUP_KEYCLOAK = "Keycloak"
GROUP_LOGGING = "Logging"

# --- registry ------------------------------------------------------------------
#
# Keys are dotted paths (section.field for nested knobs, bare for top-level).
# Fields per entry:
#   type:    "str" | "int" | "bool"
#   default: built-in default (None = optional/unset)
#   env:     environment variable name, or None when no env mapping exists
#   group:   documentation group (config.example.yml section)

KNOBS: dict[str, dict] = {
    # --- Global ---
    "state_dir": {
        "type": "str",
        "default": "~/.digital-twins",
        "env": "KB_STATE_DIR",
        "group": GROUP_GLOBAL,
    },
    "config_dir": {
        "type": "str",
        "default": "~/.config/digital-twins",
        "env": "KB_CONFIG_DIR",
        "group": GROUP_GLOBAL,
    },

    # --- Endpoints ---
    "qdrant.url": {
        "type": "str",
        "default": None,
        "env": "KB_QDRANT__URL",
        "group": GROUP_ENDPOINTS,
    },
    "qdrant.api_key": {
        "type": "str",
        "default": None,
        "env": "KB_QDRANT__API_KEY",
        "group": GROUP_ENDPOINTS,
    },
    "qdrant.collection": {
        "type": "str",
        "default": "personal_kb",
        "env": "KB_QDRANT__COLLECTION",
        "group": GROUP_ENDPOINTS,
        "doc": "Qdrant collection name for all vector ops. Default is the "
               "baseline parity value; override to target a different "
               "collection on the same Qdrant host.",
    },
    "neo4j.url": {
        "type": "str",
        "default": None,
        "env": "KB_NEO4J__URL",
        "group": GROUP_ENDPOINTS,
    },
    "neo4j.user": {
        "type": "str",
        "default": None,
        "env": "KB_NEO4J__USER",
        "group": GROUP_ENDPOINTS,
    },
    "neo4j.password": {
        "type": "str",
        "default": None,
        "env": "KB_NEO4J__PASSWORD",
        "group": GROUP_ENDPOINTS,
    },
    "llm.endpoint": {
        "type": "str",
        "default": None,
        "env": "KB_LLM__ENDPOINT",
        "group": GROUP_ENDPOINTS,
    },
    "llm.model": {
        "type": "str",
        "default": None,
        "env": "KB_LLM__MODEL",
        "group": GROUP_ENDPOINTS,
    },
    "llm.api_key": {
        "type": "str",
        "default": None,
        "env": "KB_LLM__API_KEY",
        "group": GROUP_ENDPOINTS,
    },

    # --- Embedding ---
    "embedding.model": {
        "type": "str",
        "default": "BAAI/bge-small-en-v1.5",
        "env": "KB_EMBEDDING__MODEL",
        "group": GROUP_EMBEDDING,
    },
    "embedding.device": {
        "type": "str",
        "default": "auto",
        "env": "KB_EMBEDDING__DEVICE",
        "group": GROUP_EMBEDDING,
    },
    "embedding.endpoint": {
        "type": "str",
        "default": None,
        "env": "KB_EMBEDDING__ENDPOINT",
        "group": GROUP_EMBEDDING,
    },
    "embedding.api_key": {
        "type": "str",
        "default": None,
        "env": "KB_EMBEDDING__API_KEY",
        "group": GROUP_EMBEDDING,
    },

    # --- Chunking ---
    "chunking.max_chars": {
        "type": "int",
        "default": 800,
        "env": "KB_CHUNKING__MAX_CHARS",
        "group": GROUP_CHUNKING,
    },
    "chunking.overlap": {
        "type": "int",
        "default": 100,
        "env": "KB_CHUNKING__OVERLAP",
        "group": GROUP_CHUNKING,
    },

    # --- Scheduler ---
    "scheduler.status_port": {
        "type": "int",
        "default": 8765,
        "env": "KB_SCHEDULER__STATUS_PORT",
        "group": GROUP_SCHEDULER,
    },

    # --- MCP ---
    "mcp.port": {
        "type": "int",
        "default": 8770,
        "env": "KB_MCP__PORT",
        "group": GROUP_MCP,
    },
    "mcp.service_account_email": {
        "type": "str",
        "default": "system",
        "env": "KB_MCP__SERVICE_ACCOUNT_EMAIL",
        "group": GROUP_MCP,
    },
    "mcp.host": {
        "type": "str",
        "default": "127.0.0.1",
        "env": "KB_MCP__HOST",
        "group": GROUP_MCP,
    },

    # --- Web ---
    "web.bind": {
        "type": "str",
        "default": "127.0.0.1",
        "env": "KB_WEB__BIND",
        "group": GROUP_WEB,
    },
    "web.port": {
        "type": "int",
        "default": 8767,
        "env": "KB_WEB__PORT",
        "group": GROUP_WEB,
    },
    "web.base_url": {
        "type": "str",
        "default": "http://localhost:8767",
        "env": "KB_WEB__BASE_URL",
        "group": GROUP_WEB,
    },

    # --- Extraction (LLM entity extraction, config-gated) ---
    "extraction.enabled": {
        "type": "bool",
        "default": False,
        "env": "KB_EXTRACTION__ENABLED",
        "group": GROUP_EXTRACTION,
    },
    "extraction.max_text_chars": {
        "type": "int",
        "default": 12000,
        "env": "KB_EXTRACTION__MAX_TEXT_CHARS",
        "group": GROUP_EXTRACTION,
    },
    "extraction.prompt_version": {
        "type": "str",
        "default": "",
        "env": "KB_EXTRACTION__PROMPT_VERSION",
        "group": GROUP_EXTRACTION,
    },
    "extraction.domain_schema": {
        "type": "bool",
        "default": False,
        "env": "KB_EXTRACTION__DOMAIN_SCHEMA",
        "group": GROUP_EXTRACTION,
    },
    "extraction.concurrency": {
        "type": "int",
        "default": 1,
        "env": "KB_EXTRACTION__CONCURRENCY",
        "group": GROUP_EXTRACTION,
        "doc": "Max in-flight LLM extraction calls per source batch "
               "(ThreadPool fan-out around the per-item extract step). "
               "1 = serial (legacy behavior).",
    },
    "extraction.ontology": {
        "type": "str",
        "default": None,
        "env": "KB_EXTRACTION__ONTOLOGY",
        "group": GROUP_EXTRACTION,
        "doc": "Path to a user ontology YAML file (021). "
               "Unset or empty = built-in 020 floor catalog applies.",
    },
    "extraction.extract_images": {
        "type": "bool",
        "default": False,
        "env": "KB_EXTRACTION__EXTRACT_IMAGES",
        "group": GROUP_EXTRACTION,
        "doc": "020: extract embedded PDF images and standalone raster "
               "files (020 image-ingest).  Default off — byte-for-byte "
               "unchanged pipeline when false.",
    },
    "extraction.image_caption": {
        "type": "bool",
        "default": False,
        "env": "KB_EXTRACTION__IMAGE_CAPTION",
        "group": GROUP_EXTRACTION,
        "doc": "020: send extracted images to the LLM endpoint for "
               "captioning (image_url part).  Default off; when on and "
               "llm.endpoint is unset, caption degrades to null + "
               "warning (FR-8).",
    },
    "extraction.image_store": {
        "type": "str",
        "default": "payload",
        "env": "KB_EXTRACTION__IMAGE_STORE",
        "group": GROUP_EXTRACTION,
        "doc": "020: where image bytes live — 'payload' (in Qdrant "
               "point metadata) or 'filesystem' (storage/images/). "
               "Default payload.",
    },
    "extraction.image_max_bytes": {
        "type": "int",
        "default": 10_000_000,
        "env": "KB_EXTRACTION__IMAGE_MAX_BYTES",
        "group": GROUP_EXTRACTION,
        "doc": "020: per-image byte cap; oversized images are dropped "
               "with a per-item image_too_large error (run continues). "
               "Default 10 MB.",
    },

    # --- Insights (materialized graph insights, 021) ---
    "insights.enabled": {
        "type": "bool",
        "default": False,
        "env": "KB_INSIGHTS__ENABLED",
        "group": GROUP_INSIGHTS,
        "doc": "Enables the materialized graph-insight schedule "
               "(:Community / :Surprising / :Gap labels). Default off; "
               "the MCP refresh: true and the Web endpoint work "
               "independently of this knob.",
    },
    "insights.frequency": {
        "type": "str",
        "default": "daily",
        "env": "KB_INSIGHTS__FREQUENCY",
        "group": GROUP_INSIGHTS,
        "doc": "Schedule frequency for the materialized insight pass: "
               "'daily', 'weekly', or 'manual' (manual = no automatic "
               "schedule; on-demand via kb_graph_insights refresh or the "
               "Web endpoint only).",
    },
    "insights.surprise_threshold": {
        "type": "str",
        "default": "0.7",
        "env": "KB_INSIGHTS__SURPRISE_THRESHOLD",
        "group": GROUP_INSIGHTS,
        "doc": "REL edges whose surprise score reaches this value get "
               "the :Surprising label. Deterministic formula, not model-"
               "based.",
    },
    "insights.gap_degree": {
        "type": "int",
        "default": 2,
        "env": "KB_INSIGHTS__GAP_DEGREE",
        "group": GROUP_INSIGHTS,
        "doc": "Entities whose REL degree falls below this value get "
               "the :Gap label.",
    },

    # --- Deep Research (026 — web research + KB ingestion) ---
    "research.web_provider": {
        "type": "str",
        "default": "disabled",
        "env": "KB_RESEARCH__WEB_PROVIDER",
        "group": GROUP_RESEARCH,
        "doc": "Web search backend: 'tavily', 'serpapi', 'searxng', or "
                "'disabled' (off).",
    },
    "research.tavily_api_key": {
        "type": "str",
        "default": None,
        "env": "KB_RESEARCH__TAVILY_API_KEY",
        "group": GROUP_RESEARCH,
        "doc": "Tavily API key (required when web_provider=tavily).",
    },
    "research.serpapi_key": {
        "type": "str",
        "default": None,
        "env": "KB_RESEARCH__SERPAPI_KEY",
        "group": GROUP_RESEARCH,
        "doc": "SerpAPI key (required when web_provider=serpapi).",
    },
    "research.searxng_url": {
        "type": "str",
        "default": None,
        "env": "KB_RESEARCH__SEARXNG_URL",
        "group": GROUP_RESEARCH,
        "doc": "SearXNG base URL (required when web_provider=searxng).",
    },
    "research.max_results": {
        "type": "int",
        "default": 5,
        "env": "KB_RESEARCH__MAX_RESULTS",
        "group": GROUP_RESEARCH,
        "doc": "Maximum number of web search results to retrieve (min 1).",
    },
    "research.ingest": {
        "type": "bool",
        "default": False,
        "env": "KB_RESEARCH__INGEST",
        "group": GROUP_RESEARCH,
        "doc": "When true, persist top research results into the KB "
                "Qdrant collection.",
    },

    # --- Pipeline (ingest commit granularity) ---
    "pipeline.sub_batch_size": {
        "type": "int",
        "default": 1000,
        "env": "KB_PIPELINE__SUB_BATCH_SIZE",
        "group": GROUP_PIPELINE,
        "doc": "Items per pipeline sub-batch; each sub-batch commits its own "
               "Qdrant upsert + graph upsert + highwater checkpoint. 0 = "
               "legacy single-batch behavior.",
    },

    # --- Keycloak (EYWA-425 multi-tenant identity) ---
    "keycloak.enabled": {
        "type": "bool", "default": False,
        "env": "KB_KEYCLOAK__ENABLED", "group": GROUP_KEYCLOAK,
        "doc": "Enable Keycloak as the identity source (one realm per tenant). Default off.",
    },
    "keycloak.base_url": {
        "type": "str", "default": "",
        "env": "KB_KEYCLOAK__BASE_URL", "group": GROUP_KEYCLOAK,
        "doc": "Keycloak base URL (local config/env only, never shipped). Required when enabled.",
    },
    "keycloak.web_client_id": {
        "type": "str", "default": "digital-twins-web",
        "env": "KB_KEYCLOAK__WEB_CLIENT_ID", "group": GROUP_KEYCLOAK,
    },
    "keycloak.web_audience": {
        "type": "str", "default": "digital-twins-web",
        "env": "KB_KEYCLOAK__WEB_AUDIENCE", "group": GROUP_KEYCLOAK,
    },
    "keycloak.mcp_client_id": {
        "type": "str", "default": "digital-twins-mcp",
        "env": "KB_KEYCLOAK__MCP_CLIENT_ID", "group": GROUP_KEYCLOAK,
    },
    "keycloak.mcp_audience": {
        "type": "str", "default": "digital-twins-mcp",
        "env": "KB_KEYCLOAK__MCP_AUDIENCE", "group": GROUP_KEYCLOAK,
    },
    "keycloak.admin_username": {
        "type": "str", "default": None,
        "env": "KB_KEYCLOAK__ADMIN_USERNAME", "group": GROUP_KEYCLOAK,
    },
    "keycloak.admin_password": {
        "type": "str", "default": None,
        "env": "KB_KEYCLOAK__ADMIN_PASSWORD", "group": GROUP_KEYCLOAK,
    },
    "keycloak.algorithm": {
        "type": "str", "default": "RS256",
        "env": "KB_KEYCLOAK__ALGORITHM", "group": GROUP_KEYCLOAK,
        "doc": "Pinned JWT algorithm; only RS256 is accepted.",
    },
    "keycloak.clock_leeway_s": {
        "type": "int", "default": 60,
        "env": "KB_KEYCLOAK__CLOCK_LEEWAY_S", "group": GROUP_KEYCLOAK,
    },
    "keycloak.jwks_cache_ttl_s": {
        "type": "int", "default": 300,
        "env": "KB_KEYCLOAK__JWKS_CACHE_TTL_S", "group": GROUP_KEYCLOAK,
    },

    # --- Logging (platform-logging PL-01: one definition, install-global) ---
    "logging.level": {
        "type": "str",
        "default": "INFO",
        "env": "KB_LOGGING__LEVEL",
        "group": GROUP_LOGGING,
        "doc": "Root log level: DEBUG/INFO/WARNING/ERROR/CRITICAL. "
               "Filters, not just tags — the level applies to every module.",
    },
    "logging.format": {
        "type": "str",
        "default": "json",
        "env": "KB_LOGGING__FORMAT",
        "group": GROUP_LOGGING,
        "doc": "Log line format: 'json' (default, one JSON object per line) "
               "or 'console' (human-readable debugging override).",
    },
    "logging.file": {
        "type": "str",
        "default": "",
        "env": "KB_LOGGING__FILE",
        "group": GROUP_LOGGING,
        "doc": "Optional rotating log file path (e.g. logs/app.jsonl). "
               "Empty (default) = stderr only; when set the file is written "
               "in addition to stderr (persistent, e.g. /data/logs on a "
               "volume that outlives container recreates).",
    },
    "logging.max_bytes": {
        "type": "int",
        "default": 10_000_000,
        "env": "KB_LOGGING__MAX_BYTES",
        "group": GROUP_LOGGING,
        "doc": "RotatingFileHandler rollover threshold when logging.file "
               "is set (default 10 MB).",
    },
    "logging.backup_count": {
        "type": "int",
        "default": 3,
        "env": "KB_LOGGING__BACKUP_COUNT",
        "group": GROUP_LOGGING,
        "doc": "Number of rotated backups kept when logging.file is set "
               "(default 3, so at most 4 files).",
    },

    # --- Sources (per built-in source: enabled / max_items / timeout_s) ---
}

for _name in BUILTIN_SOURCES:
    KNOBS[f"sources.{_name}.enabled"] = {
        "type": "bool",
        "default": False,
        "env": f"KB_SOURCES__{_name.upper()}__ENABLED",
        "group": GROUP_SOURCES,
    }
    KNOBS[f"sources.{_name}.max_items"] = {
        "type": "int",
        "default": 200,
        "env": f"KB_SOURCES__{_name.upper()}__MAX_ITEMS",
        "group": GROUP_SOURCES,
    }
    KNOBS[f"sources.{_name}.timeout_s"] = {
        "type": "int",
        "default": 1500,
        "env": f"KB_SOURCES__{_name.upper()}__TIMEOUT_S",
        "group": GROUP_SOURCES,
    }

# --- Source credentials + account env vars (non-KB_ env vars, documented in
#     .env.example) ---
# `credential` is the env var holding the required secret. The IMAP mail
# sources also read the account address from a per-provider env var
# (`sources.<name>.email`) — documented here so the knob-doc sync guard
# (SC-002) keeps it in .env.example.
KNOBS["sources.yahoo.credential"] = {
    "type": "str",
    "default": None,
    "env": "YMAIL_APP_PASSWORD",
    "group": GROUP_SOURCES,
}
KNOBS["sources.yahoo.email"] = {
    "type": "str",
    "default": None,
    "env": "YMAIL_EMAIL",
    "group": GROUP_SOURCES,
}
KNOBS["sources.gmail.credential"] = {
    "type": "str",
    "default": None,
    "env": "GMAIL_APP_PASSWORD",
    "group": GROUP_SOURCES,
}
KNOBS["sources.gmail.email"] = {
    "type": "str",
    "default": None,
    "env": "GMAIL_EMAIL",
    "group": GROUP_SOURCES,
}

# --- Custom-source example knobs (documented via the mytool block) ---
# mytool is the documented custom source in config.example.yml; these entries
# keep the sync guard aligned with that example block.
KNOBS["sources.mytool.enabled"] = {
    "type": "bool",
    "default": False,
    "env": None,
    "group": GROUP_SOURCES,
}
KNOBS["sources.mytool.entrypoint"] = {
    "type": "str",
    "default": None,
    "env": None,
    "group": GROUP_SOURCES,
}
KNOBS["sources.mytool.credential"] = {
    "type": "str",
    "default": None,
    "env": "MYTOOL_TOKEN",
    "group": GROUP_SOURCES,
}
KNOBS["sources.mytool.prefix"] = {
    "type": "str",
    "default": "mytool:",
    "env": None,
    "group": GROUP_SOURCES,
}

# --- fs source extra keys (per-source config under sources.fs.extra) ---
KNOBS["sources.fs.extra.dir"] = {
    "type": "str",
    "default": "",
    "env": "KB_SOURCES__FS__EXTRA__DIR",
    "group": GROUP_SOURCES,
}
KNOBS["sources.fs.extra.filter_enabled"] = {
    "type": "bool",
    "default": True,
    "env": "KB_SOURCES__FS__EXTRA__FILTER_ENABLED",
    "group": GROUP_SOURCES,
}
KNOBS["sources.fs.extra.max_bytes"] = {
    "type": "int",
    "default": 10_000_000,
    "env": "KB_SOURCES__FS__EXTRA__MAX_BYTES",
    "group": GROUP_SOURCES,
}
