"""Phase 1 (EYWA-76): hybrid retrieval — BM25 + vector fusion + graph hop.

Unit tests for ``digital_twins.retrieval``: the Okapi BM25 scorer, the
RRF combiner, and the ``hybrid_search`` fusion (vector arm + BM25 arm +
optional graph-hop siblings).  Pure functions — no stores, no network.
"""
from __future__ import annotations

from digital_twins.retrieval import (
    bm25_scores,
    hybrid_search,
    rrf_fuse,
    tokenize,
)


def test_tokenize_lowercase_alphanumeric():
    assert tokenize("Hello, World! 42") == ["hello", "world", "42"]
    assert tokenize("") == []
    assert tokenize(None) == []


def test_bm25_scores_ranks_term_match_higher():
    docs = [
        {"id": "a", "text": "sglang qwen3.8 27b serve"},
        {"id": "b", "text": "unrelated content about cooking"},
        {"id": "c", "text": "sglang serve qwen3.8"},
    ]
    scores = bm25_scores("sglang qwen3.8", docs)
    assert scores["a"] > scores["b"]
    assert scores["c"] > scores["b"]
    assert scores["a"] > 0


def test_bm25_scores_empty_pool():
    assert bm25_scores("q", []) == {}


def test_bm25_scores_no_term_overlap_zero():
    docs = [{"id": "a", "text": "cooking recipes"}]
    assert bm25_scores("sglang", docs)["a"] == 0.0


def test_rrf_fuse_sorts_by_rrf_score():
    vector_rows = [
        {"id": "a", "score": 0.9},
        {"id": "b", "score": 0.5},
    ]
    bm25_map = {"a": 0.1, "b": 0.9}  # BM25 disagrees with vector rank
    fused = rrf_fuse(vector_rows, bm25_map)
    # b wins on BM25 (rank 1) but a wins on vector (rank 1) — RRF sums both.
    assert fused[0]["id"] in {"a", "b"}
    assert fused[0]["rrf_score"] >= fused[1]["rrf_score"]
    assert fused[0]["via"] == "hybrid"


def test_hybrid_search_adds_graph_siblings_to_pool():
    vector_rows = [{"id": "a", "score": 0.9, "text": "sglang serve"}]
    siblings = [{"id": "sib1", "score": 0.0, "text": "sglang qwen3.8"}]
    fused = hybrid_search(vector_rows, "sglang qwen3.8", graph_siblings=siblings)
    ids = {r["id"] for r in fused}
    assert "sib1" in ids
    # sibling carries no vector rank — via is bm25-only
    sib = next(r for r in fused if r["id"] == "sib1")
    assert sib["via"] == "bm25"


def test_hybrid_search_dedupes_siblings_by_id():
    vector_rows = [{"id": "a", "score": 0.9, "text": "sglang"}]
    siblings = [
        {"id": "a", "score": 0.0, "text": "sglang"},  # dup of vector row
        {"id": "sib1", "score": 0.0, "text": "sglang"},
    ]
    fused = hybrid_search(vector_rows, "sglang", graph_siblings=siblings)
    ids = [r["id"] for r in fused]
    assert ids.count("a") == 1
    assert "sib1" in ids
