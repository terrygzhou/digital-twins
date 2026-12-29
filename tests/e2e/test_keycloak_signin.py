"""Playwright smoke for Keycloak sign-in (T4.3, TC-US1-12)."""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlencode

import pytest

pytest.importorskip("playwright")
from playwright.sync_api import sync_playwright

from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.hazmat.primitives import serialization

from digital_twins.config.schema import validate
from digital_twins.state import db as state_db
from digital_twins.web.app import build_web_app, serve
from tests.unit.test_keycloak_fixtures import make_token, public_jwks


@pytest.fixture(scope="module")
def rsa_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def _make_fake_kc(rsa_key, port_holder):
    key_pem = rsa_key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption())
    jwks = public_jwks(rsa_key)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *a): pass

        def do_GET(self):
            if self.path.endswith("/protocol/openid-connect/certs"):
                body = json.dumps(jwks).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body); return
            if self.path.endswith("/protocol/openid-connect/userinfo"):
                body = json.dumps({"enabled": True, "email_verified": True,
                                   "email": "kc@e"}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body); return
            if "/protocol/openid-connect/auth" in self.path:
                qs = parse_qs(self.path.split("?", 1)[1])
                cb = qs["redirect_uri"][0]
                loc = f"{cb}?code=fake-code&state={qs['state'][0]}"
                self.send_response(302); self.send_header("Location", loc); self.end_headers()
                return
            self.send_response(404); self.end_headers()

        def do_POST(self):
            if "/protocol/openid-connect/token" in self.path:
                length = int(self.headers.get("Content-Length", 0))
                self.rfile.read(length)
                base = f"http://127.0.0.1:{port_holder['port']}"
                id_token = make_token(
                    key_pem, issuer=f"{base}/realms/keyva",
                    audience="digital-twins-web", email="kc@e",
                    roles=["dt-admin"])
                body = json.dumps({"id_token": id_token, "access_token": "at"}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body); return
            if self.path.endswith("/protocol/openid-connect/userinfo"):
                body = json.dumps({"enabled": True, "email_verified": True,
                                   "email": "kc@e"}).encode()
                self.send_response(200); self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body))); self.end_headers()
                self.wfile.write(body); return
            self.send_response(404); self.end_headers()

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    port_holder["port"] = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


@pytest.fixture
def stack(tmp_path, rsa_key):
    holder = {}
    kc = _make_fake_kc(rsa_key, holder)
    conn = state_db.connect(tmp_path)
    conn.execute("INSERT INTO tenants (slug,name,status,qdrant_collection,neo4j_database,created_at)"
                 " VALUES ('keyva','keyva','active','kb-keyva','keyva',datetime('now'))")
    conn.commit()
    cfg = validate({"keycloak": {"enabled": True,
                                 "base_url": f"http://127.0.0.1:{holder['port']}"},
                    "web": {"base_url": "http://127.0.0.1:0"}})
    # webflow redirect_uri uses cfg web.base_url; tests use the real port
    # below by patching after build: instead set via handler config.
    srv = build_web_app(conn, cfg, host="127.0.0.1", port=0)
    serve(srv)
    # Point redirect_uri at the real web port now that it is bound.
    from digital_twins import keycloak
    srv.config["web"]["base_url"] = f"http://127.0.0.1:{srv.server_address[1]}"
    yield srv, holder
    srv.shutdown(); srv.server_close(); kc.shutdown()


@pytest.mark.e2e
def test_keycloak_signin_link_and_flow(stack):
    srv, _holder = stack
    with sync_playwright() as p:
        browser = p.chromium.launch()
        page = browser.new_page()
        page.goto(f"http://127.0.0.1:{srv.server_address[1]}/")
        page.wait_for_selector('a[href="/api/auth/keycloak"]')
        link = page.locator('a[href="/api/auth/keycloak"]')
        assert link.inner_text() == "Sign in with Keycloak"
        # Keyboard-reachable: tab to it
        page.keyboard.press("Tab")
        # Click through fake Keycloak to callback
        page.goto(f"http://127.0.0.1:{srv.server_address[1]}/api/auth/keycloak?realm=keyva")
        page.wait_for_function(
            "localStorage.getItem('digital_twins.session_token') !== null",
            timeout=5000)
        # Session stored and main UI bootstrapped (or at least token present)
        token = page.evaluate("localStorage.getItem('digital_twins.session_token')")
        assert token
        browser.close()


@pytest.mark.e2e
def test_keycloak_link_absent_when_disabled(tmp_path):
    conn = state_db.connect(tmp_path)
    srv = build_web_app(conn, validate({}), host="127.0.0.1", port=0)
    serve(srv)
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch()
            page = browser.new_page()
            page.goto(f"http://127.0.0.1:{srv.server_address[1]}/")
            page.wait_for_timeout(500)
            assert page.locator('a[href="/api/auth/keycloak"]').count() == 0
            browser.close()
    finally:
        srv.shutdown(); srv.server_close()
