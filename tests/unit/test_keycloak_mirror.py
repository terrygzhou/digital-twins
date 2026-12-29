"""Mirror + accounts helpers (T1.3 / T2.3)."""
from __future__ import annotations
import pytest
from digital_twins.state.db import connect
from digital_twins.state.migrations import migrate, user_version, SCHEMA_VERSION
from digital_twins.accounts import (create_account, get_account_by_external,
                                    get_account_by_tenant_email,
                                    set_role_for_keycloak)
from digital_twins.keycloak.mirror import map_roles, mirror


@pytest.fixture
def db(tmp_path):
    conn = connect(tmp_path)
    yield conn
    conn.close()


def _tenant(db, slug, status="active"):
    db.execute("INSERT INTO tenants (slug,name,status,qdrant_collection,neo4j_database,created_at)"
               " VALUES (?,?,?,?,?,datetime('now'))", (slug, slug, status, f"kb-{slug}", slug))
    db.commit()
    return db.execute("SELECT id FROM tenants WHERE slug=?", (slug,)).fetchone()[0]


def test_map_roles_highest_wins():
    assert map_roles(["dt-reader"]) == "reader"
    assert map_roles(["dt-scheduler", "dt-admin"]) == "admin"
    assert map_roles(["dt-scheduler"]) == "scheduler"
    assert map_roles([]) == "reader"


def test_mirror_creates_passwordless_and_syncs_role(db):
    tid = _tenant(db, "keyva")
    assert mirror(db, realm_slug="keyva", tenant_id=tid, subject="s1",
                  email="u@k", realm_roles=["dt-admin"]) == "u@k"
    row = get_account_by_external(db, "keyva", "s1")
    assert row[2] == "admin" and row[4] is None and row[3] == tid
    mirror(db, realm_slug="keyva", tenant_id=tid, subject="s1",
           email="u@k", realm_roles=["dt-scheduler"])
    assert get_account_by_external(db, "keyva", "s1")[2] == "scheduler"


def test_mirror_same_email_two_tenants(db):
    t1, t2 = _tenant(db, "keyva"), _tenant(db, "other")
    mirror(db, realm_slug="keyva", tenant_id=t1, subject="s1", email="same@e", realm_roles=[])
    mirror(db, realm_slug="other", tenant_id=t2, subject="s2", email="same@e", realm_roles=[])
    assert get_account_by_tenant_email(db, t1, "same@e") is not None
    assert get_account_by_tenant_email(db, t2, "same@e") is not None


def test_set_role_for_keycloak_bypasses_last_admin(db):
    create_account(db, "only@e", "pw")  # first -> admin
    set_role_for_keycloak(db, 1, "only@e", "reader")  # no LastAdminError
    assert get_account_by_tenant_email(db, 1, "only@e")[2] == "reader"


def test_v8_migration_preserves_rows_and_is_idempotent(db):
    assert user_version(db) == 8 == SCHEMA_VERSION
    create_account(db, "keep@e", "pw")
    assert migrate(db) == 8
    assert get_account_by_tenant_email(db, 1, "keep@e") is not None
    cols = {r[1] for r in db.execute("PRAGMA table_info(accounts)")}
    assert {"external_realm", "external_subject"} <= cols
    assert "oidc_pending" in {r[0] for r in db.execute(
        "SELECT name FROM sqlite_master WHERE type='table'")}
