"""check_keycloak (T5.1)."""
from __future__ import annotations
import pytest
from digital_twins.config.schema import validate
from digital_twins.state.db import connect
from digital_twins.health import check_keycloak


def test_disabled_unconfigured():
    r = check_keycloak(validate({}))
    assert r.ok and r.status == "unconfigured" and r.endpoint == "keycloak"


def test_enabled_unreachable(monkeypatch):
    import digital_twins.health as h
    monkeypatch.setattr(h.urllib.request, "urlopen",
                        lambda *a, **kw: (_ for _ in ()).throw(OSError("down")))
    r = check_keycloak(validate({"keycloak": {"enabled": True,
                                               "base_url": "http://kc"}}))
    assert r.ok and r.status == "unreachable"


def test_enabled_reachable_counts_tenants(tmp_path, monkeypatch):
    import digital_twins.health as h
    class Resp:
        def __enter__(self): return self
        def __exit__(self, *a): return False
        def read(self): return b"{}"
    monkeypatch.setattr(h.urllib.request, "urlopen", lambda *a, **kw: Resp())
    db = connect(tmp_path)
    r = check_keycloak(validate({"keycloak": {"enabled": True,
                                               "base_url": "http://kc"}}), db=db)
    assert r.ok and r.status == "reachable" and "known realms: 1" in r.detail
    db.close()
