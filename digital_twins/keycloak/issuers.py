"""Issuer registry + tenant resolution (design §3.3)."""
from __future__ import annotations
from digital_twins.config.schema import get
from .verifier import KeycloakError, UnknownIssuer, TenantForbidden


def build_issuer_registry(cfg, db, *, base_url: str | None = None) -> dict[str, str]:
    """{f"{base_url}/realms/{slug}": slug} for non-deleted tenants."""
    if base_url is None:
        base_url = (get(cfg, "keycloak.base_url") or "").strip()
    if not base_url:
        raise KeycloakError("keycloak.base_url is required when keycloak.enabled")
    base = base_url.rstrip("/")
    registry: dict[str, str] = {}
    try:
        rows = db.execute(
            "SELECT slug FROM tenants WHERE status != 'deleted'").fetchall()
    except Exception:
        rows = []
    for (slug,) in rows:
        registry[f"{base}/realms/{slug}"] = slug
    return registry


def resolve_tenant(db, slug: str) -> int:
    """Tenant id for ``slug``; deleted/unknown -> 401, suspended -> 403."""
    row = db.execute(
        "SELECT id, status FROM tenants WHERE slug=?", (slug,)).fetchone()
    if row is None or row[1] == "deleted":
        raise UnknownIssuer(slug)
    if row[1] == "suspended":
        raise TenantForbidden(slug)
    return row[0]
