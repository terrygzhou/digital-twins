"""Web Keycloak handlers (T4.1/T4.2)."""
from __future__ import annotations
import http.client, json, socket, time
import pytest
from digital_twins.config.schema import validate
from digital_twins.state import db as state_db
from digital_twins.web.app import build_web_app, serve


@pytest.fixture
def app(tmp_path):
    conn = state_db.connect(tmp_path)
    cfg = validate({"keycloak": {"enabled": True, "base_url": "http://kc"}})
    srv = build_web_app(conn, cfg, host="127.0.0.1", port=0)
    serve(srv)
    yield srv, conn
    srv.shutdown(); srv.server_close()


def _req(srv, method, path):
    host, port = srv.server_address[:2]
    c = http.client.HTTPConnection(host, port, timeout=5)
    c.request(method, path)
    r = c.getresponse()
    body = r.read().decode()
    headers = dict(r.getheaders())
    c.close()
    return r.status, headers, body


def test_status_and_disabled_start(app):
    srv, _ = app
    assert _req(srv, "GET", "/api/auth/keycloak/status")[2] == '{"enabled": true}'
    status, headers, _ = _req(srv, "GET", "/api/auth/keycloak?realm=keyva")
    assert status == 302 and "realms/keyva" in headers["Location"]


def test_callback_error_302s_to_form(app):
    srv, _ = app
    status, headers, _ = _req(
        srv, "GET", "/api/auth/keycloak/callback?error=access_denied&state=x")
    assert status == 302 and headers["Location"].startswith("/#kc_error=")


def test_disabled_start_404(tmp_path):
    conn = state_db.connect(tmp_path)
    srv = build_web_app(conn, validate({}), host="127.0.0.1", port=0)
    serve(srv)
    try:
        assert _req(srv, "GET", "/api/auth/keycloak/status")[2] == '{"enabled": false}'
        assert _req(srv, "GET", "/api/auth/keycloak?realm=keyva")[0] == 404
    finally:
        srv.shutdown(); srv.server_close()


def test_passwordless_local_signin_message(app):
    srv, conn = app
    conn.execute("INSERT INTO accounts (email, role, password_hash, tenant_id)"
                 " VALUES ('kc@e', 'reader', NULL, 1)")
    conn.commit()
    host, port = srv.server_address[:2]
    c = http.client.HTTPConnection(host, port, timeout=5)
    c.request("POST", "/api/auth/signin", body=json.dumps(
        {"email": "kc@e", "password": "x"}), headers={"Content-Type": "application/json"})
    r = c.getresponse(); body = json.loads(r.read())
    assert r.status == 401 and body["error"] == "sign in with Keycloak"
