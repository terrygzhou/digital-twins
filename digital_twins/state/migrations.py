"""Schema migrations keyed on `PRAGMA user_version`.

`migrate()` must complete before any command runs (constitution VI).

Each migration step runs in its own transaction (per-step `BEGIN`/`COMMIT`)
so a failure mid-step leaves the database in a valid state: the step's
changes are rolled back, and `user_version` only advances after the step
commits. A subsequent `migrate()` call re-runs the failed step from scratch.
"""

from .models import (apply_v1, apply_v2, apply_v3, apply_v4, apply_v6,
                     apply_v7, apply_v8, apply_v9)

MIGRATIONS = [
    # (target user_version, apply function)
    (1, apply_v1),
    (2, apply_v2),
    (3, apply_v3),
    (4, apply_v4),
    (6, apply_v6),          # 025 multi-tenant (additive-only, NFR-15)
    (7, apply_v7),          # 028 deep-research (research_runs table)
    (8, apply_v8),          # EYWA-425 Keycloak identity mirror + oidc_pending
    (9, apply_v9),          # platform-logging: schedules.tenant_id
]

SCHEMA_VERSION = 9


def migrate(conn) -> int:
    """Apply all pending migrations; return the resulting user_version.

    Each step is wrapped in a transaction: `BEGIN` before the apply
    function, `COMMIT` only after it succeeds and the PRAGMA advances.
    On failure the step's changes are rolled back and the exception
    propagates; the database remains at the previous user_version.
    """
    for target, apply in MIGRATIONS:
        if target > user_version(conn):
            try:
                conn.execute("BEGIN")
                apply(conn)
                conn.execute(f"PRAGMA user_version={target}")
                conn.commit()
            except Exception:
                conn.rollback()
                raise
    return user_version(conn)


def user_version(conn) -> int:
    return conn.execute("PRAGMA user_version").fetchone()[0]
