"""EYWA-429 T2: chat `history` — sanitised, capped, prepended to prompt."""
from __future__ import annotations

import http.client
import json
import socket
import threading
import time

import pytest

from digital_twins.accounts import create_account
from digital_twins.auth import create_session
from digital_twins.state import db as state_db
from tests.unit.test_web_app_kb import _http_post, _seed_points, _seed_embed_pool


@pytest.fixture
def web_app(tmp_path):
    db = state_db.connect(tmp_path)
    create_account(db, "web-user@example.com", "pw", role="reader")
    token = create_session(db, "web-user@example.com")[0]
    from digital_twins.web.app import build_web_app, serve
    cfg = {"state_dir": str(tmp_path), "sources": {},
           "llm": {"endpoint": "http://llm.test", "model": "fake-model",
                   "api_key": "k"}}
    app = build_web_app(db, cfg, host="127.0.0.1", port=0)
    threading.Thread(target=serve, args=(app,), daemon=True).start()
    host, port = app.server_address[:2]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1):
                break
        except OSError:
            time.sleep(0.05)
    yield app, db, host, port, token
    app.shutdown(); app.server_close(); db.close()


def test_chat_history_prepended_and_sanitised(web_app, monkeypatch):
    _app, _db, host, port, token = web_app
    _seed_points(_app)
    _seed_embed_pool(_app)
    captured = {}

    class FakeLLM:
        def complete(self, prompt):
            captured["prompt"] = prompt
            return "grounded answer"

    monkeypatch.setattr("digital_twins.ingest.llm.build_llm_client",
                        lambda cfg: FakeLLM())
    code, parsed, raw = _http_post(
        host, port, "/api/kb/chat",
        {"query": "follow-up?", "history": [
            {"role": "user", "content": "first question"},
            {"role": "assistant", "content": "first answer"},
            {"role": "system", "content": "drop me"},
            {"role": "user", "content": "x" * 5000},
            "not-a-dict",
        ]},
        headers={"Authorization": f"Bearer {token}"})
    assert code == 200, raw[:300]
    assert parsed["answer"] == "grounded answer"
    prompt = captured["prompt"]
    assert "Prior conversation:" in prompt
    assert "User: first question" in prompt
    assert "Assistant: first answer" in prompt
    assert "drop me" not in prompt
    assert "x" * 100 not in prompt
    assert prompt.index("Prior conversation:") < prompt.index("Question: follow-up?")
