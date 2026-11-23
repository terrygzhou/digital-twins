"""`opencode` source: opencode SQLite session store (<db_path> session+message tables)."""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .base import Capability, IngestItem, Source
from .session import build_content, to_iso

CAPABILITY = Capability(
    runtime="opencode-sqlite-store", credential=None, prefix="opencode:")


def _epoch_ms_to_iso(value) -> str:
    """epoch-millis int -> ISO-8601 UTC string."""
    if value is None:
        return datetime.now(timezone.utc).isoformat(timespec="microseconds")
    try:
        return datetime.fromtimestamp(int(value) / 1000, tz=timezone.utc).isoformat(
            timespec="microseconds")
    except (ValueError, OSError):
        return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class OpencodeSource(Source):
    name = "opencode"
    capability = CAPABILITY

    def __init__(self, entry: dict):
        extra = entry.get("extra") or {}
        self._db_path = str(extra.get("db_path") or "")
        self.db_path = Path(self._db_path).expanduser() if self._db_path else None
        self.window_hours = float(extra.get("window_hours", 24))
        self.min_messages = int(extra.get("min_messages", 4))

    def prerequisites(self) -> list:
        if not self._db_path:
            return [
                "sources.opencode.extra.db_path is not set (opencode SQLite path) "
                "— set it or disable sources.opencode "
                "(env: KB_SOURCES__OPENCODE__EXTRA__DB_PATH)"
            ]
        if not self.db_path or not self.db_path.is_file():
            return [
                f"database '{self.db_path}' does not exist — set "
                "sources.opencode.extra.db_path "
                "(env: KB_SOURCES__OPENCODE__EXTRA__DB_PATH)"
            ]
        return []

    def read(self, since: str | None):
        import time
        cutoff_ms = int((time.time() - self.window_hours * 3600) * 1000)
        if self.db_path is None:
            return
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        try:
            rows = conn.execute(
                """
                SELECT s.id, s.title, s.model, s.time_updated,
                       (SELECT COUNT(*) FROM message m WHERE m.session_id = s.id)
                FROM session s
                WHERE s.time_updated >= ?
                ORDER BY s.time_updated DESC
                """,
                (cutoff_ms,),
            ).fetchall()
        finally:
            conn.close()

        for row in rows:
            sid, title, model_json, time_updated, msg_count = row
            if msg_count < self.min_messages:
                continue
            if not title:
                continue

            # Read messages for this session
            conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
            try:
                msgs = conn.execute(
                    """
                    SELECT m.data, p.data
                    FROM message m
                    JOIN part p ON p.message_id = m.id
                    WHERE m.session_id = ?
                    ORDER BY m.time_created
                    """,
                    (sid,),
                ).fetchall()
            finally:
                conn.close()

            pairs = []
            for msg_json, part_json in msgs:
                try:
                    msg_data = json.loads(msg_json) if msg_json else {}
                except json.JSONDecodeError:
                    continue
                role = msg_data.get("role")
                if role not in ("user", "assistant"):
                    continue
                try:
                    part_data = json.loads(part_json) if part_json else {}
                except json.JSONDecodeError:
                    continue
                text = (part_data.get("text") or "").strip()
                if text:
                    pairs.append((role, text))

            if len(pairs) < self.min_messages:
                continue
            content = build_content(pairs, ("user", "assistant"))
            if not content:
                continue

            model_name = None
            if model_json:
                try:
                    model_name = json.loads(model_json).get("id")
                except (json.JSONDecodeError, AttributeError):
                    pass

            yield IngestItem(
                key=sid,
                content=content,
                ts=_epoch_ms_to_iso(time_updated),
                metadata={
                    "title": title,
                    "model": model_name,
                },
            )


def factory(entry: dict) -> OpencodeSource:
    return OpencodeSource(entry)
