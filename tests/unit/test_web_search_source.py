"""EYWA-429 T2: search `source` body filter (server-side, pre-limit)."""
from __future__ import annotations

from tests.unit.test_web_app_kb import (
    web_app, _http_post, _seed_points, _seed_embed_pool,
)


def test_search_source_filter_narrows_at_api(web_app):
    _app, _db, host, port, token = web_app
    _seed_points(_app)
    _seed_embed_pool(_app)
    code, parsed, raw = _http_post(
        host, port, "/api/kb/search",
        {"query": "find me", "limit": 10, "source": "hermes"},
        headers={"Authorization": f"Bearer {token}"})
    assert code == 200, raw[:300]
    results = parsed["results"]
    assert results, "hermes points exist in the seed"
    assert {r["source"] for r in results} == {"hermes"}


def test_search_blank_source_is_unfiltered(web_app):
    _app, _db, host, port, token = web_app
    _seed_points(_app)
    _seed_embed_pool(_app)
    code, parsed, raw = _http_post(
        host, port, "/api/kb/search",
        {"query": "find me", "limit": 10, "source": "  "},
        headers={"Authorization": f"Bearer {token}"})
    assert code == 200, raw[:300]
    assert len(parsed["results"]) >= 2
