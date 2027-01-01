"""EYWA-429 T3/T9: tab shell, auth toggle, labels, busy guard (static)."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HTML = (ROOT / "digital_twins" / "web" / "static" / "index.html").read_text()
CSS = (ROOT / "digital_twins" / "web" / "static" / "style.css").read_text()


def test_single_main_and_task_tabs():
    assert HTML.count('<main id="main"') == 1
    for view in ("search", "ingest", "chat", "admin"):
        assert f'id="tab-{view}"' in HTML
        assert f'id="panel-{view}"' in HTML
    assert 'role="tablist"' in HTML


def test_search_panel_has_source_and_limit_controls():
    assert 'data-testid="source-filter"' in HTML
    assert 'data-testid="result-limit"' in HTML
    assert 'data-testid="tenant-filter"' in HTML
    assert '"expand": true' in HTML or "'expand': true" in HTML or "expand: true" in HTML


def test_history_panel_renders_all_rows_with_limit_control():
    assert 'data-testid="history-limit"' in HTML
    assert 'data-testid="history-tenant"' in HTML
    assert 'id="history-rows"' in HTML
    assert "rows[0]" not in HTML


def test_chat_transcript_and_history():
    assert 'id="chat-transcript"' in HTML
    assert "chatTranscript" in HTML
    assert "history: history" in HTML


def test_auth_signup_toggle_and_password_hint():
    assert 'id="signup-card" hidden' in HTML
    assert 'id="show-signup-btn"' in HTML
    assert "Password must be at least 8 characters" in HTML
    assert 'id="toggle-signup-password"' in HTML


def test_visible_labels_and_busy_guard():
    assert "function withBusy" in HTML
    assert 'setAttribute("for"' in HTML or "setAttribute('for'" in HTML
    assert 'id="service-url-' in HTML or "service-url-" in HTML


def test_focus_visible_covers_buttons_and_links():
    assert re.search(r"button:focus-visible", CSS)
    assert re.search(r"a:focus-visible", CSS)


def test_tenants_and_schedules_panels():
    assert 'id="tenants-panel"' in HTML
    assert 'id="schedules-panel"' in HTML
    assert 'id="tenant-delete-dialog"' in HTML
    assert 'data-testid="schedule-preset"' in HTML
    assert 'data-testid="history-limit"' in HTML
