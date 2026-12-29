"""Shared Keycloak test fixture: RSA keypair, FakeJWKS, token factory.

T2.1: mints RS256/HS256/none tokens with controllable claims so the
verifier tests are deterministic and host-free.
"""
from __future__ import annotations

import time

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization


@pytest.fixture(scope="module")
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@pytest.fixture(scope="module")
def key_pem(rsa_key):
    return rsa_key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption())


def public_jwks(rsa_key) -> dict:
    from jwt.algorithms import RSAAlgorithm
    jwk = RSAAlgorithm.to_jwk(rsa_key.public_key())
    import json
    d = json.loads(jwk)
    d["kid"] = "test-kid-1"
    d["use"] = "sig"
    d["alg"] = "RS256"
    return {"keys": [d]}


class FakeJWKS:
    """Serves a JWKS dict; counts fetches (for the cache test)."""

    def __init__(self, rsa_key):
        self.jwks = public_jwks(rsa_key)
        self.calls = 0

    def fetch(self, *args, **kwargs):
        self.calls += 1
        return self.jwks


def make_token(key_pem, *, issuer, subject="sub-1", email="user@example.com",
               audience="digital-twins-mcp", roles=None, alg="RS256",
               kid="test-kid-1", exp_delta=600, enabled=True,
               extra=None, **claims):
    now = int(time.time())
    payload = {
        "iss": issuer, "sub": subject, "aud": audience,
        "exp": now + exp_delta, "iat": now - 10, "nbf": now - 10,
        "email": email, "enabled": enabled,
        "realm_access": {"roles": roles or []},
    }
    payload.update(claims)
    if extra:
        payload.update(extra)
    if alg == "none":
        return jwt.encode(payload, key="", algorithm="none",
                          headers={"kid": kid})
    if alg == "HS256":
        return jwt.encode(payload, key="secret", algorithm="HS256",
                          headers={"kid": kid})
    return jwt.encode(payload, key=key_pem, algorithm="RS256",
                      headers={"kid": kid})


def test_fixture_mints_rs256_token_with_kid(key_pem):
    token = make_token(key_pem, issuer="http://kc/realms/keyva")
    header = jwt.get_unverified_header(token)
    assert header["alg"] == "RS256"
    assert header["kid"] == "test-kid-1"
    assert jwt.decode(token, options={"verify_signature": False})["iss"] == \
        "http://kc/realms/keyva"


def test_fake_jwks_counts_fetches(rsa_key):
    fake = FakeJWKS(rsa_key)
    assert fake.fetch()["keys"][0]["kid"] == "test-kid-1"
    fake.fetch()
    assert fake.calls == 2
