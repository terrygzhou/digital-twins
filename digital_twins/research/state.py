"""028 Deep Research — research_runs table helpers.

The ``research_runs`` table is created by ``state.db.create_research_runs_table``
(idempotent) and also applied by the ``apply_v7`` migration (6→7).
"""

from __future__ import annotations

import sqlite3

DDL = """\
CREATE TABLE IF NOT EXISTS research_runs (
    run_id              TEXT PRIMARY KEY,
    topic               TEXT NOT NULL,
    provider            TEXT NOT NULL,
    status              TEXT NOT NULL,
    created_at          TEXT NOT NULL,
    finished_at         TEXT,
    ingested_point_ids  TEXT,
    answer              TEXT,
    error               TEXT
);
"""


def create_research_runs_table(conn: sqlite3.Connection) -> None:
    """Idempotently create the ``research_runs`` table."""
    conn.execute(DDL)
    conn.commit()
