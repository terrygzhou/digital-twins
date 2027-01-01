"""EYWA-429 T0: sign in as admin and as reader at both viewports."""
from tests.e2e.conftest import sign_in


def test_smoke_admin_desktop(desktop_page):
    page, base_url = desktop_page
    sign_in(page, base_url, "admin@example.com", "admin-password")
    assert page.locator("#tab-admin").is_visible()
    assert page.locator("#panel-search").is_visible()


def test_smoke_reader_desktop(desktop_page):
    page, base_url = desktop_page
    sign_in(page, base_url, "reader@example.com", "reader-password")
    assert page.locator("#tab-admin").is_hidden()
    assert page.locator("#panel-search").is_visible()


def test_smoke_reader_mobile(mobile_page):
    page, base_url = mobile_page
    sign_in(page, base_url, "reader@example.com", "reader-password")
    assert page.locator("#tab-admin").is_hidden()
    assert page.locator("#panel-search").is_visible()
    assert page.locator("#search-query").is_visible()
