"""027 — Web UI accessibility remediation (static-contract assertions).

T003/T007 GREEN: pins the shipped ``digital_twins/web/static/index.html``
and ``style.css`` to the FR-001..FR-011 requirements and SC-007 regression
from ``specs/027-web-a11y-remediation/spec.md``.

These are pure static assertions over the shipped assets (no HTTP, no
socket) — they mirror the existing ``test_web_config_probe.py`` /
``test_web_config_credentials_ui.py`` static-contract style.

Band A (defect-grade, MUST ship):
  FR-001 (M1)  channels <h2> contains no <button; Refresh button is a sibling.
  FR-002 (M2)  #ingest-source select has no aria-label.
  FR-003 (m1)  #points-error slot with role="alert"; refreshPoints JS writes
               to "points-error", not "search-error".
  FR-004 (m2/m7)  #ingest-result, #chat-answer, #search-results carry
               role="status".

Band B (nice-to-have):
  FR-005 (i3)  clearError(slot) helper defined; "clear-before-async" call
               sites use clearError, not showError(slot, null).
  FR-006 (m4)  :focus-visible is the primary focus rule.
  FR-007 (m5)  no secondary-text font-size < 0.85rem.
  FR-008 (m6)  @media (prefers-color-scheme: dark) block present.
  FR-009 (m3)  "Load credentials" button not mixed inline into a <p class="hint">.
  FR-010 (i1)  skip-link <a class="skip-link" href="#auth-view"> present;
               #auth-view target carries tabindex="-1".
  FR-011 (i2)  visually-hidden <h1> present.

SC-007 regression: all 13 role="alert" error slots still present.
NFR-13: no host path / username / install location in shipped assets.
"""

import re
from pathlib import Path

_INDEX_HTML = (
    Path(__file__).resolve().parents[2]
    / "digital_twins" / "web" / "static" / "index.html"
)
_STYLE_CSS = (
    Path(__file__).resolve().parents[2]
    / "digital_twins" / "web" / "static" / "style.css"
)


def _html():
    return _INDEX_HTML.read_text(encoding="utf-8")


def _css():
    return _STYLE_CSS.read_text(encoding="utf-8")


def _js():
    text = _html()
    start = text.index("<script>") + len("<script>")
    end = text.index("</script>", start)
    return text[start:end]


# =============================================================================
# Band A
# =============================================================================

def test_fr001_channels_heading_has_no_button():
    """FR-001 (M1): the channels <h2> contains no <button>; the Refresh
    button (id=channels-refresh-btn) is a sibling element below the heading."""
    html = _html()

    # The <h2>Ingestion channels (admin only)</h2> must close before any
    # <button.  Find the heading open..close span and assert no <button inside.
    m = re.search(r"<h2>\s*Ingestion channels[^<]*</h2>", html)
    assert m is not None, (
        "channels <h2> heading (id text 'Ingestion channels (admin only)') "
        "not found in index.html")
    heading_text = m.group(0)
    assert "<button" not in heading_text, (
        f"FR-001 (M1): channels <h2> must contain no <button; got: "
        f"{heading_text!r}")

    # The Refresh button must still exist (behaviour preserved).
    assert 'id="channels-refresh-btn"' in html, (
        "FR-001: channels-refresh-btn id must still exist after the move")


def test_fr002_ingest_source_select_has_no_aria_label():
    """FR-002 (M2): #ingest-source select carries no aria-label — the
    visible <label> is the sole accessible-name source."""
    html = _html()
    m = re.search(r'<select[^>]*id="ingest-source"[^>]*>', html)
    assert m is not None, "#ingest-source select not found"
    assert "aria-label" not in m.group(0), (
        f"FR-002 (M2): #ingest-source must have NO aria-label "
        f"(double-label conflict); got: {m.group(0)!r}")


def test_fr003_points_error_slot_and_refreshpoints():
    """FR-003 (m1): a dedicated #points-error slot with role="alert" exists,
    and refreshPoints() routes failures to 'points-error', never
    'search-error'."""
    html = _html()
    m = re.search(r'<p[^>]*id="points-error"[^>]*>', html)
    assert m is not None, (
        "FR-003 (m1): <p id=\"points-error\"> slot not found in index.html")
    assert 'role="alert"' in m.group(0), (
        f"FR-003: #points-error must carry role=\"alert\"; got {m.group(0)!r}")

    js = _js()
    # refreshPoints must reference points-error, not search-error.
    m_fn = re.search(r"function refreshPoints\(\)[^{]*\{", js)
    assert m_fn is not None, "refreshPoints() function not found in JS"
    fn_start = m_fn.end()
    fn_end = js.index("}", fn_start)  # rough; the assertions below are enough
    # Stronger: assert the JS uses showError("points-error", ...) and does NOT
    # call showError("search-error", ...) inside refreshPoints.
    assert 'showError("points-error"' in js or "showError('points-error'" in js, (
        "FR-003: refreshPoints() must call showError(\"points-error\", …)")
    # The points-count failure path must not write to search-error.
    # (doSearch legitimately uses search-error; we assert the points path
    # specifically references points-error.)
    # Extract the refreshPoints body by brace matching.
    i = js.index("function refreshPoints(")
    j = js.index("{", i)
    depth = 0
    for k in range(j, len(js)):
        if js[k] == "{":
            depth += 1
        elif js[k] == "}":
            depth -= 1
            if depth == 0:
                body = js[i:k + 1]
                break
    assert 'showError("search-error"' not in body, (
        "FR-003 (m1): refreshPoints() must NOT route point-count failures "
        "to the search-error slot")


def test_fr004_async_success_slots_carry_role_status():
    """FR-004 (m2/m7): #ingest-result, #chat-answer, #search-results each
    carry role="status"."""
    html = _html()
    for slot_id in ("ingest-result", "chat-answer", "search-results"):
        m = re.search(r'<[a-z]+[^>]*id="' + slot_id + r'"[^>]*>', html)
        assert m is not None, f"#{slot_id} element not found"
        assert 'role="status"' in m.group(0), (
            f"FR-004 (m2/m7): #{slot_id} must carry role=\"status\"; "
            f"got {m.group(0)!r}")


# =============================================================================
# Band B
# =============================================================================

def test_fr005_clearerror_helper_defined():
    """FR-005 (i3): clearError(slot) helper is defined in the shipped JS."""
    js = _js()
    assert "function clearError(" in js, (
        "FR-005 (i3): clearError(slot) helper must be defined in index.html")


def test_fr005_no_showerror_null_clear_before_async():
    """FR-005 (i3): the misleading showError(slot, null) 'clear-before-async'
    call sites (at the TOP of an async handler, to clear a stale error before
    the request) are gone — they now use clearError(slot).  The genuine
    catch-path showError(slot, null) calls remain (those are the silent-
    failure guard on a real network failure and MUST be preserved per the
    spec's non-negotiable constraint).

    Distinction: a clear-before-async call appears BEFORE the fetch() in the
    handler body; a catch-path call appears INSIDE a .catch(function () {...})
    block.  We assert: (a) clearError is used at the entry of the main
    handlers, and (b) no handler calls showError(slot, null) on the line
    immediately following the event.preventDefault() / handler-entry
    (the clear-before-async position).
    """
    js = _js()
    # The handlers that previously used showError(slot, null) to clear a
    # stale error before the request now use clearError(slot).  Assert
    # clearError is called in the shipped JS (positive proof the API is used).
    assert re.search(r"clearError\(\s*\"[a-z-]+\"\s*\)", js), (
        "FR-005 (i3): clearError(slot) must be called at handler entry "
        "(replacing the old showError(slot, null) clear-before-async)")
    # The handlers that do async work and previously cleared with
    # showError(slot, null) on entry: doSearch, doIngest, doChat, saveService,
    # saveChannel, doLoadCredentials.  Verify none of them call
    # showError(slot, null) as their FIRST statement (clear-before-async).
    # We check the specific known clear-before-async slots: search-error,
    # ingest-error, chat-error, services-error, channels-error.
    for slot in ("search-error", "ingest-error", "chat-error",
                 "services-error", "channels-error"):
        # A clear-before-async would look like:
        #   showError("search-error", null);
        #   el("search-results").textContent = "Searching…";
        # i.e. showError(slot, null) IMMEDIATELY followed by setting the
        # result slot's textContent (the "in progress" indicator).
        pattern = (
            r"showError\(\s*\"" + slot + r"\"\s*,\s*null\s*\)"
            r"\s*;?\s*\n\s*el\(")
        assert not re.search(pattern, js), (
            f"FR-005 (i3): showError(\"{slot}\", null) immediately "
            f"followed by el(...) is the clear-before-async misuse — "
            f"it must use clearError(\"{slot}\") instead")


def test_fr006_focus_visible_primary():
    """FR-006 (m4): :focus-visible is used as the focus rule in style.css.
    Keyboard focus remains visible (the :focus-visible rule provides the ring)."""
    css = _css()
    assert ":focus-visible" in css, (
        "FR-006 (m4): style.css must use :focus-visible for the focus ring")
    # The old :focus-only rule (input:focus, select:focus) must be gone or
    # superseded.  We assert the focus-visible rule covers input/select.
    assert re.search(r"(input|select)\s*:focus-visible", css), (
        "FR-006 (m4): a (input|select):focus-visible rule must exist")


def test_fr007_no_secondary_text_below_0_85rem():
    """FR-007 (m5): no secondary-text font-size < 0.85rem in style.css.
    The audit's selectors (.badge variants, .status-pill, .env-override,
    .service-remediation, .dash-row variants) must all be ≥ 0.85rem."""
    css = _css()
    # Find every font-size declaration and assert none is below 0.85rem.
    sizes = re.findall(r"font-size:\s*([\d.]+)rem", css)
    for size in sizes:
        val = float(size)
        assert val >= 0.85, (
            f"FR-007 (m5): font-size {size}rem is below the 0.85rem "
            f"secondary-text minimum")


def test_fr008_dark_mode_media_block():
    """FR-008 (m6): an @media (prefers-color-scheme: dark) block redefines
    the palette CSS custom properties."""
    css = _css()
    m = re.search(
        r"@media\s*\(\s*prefers-color-scheme:\s*dark\s*\)", css)
    assert m is not None, (
        "FR-008 (m6): @media (prefers-color-scheme: dark) block not found "
        "in style.css")
    # The block must redefine at least the core palette tokens.
    block_start = m.end()
    # capture to the next top-level '}' after the block opens
    depth = 0
    block_end = block_start
    for k in range(block_start, len(css)):
        if css[k] == "{":
            depth += 1
        elif css[k] == "}":
            depth -= 1
            if depth == 0:
                block_end = k + 1
                break
    block = css[block_start:block_end]
    for token in ("--bg", "--card", "--ink", "--muted", "--accent"):
        assert token in block, (
            f"FR-008 (m6): dark-mode block must redefine {token}; "
            f"block = {block[:300]!r}")


def test_fr009_load_credentials_button_not_in_p():
    """FR-009 (m3): the 'Load credentials' button is NOT mixed inline into
    a <p class=\"hint\"> sentence — it is in its own row."""
    html = _html()
    # The button id must exist.
    assert 'id="load-credentials-btn"' in html, (
        "FR-009: load-credentials-btn id must exist")
    # It must NOT be inside a <p class="hint">...</p> span.
    m = re.search(
        r'<p[^>]*class="hint"[^>]*>(?:(?!</p>).)*'
        r'id="load-credentials-btn"(?:(?!</p>).)*</p>',
        html, re.DOTALL)
    assert m is None, (
        "FR-009 (m3): the Load credentials button must not be inside a "
        "<p class=\"hint\">; move it to its own row")


def test_fr010_skip_link_present():
    """FR-010 (i1): a skip-link <a class=\"skip-link\" href=\"#auth-view\">
    is the first focusable element in <body>; the target carries
    tabindex="-1"."""
    html = _html()
    m = re.search(
        r'<a[^>]*class="skip-link"[^>]*href="#auth-view"[^>]*>'
        r'[^<]*Skip to content[^<]*</a>',
        html)
    assert m is not None, (
        "FR-010 (i1): <a class=\"skip-link\" href=\"#auth-view\">"
        "Skip to content</a> not found in index.html")
    # The skip-link must appear BEFORE the <header> (first focusable).
    skip_pos = html.index(m.group(0))
    header_pos = html.index("<header")
    assert skip_pos < header_pos, (
        "FR-010 (i1): skip-link must precede <header> (first focusable element)")
    # The target must carry tabindex="-1" so it can receive programmatic focus.
    assert 'id="auth-view" tabindex="-1"' in html or \
           'id="auth-view"\ntabindex="-1"' in html or \
           re.search(r'<main[^>]*id="auth-view"[^>]*tabindex="-1"', html), (
        "FR-010 (i1): #auth-view target must carry tabindex=\"-1\"")


def test_fr011_visually_hidden_h1():
    """FR-011 (i2): a visually-hidden <h1> naming the application is present."""
    html = _html()
    m = re.search(r'<h1[^>]*class="visually-hidden"[^>]*>.*?</h1>', html)
    assert m is not None, (
        "FR-011 (i2): <h1 class=\"visually-hidden\"> not found in index.html")


# =============================================================================
# SC-007 regression + NFR-13
# =============================================================================

def test_sc007_thirteen_role_alert_slots_unchanged():
    """SC-007 regression: all 13 role="alert" error slots are present and
    unchanged in count after the a11y remediation."""
    html = _html()
    alert_slots = re.findall(r'id="([a-z0-9-]+)"[^>]*role="alert"', html)
    # Also catch role before id ordering.
    alert_slots2 = re.findall(r'role="alert"[^>]*id="([a-z0-9-]+)"', html)
    combined = set(alert_slots) | set(alert_slots2)
    assert len(combined) >= 13, (
        f"SC-007: expected >= 13 role=\"alert\" error slots, "
        f"got {len(combined)}: {sorted(combined)}")


def test_nfr13_no_host_path_in_shipped_assets():
    """NFR-13: no host path / username / install location in the shipped
    index.html or style.css (the skip-link / <h1> / palette tokens are
    generic)."""
    html = _html()
    css = _css()
    for blob, label in ((html, "index.html"), (css, "style.css")):
        assert "/home/" not in blob, (
            f"NFR-13: {label} must not contain a host path (/home/…)")
        assert "terry" not in blob.lower(), (
            f"NFR-13: {label} must not contain the username 'terry'")
        assert "/tmp/dtkb" not in blob, (
            f"NFR-13: {label} must not contain an install location")
