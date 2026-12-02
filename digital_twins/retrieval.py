"""Hybrid retrieval: BM25 + vector fusion + entity/graph hop.

Phase 1 (EYWA-76) — the retrieval-quality pass on top of the 025/026
tenant-binding path.  The vector arm (Qdrant ``query_points``) is the
primary signal; this module adds the two arms that make short,
name-dense queries answerable:

  * **BM25** — a bounded in-process Okapi BM25 over the candidate pool
    (the vector hits + any graph-expanded siblings).  No external
    dependency; the pool is small (≤ ``limit`` + graph siblings) so the
    scoring is cheap and bounded.
  * **RRF fusion** — Reciprocal Rank Fusion over the vector rank and the
    BM25 rank (``k = 60``), the standard hybrid-retrieval combiner.
  * **Entity/graph hop** — sibling ``SourceItem`` rows in the same
    channel, expanded via :mod:`digital_twins.ingest.graph_query`.
    The hop enriches the candidate pool so BM25 can score graph-related
    content that the vector arm missed.

The module is deliberately **additive and pure**: it takes already-fetched
rows and a query string, and returns a sorted list.  It does no I/O of its
own (the caller owns the Qdrant/Neo4j/embedder seams), so it is unit-testable
without any live stores.
"""
from __future__ import annotations

import math
import re

# RRF constant (standard default; 60 is the value used by the reference
# hybrid-retrieval literature).
RRF_K = 60

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def tokenize(text: str) -> list[str]:
    """Lowercase word tokenizer (alphanumeric runs)."""
    if not isinstance(text, str):
        return []
    return _TOKEN_RE.findall(text.lower())


def bm25_scores(query: str, docs: list[dict]) -> dict:
    """Okapi BM25 over a candidate pool.

    ``docs`` is a list of row dicts; each row must carry ``id`` (the
    document key) and ``text`` (the text to score).  Returns
    ``{doc_id: score}``.  Rows with no text contribute 0.

    BM25 parameters: ``k1 = 1.5``, ``b = 0.75`` (the standard defaults).
    """
    if not docs:
        return {}
    tokenized = [(d.get("id"), tokenize(d.get("text") or "")) for d in docs]
    tokenized = [(i, toks) for i, toks in tokenized if i is not None]
    if not tokenized:
        return {}

    # Document lengths + average document length.
    doc_lens = [len(toks) for _, toks in tokenized]
    avgdl = sum(doc_lens) / len(doc_lens) if doc_lens else 0.0

    # Document frequency per term.
    df: dict[str, int] = {}
    for _, toks in tokenized:
        for term in set(toks):
            df[term] = df.get(term, 0) + 1
    n_docs = len(tokenized)

    q_terms = tokenize(query)
    scores: dict = {}
    for doc_id, toks in tokenized:
        if not toks:
            scores[doc_id] = 0.0
            continue
        tf: dict[str, int] = {}
        for t in toks:
            tf[t] = tf.get(t, 0) + 1
        dl = len(toks)
        score = 0.0
        for term in q_terms:
            if term not in tf:
                continue
            f = tf[term]
            idf = math.log(1 + (n_docs - df.get(term, 0) + 0.5) / (df.get(term, 0) + 0.5))
            denom = f + 1.5 * (1 - 0.75 + 0.75 * dl / (avgdl or 1.0))
            score += idf * (f * (1.5 + 1) / denom)
        scores[doc_id] = score
    return scores


def rrf_fuse(vector_rows: list[dict], bm25_map: dict, k: int = RRF_K,
             pool: list[dict] | None = None) -> list[dict]:
    """Reciprocal Rank Fusion over the vector rank and the BM25 rank.

    ``vector_rows`` is the vector-arm result list (already sorted by
    vector score, best first) — its position is the vector rank.
    ``bm25_map`` is ``{doc_id: bm25_score}``.  ``pool`` is the full
    candidate pool (vector rows + graph-hop siblings); when omitted it
    defaults to ``vector_rows``.  Returns a new list of rows (the same
    dicts, with an added ``rrf_score`` and ``via`` field) sorted by RRF
    score descending.

    The vector rank is the position in ``vector_rows``; the BM25 rank is
    the position in the BM25-sorted pool.  A row present in only one arm
    still gets the other arm's contribution as 0.
    """
    if pool is None:
        pool = vector_rows
    # Rank maps (1-indexed).
    vector_rank = {row.get("id"): i + 1 for i, row in enumerate(vector_rows)}
    bm25_rank = {
        doc_id: i + 1
        for i, (doc_id, _) in enumerate(
            sorted(bm25_map.items(), key=lambda kv: kv[1], reverse=True)
        )
    }
    fused = []
    for row in pool:
        doc_id = row.get("id")
        r_vec = vector_rank.get(doc_id)
        r_bm25 = bm25_rank.get(doc_id)
        rrf = 0.0
        if r_vec is not None:
            rrf += 1.0 / (k + r_vec)
        if r_bm25 is not None:
            rrf += 1.0 / (k + r_bm25)
        via = "hybrid" if (r_vec is not None and r_bm25 is not None) else (
            "vector" if r_vec is not None else "bm25")
        new_row = dict(row)
        new_row["rrf_score"] = rrf
        new_row["via"] = via
        fused.append(new_row)
    fused.sort(key=lambda r: r.get("rrf_score", 0.0), reverse=True)
    return fused


def hybrid_search(vector_rows: list[dict], query: str,
                  graph_siblings: list[dict] | None = None) -> list[dict]:
    """Fuse the vector arm with BM25 (+ optional graph-hop siblings).

    ``vector_rows`` is the vector-arm result list (best first).
    ``graph_siblings`` is an optional list of sibling rows (from the
    entity/graph hop) to add to the candidate pool — they are scored by
    BM25 but carry no vector rank (their ``score`` is 0).

    Returns the fused, sorted list.  Rows keep their original ``score``
    (the vector score) and gain ``rrf_score`` + ``via``.
    """
    pool = list(vector_rows)
    if graph_siblings:
        existing_ids = {r.get("id") for r in pool}
        for sib in graph_siblings:
            if sib.get("id") not in existing_ids:
                pool.append(sib)
    bm25_map = bm25_scores(query, pool)
    # BM25-only rows (graph siblings not in the vector arm) get a vector
    # rank of None — they enter the pool via BM25 only.  ``vector_rows``
    # (the original vector arm) is passed as the vector-rank source so
    # siblings carry no vector rank.
    return rrf_fuse(vector_rows, bm25_map, pool=pool)
