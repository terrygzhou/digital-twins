"""RS256/JWKS token verification (design §3.2)."""
from __future__ import annotations

import time
from dataclasses import dataclass

import jwt
import requests
from jwt import PyJWKClient


class KeycloakError(Exception):
    """Base error; subclasses map to HTTP statuses."""


class UnknownIssuer(KeycloakError):
    """Unknown / deleted tenant issuer -> 401."""


class InvalidToken(KeycloakError):
    """Bad signature, expiry, audience, alg, kid, or missing claim -> 401."""


class TenantForbidden(KeycloakError):
    """Suspended tenant -> 403."""


@dataclass
class VerifiedIdentity:
    realm_slug: str
    subject: str
    email: str
    roles: list[str]
    enabled: bool = True
    tenant_id: int | None = None


# In-process JWKS cache: issuer -> (fetched_at monotonic, PyJWKClient)
_JWKS_CACHE: dict[str, tuple[float, PyJWKClient]] = {}


def _leeway(cfg) -> int:
    from digital_twins.config.schema import get
    try:
        return int(get(cfg, "keycloak.clock_leeway_s") or 60)
    except (TypeError, ValueError):
        return 60


def _ttl(cfg) -> int:
    from digital_twins.config.schema import get
    try:
        return int(get(cfg, "keycloak.jwks_cache_ttl_s") or 300)
    except (TypeError, ValueError):
        return 300


def fetch_jwks(base_url: str, realm_slug: str) -> dict:
    url = f"{base_url.rstrip('/')}/realms/{realm_slug}/protocol/openid-connect/certs"
    resp = requests.get(url, timeout=5)
    resp.raise_for_status()
    return resp.json()


def _jwk_client(base_url: str, realm_slug: str, *, force_refresh: bool = False):
    issuer = f"{base_url.rstrip('/')}/realms/{realm_slug}"
    entry = _JWKS_CACHE.get(issuer)
    if entry and not force_refresh:
        return entry[1]
    client = PyJWKClient(
        f"{issuer}/protocol/openid-connect/certs",
        cache_keys=False,
        # The IdP edge rejects the default Python-urllib UA (403).
        headers={"User-Agent": "digital-twins/1.1.0"})
    _JWKS_CACHE[issuer] = (time.monotonic(), client)
    return client


def clear_jwks_cache() -> None:
    _JWKS_CACHE.clear()


def verify_token(cfg, db, token: str, *, audience: str, surface: str,
                 base_url: str | None = None) -> VerifiedIdentity:
    """Verify an RS256 access/id token against its realm JWKS.

    Issuer must exactly match the registry built from ``base_url`` +
    tenant rows. ``email`` is a required claim on both surfaces.
    """
    from .issuers import build_issuer_registry, resolve_tenant

    if base_url is None:
        from .config import base_url as _base_url
        base_url = _base_url(cfg)
    if not base_url:
        raise KeycloakError("keycloak.base_url is required")
    registry = build_issuer_registry(cfg, db, base_url=base_url)
    try:
        header = jwt.get_unverified_header(token)
    except Exception as exc:
        raise InvalidToken(f"unreadable header: {exc}") from exc
    kid = header.get("kid")
    if not kid:
        raise InvalidToken("missing kid")
    if header.get("alg") != "RS256":
        raise InvalidToken(f"alg must be RS256, got {header.get('alg')!r}")
    # Peek unverified payload for iss routing only.
    try:
        claims = jwt.decode(token, options={"verify_signature": False})
    except Exception as exc:
        raise InvalidToken(f"unreadable claims: {exc}") from exc
    iss = claims.get("iss")
    if iss not in registry:
        raise UnknownIssuer(f"unknown issuer: {iss}")
    slug = registry[iss]
    tenant_id = resolve_tenant(db, slug)  # raises UnknownIssuer/TenantForbidden
    client = _jwk_client(base_url, slug)
    try:
        signing_key = client.get_signing_key_from_jwt(token)
    except Exception:
        # One refetch on unknown kid.
        try:
            signing_key = _jwk_client(base_url, slug, force_refresh=True).get_signing_key_from_jwt(token)
        except Exception as exc:
            raise InvalidToken(f"unknown kid: {exc}") from exc
    try:
        payload = jwt.decode(
            token, signing_key.key, algorithms=["RS256"], audience=audience,
            issuer=iss, leeway=_leeway(cfg),
            # nbf is not emitted by Keycloak access tokens by default;
            # exp/iat/sub/iss/aud/email are the hard claims.
            options={"require": ["exp", "iat", "sub", "iss", "aud", "email"]},
        )
    except jwt.PyJWTError as exc:
        raise InvalidToken(str(exc)) from exc
    if not payload.get("email"):
        raise InvalidToken("missing email claim")
    roles = []
    realm_access = payload.get("realm_access") or {}
    if isinstance(realm_access, dict):
        roles = list(realm_access.get("roles") or [])
    return VerifiedIdentity(
        realm_slug=slug, subject=str(payload["sub"]),
        email=str(payload["email"]), roles=roles,
        enabled=bool(payload.get("enabled", True)), tenant_id=tenant_id)
