"""EYWA-429 T0: Python Playwright harness.

Starts the real WebApp on 127.0.0.1:0 with seeded admin + reader
accounts (first signup becomes admin), and provides viewport contexts
for 1440x900 and 390x844 plus a page-injected axe-core helper.
"""
from __future__ import annotations

import http.client
import json
import socket
import threading
import time

import pytest

from digital_twins.accounts import create_account
from digital_twins.state import db as state_db

DESKTOP = {"width": 1440, "height": 900}
MOBILE = {"width": 390, "height": 844}

AXE_JS = """
async () => {
  if (!window.axe) {
    await new Promise((resolve, reject) => {
      const s = document.createElement('script');
      s.src = 'https://cdn.jsdelivr.net/npm/axe-core@4.10.2/axe.min.js';
      s.onload = resolve; s.onerror = reject;
      document.head.appendChild(s);
    });
  }
  return await axe.run(document, {resultTypes: ['violations']});
}
"""


@pytest.fixture(scope="module")
def web_url(tmp_path_factory):
    from digital_twins.web.app import build_web_app, serve
    tmp = tmp_path_factory.mktemp("eywa429")
    db = state_db.connect(tmp)
    create_account(db, "admin@example.com", "admin-password", role="admin")
    create_account(db, "reader@example.com", "reader-password", role="reader")
    cfg = {"state_dir": str(tmp), "sources": {}}
    app = build_web_app(db, cfg, host="127.0.0.1", port=0)
    threading.Thread(target=serve, args=(app,), daemon=True).start()
    host, port = app.server_address[:2]
    deadline = time.monotonic() + 5
    while time.monotonic() < deadline:
        try:
            with socket.create_connection((host, port), timeout=1):
                break
        except OSError:
            time.sleep(0.05)
    yield f"http://{host}:{port}"
    app.shutdown(); app.server_close(); db.close()


def sign_in(page, base_url, email, password):
    page.goto(base_url)
    page.fill("#signin-email", email)
    page.fill("#signin-password", password)
    page.click('#signin-form button[type="submit"]')
    page.wait_for_selector("#kb-view:not([hidden])", timeout=5000)


@pytest.fixture
def desktop_page(web_url):
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=DESKTOP)
        yield page, web_url
        browser.close()


@pytest.fixture
def mobile_page(web_url):
    pytest.importorskip("playwright")
    from playwright.sync_api import sync_playwright
    with sync_playwright() as pw:
        browser = pw.chromium.launch()
        page = browser.new_page(viewport=MOBILE)
        yield page, web_url
        browser.close()
