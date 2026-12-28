"""hermesprofiles source: reads profile state.db files directly (no CLI)."""
import sqlite3
import time

import pytest

from digital_twins.sources import build


def _make_db(path, sessions):
    """sessions: [(session_id, title, started_at_epoch, message_count,
    [(role, content), ...])]"""
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE sessions (id TEXT, title TEXT, "
                 "started_at REAL, model TEXT, message_count INTEGER)")
    conn.execute("CREATE TABLE messages (session_id TEXT, role TEXT, "
                 "content TEXT, timestamp REAL)")
    for sid, title, started, n, msgs in sessions:
        conn.execute("INSERT INTO sessions VALUES (?,?,?,?,?)",
                     (sid, title, started, "test-model", n))
        for role, content in msgs:
            conn.execute("INSERT INTO messages VALUES (?,?,?,?)",
                         (sid, role, content, started + 1))
    conn.commit()
    conn.close()


def test_missing_hermes_home_is_prerequisite(monkeypatch):
    monkeypatch.delenv("HERMES_HOME", raising=False)
    source = build("hermesprofiles", {})
    assert source.prerequisites()
    assert "HERMES_HOME" in source.prerequisites()[0]


def test_reads_default_and_profile_dbs(monkeypatch, tmp_path):
    now = time.time()
    home = tmp_path / ".hermes"
    home.mkdir()
    _make_db(home / "state.db", [
        ("sess-default", "Default chat", now - 3600, 2,
         [("user", "hello from default"), ("assistant", "hi back")]),
    ])
    prof = home / "profiles" / "work"
    prof.mkdir(parents=True)
    _make_db(prof / "state.db", [
        ("sess-work", "Work chat", now - 3600, 2,
         [("user", "hello from work"), ("tool", "tool output ignored")]),
    ])
    monkeypatch.setenv("HERMES_HOME", str(home))
    source = build("hermesprofiles", {})
    assert source.prerequisites() == []
    items = list(source.read(None))
    keys = {i.key for i in items}
    assert keys == {"default/sess-default", "work/sess-work"}
    work = next(i for i in items if i.key == "work/sess-work")
    assert "hello from work" in work.content
    assert "tool output ignored" not in work.content
    assert work.metadata["profile"] == "work"


def test_min_messages_skips_trivial_sessions(monkeypatch, tmp_path):
    now = time.time()
    home = tmp_path / ".hermes"
    home.mkdir()
    _make_db(home / "state.db", [
        ("sess-1", "Trivial", now - 3600, 1, [("user", "hi")]),
    ])
    monkeypatch.setenv("HERMES_HOME", str(home))
    source = build("hermesprofiles", {"extra": {"min_messages": 2}})
    assert list(source.read(None)) == []
