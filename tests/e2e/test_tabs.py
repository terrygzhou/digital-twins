"""EYWA-429 T3: APG keyboard pass + tab visibility per role."""
from tests.e2e.conftest import sign_in


def test_tablist_arrow_keys_home_end_and_roving_tabindex(desktop_page):
    page, base_url = desktop_page
    sign_in(page, base_url, "reader@example.com", "reader-password")
    page.locator("#tab-search").focus()
    page.keyboard.press("ArrowRight")
    assert page.locator("#tab-ingest").get_attribute("aria-selected") == "true"
    assert page.locator("#panel-ingest").is_visible()
    assert page.locator("#panel-search").is_hidden()
    page.keyboard.press("End")
    assert page.locator("#tab-chat").get_attribute("aria-selected") == "true"
    page.keyboard.press("Home")
    assert page.locator("#tab-search").get_attribute("aria-selected") == "true"
    assert page.locator("#tab-ingest").get_attribute("tabindex") == "-1"


def test_admin_tab_hidden_for_reader(desktop_page):
    page, base_url = desktop_page
    sign_in(page, base_url, "reader@example.com", "reader-password")
    assert page.locator("#tab-admin").is_hidden()
    page.goto(base_url + "#admin")
    page.wait_for_timeout(300)
    assert page.locator("#panel-search").is_visible()


def test_search_first_on_mobile(mobile_page):
    page, base_url = mobile_page
    sign_in(page, base_url, "reader@example.com", "reader-password")
    assert page.locator("#panel-search").is_visible()
    assert page.locator("#panel-admin").is_hidden()
