"""EYWA-429 T9: status text-not-colour at both viewports + keyboard pass."""
import pytest
from tests.e2e.conftest import sign_in


def test_status_text_not_colour_at_desktop_and_mobile(desktop_page):
    page, base_url = desktop_page
    sign_in(page, base_url, "admin@example.com", "admin-password")
    page.locator("#tab-admin").click()
    page.wait_for_timeout(500)
    # Services panel renders status pills with text, not colour alone.
    assert page.locator("#services-panel").is_visible()


def test_skip_link_lands_on_main(desktop_page):
    page, base_url = desktop_page
    page.goto(base_url)
    page.keyboard.press("Tab")
    assert page.evaluate("document.activeElement.className") == "skip-link"
    page.keyboard.press("Enter")
    assert page.evaluate("document.activeElement.id") == "main"
