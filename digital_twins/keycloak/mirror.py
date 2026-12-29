"""Identity mirror: (realm, subject) -> local account (design §3.4)."""
from __future__ import annotations

from digital_twins import accounts as _accounts
from digital_twins.accounts import DuplicateEmailError

ROLE_MAP = {"dt-admin": "admin", "dt-scheduler": "scheduler"}


def map_roles(realm_roles: list[str]) -> str:
    """Highest wins: dt-admin > dt-scheduler > reader."""
    if "dt-admin" in realm_roles:
        return "admin"
    if "dt-scheduler" in realm_roles:
        return "scheduler"
    return "reader"


def mirror(db, *, realm_slug: str, tenant_id: int, subject: str,
           email: str, realm_roles: list[str], enabled: bool = True) -> str:
    """Create or sync the local account for (realm, subject).

    Returns the account email. Local (non-Keycloak) rows untouched.
    """
    role = map_roles(realm_roles)
    existing = _accounts.get_account_by_external(db, realm_slug, subject)
    if existing is not None:
        # existing: id, email, role, tenant_id, password_hash
        if existing[2] != role:
            _accounts.set_role_for_keycloak(db, existing[3], existing[1], role)
        if existing[1] != email:
            db.execute(
                "UPDATE accounts SET email=? WHERE external_realm=? "
                "AND external_subject=?", (email, realm_slug, subject))
            db.commit()
        return email
    # Collision with a same-tenant local account: adopt it, else new row.
    same_tenant = _accounts.get_account_by_tenant_email(db, tenant_id, email)
    if same_tenant is not None:
        db.execute(
            "UPDATE accounts SET external_realm=?, external_subject=?, role=? "
            "WHERE id=?", (realm_slug, subject, role, same_tenant[0]))
        db.commit()
        return email
    _accounts.create_keycloak_account(db, tenant_id, email, role, realm_slug, subject)
    return email
