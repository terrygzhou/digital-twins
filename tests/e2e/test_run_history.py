"""EYWA-429 T6: run history view for admin (empty state + limit control)."""
from tests.e2e.conftest import sign_in


def test_run_history_empty_state_and_limit_control(desktop_page):
    page, base_url = desktop_page
    sign_in(page, base_url, "admin@example.com", "admin-password")
    page.locator("#tab-ingest").click()
    page.wait_for_selector("#history-limit", timeout=5000)
    assert page.locator("#history-limit").is_visible()
    page.wait_for_function(
        "() => document.querySelector('#history-rows').textContent.includes('No runs yet')",
        timeout=5000)
    assert "No runs yet" in page.locator("#history-rows").inner_text()
