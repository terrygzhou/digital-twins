"""MCP Keycloak credential integration (T3.1)."""
from __future__ import annotations
import pytest
from digital_twins.config.schema import validate
from digital_twins.state.db import connect
from digital_twins.mcp.auth import mcp_authenticator
from digital_twins.keycloak import verifier as V
from tests.unit.test_keycloak_fixtures import make_token


@pytest.fixture
def db(tmp_path):
    conn = connect(tmp_path)
    yield conn
    conn.close()


@pytest.fixture
def cfg():
    return validate({"keycloak": {"enabled": True, "base_url": "http://kc"}})


def _tenant(db, slug="keyva", status="active"):
    db.execute("INSERT INTO tenants (slug,name,status,qdrant_collection,neo4j_database,created_at)"
               " VALUES (?,?,?,?,?,datetime('now'))", (slug, slug, status, f"kb-{slug}", slug))
    db.commit()
    return db.execute("SELECT id FROM tenants WHERE slug=?", (slug,)).fetchone()[0]


@pytest.fixture
def stub_jwks(monkeypatch):
    from cryptography.hazmat.primitives.asymmetric import rsa
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    class _Key:
        def __init__(self, pub): self.key = pub
    class _Client:
        def get_signing_key_from_jwt(self, token): return _Key(key.public_key())
    monkeypatch.setattr(V, "_jwk_client", lambda base, slug, **kw: _Client())
    return key


def test_mcp_keycloak_token_resolves_tenant(db, cfg, stub_jwks, monkeypatch):
    from digital_twins.keycloak import webflow
    tid = _tenant(db)
    monkeypatch.setattr(webflow, "fetch_userinfo",
                        lambda *a, **kw: {"enabled": True, "email_verified": True,
                                          "email": "u@k"})
    from digital_twins.keycloak.webflow import fetch_userinfo
    # mcp/auth imports fetch_userinfo at call time from webflow module
    token = make_token(stub_jwks.private_bytes(
        __import__("cryptography.hazmat.primitives", fromlist=["serialization"]).serialization.Encoding.PEM,
        __import__("cryptography.hazmat.primitives", fromlist=["serialization"]).serialization.PrivateFormat.PKCS8,
        __import__("cryptography.hazmat.primitives", fromlist=["serialization"]).serialization.NoEncryption()),
        issuer="http://kc/realms/keyva", email="u@k", roles=["dt-scheduler"])
    auth = mcp_authenticator(db, cfg=cfg)
    assert auth({"Authorization": f"Bearer {token}"}) == (True, tid, "u@k")


def test_mcp_disabled_skips_keycloak(db):
    auth = mcp_authenticator(db)  # no cfg -> disabled
    assert auth({"Authorization": "Bearer whatever"}) == (False, None, None)


def test_mcp_dead_token_fails_closed(db, cfg, stub_jwks):
    _tenant(db)
    token = make_token(stub_jwks.private_bytes(
        __import__("cryptography.hazmat.primitives", fromlist=["serialization"]).serialization.Encoding.PEM,
        __import__("cryptography.hazmat.primitives", fromlist=["serialization"]).serialization.PrivateFormat.PKCS8,
        __import__("cryptography.hazmat.primitives", fromlist=["serialization"]).serialization.NoEncryption()),
        issuer="http://kc/realms/keyva", exp_delta=-120)
    assert mcp_authenticator(db, cfg=cfg)({"Authorization": f"Bearer {token}"}) == (False, None, None)
