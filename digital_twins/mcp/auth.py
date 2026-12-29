"""MCP credential gate (feature 004, R1 / R12, T004; 025 T010/T019).

``mcp_authenticator(db, service_account_email="system")`` returns a
callable ``authenticate(headers) -> (ok, tenant_id, account_email)``
that accepts, in the *same order* as 003's ``cli._auth_checker``:

  1. a valid per-tenant service token (025 T019, C-1 hash pattern) —
     ``tenant_service.verify_service_token``; on a match the caller is
     the *issuing tenant* (int; a service token mints no account, so
     ``account_email`` is None);
  3. a valid personal token (003 ``auth.verify_personal_token``);
  4. a valid session token (003 ``auth.verify_session``).

It reuses 003's verifiers verbatim — there is no fifth credential type.

Return contract (025 T010: a 3-tuple so the MCP executor can resolve
the caller's role via ``accounts.get_role`` AND thread the tenant id
into the store-resolution seam without a second query):

* ``(True, <tenant_id>, <email>)`` — a personal or session token,
  scoped to its account's tenant (029: accounts are unique per
  ``(tenant_id, email)``).
* ``(True, <tenant_id>, None)`` — per-tenant service token accepted; the
  issuing tenant's id (``int``) with ``account_email`` None.  The tenant
  row must exist and not be suspended; cross-tenant presentation is
  401-class (SC-001 fail-closed: the token verifies only against its own
  tenant, there is no install-wide fallback in v1).
* ``(False, None, None)`` — no credential, a credential that matches
  none of the four sources (unknown → 401-class), or a dead per-tenant
  service token (the tenant row is gone or deleted → 401-class).
* ``(False, None, <reason>)`` — a *known* credential whose account/tenant
  is suspended (fail closed, mirroring 003's checker: 403-class denial,
  the reason string names the failure).

Host-neutral (NFR-13): all credentials are verified against the state
DB; nothing is read from ``os.environ`` here.
"""

from __future__ import annotations

from .. import accounts as _accounts
from .. import auth as _auth


def mcp_authenticator(db, service_account_email: str = "system", cfg=None):
    """Build the MCP ``authenticate(headers) -> (ok, tenant_id, account_email)``
    callable.

    ``db`` is a migrated state connection (accounts / personal_tokens /
    sessions / tenant_service_tokens / tenants tables).
    ``service_account_email`` is kept for call compatibility; no
    credential resolves through it since EYWA-406 retired the shared
    ``DT_SERVICE_TOKEN`` (the legacy install-tenant service token is now
    a per-tenant token in ``tenant_service_tokens``).

    The credential order is identical to 003's ``cli._auth_checker``
    (per-tenant service token → personal token →
    session token). The return is a 3-tuple:

    * ``ok`` — the credential was accepted.
    * ``tenant_id`` — the tenant the caller is scoped to: the account's
      tenant for personal / session tokens, the issuing tenant's id for
      a per-tenant service token, or the Keycloak realm's tenant;
      ``None`` on a denial.
    * ``account_email`` — the resolved account email (the account's
      email on a personal/session success, ``None`` for a per-tenant
      service token — a service token mints no account) or the short
      reason string for a known-but-dead credential (403-class, fail
      closed); ``None`` for an unknown credential (401-class).
    """

    def authenticate(headers) -> tuple[bool, int | None, str | None]:
        auth = headers.get("Authorization", "")
        if not auth.startswith("Bearer "):
            return (False, None, None)  # no credential
        token = auth[len("Bearer "):].strip()

        # 1) per-tenant service token (T019, C-1 hash pattern) → the
        #    issuing tenant's id.  The *tenant id* is the auth
        #    principal for a service token; ``account_email`` stays
        #    None (a service token mints no account).  A cross-tenant
        #    presentation is a 401-class unknown (SC-001 fail-closed:
        #    there is no install-wide fallback in v1).
        from .. import tenant_service as _tenant_service
        verified = _tenant_service.verify_service_token(db, token)
        if verified is not None:
            tenant_id, _ = verified
            # Fail closed: the tenant row must exist and not be
            # suspended (the tenant-service layer decides lifecycle;
            # the token path just pins the principal).  A deleted
            # tenant is 401-class (the row is gone); a suspended
            # tenant is 403-class (the row is there, status is the
            # denial).
            row = db.execute(
                "SELECT status FROM tenants WHERE id=?",
                (tenant_id,)).fetchone()
            if row is None:
                # The token row outlives the tenant row (NFR-15
                # additive-only): 401-class, the principal is gone.
                return (False, None, None)
            status = row[0]
            if status == "deleted":
                return (False, None, None)
            if status == "suspended":
                return (False, None, "tenant suspended")
            return (True, tenant_id, None)

        # 2) personal token (003 verify_personal_token) → its account
        #    email, scoped to that account's tenant (029: accounts are
        #    unique per (tenant_id, email); Keycloak-seeded users live
        #    on their own tenant, not the install tenant).
        email = _auth.verify_personal_token(db, token)
        if email is not None:
            # Fail closed: the credential is known (the token row is
            # live) but if its account no longer exists, deny with a
            # reason.
            tenant_id = _accounts.account_tenant_id(db, email)
            if tenant_id is None:
                return (False, None, "account no longer exists")
            return (True, tenant_id, email)

        # 3) session token (003 verify_session, TTL + revoked) → its
        #    account email, scoped to that account's tenant (as above).
        email = _auth.verify_session(db, token)
        if email is not None:
            tenant_id = _accounts.account_tenant_id(db, email)
            if tenant_id is None:
                return (False, None, "account no longer exists")
            return (True, tenant_id, email)

        # 4) Keycloak access token (EYWA-425, only when enabled).
        #    A present-but-dead token fails closed (no fall-through).
        if cfg is not None:
            from digital_twins.config.schema import get as _get
            if _get(cfg, "keycloak.enabled"):
                from digital_twins.keycloak import verify_token
                from digital_twins.keycloak.config import base_url as _kc_base
                try:
                    ident = verify_token(
                        cfg, db, token,
                        audience=_get(cfg, "keycloak.mcp_audience")
                        or "digital-twins-mcp",
                        surface="mcp", base_url=_kc_base(cfg))
                except Exception as exc:
                    from digital_twins.keycloak.verifier import TenantForbidden
                    if isinstance(exc, TenantForbidden):
                        return (False, None, "tenant suspended")
                    return (False, None, None)
                # First-call mirror gates on userinfo enabled/email_verified.
                from digital_twins.keycloak.webflow import fetch_userinfo
                from digital_twins.keycloak.mirror import mirror
                if _accounts.get_account_by_external(
                        db, ident.realm_slug, ident.subject) is None:
                    try:
                        info = fetch_userinfo(
                            cfg, base_url=_kc_base(cfg),
                            realm_slug=ident.realm_slug, access_token=token)
                    except Exception:
                        info = {}
                    if info.get("enabled") is False or info.get("email_verified") is False:
                        return (False, None, None)
                mirror(db, realm_slug=ident.realm_slug,
                       tenant_id=ident.tenant_id or 1, subject=ident.subject,
                       email=ident.email, realm_roles=ident.roles)
                return (True, ident.tenant_id, ident.email)

        # 5) a Bearer that matches none of the above: unknown →
        #    (False, None, None) (401-class; mirrors 003's /status
        #    behavior).
        return (False, None, None)

    return authenticate
