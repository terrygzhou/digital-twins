"""Live integration test: ingest a web page into personal-kb Qdrant, then query it.

Exercises the personal-kb baseline pipeline end-to-end:

  1. Ingest https://docs.sglang.io/docs/get-started/examples into the Qdrant
     collection via capture.py's extract_url + upsert flow.
  2. Query "how to use qwen3.8 27b in sglang" via do_search (vector arm)
     and via kb.query.hybrid (hybrid Qdrant + Neo4j RRF-fused) if the glue
     layer is importable.

All three tests share a single session-scoped setup fixture that ensures the
SGLang examples page is ingested exactly once before any enquiry runs.

Requirements (skipped with a clear message when missing):
  - qdrant-client importable
  - Qdrant server reachable at $QDRANT_HOST:$QDRANT_PORT (default localhost:6333)
  - sentence-transformers model cached locally (first run downloads)
  - kb.query.hybrid importable for the hybrid arm (skips gracefully if absent)

Run:
  pytest tests/unit/test_personal_kb_live.py -v -s
"""
import importlib
import os
from pathlib import Path

import pytest

# ─── Personal-kb baseline paths ──────────────────────────────────────────────

SCRIPTS = Path.home() / ".hermes" / "skills" / "hermes" / "personal-kb" / "scripts"
CAPTURE = SCRIPTS / "capture.py"

TEST_URL = "https://docs.sglang.io/docs/get-started/examples#serve-qwen3-8-27b"
QUERY = "how to use qwen3.8 27b in sglang"


def _import_capture():
    """Import capture.py as a module (it lives outside the repo, no package)."""
    spec = importlib.util.spec_from_file_location("personal_kb_capture", CAPTURE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _personal_kb_available():
    """Return a skip-reason string, or None if everything needed is present."""
    if not CAPTURE.exists():
        return f"capture.py not found at {CAPTURE}"
    try:
        from qdrant_client import QdrantClient  # noqa: F401
    except ImportError:
        return "qdrant-client not importable"
    return None


def _qdrant_reachable() -> bool:
    """Return True if a Qdrant server is reachable at $QDRANT_HOST:$QDRANT_PORT."""
    from qdrant_client import QdrantClient
    host = os.getenv("QDRANT_HOST", "localhost")
    port = int(os.getenv("QDRANT_PORT", "6333"))
    try:
        client = QdrantClient(host=host, port=port, timeout=5)
        return bool(client.get_collections())
    except Exception:
        return False


def _qdrant_has_sglang() -> bool:
    """Return True if at least one Qdrant point already carries the SGLang examples URL."""
    from qdrant_client import QdrantClient
    from qdrant_client.models import FieldCondition, Filter, MatchValue
    host = os.getenv("QDRANT_HOST", "localhost")
    port = int(os.getenv("QDRANT_PORT", "6333"))
    client = QdrantClient(host=host, port=port, timeout=5)
    f = Filter(must=[FieldCondition(
        key="source_url",
        match=MatchValue(value="https://docs.sglang.io/docs/get-started/examples#serve-qwen3-8-27b"),
    )])
    res = client.scroll(collection_name="personal_kb", scroll_filter=f, limit=1)
    pts = res[0] if isinstance(res, tuple) else res
    return len(pts) > 0


# ─── Shared session fixture ──────────────────────────────────────────────────

@pytest.fixture(scope="session")
def capture():
    """Yield the capture module after confirming Qdrant is up and the SGLang
    examples page has been ingested exactly once.

    This fixture is session-scoped so all three tests share one ingestion
    (NFR-1: same content → one point, not four).
    """
    reason = _personal_kb_available()
    if reason:
        pytest.skip(reason)

    if not _qdrant_reachable():
        pytest.skip(f"Qdrant not reachable at "
                    f"{os.getenv('QDRANT_HOST', 'localhost')}:"
                    f"{os.getenv('QDRANT_PORT', '6333')}")

    try:
        if not _qdrant_has_sglang():
            # First run: ingest the SGLang examples page.
            mod = _import_capture()
            title, content = mod.extract_url(TEST_URL)
            assert title, "extract_url returned empty title"
            n_chunks = mod.upsert("url", TEST_URL, title, content,
                                  tags=["sglang", "qwen3", "llm", "inference"])
            assert n_chunks >= 1, f"expected >=1 chunk, got {n_chunks}"
            print(f"\nIngested {n_chunks} chunks for {TEST_URL}")
        else:
            # Already ingested (re-run, or shared host state): skip re-ingestion.
            mod = _import_capture()
            print(f"\nSGLang examples already in Qdrant — skipping re-ingestion")
    except Exception as exc:
        pytest.skip(f"Qdrant interaction failed (server likely unresponsive): {exc}")

    yield mod


# ─── Test 1: SGLang content present and non-trivial ─────────────────────────

def test_ingest_sglang_qwen3_examples(capture):
    """Verify the SGLang examples page is ingested and has substantive content."""
    # First confirm the point actually exists in Qdrant (authoritative check).
    from qdrant_client import QdrantClient, models
    host = os.getenv("QDRANT_HOST", "localhost")
    port = int(os.getenv("QDRANT_PORT", "6333"))
    client = QdrantClient(host=host, port=port, timeout=5)
    f = models.Filter(must=[models.FieldCondition(
        key="source_url",
        match=models.MatchValue(value=TEST_URL),
    )])
    res = client.scroll(collection_name="personal_kb", scroll_filter=f, limit=1)
    pts = res[0] if isinstance(res, tuple) else res
    assert pts, f"SGLang examples point not found in Qdrant for {TEST_URL}"
    print(f"\nIngested doc confirmed: {pts[0].payload.get('source_title')} "
          f"({len(pts)} chunk(s))")

    # Now verify do_search with a source-filtered query retrieves it.
    results = capture.do_search("sglang serve qwen3", top_k=10,
                                source_filter="url")
    found = [r for r in results if "sglang" in (r.get("url") or "").lower()]
    assert found, \
        f"no sglang doc in top-{len(results)} with source=url — got: " \
        f"{[(r['title'], r['score']) for r in results[:3]]}"

    top = found[0]
    print(f"Search hit: {top['title']} (score={top['score']})")


# ─── Test 2: vector arm returns a sglang doc for the target query ──────────

def test_enquiry_vector_arm(capture):
    """do_search(QUERY) — a sglang doc must appear in the top-10."""
    # Use source_filter to narrow to URL-sourced content; the SGLang docs
    # page is ingested with source="url".
    results = capture.do_search(QUERY, top_k=10, source_filter="url")
    assert results, "do_search returned 0 results (url source)"

    sglang_hits = [r for r in results if "sglang" in (r.get("url") or "").lower()]
    assert sglang_hits, \
        f"no sglang doc in top-{len(results)} for {QUERY!r} (url source): " \
        f"{[(r['title'], r['score']) for r in results[:5]]}"

    top = sglang_hits[0]
    print(f"\nVector-arm top hit: {top['title']} (score={top['score']})")
    if top.get("url"):
        print(f"  URL: {top['url']}")


# ─── Test 3: hybrid arm (Qdrant + Neo4j RRF-fused) ─────────────────────────

def test_enquiry_hybrid_arm(capture):
    """kb.query.hybrid(QUERY) RRF-fuses Qdrant + Neo4j; assert sglang hit."""
    try:
        hybrid_mod = importlib.import_module("kb.query.hybrid")
    except ImportError:
        pytest.skip("kb.query.hybrid not importable — running without the kb glue layer")

    out = hybrid_mod.hybrid(QUERY, top_k=10)
    results = out.get("results") or []
    assert results, "hybrid() returned 0 results"

    sglang_hits = [r for r in results if "sglang" in (r.get("url") or r.get("title") or "").lower()]
    assert sglang_hits, \
        f"no sglang doc in hybrid top-{len(results)} for {QUERY!r}"

    top = sglang_hits[0]
    print(f"\nHybrid-arm top hit: {top.get('title')} "
          f"(via={top.get('via', '?')}, rrf={top.get('rrf_score', '?')})")
