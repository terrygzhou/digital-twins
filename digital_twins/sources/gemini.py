"""`gemini` source: gemini antigravity conversation index (<db_path> FTS table)."""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path

from .base import Capability, IngestItem, Source
from .session import build_content, to_iso

CAPABILITY = Capability(
    runtime="gemini-conversation-index", credential=None, prefix="gemini:")


def _ns_to_iso(value) -> str:
    """nanoseconds -> ISO-8601 UTC string."""
    if value is None:
        return datetime.now(timezone.utc).isoformat(timespec="microseconds")
    try:
        return datetime.fromtimestamp(int(value) / 1e9, tz=timezone.utc).isoformat(
            timespec="microseconds")
    except (ValueError, OSError, TypeError):
        return datetime.now(timezone.utc).isoformat(timespec="microseconds")


class GeminiSource(Source):
    name = "gemini"
    capability = CAPABILITY

    def __init__(self, entry: dict):
        extra = entry.get("extra") or {}
        self._db_path = str(extra.get("db_path") or "")
        self.db_path = Path(self._db_path).expanduser() if self._db_path else None
        self.window_hours = float(extra.get("window_hours", 24))
        self.min_messages = int(extra.get("min_messages", 1))

    def prerequisites(self) -> list:
        if not self._db_path:
            return [
                "sources.gemini.extra.db_path is not set (gemini conversation index "
                "path) — set it or disable sources.gemini "
                "(env: KB_SOURCES__GEMINI__EXTRA__DB_PATH)"
            ]
        if not self.db_path or not self.db_path.is_file():
            return [
                f"database '{self.db_path}' does not exist — set "
                "sources.gemini.extra.db_path "
                "(env: KB_SOURCES__GEMINI__EXTRA__DB_PATH)"
            ]
        return []

    def read(self, since: str | None):
        import time
        cutoff = time.time() - self.window_hours * 3600
        if self.db_path is None:
            return
        conn = sqlite3.connect(f"file:{self.db_path}?mode=ro", uri=True)
        try:
            # Chunk rows (c1 >= 0) have user_body/agent_body; main rows (c1 = -1)
            # have last_modified_time. Join to get both.
            rows = conn.execute(
                """
                SELECT ch.c0, main.c4, main.c10, main.c11, main.c12,
                       ch.c13, ch.c14
                FROM conversations_fts_content ch
                JOIN conversations_fts_content main
                  ON ch.c0 = main.c0 AND main.c1 = -1
                WHERE ch.c1 >= 0 AND main.c4 >= ?
                ORDER BY main.c4 DESC
                """,
                (cutoff,),
            ).fetchall()
        except sqlite3.OperationalError:
            return
        finally:
            conn.close()

        for row in rows:
            cid, last_mod, title, workspace, project, user_body, agent_body = row
            user_text = (user_body or "").strip()
            agent_text = (agent_body or "").strip()

            if not user_text and not agent_text:
                continue

            # Build content from user/agent bodies
            pairs = []
            if user_text:
                pairs.append(("user", user_text))
            if agent_text:
                pairs.append(("assistant", agent_text))

            if len(pairs) < self.min_messages:
                continue

            content = build_content(pairs, ("user", "assistant"))
            if not content:
                continue

            # last_mod is nanoseconds; convert to ISO
            yield IngestItem(
                key=cid,
                content=content,
                ts=_ns_to_iso(last_mod),
                metadata={
                    "title": title,
                    "workspace": workspace,
                    "project": project,
                },
            )


def factory(entry: dict) -> GeminiSource:
    return GeminiSource(entry)
