"""028 research_run MCP tool body tests.

Covers the full dispatch path for the ``research_run`` tool:

  (a) capability gate — reader role → ``permission_denied``,
      zero ``run_research`` calls.
  (b) missing/empty/non-string ``topic`` → ``bad_request``,
      zero ``run_research`` calls.
  (c) ``max_results`` clamping: out-of-range → clamped to [1, 20];
      invalid type/value → default 5.
  (d) ``ingest`` defaults to ``False``.
  (e) success path — pipeline returns ``status="success"`` →
      ``{"ok": True, "run_id", "topic", "provider", "answer",
      "ingested_point_ids"}``.
  (f) ``status="disabled"`` → ``research_disabled``.
  (g) ``status="failure"`` with ``"provider_unconfigured"`` in
      error text → ``provider_unconfigured``.
  (h) ``status="failure"`` other → ``run_failed`` with message.
  (i) unexpected exception from pipeline → ``run_failed``.
  (j) ``ctx.config is None`` → ``config_not_loaded`` (fail-closed).
"""
from __future__ import annotations

import pytest

import digital_twins.mcp.dispatch as dispatch_mod
from digital_twins.mcp.dispatch import dispatch
from digital_twins.mcp.registry import MCPContext


# ---------------------------------------------------------------------------
# fixtures
# ---------------------------------------------------------------------------

@pytest.fixture
def db(tmp_path):
    from digital_twins.state.db import connect
    conn = connect(str(tmp_path / "kb.sqlite3"))
    try:
        yield conn
    finally:
        conn.close()


def _ctx(db, config=None, email="admin@example.com", role="admin",
         agent_kind="test-agent"):
    return MCPContext(
        db=db,
        caller_email=email,
        caller_role=role,
        agent_kind=agent_kind,
        config=config,
    )


# A minimal config that passes schema validation (research section present).
_CFG = {
    "research": {
        "web_provider": "tavily",
        "tavily_api_key": "tvly-test-key",
        "serpapi_key": None,
        "searxng_url": None,
        "max_results": 5,
        "ingest": False,
    },
}


# ---------------------------------------------------------------------------
# ResearchRecorder — spy on run_research
# ---------------------------------------------------------------------------

class _ResearchRecorder:
    """Spy on the research pipeline seam.

    Records call signature and returns a canned result dict (or raises
    a canned exception) so the test can assert on the hand-off shape
    without a real provider.
    """

    def __init__(self, result=None, exc=None):
        self.result = result
        self.exc = exc
        self.calls = []

    def __call__(self, *args, **kwargs):
        self.calls.append({"args": args, "kwargs": kwargs})
        if self.exc is not None:
            raise self.exc
        return self.result


def _patch_research(monkeypatch, recorder):
    """Monkeypatch ``digital_twins.research.pipeline.run_research``."""
    import digital_twins.research.pipeline as rp
    monkeypatch.setattr(rp, "run_research", recorder)


# ---------------------------------------------------------------------------
# (a) capability gate — reader → permission_denied
# ---------------------------------------------------------------------------

def test_research_run_reader_denied(db, monkeypatch):
    """reader role → permission_denied; run_research NOT called."""
    rec = _ResearchRecorder(result={"status": "success"})
    _patch_research(monkeypatch, rec)

    result = dispatch(_ctx(db, config=dict(_CFG), role="reader"),
                      "research_run", {"topic": "test"})
    assert result["ok"] is False
    assert result["error"]["code"] == "permission_denied"
    assert rec.calls == [], (
        f"run_research was called on a refused call: {rec.calls}")


# ---------------------------------------------------------------------------
# (b) topic validation → bad_request
# ---------------------------------------------------------------------------

def test_research_run_missing_topic(db, monkeypatch):
    """No topic arg → bad_request."""
    rec = _ResearchRecorder(result={"status": "success"})
    _patch_research(monkeypatch, rec)

    result = dispatch(_ctx(db, config=dict(_CFG)), "research_run", {})
    assert result["ok"] is False
    assert result["error"]["code"] == "bad_request"
    assert "topic" in result["error"]["message"].lower()
    assert rec.calls == []


def test_research_run_empty_topic(db, monkeypatch):
    """Empty-string topic → bad_request."""
    rec = _ResearchRecorder(result={"status": "success"})
    _patch_research(monkeypatch, rec)

    result = dispatch(_ctx(db, config=dict(_CFG)),
                      "research_run", {"topic": ""})
    assert result["ok"] is False
    assert result["error"]["code"] == "bad_request"
    assert rec.calls == []


def test_research_run_non_string_topic(db, monkeypatch):
    """Non-string topic (e.g. 42) → bad_request."""
    rec = _ResearchRecorder(result={"status": "success"})
    _patch_research(monkeypatch, rec)

    result = dispatch(_ctx(db, config=dict(_CFG)),
                      "research_run", {"topic": 42})
    assert result["ok"] is False
    assert result["error"]["code"] == "bad_request"
    assert rec.calls == []


# ---------------------------------------------------------------------------
# (c) max_results clamping
# ---------------------------------------------------------------------------

def test_research_run_max_results_clamped_high(db, monkeypatch):
    """max_results=100 → clamped to 20."""
    rec = _ResearchRecorder(result={"status": "success",
                                    "run_id": "r1", "topic": "t",
                                    "provider": "tavily", "answer": "a",
                                    "ingested_point_ids": []})
    _patch_research(monkeypatch, rec)

    dispatch(_ctx(db, config=dict(_CFG)),
             "research_run", {"topic": "t", "max_results": 100})
    assert len(rec.calls) == 1
    assert rec.calls[0]["kwargs"]["max_results"] == 20


def test_research_run_max_results_clamped_low(db, monkeypatch):
    """max_results=0 → clamped to 1."""
    rec = _ResearchRecorder(result={"status": "success",
                                    "run_id": "r1", "topic": "t",
                                    "provider": "tavily", "answer": "a",
                                    "ingested_point_ids": []})
    _patch_research(monkeypatch, rec)

    dispatch(_ctx(db, config=dict(_CFG)),
             "research_run", {"topic": "t", "max_results": 0})
    assert len(rec.calls) == 1
    assert rec.calls[0]["kwargs"]["max_results"] == 1


def test_research_run_max_results_invalid_type(db, monkeypatch):
    """max_results='abc' (non-numeric) → default 5."""
    rec = _ResearchRecorder(result={"status": "success",
                                    "run_id": "r1", "topic": "t",
                                    "provider": "tavily", "answer": "a",
                                    "ingested_point_ids": []})
    _patch_research(monkeypatch, rec)

    dispatch(_ctx(db, config=dict(_CFG)),
             "research_run", {"topic": "t", "max_results": "abc"})
    assert len(rec.calls) == 1
    assert rec.calls[0]["kwargs"]["max_results"] == 5


def test_research_run_max_results_default(db, monkeypatch):
    """No max_results arg → default 5."""
    rec = _ResearchRecorder(result={"status": "success",
                                    "run_id": "r1", "topic": "t",
                                    "provider": "tavily", "answer": "a",
                                    "ingested_point_ids": []})
    _patch_research(monkeypatch, rec)

    dispatch(_ctx(db, config=dict(_CFG)),
             "research_run", {"topic": "t"})
    assert len(rec.calls) == 1
    assert rec.calls[0]["kwargs"]["max_results"] == 5


# ---------------------------------------------------------------------------
# (d) ingest defaults to False
# ---------------------------------------------------------------------------

def test_research_run_ingest_default_false(db, monkeypatch):
    """No ingest arg → False passed to run_research."""
    rec = _ResearchRecorder(result={"status": "success",
                                    "run_id": "r1", "topic": "t",
                                    "provider": "tavily", "answer": "a",
                                    "ingested_point_ids": []})
    _patch_research(monkeypatch, rec)

    dispatch(_ctx(db, config=dict(_CFG)),
             "research_run", {"topic": "t"})
    assert len(rec.calls) == 1
    assert rec.calls[0]["kwargs"]["ingest"] is False


def test_research_run_ingest_true(db, monkeypatch):
    """ingest=True → True passed to run_research."""
    rec = _ResearchRecorder(result={"status": "success",
                                    "run_id": "r1", "topic": "t",
                                    "provider": "tavily", "answer": "a",
                                    "ingested_point_ids": []})
    _patch_research(monkeypatch, rec)

    dispatch(_ctx(db, config=dict(_CFG)),
             "research_run", {"topic": "t", "ingest": True})
    assert len(rec.calls) == 1
    assert rec.calls[0]["kwargs"]["ingest"] is True


# ---------------------------------------------------------------------------
# (e) success path
# ---------------------------------------------------------------------------

def test_research_run_success(db, monkeypatch):
    """Pipeline returns status=success → ok shape with all fields."""
    canned = {
        "status": "success",
        "run_id": "run-abc",
        "topic": "quantum computing",
        "provider": "tavily",
        "answer": "Quantum computing is... ",
        "ingested_point_ids": ["pt1", "pt2"],
    }
    rec = _ResearchRecorder(result=canned)
    _patch_research(monkeypatch, rec)

    result = dispatch(_ctx(db, config=dict(_CFG)),
                      "research_run", {"topic": "quantum computing"})
    assert result["ok"] is True
    assert result["run_id"] == "run-abc"
    assert result["topic"] == "quantum computing"
    assert result["provider"] == "tavily"
    assert result["answer"] == "Quantum computing is... "
    assert result["ingested_point_ids"] == ["pt1", "pt2"]
    assert len(rec.calls) == 1


def test_research_run_success_defaults_answer_and_ids(db, monkeypatch):
    """Pipeline returns success without answer/ids keys → defaults applied."""
    canned = {"status": "success", "run_id": "run-x", "topic": "t",
              "provider": "tavily"}
    rec = _ResearchRecorder(result=canned)
    _patch_research(monkeypatch, rec)

    result = dispatch(_ctx(db, config=dict(_CFG)),
                      "research_run", {"topic": "t"})
    assert result["ok"] is True
    assert result["answer"] == ""
    assert result["ingested_point_ids"] == []


# ---------------------------------------------------------------------------
# (f) disabled → research_disabled
# ---------------------------------------------------------------------------

def test_research_run_disabled(db, monkeypatch):
    """Pipeline returns status=disabled → research_disabled error."""
    canned = {"status": "disabled", "error": "provider is disabled"}
    rec = _ResearchRecorder(result=canned)
    _patch_research(monkeypatch, rec)

    result = dispatch(_ctx(db, config=dict(_CFG)),
                      "research_run", {"topic": "t"})
    assert result["ok"] is False
    assert result["error"] == "research_disabled"
    assert result.get("message", "").__contains__("disabled")


# ---------------------------------------------------------------------------
# (g) failure with provider_unconfigured
# ---------------------------------------------------------------------------

def test_research_run_provider_unconfigured(db, monkeypatch):
    """Pipeline returns failure with 'provider_unconfigured' in error
    → provider_unconfigured error code."""
    canned = {"status": "failure",
              "error": "provider_unconfigured: no API key found"}
    rec = _ResearchRecorder(result=canned)
    _patch_research(monkeypatch, rec)

    result = dispatch(_ctx(db, config=dict(_CFG)),
                      "research_run", {"topic": "t"})
    assert result["ok"] is False
    assert result["error"] == "provider_unconfigured"


# ---------------------------------------------------------------------------
# (h) failure other → run_failed
# ---------------------------------------------------------------------------

def test_research_run_failure_other(db, monkeypatch):
    """Pipeline returns failure without provider_unconfigured
    → run_failed with message."""
    canned = {"status": "failure",
              "error": "HTTP 500 from provider"}
    rec = _ResearchRecorder(result=canned)
    _patch_research(monkeypatch, rec)

    result = dispatch(_ctx(db, config=dict(_CFG)),
                      "research_run", {"topic": "t"})
    assert result["ok"] is False
    assert result["error"] == "run_failed"
    assert result.get("message") == "HTTP 500 from provider"


# ---------------------------------------------------------------------------
# (i) unexpected exception → run_failed
# ---------------------------------------------------------------------------

def test_research_run_unexpected_exception(db, monkeypatch):
    """Pipeline raises an unexpected exception → run_failed."""
    rec = _ResearchRecorder(exc=RuntimeError("boom"))
    _patch_research(monkeypatch, rec)

    result = dispatch(_ctx(db, config=dict(_CFG)),
                      "research_run", {"topic": "t"})
    assert result["ok"] is False
    assert result["error"]["code"] == "run_failed"
    assert "boom" in result["error"]["message"]


# ---------------------------------------------------------------------------
# (j) config=None → config_not_loaded (fail-closed)
# ---------------------------------------------------------------------------

def test_research_run_config_none(db, monkeypatch):
    """ctx.config is None → config_not_loaded; run_research NOT called."""
    rec = _ResearchRecorder(result={"status": "success"})
    _patch_research(monkeypatch, rec)

    result = dispatch(_ctx(db, config=None),
                      "research_run", {"topic": "t"})
    assert result["ok"] is False
    assert result["error"]["code"] == "config_not_loaded"
    assert rec.calls == []
