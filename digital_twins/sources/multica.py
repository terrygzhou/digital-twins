"""`multica` source: multica hermes-sessions SQLite store (<dir>/*/  */state.db)."""

from __future__ import annotations

import glob
import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .base import Capability, IngestItem, Source
from .session import build_content, extract_text, to_iso

CAPABILITY = Capability(
    runtime="multica-sqlite-store", credential=None, prefix="multica:")


def _parse_ts(value) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return datetime.fromtimestamp(value, tz=timezone.utc)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


def _flatten_multica(db_path: Path) -> dict:
    """One multica state.db -> {session_id, title, model, started, messages: [(role, text, ts)]}."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        row = conn.execute(
            "SELECT id, title, model, started_at FROM sessions LIMIT 1"
        ).fetchone()
        if not row:
            return {"id": None, "title": None, "model": None,
                    "started": None, "messages": []}
        sid, title, model, started_raw = row
        started = _parse_ts(started_raw)

        msgs = conn.execute(
            """
            SELECT role, content, timestamp
            FROM messages
            WHERE active = 1 AND compacted = 0
            ORDER BY timestamp
            """
        ).fetchall()
    finally:
        conn.close()

    pairs = []
    last_ts = None
    for role, content_json, ts_raw in msgs:
        if role not in ("user", "assistant"):
            continue
        ts = _parse_ts(ts_raw)
        if ts:
            last_ts = ts
        # content may be a JSON string with a "content" field, or plain text
        text = ""
        if content_json:
            try:
                c = json.loads(content_json)
                text = extract_text(c) if isinstance(c, (list, dict)) else str(c)
            except (json.JSONDecodeError, TypeError):
                text = str(content_json)
        text = text.strip()
        if text:
            pairs.append((role, text, ts))

    return {
        "id": sid,
        "title": title,
        "model": model,
        "started": started,
        "last_ts": last_ts,
        "messages": pairs,
    }


class MulticaSource(Source):
    name = "multica"
    capability = CAPABILITY

    def __init__(self, entry: dict):
        extra = entry.get("extra") or {}
        self._sessions_dir = str(extra.get("sessions_dir") or "")
        self.dir = Path(self._sessions_dir).expanduser() if self._sessions_dir else None
        self.window_hours = float(extra.get("window_hours", 24))
        self.min_messages = int(extra.get("min_messages", 4))

    def prerequisites(self) -> list:
        if not self._sessions_dir:
            return [
                "sources.multica.extra.sessions_dir is not set (multica session store "
                "path) — set it or disable sources.multica "
                "(env: KB_SOURCES__MULTICA__EXTRA__SESSIONS_DIR)"
            ]
        if not self.dir or not self.dir.is_dir():
            return [
                f"session store '{self.dir}' does not exist — set "
                "sources.multica.extra.sessions_dir "
                "(env: KB_SOURCES__MULTICA__EXTRA__SESSIONS_DIR)"
            ]
        return []

    def read(self, since: str | None):
        import time
        cutoff = time.time() - self.window_hours * 3600
        if self.dir is None:
            return
        # multica layout: <agent_id>/<user>/<session_id>/state.db
        for db_path in sorted(glob.glob(str(self.dir / "*" / "*" / "*" / "state.db"))):
            db_p = Path(db_path)
            try:
                if db_p.stat().st_mtime < cutoff:
                    continue
            except OSError:
                continue

            data = _flatten_multica(db_p)
            if not data["id"]:
                continue
            if len(data["messages"]) < self.min_messages:
                continue

            content = build_content(
                [(r, t) for r, t, _ in data["messages"]], ("user", "assistant"))
            if not content:
                continue

            last = data["last_ts"] or data["started"]
            # Derive agent/user from path: <agent_id>/<user>/<session_id>/state.db
            parts = db_p.parent.parent.name, db_p.parent.name
            agent_id, user_name = parts[0], parts[1]

            yield IngestItem(
                key=data["id"],
                content=content,
                ts=to_iso(last),
                metadata={
                    "agent": agent_id,
                    "user": user_name,
                    "title": data["title"],
                    "model": data["model"],
                },
            )


def factory(entry: dict) -> MulticaSource:
    return MulticaSource(entry)
