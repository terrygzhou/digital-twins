"""Idempotent realm provisioning via the Admin API (design §3.8)."""
from __future__ import annotations

from dataclasses import dataclass

import requests

from digital_twins.config.schema import get
from .config import base_url as _base_url

ROLES = ("dt-admin", "dt-scheduler", "dt-reader")
CLIENTS = (
    ("digital-twins-web", "digital-twins-web"),
    ("digital-twins-mcp", "digital-twins-mcp"),
)


@dataclass
class RealmResult:
    status: str  # created | exists | pending
    next_step: str = ""


def _admin_token(cfg, base: str, http_post=None):
    post = http_post or requests.post
    resp = post(
        f"{base}/realms/master/protocol/openid-connect/token",
        data={
            "grant_type": "password",
            "client_id": "admin-cli",
            "username": get(cfg, "keycloak.admin_username") or "",
            "password": get(cfg, "keycloak.admin_password") or "",
        }, timeout=5)
    resp.raise_for_status()
    return resp.json()["access_token"]


def _exists(resp) -> bool:
    return resp.status_code == 200


def _create(resp) -> bool:
    return resp.status_code in (201, 409)


def provision_realm(cfg, *, slug: str, name: str | None = None,
                    http_get=None, http_post=None) -> RealmResult:
    """Create (idempotently) realm + two clients + three dt-* roles."""
    base = _base_url(cfg)
    display = name or ("Eywalink" if slug == "personal-kb" else slug.capitalize())
    get_fn, post_fn = http_get or requests.get, http_post or requests.post
    try:
        token = _admin_token(cfg, base, http_post=post_fn)
        headers = {"Authorization": f"Bearer {token}",
                   "Content-Type": "application/json"}
        status = "created"
        # Realm
        resp = get_fn(f"{base}/admin/realms/{slug}", headers=headers, timeout=5)
        if _exists(resp):
            status = "exists"
        else:
            resp = post_fn(f"{base}/admin/realms", headers=headers,
                           json={"realm": slug, "displayName": display,
                                 "enabled": True}, timeout=5)
            if not _create(resp):
                return RealmResult("pending", f"retry: digital-twins tenant create --slug {slug}")
        # Clients
        for client_id, audience in CLIENTS:
            resp = get_fn(f"{base}/admin/realms/{slug}/clients",
                          headers=headers, params={"clientId": client_id}, timeout=5)
            try:
                found = bool(resp.json()) if resp.status_code == 200 else False
            except Exception:
                found = False
            if not found:
                resp = post_fn(f"{base}/admin/realms/{slug}/clients",
                               headers=headers,
                               json={"clientId": client_id, "enabled": True,
                                     "publicClient": False,
                                     "standardFlowEnabled": True,
                                     "directAccessGrantsEnabled": True,
                                     "attributes": {"audience": audience}},
                               timeout=5)
                if not _create(resp):
                    return RealmResult("pending", f"retry: digital-twins tenant create --slug {slug}")
        # Roles
        for role in ROLES:
            resp = post_fn(f"{base}/admin/realms/{slug}/roles",
                           headers=headers,
                           json={"name": role, "description": role}, timeout=5)
            if not _create(resp):
                return RealmResult("pending", f"retry: digital-twins tenant create --slug {slug}")
        return RealmResult(status, "")
    except Exception as exc:
        return RealmResult("pending", f"retry: digital-twins tenant create --slug {slug} ({exc})")
