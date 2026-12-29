"""Typed accessors over keycloak.* knobs (design §3.6)."""
from __future__ import annotations
from digital_twins.config.schema import get
from .verifier import KeycloakError  # noqa: F401  (re-exported for callers)


def enabled(cfg) -> bool:
    return bool(get(cfg, "keycloak.enabled"))


def base_url(cfg) -> str:
    """Keycloak base URL; fail-fast when enabled but unset."""
    url = (get(cfg, "keycloak.base_url") or "").strip()
    if enabled(cfg) and not url:
        raise KeycloakError("keycloak.base_url is required when keycloak.enabled")
    return url.rstrip("/")


def require_base_url(cfg) -> str:
    return base_url(cfg)


def algorithm(cfg) -> str:
    alg = get(cfg, "keycloak.algorithm") or "RS256"
    if alg != "RS256":
        raise KeycloakError(f"keycloak.algorithm must be RS256, got {alg!r}")
    return alg


def leeway(cfg) -> int:
    try:
        return int(get(cfg, "keycloak.clock_leeway_s") or 60)
    except (TypeError, ValueError):
        return 60


def jwks_ttl(cfg) -> int:
    try:
        return int(get(cfg, "keycloak.jwks_cache_ttl_s") or 300)
    except (TypeError, ValueError):
        return 300


def client_id(cfg, surface: str) -> str:
    return get(cfg, f"keycloak.{surface}_client_id") or f"digital-twins-{surface}"


def audience(cfg, surface: str) -> str:
    return get(cfg, f"keycloak.{surface}_audience") or f"digital-twins-{surface}"
