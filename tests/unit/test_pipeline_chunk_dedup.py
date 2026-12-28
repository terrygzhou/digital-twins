"""Cross-item chunk dedup (chunk_hash): a chunk already in the collection
is skipped even under a different item_key, and duplicates within one
batch collapse. Fail-open when the scroll lookup fails."""
from __future__ import annotations

from types import SimpleNamespace

from digital_twins.ingest import pipeline
from digital_twins.ingest.pipeline import _chunk_hash, run_pipeline
from digital_twins.state.db import connect
from digital_twins.state import migrations
from digital_twins.health import QDRANT_COLLECTION
from qdrant_client import models as qm


class _Source:
    class capability:
        prefix = "fake://"

    def __init__(self, items):
        self._items = items

    def prerequisites(self):
        return []

    def read(self, since=None):
        for key, content in self._items:
            yield _Item(key, content)

    def close(self):
        pass


class _Item:
    def __init__(self, key, content, ts="2026-01-01T00:00:00Z"):
        self.key = key
        self.content = content
        self.ts = ts
        self.metadata = {}


class DedupQdrant:
    """Fake Qdrant with a scroll() returning preset existing chunk_hashes."""

    def __init__(self, existing_hashes=(), scroll_raises=False):
        self.upserts = []  # payload lists, one per upsert call
        self.existing = set(existing_hashes)
        self.scroll_raises = scroll_raises
        self.index_calls = []

    def collection_exists(self, name):
        return name == QDRANT_COLLECTION

    def create_collection(self, name, vectors_config):
        pass

    def get_collection(self, name):
        params = type("Params", (), {
            "vectors": qm.VectorParams(
                size=384, distance=qm.Distance.COSINE)})
        config = type("Config", (), {"params": params})()
        return type("Info", (), {"config": config})()

    def create_payload_index(self, coll, field_name, field_schema):
        self.index_calls.append(field_name)

    def scroll(self, coll, scroll_filter=None, limit=256, with_payload=None,
               offset=None):
        if self.scroll_raises:
            raise RuntimeError("boom")
        pts = [SimpleNamespace(payload={"chunk_hash": h})
               for h in self.existing]
        return pts, None

    def upsert(self, coll, points, wait=None):
        self.upserts.append([p.payload for p in points])


def _cfg():
    return {
        "state_dir": "/tmp/x",
        "config_dir": "/tmp/y",
        "embedding": {"model": "BAAI/bge-small-en-v1.5", "device": "cpu"},
        "chunking": {"max_chars": 200, "overlap": 20},
        "pipeline": {"sub_batch_size": 0},
        "extraction": {
            "enabled": False, "max_text_chars": 12000,
            "prompt_version": "", "concurrency": 1,
        },
        "sources": {"fake": {"enabled": True}},
    }


def _run(tmp_path, monkeypatch, items, fake_q):
    monkeypatch.setattr(pipeline, "build_source",
                        lambda name, entry: _Source(items))
    monkeypatch.setattr(pipeline, "model_dimension", lambda model: 384)
    monkeypatch.setattr(pipeline, "preflight", lambda cfg: None)
    monkeypatch.setattr(pipeline, "_run_extraction", lambda *a, **kw: None)
    monkeypatch.setattr(pipeline, "chunk_text",
                        lambda content, mc, ov: [content])
    state_dir = tmp_path / "state"
    state_dir.mkdir()
    conn = connect(state_dir)
    migrations.migrate(conn)
    summary = run_pipeline(_cfg(), conn, fake_q,
                           embedder=lambda texts: [[0.0] * 384 for _ in texts],
                           neo4j=None)
    hw = conn.execute(
        "SELECT last_key FROM highwater WHERE source='fake'").fetchall()
    conn.close()
    return summary, hw


def test_chunk_hash_is_whitespace_normalized():
    assert _chunk_hash("hello   world\n") == _chunk_hash("hello world")


def test_duplicate_chunk_under_different_item_key_skipped(tmp_path, monkeypatch):
    fake = DedupQdrant(existing_hashes=[_chunk_hash("same content")])
    summary, hw = _run(tmp_path, monkeypatch,
                       [("item-1", "same content"), ("item-2", "same content")],
                       fake)
    assert summary.status == "ok"
    assert summary.points == 0
    assert fake.upserts == []
    assert fake.index_calls == ["chunk_hash"]
    assert len(hw) == 2  # highwater still advances for both items


def test_within_batch_duplicate_collapses(tmp_path, monkeypatch):
    fake = DedupQdrant()
    summary, hw = _run(tmp_path, monkeypatch,
                       [("item-1", "same content"), ("item-2", "same content")],
                       fake)
    assert summary.points == 1
    assert len(fake.upserts) == 1 and len(fake.upserts[0]) == 1
    assert fake.upserts[0][0]["chunk_hash"] == _chunk_hash("same content")
    assert len(hw) == 2


def test_dedup_lookup_failure_is_fail_open(tmp_path, monkeypatch):
    fake = DedupQdrant(scroll_raises=True)
    summary, _ = _run(tmp_path, monkeypatch,
                      [("item-1", "alpha"), ("item-2", "beta")], fake)
    assert summary.points == 2
