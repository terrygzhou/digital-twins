"""EYWA-429 T8: chat transcript + citations (unconfigured -> 501 remediation)."""
from tests.e2e.conftest import sign_in


def test_chat_unconfigured_shows_remediation_and_keeps_transcript(desktop_page):
    page, base_url = desktop_page
    sign_in(page, base_url, "reader@example.com", "reader-password")
    page.locator("#tab-chat").click()
    page.fill("#chat-query", "What is in my KB?")
    page.click("#chat-btn")
    page.wait_for_selector("#chat-transcript .chat-exchange", timeout=5000)
    assert "You: What is in my KB?" in page.locator("#chat-transcript").inner_text()
    assert page.locator("#chat-error").inner_text()
