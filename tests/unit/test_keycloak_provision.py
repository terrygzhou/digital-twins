"""provision_realm contract tests (T5.2)."""
from __future__ import annotations
import pytest
from digital_twins.config.schema import validate
from digital_twins.keycloak.provision import provision_realm


class Resp:
    def __init__(self, status, payload=None):
        self.status_code = status; self._p = payload or {}
    def json(self): return self._p
    def raise_for_status(self): pass


def _cfg():
    return validate({"keycloak": {"enabled": True, "base_url": "http://kc",
                                  "admin_username": "admin", "admin_password": "pw"}})


def test_provision_idempotent_existing():
    calls = []
    def get(url, headers=None, params=None, timeout=5):
        calls.append(("GET", url))
        return Resp(200, [{"id": "1"}]) if "clients" in url else Resp(200)
    def post(url, headers=None, data=None, json=None, timeout=5):
        calls.append(("POST", url, json or data))
        if url.endswith("/token"): return Resp(200, {"access_token": "t"})
        return Resp(409)
    r = provision_realm(_cfg(), slug="personal-kb", http_get=get, http_post=post)
    assert r.status == "exists"
    assert any(c[0] == "POST" and c[1].endswith("/roles") for c in calls)


def test_provision_created_with_eywalink_display():
    seen = []
    def get(url, headers=None, params=None, timeout=5):
        return Resp(404) if "clients" not in url else Resp(200, [])
    def post(url, headers=None, data=None, json=None, timeout=5):
        seen.append((url, json or data))
        if url.endswith("/token"): return Resp(200, {"access_token": "t"})
        return Resp(201)
    r = provision_realm(_cfg(), slug="personal-kb", http_get=get, http_post=post)
    assert r.status == "created"
    realm_post = [j for u, j in seen if u.endswith("/admin/realms")][0]
    assert realm_post["displayName"] == "Eywalink"
    clients = [j for u, j in seen if u.endswith("/clients")]
    assert {c["clientId"] for c in clients} == {"digital-twins-web", "digital-twins-mcp"}
    roles = [j["name"] for u, j in seen if u.endswith("/roles")]
    assert roles == ["dt-admin", "dt-scheduler", "dt-reader"]


def test_provision_failure_pending():
    def get(url, headers=None, params=None, timeout=5): return Resp(404)
    def post(url, headers=None, data=None, json=None, timeout=5):
        if url.endswith("/token"): return Resp(200, {"access_token": "t"})
        return Resp(500)
    r = provision_realm(_cfg(), slug="acme", http_get=get, http_post=post)
    assert r.status == "pending" and "acme" in r.next_step
