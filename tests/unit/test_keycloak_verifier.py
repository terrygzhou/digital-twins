"""Verifier + issuers unit tests (T2.2)."""
from __future__ import annotations

import pytest

from digital_twins.config.schema import validate
from digital_twins.state.db import connect
from digital_twins.state.migrations import migrate
from digital_twins.keycloak import verifier as V
from digital_twins.keycloak.issuers import build_issuer_registry, resolve_tenant
from digital_twins.keycloak.verifier import (
    InvalidToken, TenantForbidden, UnknownIssuer, verify_token)
from tests.unit.test_keycloak_fixtures import make_token, public_jwks


@pytest.fixture(scope="module")
def rsa_key():
    from cryptography.hazmat.primitives.asymmetric import rsa
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def key_pem(rsa_key):
    from cryptography.hazmat.primitives import serialization
    return rsa_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption())


@pytest.fixture
def db(tmp_path):
    conn = connect(tmp_path)
    yield conn
    conn.close()


def _cfg(base="http://kc"):
    return validate({"keycloak": {"enabled": True, "base_url": base}})


@pytest.fixture(autouse=True)
def _stub_jwks(monkeypatch, rsa_key):
    class _Key:
        def __init__(self, pub): self.key = pub
    class _Client:
        def __init__(self, pub): self.pub = pub
        def get_signing_key_from_jwt(self, token):
            return _Key(self.pub)
    monkeypatch.setattr(V, "_jwk_client",
                        lambda base, slug, **kw: _Client(rsa_key.public_key()))


def _seed_tenant(db, slug, status="active"):
    db.execute(
        "INSERT INTO tenants (slug, name, status, qdrant_collection,"
        " neo4j_database, created_at) VALUES (?, ?, ?, ?, ?, datetime('now'))",
        (slug, slug, status, f"kb-{slug}", slug))
    db.commit()


def test_registry_exact_issuer_strings(db):
    _seed_tenant(db, "keyva")
    reg = build_issuer_registry(_cfg(), db)
    assert reg["http://kc/realms/keyva"] == "keyva"


def test_resolve_tenant_deleted_401_suspended_403(db):
    _seed_tenant(db, "gone", "deleted")
    _seed_tenant(db, "paused", "suspended")
    _seed_tenant(db, "keyva")
    with pytest.raises(UnknownIssuer):
        resolve_tenant(db, "gone")
    with pytest.raises(TenantForbidden):
        resolve_tenant(db, "paused")
    assert resolve_tenant(db, "keyva") > 0


def test_verify_valid_rs256(db, key_pem):
    _seed_tenant(db, "keyva")
    token = make_token(key_pem, issuer="http://kc/realms/keyva",
                       roles=["dt-admin"])
    ident = verify_token(_cfg(), db, token, audience="digital-twins-mcp",
                         surface="mcp")
    assert ident.realm_slug == "keyva" and ident.email == "user@example.com"
    assert ident.roles == ["dt-admin"]


def test_verify_unknown_issuer_and_missing_kid(db, key_pem):
    _seed_tenant(db, "keyva")
    token = make_token(key_pem, issuer="http://kc/realms/evil")
    with pytest.raises(UnknownIssuer):
        verify_token(_cfg(), db, token, audience="digital-twins-mcp", surface="mcp")
    no_kid = jwt_no_kid(key_pem)
    with pytest.raises(InvalidToken):
        verify_token(_cfg(), db, no_kid, audience="digital-twins-mcp", surface="mcp")


def jwt_no_kid(key_pem):
    import jwt, time
    now = int(time.time())
    return jwt.encode(
        {"iss": "http://kc/realms/keyva", "sub": "s", "aud": "digital-twins-mcp",
         "exp": now + 600, "iat": now, "nbf": now, "email": "u@e.com"},
        key=key_pem, algorithm="RS256")


def test_verify_rejects_hs256_expired_and_missing_email(db, key_pem):
    _seed_tenant(db, "keyva")
    for token in (
        make_token(key_pem, issuer="http://kc/realms/keyva", alg="HS256"),
        make_token(key_pem, issuer="http://kc/realms/keyva", exp_delta=-120),
        make_token(key_pem, issuer="http://kc/realms/keyva", extra={"email": None}),
    ):
        with pytest.raises(InvalidToken):
            verify_token(_cfg(), db, token, audience="digital-twins-mcp", surface="mcp")


def test_verify_suspended_tenant_403(db, key_pem):
    _seed_tenant(db, "keyva", "suspended")
    token = make_token(key_pem, issuer="http://kc/realms/keyva")
    with pytest.raises(TenantForbidden):
        verify_token(_cfg(), db, token, audience="digital-twins-mcp", surface="mcp")
