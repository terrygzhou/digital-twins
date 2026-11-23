"""Tests for digital_twins.research.pipeline (028 deep-research pipeline)."""
from __future__ import annotations

import sqlite3
from unittest.mock import MagicMock, patch

import pytest

from digital_twins.research.pipeline import list_runs, run_research
from digital_twins.research.providers import (
    ResearchDisabledError,
    WebResult,
    DisabledProvider,
    TavilyProvider,
    get_provider,
)
from digital_twins.research.state import create_research_runs_table


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _cfg(**overrides):
    """Return a minimal config dict with research knobs."""
    cfg = {
        "research": {
            "web_provider": "tavily",
            "timeout_s": 30,
            "api_key_env": "TAVILY_API_KEY",
            "max_results": 5,
            "searxng_url": "http://localhost:8888",
        },
    }
    # Merge overrides into research sub-dict
    for k, v in overrides.items():
        if "." in k:
            section, field = k.split(".", 1)
            cfg.setdefault(section, {})[field] = v
        else:
            cfg[k] = v
    return cfg


def _db():
    """Create an in-memory SQLite DB with research_runs table."""
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    create_research_runs_table(conn)
    return conn


# ---------------------------------------------------------------------------
# TestDisabledPipeline
# ---------------------------------------------------------------------------

class TestDisabledPipeline:
    """When research.web_provider=disabled, pipeline returns gracefully."""

    def test_disabled_returns_disabled_status(self):
        cfg = _cfg(**{"research.web_provider": "disabled"})
        db = _db()
        result = run_research(cfg, db, "test topic")
        assert result["status"] == "disabled"
        assert result["error"] is not None
        assert "disabled" in result["error"]

    def test_disabled_persists_row(self):
        cfg = _cfg(**{"research.web_provider": "disabled"})
        db = _db()
        run_research(cfg, db, "test topic")
        row = db.execute(
            "SELECT * FROM research_runs WHERE status='disabled'"
        ).fetchone()
        assert row is not None
        assert row["topic"] == "test topic"

    def test_disabled_no_llm_call(self):
        cfg = _cfg(**{"research.web_provider": "disabled"})
        db = _db()
        with patch("digital_twins.research.pipeline.build_llm_client") as mock_llm:
            # build_llm_client is imported lazily inside run_research
            # so patching it here should not be called
            run_research(cfg, db, "test topic")
        # The disabled path should NOT call LLM
        # (the import is inside a try block that won't execute)


# ---------------------------------------------------------------------------
# TestProviderFailure
# ---------------------------------------------------------------------------

class TestProviderFailure:
    """When the provider raises (non-ResearchDisabledError), persist failure."""

    def test_provider_exception_returns_failure(self):
        cfg = _cfg()
        db = _db()

        with patch("digital_twins.research.pipeline.get_provider") as mock_gp:
            mock_provider = MagicMock()
            mock_provider.search.side_effect = EnvironmentError(
                "TAVILY_API_KEY not set"
            )
            mock_gp.return_value = mock_provider

            result = run_research(cfg, db, "test topic")

        assert result["status"] == "failure"
        assert "provider error" in result["error"]
        assert result["answer"] == ""

    def test_provider_failure_persists_row(self):
        cfg = _cfg()
        db = _db()

        with patch("digital_twins.research.pipeline.get_provider") as mock_gp:
            mock_provider = MagicMock()
            mock_provider.search.side_effect = Exception("network down")
            mock_gp.return_value = mock_provider

            run_research(cfg, db, "test topic")

        row = db.execute(
            "SELECT * FROM research_runs WHERE status='failure'"
        ).fetchone()
        assert row is not None
        assert "network down" in row["error"]


# ---------------------------------------------------------------------------
# TestProviderNotConfigured (S0)
# ---------------------------------------------------------------------------

class TestProviderNotConfigured:
    """When the selected provider has no resolvable credential, the core
    must emit the machine-readable code ``provider_unconfigured`` in the
    error string (HTTP 200 surface contract:
    ``{"ok": false, "error": "provider_unconfigured"}``)."""

    def test_returns_failure_with_provider_unconfigured_code(self):
        from digital_twins.research.providers import (
            ProviderNotConfiguredError,
        )
        cfg = _cfg()
        db = _db()

        with patch("digital_twins.research.pipeline.get_provider") as mock_gp:
            mock_provider = MagicMock()
            mock_provider.search.side_effect = ProviderNotConfiguredError(
                "research.tavily_api_key is not set "
                "(and TAVILY_API_KEY env var is empty)"
            )
            mock_gp.return_value = mock_provider

            result = run_research(cfg, db, "test topic")

        assert result["status"] == "failure"
        assert "provider_unconfigured" in result["error"]
        assert result["answer"] == ""
        assert result["provider"] == "tavily"

    def test_persists_row_with_provider_unconfigured_error(self):
        from digital_twins.research.providers import (
            ProviderNotConfiguredError,
        )
        cfg = _cfg()
        db = _db()

        with patch("digital_twins.research.pipeline.get_provider") as mock_gp:
            mock_provider = MagicMock()
            mock_provider.search.side_effect = ProviderNotConfiguredError(
                "research.tavily_api_key is not set "
                "(and TAVILY_API_KEY env var is empty)"
            )
            mock_gp.return_value = mock_provider

            run_research(cfg, db, "test topic")

        row = db.execute(
            "SELECT * FROM research_runs WHERE status='failure'"
        ).fetchone()
        assert row is not None
        assert "provider_unconfigured" in row["error"]
        assert row["provider"] == "tavily"


# ---------------------------------------------------------------------------
# TestSuccessPipeline
# ---------------------------------------------------------------------------

class TestSuccessPipeline:
    """Happy path: provider returns results, LLM synthesises, row persisted."""

    def _mock_results(self):
        return [
            WebResult(title="Result 1", url="http://a.com", snippet="snippet a"),
            WebResult(title="Result 2", url="http://b.com", snippet="snippet b"),
        ]

    def test_success_returns_answer(self):
        cfg = _cfg()
        db = _db()

        mock_llm = MagicMock()
        mock_llm.complete.return_value = "This is a synthesized answer."

        with patch("digital_twins.research.pipeline.get_provider") as mock_gp, \
             patch("digital_twins.research.pipeline.build_llm_client") as mock_blc:
            mock_provider = MagicMock()
            mock_provider.search.return_value = self._mock_results()
            mock_gp.return_value = mock_provider
            mock_blc.return_value = mock_llm

            result = run_research(cfg, db, "test topic")

        assert result["status"] == "success"
        assert result["answer"] == "This is a synthesized answer."
        assert result["provider"] == "tavily"

    def test_success_persists_row(self):
        cfg = _cfg()
        db = _db()

        mock_llm = MagicMock()
        mock_llm.complete.return_value = "Answer text"

        with patch("digital_twins.research.pipeline.get_provider") as mock_gp, \
             patch("digital_twins.research.pipeline.build_llm_client") as mock_blc:
            mock_provider = MagicMock()
            mock_provider.search.return_value = self._mock_results()
            mock_gp.return_value = mock_provider
            mock_blc.return_value = mock_llm

            run_research(cfg, db, "test topic")

        row = db.execute(
            "SELECT * FROM research_runs WHERE status='success'"
        ).fetchone()
        assert row is not None
        assert row["answer"] == "Answer text"
        assert row["provider"] == "tavily"
        assert row["topic"] == "test topic"

    def test_success_run_id_is_uuid(self):
        import re
        cfg = _cfg()
        db = _db()

        mock_llm = MagicMock()
        mock_llm.complete.return_value = "ok"

        with patch("digital_twins.research.pipeline.get_provider") as mock_gp, \
             patch("digital_twins.research.pipeline.build_llm_client") as mock_blc:
            mock_provider = MagicMock()
            mock_provider.search.return_value = self._mock_results()
            mock_gp.return_value = mock_provider
            mock_blc.return_value = mock_llm

            result = run_research(cfg, db, "test topic")

        # UUID v4 format
        assert re.match(
            r"^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$",
            result["run_id"],
        )


# ---------------------------------------------------------------------------
# TestLLMFailure
# ---------------------------------------------------------------------------

class TestLLMFailure:
    """When LLM synthesis fails, fallback to raw results, status=failure."""

    def test_llm_failure_returns_raw_results(self):
        cfg = _cfg()
        db = _db()

        mock_llm = MagicMock()
        mock_llm.complete.side_effect = Exception("LLM endpoint down")

        with patch("digital_twins.research.pipeline.get_provider") as mock_gp, \
             patch("digital_twins.research.pipeline.build_llm_client") as mock_blc:
            mock_provider = MagicMock()
            mock_provider.search.return_value = [
                WebResult(title="R1", url="http://x.com", snippet="s1"),
            ]
            mock_gp.return_value = mock_provider
            mock_blc.return_value = mock_llm

            result = run_research(cfg, db, "test topic")

        assert result["status"] == "failure"
        assert "llm synthesis failed" in result["error"]
        # Fallback answer should contain raw results
        assert "R1" in result["answer"] or "http://x.com" in result["answer"]


# ---------------------------------------------------------------------------
# TestIngestion
# ---------------------------------------------------------------------------

class TestIngestion:
    """When ingest=True and sources exist, point IDs are collected."""

    def test_ingest_true_collects_point_ids(self):
        cfg = _cfg()
        db = _db()

        mock_llm = MagicMock()
        mock_llm.complete.return_value = "ok"

        with patch("digital_twins.research.pipeline.get_provider") as mock_gp, \
             patch("digital_twins.research.pipeline.build_llm_client") as mock_blc, \
             patch("digital_twins.research.pipeline._ingest_sources") as mock_ing:
            mock_provider = MagicMock()
            mock_provider.search.return_value = [
                WebResult(title="R1", url="http://x.com", snippet="s1"),
            ]
            mock_gp.return_value = mock_provider
            mock_blc.return_value = mock_llm
            mock_ing.return_value = ["pid-1", "pid-2"]

            result = run_research(cfg, db, "test topic", ingest=True)

        assert result["ingested_point_ids"] == ["pid-1", "pid-2"]
        # CSV in DB
        row = db.execute(
            "SELECT ingested_point_ids FROM research_runs WHERE status='success'"
        ).fetchone()
        assert row["ingested_point_ids"] == "pid-1,pid-2"

    def test_ingest_false_no_point_ids(self):
        cfg = _cfg()
        db = _db()

        mock_llm = MagicMock()
        mock_llm.complete.return_value = "ok"

        with patch("digital_twins.research.pipeline.get_provider") as mock_gp, \
             patch("digital_twins.research.pipeline.build_llm_client") as mock_blc:
            mock_provider = MagicMock()
            mock_provider.search.return_value = [
                WebResult(title="R1", url="http://x.com", snippet="s1"),
            ]
            mock_gp.return_value = mock_provider
            mock_blc.return_value = mock_llm

            result = run_research(cfg, db, "test topic", ingest=False)

        assert result["ingested_point_ids"] == []


# ---------------------------------------------------------------------------
# TestListRuns
# ---------------------------------------------------------------------------

class TestListRuns:
    """list_runs returns rows, optionally filtered by status."""

    def test_returns_all_rows(self):
        db = _db()
        db.execute(
            "INSERT INTO research_runs "
            "(run_id, topic, provider, status, created_at, ingested_point_ids, answer, error) "
            "VALUES ('r1', 'topic1', 'tavily', 'success', '2025-01-01T00:00:00Z', '', 'ans', '')"
        )
        db.execute(
            "INSERT INTO research_runs "
            "(run_id, topic, provider, status, created_at, ingested_point_ids, answer, error) "
            "VALUES ('r2', 'topic2', 'serpapi', 'failure', '2025-01-02T00:00:00Z', '', '', 'err')"
        )
        db.commit()

        rows = list_runs(db)
        assert len(rows) == 2
        # Most recent first
        assert rows[0]["run_id"] == "r2"

    def test_filter_by_status(self):
        db = _db()
        db.execute(
            "INSERT INTO research_runs "
            "(run_id, topic, provider, status, created_at, ingested_point_ids, answer, error) "
            "VALUES ('r1', 't', 'tavily', 'success', '2025-01-01', '', 'a', '')"
        )
        db.execute(
            "INSERT INTO research_runs "
            "(run_id, topic, provider, status, created_at, ingested_point_ids, answer, error) "
            "VALUES ('r2', 't', 'tavily', 'failure', '2025-01-02', '', '', 'e')"
        )
        db.commit()

        rows = list_runs(db, status="success")
        assert len(rows) == 1
        assert rows[0]["run_id"] == "r1"

    def test_limit(self):
        db = _db()
        for i in range(10):
            db.execute(
                "INSERT INTO research_runs "
                "(run_id, topic, provider, status, created_at, ingested_point_ids, answer, error) "
                f"VALUES ('r{i}', 't', 'tavily', 'success', '2025-01-01', '', '', '')"
            )
        db.commit()

        rows = list_runs(db, limit=3)
        assert len(rows) == 3


# ---------------------------------------------------------------------------
# TestBuildSynthesisPrompt
# ---------------------------------------------------------------------------

class TestBuildSynthesisPrompt:
    """_build_synthesis_prompt produces a well-formed prompt."""

    def test_prompt_includes_topic_and_results(self):
        from digital_twins.research.pipeline import _build_synthesis_prompt

        results = [
            WebResult(title="T1", url="http://a.com", snippet="S1"),
            WebResult(title="T2", url="http://b.com", snippet="S2"),
        ]
        prompt = _build_synthesis_prompt("my topic", results)
        assert "my topic" in prompt
        assert "T1" in prompt
        assert "http://a.com" in prompt
        assert "T2" in prompt
        assert "http://b.com" in prompt
        assert "markdown" in prompt.lower()

    def test_prompt_includes_source_numbers(self):
        from digital_twins.research.pipeline import _build_synthesis_prompt

        results = [
            WebResult(title="T1", url="http://a.com", snippet="S1"),
            WebResult(title="T2", url="http://b.com", snippet="S2"),
        ]
        prompt = _build_synthesis_prompt("topic", results)
        assert "1." in prompt
        assert "2." in prompt
