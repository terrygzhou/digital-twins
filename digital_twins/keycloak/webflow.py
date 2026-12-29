"""OIDC authorization-code + PKCE web flow (design §3.3)."""
from __future__ import annotations

import base64
import hashlib
import secrets
import time
from datetime import datetime, timezone
from urllib.parse import urlencode

import requests

from digital_twins import auth as _auth
from digital_twins.config.schema import get
from .config import base_url as _base_url, audience as _audience, client_id as _client_id
from .issuers import resolve_tenant
from .mirror import mirror
from .verifier import KeycloakError, verify_token

_PENDING_TTL_S = 600


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _redirect_uri(cfg) -> str:
    base = (get(cfg, "web.base_url") or "http://localhost:8767").rstrip("/")
    return f"{base}/api/auth/keycloak/callback"


def start_flow(cfg, db, *, redirect_uri: str | None = None,
               realm_slug: str) -> str:
    """Build the authorization URL for ``realm_slug`` and store pending flow.

    The realm is only the starting point; the tenant is still derived
    from the issued token's issuer at callback.
    """
    base = _base_url(cfg)
    if redirect_uri is None:
        redirect_uri = _redirect_uri(cfg)
    verifier = secrets.token_urlsafe(64)
    challenge = hashlib.sha256(verifier.encode()).digest()
    challenge_b64 = base64.urlsafe_b64encode(challenge).rstrip(b"=").decode()
    state = secrets.token_urlsafe(32)
    nonce = secrets.token_urlsafe(32)
    state_hash = hashlib.sha256(state.encode()).hexdigest()
    db.execute(
        "INSERT INTO oidc_pending (state_hash, verifier, nonce, redirect_uri,"
        " created_at, expires_at, realm_slug) VALUES (?, ?, ?, ?, ?, ?, ?)",
        (state_hash, verifier, nonce, redirect_uri, _now(),
         datetime.fromtimestamp(time.time() + _PENDING_TTL_S, timezone.utc).isoformat(timespec="seconds"),
         realm_slug),
    )
    db.commit()
    params = {
        "response_type": "code",
        "client_id": _client_id(cfg, "web"),
        "redirect_uri": redirect_uri,
        "scope": "openid profile email",
        "state": state,
        "nonce": nonce,
        "code_challenge": challenge_b64,
        "code_challenge_method": "S256",
    }
    return (f"{base}/realms/{realm_slug}/protocol/openid-connect/auth"
            f"?{urlencode(params)}")


def _pop_pending(db, state: str) -> dict:
    state_hash = hashlib.sha256(state.encode()).hexdigest()
    row = db.execute(
        "SELECT verifier, nonce, redirect_uri, expires_at, realm_slug "
        "FROM oidc_pending WHERE state_hash=?", (state_hash,)).fetchone()
    db.execute("DELETE FROM oidc_pending WHERE state_hash=?", (state_hash,))
    db.commit()
    if row is None:
        raise KeycloakError("unknown or expired sign-in state")
    if row[3] < datetime.now(timezone.utc).isoformat(timespec="seconds"):
        raise KeycloakError("sign-in state expired")
    return {"verifier": row[0], "nonce": row[1], "redirect_uri": row[2],
            "realm_slug": row[4]}


def fetch_userinfo(cfg, *, base_url: str, realm_slug: str, access_token: str,
                   http_get=None) -> dict:
    get_fn = http_get or requests.get
    resp = get_fn(
        f"{base_url.rstrip('/')}/realms/{realm_slug}/protocol/openid-connect/userinfo",
        headers={"Authorization": f"Bearer {access_token}"}, timeout=5)
    resp.raise_for_status()
    return resp.json()


def complete_flow(cfg, db, *, state: str, code: str | None = None,
                  error: str | None = None, http_post=None,
                  http_get=None) -> str:
    """Validate state, exchange code, mirror, mint a local session.

    Returns the plaintext session token. Raises KeycloakError with a
    user-facing message on any failure.
    """
    if error:
        # Still consume the pending row if present.
        try:
            _pop_pending(db, state)
        except KeycloakError:
            pass
        raise KeycloakError(error.replace("_", " "))
    if not code:
        raise KeycloakError("missing authorization code")
    pending = _pop_pending(db, state)
    base = _base_url(cfg)
    realm = pending["realm_slug"]
    post_fn = http_post or requests.post
    try:
        resp = post_fn(
            f"{base}/realms/{realm}/protocol/openid-connect/token",
            data={
                "grant_type": "authorization_code", "code": code,
                "redirect_uri": pending["redirect_uri"],
                "client_id": _client_id(cfg, "web"),
                "code_verifier": pending["verifier"],
            }, timeout=5)
        resp.raise_for_status()
        tokens = resp.json()
    except Exception as exc:
        raise KeycloakError(f"token exchange failed: {exc}") from exc
    id_token = tokens.get("id_token")
    access_token = tokens.get("access_token")
    if not id_token:
        raise KeycloakError("token response missing id_token")
    try:
        identity = verify_token(
            cfg, db, id_token, audience=_audience(cfg, "web"),
            surface="web", base_url=base)
    except KeycloakError as exc:
        raise KeycloakError(str(exc)) from exc
    if identity.realm_slug != realm:
        raise KeycloakError("token issuer does not match sign-in realm")
    import jwt as _jwt
    _claims = _jwt.decode(id_token, options={"verify_signature": False})
    if _claims.get("nonce") and _claims["nonce"] != pending["nonce"]:
        raise KeycloakError("nonce mismatch")
    # userinfo gate: enabled + email_verified
    try:
        info = fetch_userinfo(cfg, base_url=base, realm_slug=realm,
                              access_token=access_token or "", http_get=http_get)
    except Exception as exc:
        raise KeycloakError(f"userinfo failed: {exc}") from exc
    if info.get("enabled") is False or identity.enabled is False:
        raise KeycloakError("account disabled")
    if info.get("email_verified") is False:
        raise KeycloakError("email not verified")
    email = str(info.get("email") or identity.email)
    tenant_id = resolve_tenant(db, identity.realm_slug)
    mirror(db, realm_slug=identity.realm_slug, tenant_id=tenant_id,
           subject=identity.subject, email=email, realm_roles=identity.roles)
    token, _expires = _auth.create_session(db, email)
    return token
