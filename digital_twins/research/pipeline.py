"""028 Deep Research — pipeline orchestration.

``run_research(cfg, db, topic, max_results=5, ingest=False) -> dict``

Coordinates:
1. Provider selection via ``research.web_provider`` knob
2. Web search (up to ``max_results`` results)
3. LLM synthesis of results into a coherent answer
4. Optional KB ingestion of source pages (collect point IDs)
5. Persistence to ``research_runs`` table
6. Return structured result dict
"""
from __future__ import annotations

import logging
import time
import uuid
from typing import Any

from digital_twins.ingest.llm import build_llm_client
from digital_twins.research.providers import (
    ProviderNotConfiguredError,
    ResearchDisabledError,
    WebResult,
    get_provider,
)
from digital_twins.research.state import create_research_runs_table

logger = logging.getLogger(__name__)


def _build_synthesis_prompt(topic: str, results: list[WebResult]) -> str:
    """Construct the LLM prompt for synthesising search results into an answer."""
    sources_block = "\n".join(
        f"{i+1}. {r.title}\n   URL: {r.url}\n   {r.snippet}"
        for i, r in enumerate(results)
    )
    return (
        f"You are a research assistant. Based on the following web search "
        f"results about \"{topic}\", write a comprehensive, well-structured "
        f"answer. Cite sources by number where appropriate.\n\n"
        f"Topic: {topic}\n\n"
        f"Search Results:\n{sources_block}\n\n"
        f"Write your answer in markdown format."
    )


def run_research(
    cfg: dict,
    db: Any,
    topic: str,
    max_results: int = 5,
    ingest: bool = False,
) -> dict:
    """Execute the deep-research pipeline for *topic*.

    Parameters
    ----------
    cfg : dict
        The loaded configuration (nested dict with ``research.*`` knobs).
    db : sqlite3.Connection
        Open state database connection.
    topic : str
        The research question / topic string.
    max_results : int
        Maximum number of web-search results to retrieve.
    ingest : bool
        When True, ingest source pages into the knowledge base.

    Returns
    -------
    dict
        ``{"run_id", "status", "topic", "provider", "answer",
           "ingested_point_ids", "error"}``
    """
    # Ensure the research_runs table exists (idempotent)
    create_research_runs_table(db)

    run_id = str(uuid.uuid4())
    research_cfg = cfg.get("research", {}) if isinstance(cfg, dict) else {}
    provider_name = research_cfg.get("web_provider", "disabled")
    created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())

    # --- 1. Provider selection + search -----------------------------------
    provider = get_provider(cfg)

    try:
        results = provider.search(topic, max_results=max_results)
    except ResearchDisabledError:
        # Persist a `disabled` row and return gracefully
        db.execute(
            "INSERT OR REPLACE INTO research_runs "
            "(run_id, topic, provider, status, created_at, finished_at, "
            " ingested_point_ids, answer, error) "
            "VALUES (?, ?, ?, 'disabled', ?, ?, '', '', ?)",
            (run_id, topic, provider_name, created_at,
             time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
             "web research is disabled (research.web_provider=disabled)"),
        )
        db.commit()
        return {
            "run_id": run_id,
            "status": "disabled",
            "topic": topic,
            "provider": provider_name,
            "answer": "",
            "ingested_point_ids": [],
            "error": "web research is disabled (research.web_provider=disabled)",
        }
    except ProviderNotConfiguredError as exc:
        # No resolvable credential for the selected provider.
        # The core carries the machine-readable code `provider_unconfigured`
        # in the error string so the MCP dispatch layer and the Web API can
        # surface it to the caller as {"ok": false, "error": "provider_unconfigured"}.
        finished_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        error_msg = f"provider_unconfigured: {exc}"
        db.execute(
            "INSERT OR REPLACE INTO research_runs "
            "(run_id, topic, provider, status, created_at, finished_at, "
            " ingested_point_ids, answer, error) "
            "VALUES (?, ?, ?, 'failure', ?, ?, '', '', ?)",
            (run_id, topic, provider_name, created_at, finished_at, error_msg),
        )
        db.commit()
        logger.warning(
            "research.provider_unconfigured: deep-research provider not configured for topic %r: %s",
            topic, error_msg,
        )
        return {
            "run_id": run_id,
            "status": "failure",
            "topic": topic,
            "provider": provider_name,
            "answer": "",
            "ingested_point_ids": [],
            "error": error_msg,
        }
    except Exception as exc:
        # Provider failed (network, auth, etc.)
        finished_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        error_msg = f"provider error: {type(exc).__name__}: {exc}"
        db.execute(
            "INSERT OR REPLACE INTO research_runs "
            "(run_id, topic, provider, status, created_at, finished_at, "
            " ingested_point_ids, answer, error) "
            "VALUES (?, ?, ?, 'failure', ?, ?, '', '', ?)",
            (run_id, topic, provider_name, created_at, finished_at, error_msg),
        )
        db.commit()
        logger.error("research.provider_failed: deep-research provider failure for topic %r: %s",
                       topic, error_msg)
        return {
            "run_id": run_id,
            "status": "failure",
            "topic": topic,
            "provider": provider_name,
            "answer": "",
            "ingested_point_ids": [],
            "error": error_msg,
        }

    # --- 2. LLM synthesis -------------------------------------------------
    answer = ""
    llm_error = ""
    try:
        llm = build_llm_client(cfg)
        prompt = _build_synthesis_prompt(topic, results)
        answer = llm.complete(prompt)
    except Exception as exc:
        llm_error = f"llm synthesis failed: {type(exc).__name__}: {exc}"
        logger.error("research.synthesis_failed: deep-research LLM synthesis failed for topic %r: %s",
                       topic, llm_error)
        # Still return the raw results as a fallback answer
        answer = "\n".join(
            f"- {r.title}: {r.url} ({r.snippet})" for r in results
        )

    # --- 3. Optional KB ingestion -----------------------------------------
    ingested_point_ids: list[str] = []
    if ingest and results:
        try:
            ingested_point_ids = _ingest_sources(cfg, db, results, topic)
        except Exception as exc:
            logger.error("research.ingest_failed: deep-research KB ingestion failed: %s", exc)
            # Ingestion failure is non-fatal for the research result

    # --- 4. Persist the run -----------------------------------------------
    finished_at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    status = "success" if not llm_error else "failure"
    error = llm_error or ""
    ingested_csv = ",".join(ingested_point_ids) if ingested_point_ids else ""

    db.execute(
        "INSERT OR REPLACE INTO research_runs "
        "(run_id, topic, provider, status, created_at, finished_at, "
        " ingested_point_ids, answer, error) "
        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (run_id, topic, provider_name, status, created_at, finished_at,
         ingested_csv, answer, error),
    )
    db.commit()

    return {
        "run_id": run_id,
        "status": status,
        "topic": topic,
        "provider": provider_name,
        "answer": answer,
        "ingested_point_ids": ingested_point_ids,
        "error": error,
    }


def _ingest_sources(
    cfg: dict, db: Any, results: list[WebResult], topic: str
) -> list[str]:
    """Ingest source pages into the KB and return collected point IDs.

    Uses the existing ingest pipeline's embedding + upsert path.
    Each source page's content (title + snippet + URL) is treated as a
    single chunk for simplicity.
    """
    import hashlib
    from qdrant_client import models as qm

    from digital_twins.config.schema import get as cfg_get
    from digital_twins.ingest.embedding import build_endpoint_embedder, load_embedder
    from digital_twins.health import qdrant_collection

    # Resolve embedder
    if cfg_get(cfg, "embedding.endpoint"):
        embedder = build_endpoint_embedder(cfg)
    else:
        embedder = load_embedder(
            cfg_get(cfg, "embedding.model"),
            cfg_get(cfg, "embedding.device") or "auto",
        )

    # Resolve Qdrant client (same pattern as cli._qdrant_client /
    # mcp.dispatch._resolve_qdrant_client)
    qdrant_url = cfg_get(cfg, "qdrant.url")
    if not qdrant_url:
        raise ValueError(
            "qdrant.url is not set — required for KB ingestion")
    from qdrant_client import QdrantClient

    client = QdrantClient(
        url=qdrant_url,
        api_key=cfg_get(cfg, "qdrant.api_key") or None,
    )
    collection = qdrant_collection(cfg)

    point_ids: list[str] = []
    for r in results:
        # Build a deterministic point ID from URL + topic
        content = f"{r.title}\n{r.url}\n{r.snippet}"
        content_hash = hashlib.sha256(content.encode()).hexdigest()[:16]
        point_id = str(
            __import__("uuid").UUID(
                bytes=bytes.fromhex(content_hash)
            )
        )
        point_ids.append(point_id)

        # Embed and upsert
        vector = embedder([content])[0]
        client.upsert(
            collection_name=collection,
            points=[qm.PointStruct(
                id=point_id,
                vector=vector,
                payload={
                    "source_url": r.url,
                    "source": "deep_research",
                    "title": r.title,
                    "text": r.snippet,
                    "topic": topic,
                },
            )],
        )

    return point_ids


def list_runs(db: Any, status: str | None = None, limit: int = 50) -> list[dict]:
    """Return recent research runs, optionally filtered by status."""
    create_research_runs_table(db)
    sql = "SELECT * FROM research_runs"
    params: list[Any] = []
    if status:
        sql += " WHERE status = ?"
        params.append(status)
    sql += " ORDER BY created_at DESC LIMIT ?"
    params.append(limit)
    rows = db.execute(sql, params).fetchall()
    return [dict(r) for r in rows]
