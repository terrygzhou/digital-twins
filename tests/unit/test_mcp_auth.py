"""T003 (RED): mcp_authenticator — MCP credential gate (feature 004, R1).

Mirrors 003's ``_auth_checker`` credential order (cli.py) but returns
``(bool, tenant_id | None, email_or_reason | None)`` so the MCP
executor (T010) can resolve the caller's role via
``accounts.get_role``.

Credential order (identical to 003):
  1. ``DT_SERVICE_TOKEN`` env + ``hmac.compare_digest`` → service account
     email (the ``mcp.service_account_email`` knob, default ``"system"``),
     scoped to the install tenant (id 1).
  2. Per-tenant service token (T019) → the issuing tenant's id;
     ``account_email`` stays ``None`` (a service token mints no
     account).
  3. ``verify_personal_token(db, token)`` → the token's account email,
     scoped to the install tenant (id 1).
  4. ``verify_session(db, token)`` → the session's account email,
     scoped to the install tenant (id 1).

Fail-closed semantics (mirroring 003's checker):
- missing / no ``Bearer`` prefix / unknown credential →
  ``(False, None, None)``
- a *known* credential whose account no longer exists →
  ``(False, None, reason)`` where ``reason`` is a non-empty string
  naming the failure (403-class denial, not a 401-class
  unknown-credential denial).
"""

import os

import pytest

from digital_twins.accounts import create_account
from digital_twins.auth import create_personal_token, create_session
from digital_twins.state.db import connect
from digital_twins.state.migrations import migrate


# ---------------------------------------------------------------------------
# fixtures / helpers
# ---------------------------------------------------------------------------

@pytest.fixture()
def db(tmp_path):
    """A migrated (v3) state DB with accounts / personal_tokens / sessions."""
    conn = connect(tmp_path)
    migrate(conn)
    yield conn
    conn.close()


@pytest.fixture(autouse=True)
def _clean_service_env(monkeypatch):
    """Ensure DT_SERVICE_TOKEN is absent unless a test sets it explicitly."""
    monkeypatch.delenv("DT_SERVICE_TOKEN", raising=False)


def _bearer(token: str) -> dict:
    return {"Authorization": f"Bearer {token}"}


# ---------------------------------------------------------------------------
# T003: mcp_authenticator returns a callable with the right contract
# ---------------------------------------------------------------------------

def test_returns_callable(db):
    """mcp_authenticator(db) returns a callable authenticate(headers)."""
    from digital_twins.mcp.auth import mcp_authenticator
    auth = mcp_authenticator(db)
    assert callable(auth)


def test_callable_returns_tuple(db):
    """authenticate(headers) always returns a 3-tuple
    (bool, tenant_id|None, email_or_reason|None)."""
    from digital_twins.mcp.auth import mcp_authenticator
    auth = mcp_authenticator(db)
    # No Authorization header at all → missing credential →
    # (False, None, None)
    result = auth({})
    assert isinstance(result, tuple)
    assert len(result) == 3
    ok, tenant_id, email_or_reason = result
    assert ok is False
    assert tenant_id is None
    assert email_or_reason is None


# ---------------------------------------------------------------------------
# T003: valid personal token → (True, <email>)
# ---------------------------------------------------------------------------

def test_valid_personal_token(db):
    """A live personal token authenticates to its account's email."""
    from digital_twins.mcp.auth import mcp_authenticator
    create_account(db, "alice@example.com", "pw-alice")
    _tid, plaintext = create_personal_token(db, "alice@example.com")
    auth = mcp_authenticator(db)
    ok, tenant_id, email = auth(_bearer(plaintext))
    assert ok is True
    assert tenant_id == 1
    assert email == "alice@example.com"


# ---------------------------------------------------------------------------
# T003: valid session token → (True, <email>)
# ---------------------------------------------------------------------------

def test_valid_session_token(db):
    """A live session token authenticates to its account's email."""
    from digital_twins.mcp.auth import mcp_authenticator
    create_account(db, "bob@example.com", "pw-bob")
    plaintext, _expires = create_session(db, "bob@example.com")
    auth = mcp_authenticator(db)
    ok, tenant_id, email = auth(_bearer(plaintext))
    assert ok is True
    assert tenant_id == 1
    assert email == "bob@example.com"


# ---------------------------------------------------------------------------
# T003: valid DT_SERVICE_TOKEN → (True, mcp.service_account_email)
# ---------------------------------------------------------------------------

def test_service_token_resolves_to_default_email(db, monkeypatch):
    """A minted per-tenant service token -> (True, <tenant_id>, None).

    EYWA-406: the shared DT_SERVICE_TOKEN env is retired; the token is
    minted via tenant_service.issue_service_token and verified by hash.
    """
    from digital_twins import tenant_service
    from digital_twins.mcp.auth import mcp_authenticator
    tenant_id = tenant_service.provision_tenant(db, "acme")
    plaintext = tenant_service.issue_service_token(db, tenant_id)
    auth = mcp_authenticator(db)  # default service_account_email="system"
    ok, granted_tenant, email = auth(_bearer(plaintext))
    assert ok is True
    assert granted_tenant == tenant_id
    assert email is None


def test_service_token_custom_email(db, monkeypatch):
    """A minted per-tenant service token is scoped to its tenant, not
    to the (now vestigial) service_account_email knob."""
    from digital_twins import tenant_service
    from digital_twins.mcp.auth import mcp_authenticator
    tenant_id = tenant_service.provision_tenant(db, "acme")
    plaintext = tenant_service.issue_service_token(db, tenant_id)
    auth = mcp_authenticator(db, service_account_email="svc@example.com")
    ok, granted_tenant, email = auth(_bearer(plaintext))
    assert ok is True
    assert granted_tenant == tenant_id
    assert email is None


def test_service_token_wrong_value_denied(db, monkeypatch):
    """A Bearer matching no minted token is not a service auth."""
    from digital_twins import tenant_service
    from digital_twins.mcp.auth import mcp_authenticator
    tenant_id = tenant_service.provision_tenant(db, "acme")
    tenant_service.issue_service_token(db, tenant_id)
    auth = mcp_authenticator(db)
    # "wrong-secret" matches no minted token and no personal/session
    # token either -> unknown credential -> (False, None).
    ok, tenant_id_out, email = auth(_bearer("wrong-secret"))
    assert ok is False
    assert tenant_id_out is None
    assert email is None


def test_legacy_shared_env_value_no_longer_authenticates(db, monkeypatch):
    """EYWA-406: a bare DT_SERVICE_TOKEN env value with no DB row behind
    it is just an unknown credential -- fail-closed, no install-wide
    fallback."""
    from digital_twins.mcp.auth import mcp_authenticator
    monkeypatch.setenv("DT_SERVICE_TOKEN", "svc-secret-token")
    auth = mcp_authenticator(db)
    ok, tenant_id, email = auth(_bearer("svc-secret-token"))
    assert ok is False
    assert tenant_id is None
    assert email is None


# ---------------------------------------------------------------------------
# T003: missing / unknown Bearer → (False, None)
# ---------------------------------------------------------------------------

def test_missing_authorization_header(db):
    """No Authorization header at all → (False, None)."""
    from digital_twins.mcp.auth import mcp_authenticator
    auth = mcp_authenticator(db)
    ok, tenant_id, email = auth({})
    assert ok is False
    assert tenant_id is None
    assert email is None


def test_no_bearer_prefix(db):
    """Authorization without a 'Bearer ' prefix → (False, None, None)."""
    from digital_twins.mcp.auth import mcp_authenticator
    auth = mcp_authenticator(db)
    ok, tenant_id, email = auth({"Authorization": "Basic dXNlcjpwYXNz"})
    assert ok is False
    assert tenant_id is None
    assert email is None


def test_unknown_bearer(db):
    """A Bearer that matches no credential → (False, None, None)."""
    from digital_twins.mcp.auth import mcp_authenticator
    auth = mcp_authenticator(db)
    ok, tenant_id, email = auth(_bearer("totally-unknown-credential"))
    assert ok is False
    assert tenant_id is None
    assert email is None


# ---------------------------------------------------------------------------
# T003: fail closed — a credential whose account no longer exists is denied
# ---------------------------------------------------------------------------
#
# personal_tokens.account_email / sessions.account_email carry
# ``ON DELETE CASCADE`` (state.models v3, FKs ON in the connection). Deleting
# an account cascade-deletes its token rows, so after the delete the bearer
# is genuinely *unknown* → ``(False, None)`` (401-class), exactly as 003's
# read-only /status checker fails closed on any unknown credential. The
# ``(False, <reason>)`` 403-class branch is reserved for a *known* credential
# whose account is suspended (future mutating routes — 004/005), not for the
# cascade-deleted case. These tests pin that an account deletion never
# yields an ``(True, ...)`` grant (no orphan-credential grant, fail closed).

def test_personal_token_for_deleted_account_fails_closed(db):
    """Deleting an account cascade-deletes its personal token → no grant.

    Fail closed: after the delete the bearer is unknown → ``(False, None)``.
    The critical assertion is that it is NOT granted an
    ``(True, <email>)`` — an orphaned credential must not authenticate.
    """
    from digital_twins.mcp.auth import mcp_authenticator
    create_account(db, "ghost@example.com", "pw-ghost")
    _tid, plaintext = create_personal_token(db, "ghost@example.com")
    db.execute("DELETE FROM accounts WHERE email=?", ("ghost@example.com",))
    db.commit()
    auth = mcp_authenticator(db)
    ok, tenant_id, email_or_reason = auth(_bearer(plaintext))
    # No grant under any circumstance (fail closed).
    assert ok is False
    assert tenant_id is None
    # Cascade-deleted → the token row is gone → unknown credential → None
    # (401-class), mirroring 003's /status behavior on an unknown bearer.
    assert email_or_reason is None


def test_session_token_for_deleted_account_fails_closed(db):
    """Deleting an account cascade-deletes its session → no grant.

    Same fail-closed contract as the personal-token case: the bearer is
    unknown after the delete → ``(False, None)``, never ``(True, ...)``.
    """
    from digital_twins.mcp.auth import mcp_authenticator
    create_account(db, "phantom@example.com", "pw-phantom")
    plaintext, _expires = create_session(db, "phantom@example.com")
    db.execute("DELETE FROM accounts WHERE email=?", ("phantom@example.com",))
    db.commit()
    auth = mcp_authenticator(db)
    ok, tenant_id, email_or_reason = auth(_bearer(plaintext))
    assert ok is False
    assert tenant_id is None
    assert email_or_reason is None


def test_known_credential_dead_account_returns_reason_not_grant(db, monkeypatch):
    """The 403-class fail-closed branch: a *known* credential whose account
    no longer resolves to a role → ``(False, None, <reason>)``, never a
    grant.

    This exercises the ``get_role`` fail-closed branch in the authenticator
    (independent of the schema's ON DELETE CASCADE) by driving the
    underlying verifiers directly: a personal-token lookup that returns an
    email with no live account must be denied with a named reason, not
    granted. Patched at the unit boundary so the branch is asserted in
    isolation.
    """
    from digital_twins import accounts, auth as auth_mod
    from digital_twins.mcp.auth import mcp_authenticator

    # Drive the personal-token branch to an email whose get_role is
    # None.  Patch the source modules (mcp.auth references them as
    # _auth / _accounts) so the unit boundary is exercised in
    # isolation.
    monkeypatch.setattr(auth_mod, "verify_personal_token",
                        lambda db, token: "orphan@example.com")
    monkeypatch.setattr(auth_mod, "verify_session", lambda db, token: None)
    monkeypatch.setattr(accounts, "get_role", lambda db, email: None)
    auth = mcp_authenticator(db)
    ok, tenant_id, email_or_reason = auth(_bearer("whatever"))
    assert ok is False
    assert tenant_id is None
    # A known-but-dead credential is denied with a reason (403-class),
    # not a bare unknown-credential None.
    assert isinstance(email_or_reason, str) and email_or_reason


# ---------------------------------------------------------------------------
# T019: per-tenant service token (verify_service_token branch)
# ---------------------------------------------------------------------------
#
# A per-tenant service token (issued via
# ``tenant_service.issue_service_token``) authenticates to the issuing
# tenant's id: ``(True, <tenant_id>, None)``.  A service token mints no
# account (v1 is install-tenant-only for accounts), so
# ``account_email`` stays ``None`` on success.
#
# Fail-closed parity with SC-001: the token verifies only against its
# issuing tenant — there is no install-wide fallback — and a suspended
# or deleted tenant denies the token even when the row still matches a
# live hash (403-class for suspended, 401-class for deleted).


@pytest.fixture()
def tenant_db(db):
    """A migrated db with an extra tenant provisioned for token tests.

    Returns ``(db, tenant_id, plaintext)`` after provisioning a
    non-install tenant and issuing its service token."""
    from digital_twins import tenant_service

    tenant_id = tenant_service.provision_tenant(db, "acme")
    plaintext = tenant_service.issue_service_token(db, tenant_id)
    return db, tenant_id, plaintext


def test_per_tenant_service_token_grants_its_tenant(db, tenant_db):
    """Live per-tenant service token → (True, <tenant_id>, None)."""
    from digital_twins.mcp.auth import mcp_authenticator

    _db, tenant_id, plaintext = tenant_db
    auth = mcp_authenticator(_db)
    ok, granted_tenant, email_or_reason = auth(_bearer(plaintext))
    assert ok is True
    assert granted_tenant == tenant_id
    assert email_or_reason is None  # service token mints no account


def test_per_tenant_service_token_cross_tenant_fail_closed(db, tenant_db):
    """SC-001: a token issued for tenant A resolves to tenant A's id
    only; a surface pinned to a different tenant must fail closed.
    The authenticator grants the *issuing* tenant — the request-side
    comparison (caller tenant != surface tenant → 401) is the 025
    threading contract this test pins."""
    from digital_twins.mcp.auth import mcp_authenticator

    _db, tenant_id, plaintext = tenant_db
    auth = mcp_authenticator(_db)
    ok, granted_tenant, _ = auth(_bearer(plaintext))
    assert ok is True
    # The install tenant (id 1) surface must NOT inherit this grant.
    assert tenant_id != 1
    assert granted_tenant != 1
    assert granted_tenant == tenant_id


def test_suspended_tenant_service_token_denied(db):
    """Suspended tenant: even a hash-matching token is 403-class
    denied with a non-empty reason; never granted."""
    from digital_twins import tenant_service
    from digital_twins.mcp.auth import mcp_authenticator

    tenant_id = tenant_service.provision_tenant(db, "acme")
    plaintext = tenant_service.issue_service_token(db, tenant_id)
    tenant_service.suspend_tenant(db, tenant_id)

    auth = mcp_authenticator(db)
    ok, granted_tenant, email_or_reason = auth(_bearer(plaintext))
    assert ok is False
    assert granted_tenant is None
    assert isinstance(email_or_reason, str) and email_or_reason


def test_deleted_tenant_service_token_denied(db):
    """Deleted tenant: the token row still exists (additive-only,
    NFR-15) but the tenant row is gone → 401-class denial."""
    from digital_twins import tenant_service
    from digital_twins.mcp.auth import mcp_authenticator

    tenant_id = tenant_service.provision_tenant(db, "acme")
    plaintext = tenant_service.issue_service_token(db, tenant_id)
    tenant_service.delete_tenant(db, tenant_id)

    auth = mcp_authenticator(db)
    ok, granted_tenant, email_or_reason = auth(_bearer(plaintext))
    assert ok is False
    assert granted_tenant is None
    assert email_or_reason is None


# ---------------------------------------------------------------------------
# T003: fail closed — a credential whose account no longer exists is
# denied
# ---------------------------------------------------------------------------

def test_orphan_credential_branch_via_patched_verifiers(db, monkeypatch):
    """Patch verify_personal_token / get_role at the source module so
    the fail-closed 403-class branch is exercised in isolation
    (the unit boundary; see module docstring)."""
    from digital_twins import accounts, auth as auth_mod
    from digital_twins.mcp.auth import mcp_authenticator

    monkeypatch.setattr(auth_mod, "verify_personal_token",
                        lambda db, token: "orphan@example.com")
    monkeypatch.setattr(auth_mod, "verify_session", lambda db, token: None)
    monkeypatch.setattr(accounts, "get_role", lambda db, email: None)
    auth = mcp_authenticator(db)
    ok, tenant_id, email_or_reason = auth(_bearer("whatever"))
    assert ok is False
    assert tenant_id is None
    # 403-class: a *known* credential whose account no longer resolves
    # to a role is denied with a named reason, not a bare None.
    assert isinstance(email_or_reason, str) and email_or_reason


def test_cascade_deleted_personal_token_fails_closed(db):
    """Deleting an account cascade-deletes its personal token → no
    grant.  Fail closed: after the delete the bearer is unknown →
    ``(False, None, None)``; it is never granted an
    ``(True, ...)`` — an orphaned credential must not authenticate."""
    from digital_twins.mcp.auth import mcp_authenticator
    create_account(db, "ghost@example.com", "pw-ghost")
    _tid, plaintext = create_personal_token(db, "ghost@example.com")
    db.execute("DELETE FROM accounts WHERE email=?", ("ghost@example.com",))
    db.commit()
    auth = mcp_authenticator(db)
    ok, tenant_id, email_or_reason = auth(_bearer(plaintext))
    assert ok is False
    assert tenant_id is None
    assert email_or_reason is None


def test_cascade_deleted_session_token_fails_closed(db):
    """Same fail-closed contract for session tokens."""
    from digital_twins.mcp.auth import mcp_authenticator
    create_account(db, "phantom@example.com", "pw-phantom")
    plaintext, _expires = create_session(db, "phantom@example.com")
    db.execute("DELETE FROM accounts WHERE email=?",
               ("phantom@example.com",))
    db.commit()
    auth = mcp_authenticator(db)
    ok, tenant_id, email_or_reason = auth(_bearer(plaintext))
    assert ok is False
    assert tenant_id is None
    assert email_or_reason is None


# ---------------------------------------------------------------------------
# 029: personal / session tokens scope to the account's tenant
# ---------------------------------------------------------------------------

def test_personal_token_scopes_to_tenant_account(db):
    """A personal token for a Keycloak-mirrored tenant account resolves
    to that tenant (not the install tenant)."""
    from digital_twins.accounts import create_keycloak_account
    from digital_twins.mcp.auth import mcp_authenticator
    from digital_twins.tenant_service import provision_tenant
    tenant_id = provision_tenant(db, "keyva", name="Keyva")
    create_keycloak_account(db, tenant_id, "mike@keyva.example",
                            "reader", "keyva", "sub-mike")
    _tid, plaintext = create_personal_token(db, "mike@keyva.example")
    ok, resolved, email = mcp_authenticator(db)(_bearer(plaintext))
    assert (ok, resolved, email) == (True, tenant_id, "mike@keyva.example")


def test_session_token_scopes_to_tenant_account(db):
    """A session token (web sign-in) likewise scopes to its tenant."""
    from digital_twins.accounts import create_keycloak_account
    from digital_twins.mcp.auth import mcp_authenticator
    from digital_twins.tenant_service import provision_tenant
    tenant_id = provision_tenant(db, "personal-kb", name="Personal KB")
    create_keycloak_account(db, tenant_id, "carol@personal-kb.example",
                            "reader", "personal-kb", "sub-carol")
    plaintext, _expires = create_session(db, "carol@personal-kb.example")
    ok, resolved, email = mcp_authenticator(db)(_bearer(plaintext))
    assert (ok, resolved, email) == (
        True, tenant_id, "carol@personal-kb.example")


def test_account_tenant_id_prefers_keycloak_row(db):
    """Same email in two tenants: the Keycloak-mirrored row wins."""
    from digital_twins.accounts import (account_tenant_id,
                                        create_keycloak_account)
    from digital_twins.tenant_service import provision_tenant
    tenant_id = provision_tenant(db, "keyva", name="Keyva")
    create_account(db, "dup@example.com", "pw-dup")  # install tenant
    create_keycloak_account(db, tenant_id, "dup@example.com",
                            "reader", "keyva", "sub-dup")
    assert account_tenant_id(db, "dup@example.com") == tenant_id
    assert account_tenant_id(db, "nobody@example.com") is None
