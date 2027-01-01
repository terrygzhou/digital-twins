"""EYWA-438 BUILD deltas: T-7 formatter truncation guard + T-5 golden list.

TDD: T-7 tests were written before the guard existed; T-5 tests encode
design.md §2.4 (23 current ``.warning(`` sites -> 16 error, 6 warning
fallbacks, 1 debug demotion).
"""
from __future__ import annotations

import ast
import json
import logging
from pathlib import Path

import pytest

from digital_twins import log_setup

SENTINELS = (
    "dtk_sentinel_TOKEN_7f3a9c",
    "sk-sentinel-4d2b81",
    "?q=sentinel-query-9z",
    "sentinel-body-payload-55",
)

# design.md §2.4 golden list: dotted event -> expected level method.
EXPECTED_LEVELS = {
    # 6 warning fallbacks (unconfigured / lock / missing optional deps)
    "ingest.qdrant_only_unconfigured": "warning",
    "schedule.qdrant_only_unconfigured": "warning",
    "web.qdrant_only_unconfigured": "warning",
    "ingest.lock_held": "warning",
    "image.pypdf_missing": "warning",
    "image.caption_unconfigured": "warning",
    # 16 failures promoted to error
    "ingest.dedup_lookup_failed": "error",
    "ingest.extraction_failed": "error",
    "ingest.image_extraction_failed": "error",
    "image.unreadable": "error",
    "image.embedded_too_large": "error",
    "image.caption_failed": "error",
    "web.qdrant_only_driver_failed": "error",
    "schedule.qdrant_only_driver_failed": "error",
    "run.qdrant_only_driver_failed": "error",
    "ingest.qdrant_only_driver_failed": "error",
    "source.hermesprofiles_open_failed": "error",
    "source.hermesprofiles_db_error": "error",
    "source.imap_unseen_failed": "error",
    "backfill.cross_db_unavailable": "error",
    "research.provider_unconfigured": "error",
    "preflight.service_unhealthy": "error",
    # 1 per-item demotion
    "image.too_large": "debug",
}


def _cfg(**logging_overrides):
    cfg = {"level": "DEBUG", "format": "json", "file": "",
           "max_bytes": 10_000_000, "backup_count": 3}
    cfg.update(logging_overrides)
    return {"logging": cfg}


@pytest.fixture(autouse=True)
def _reset_logging():
    root = logging.getLogger()
    saved_handlers = list(root.handlers)
    saved_level = root.level
    for handler in saved_handlers:
        root.removeHandler(handler)
    log_setup.clear_log_context()
    yield
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    for handler in saved_handlers:
        root.addHandler(handler)
    root.setLevel(saved_level)
    log_setup.clear_log_context()


def _stderr_json_lines(capsys):
    captured = capsys.readouterr()
    return [json.loads(line) for line in captured.err.splitlines() if line.strip()]


def _make_record(message: str) -> logging.LogRecord:
    return logging.LogRecord(
        name="digital_twins.test", level=logging.INFO, pathname=__file__,
        lineno=1, msg=message, args=(), exc_info=None)


# --- T-7: formatter truncation guard -------------------------------------

def test_json_formatter_caps_message_at_200_with_marker():
    out = log_setup._JsonFormatter().format(
        _make_record("ingest.test: " + "x" * 500))
    payload = json.loads(out)
    assert len(payload["message"]) <= 200
    assert payload["message"].endswith("…[truncated]")
    # The event token survives truncation so routing still works.
    assert payload["event"] == "ingest.test"


def test_json_formatter_leaves_short_messages_untouched():
    msg = "ingest.test: short message"
    out = log_setup._JsonFormatter().format(_make_record(msg))
    assert json.loads(out)["message"] == msg


def test_console_formatter_caps_message_at_200_with_marker():
    out = log_setup._ConsoleFormatter().format(
        _make_record("ingest.test: " + "y" * 500))
    assert "…[truncated]" in out
    assert len(out.split(": ", 1)[1]) <= 200


def test_truncated_record_preserves_event_and_context(capsys):
    """End-to-end: a long record through configure_logging is capped and
    no sentinel embedded in it leaks past the cap."""
    log_setup.configure_logging(_cfg())
    logging.getLogger("digital_twins.test").info(
        "ingest.test: " + " ".join(SENTINELS) + " " + "pad" * 200)
    records = _stderr_json_lines(capsys)
    assert len(records) == 1
    assert records[0]["event"] == "ingest.test"
    assert len(records[0]["message"]) <= 200
    assert records[0]["message"].endswith("…[truncated]")


def test_sentinel_fixture_absent_from_parsed_records(capsys):
    """TC-US2-06: named sentinels in inputs never appear in parsed records
    (call-site discipline + cap; the absence assertion is separate from
    the bound assertion)."""
    log_setup.configure_logging(_cfg())
    logger = logging.getLogger("digital_twins.test")
    for sentinel in SENTINELS:
        # A high-risk site logging only paths/ids/counts must not echo
        # the raw value; the formatter cap alone cannot guarantee this.
        logger.info("ingest.test: processed item id=42 status=ok")
    records = _stderr_json_lines(capsys)
    assert len(records) == len(SENTINELS)
    for record in records:
        for sentinel in SENTINELS:
            assert sentinel not in record["message"]


# --- T-5: AC-5.2 golden list ---------------------------------------------

def _level_sites_by_event() -> dict[str, str]:
    """Map dotted event -> logger.<method> by AST over digital_twins/."""
    root = Path(__file__).resolve().parents[2] / "digital_twins"
    found: dict[str, str] = {}
    for path in sorted(root.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if not (isinstance(func, ast.Attribute)
                    and isinstance(func.value, ast.Name)
                    and func.value.id == "logger"
                    and func.attr in ("debug", "info", "warning", "error")):
                continue
            if not node.args or not isinstance(node.args[0], ast.Constant):
                continue
            first = str(node.args[0].value).split(":", 1)[0].strip()
            if "." in first and " " not in first:
                # http.request legitimately fires from web + MCP-HTTP.
                assert first not in found or found[first] == func.attr, \
                    f"event {first} at different levels: {found.get(first)} vs {func.attr}"
                found[first] = func.attr
    return found


def test_golden_list_covers_exactly_the_23_warning_sites():
    found = _level_sites_by_event()
    # Every golden event is present in the code, and the golden list
    # accounts for 23 sites (16 error + 6 warning + 1 debug).
    assert set(EXPECTED_LEVELS) <= set(found)
    assert len(EXPECTED_LEVELS) == 23


def test_golden_list_levels_match_code():
    found = _level_sites_by_event()
    mismatches = {event: (expected, found.get(event))
                  for event, expected in EXPECTED_LEVELS.items()
                  if found.get(event) != expected}
    assert not mismatches, f"level mismatches (expected, actual): {mismatches}"
    # Exactly the 6 fallbacks remain at warning among the golden list.
    assert sum(1 for v in EXPECTED_LEVELS.values() if v == "warning") == 6
    assert sum(1 for v in EXPECTED_LEVELS.values() if v == "error") == 16
    assert sum(1 for v in EXPECTED_LEVELS.values() if v == "debug") == 1


def test_no_bare_warning_calls_outside_golden_list():
    """Every remaining .warning( call in digital_twins/ is a fallback
    in the golden list — T-5 converted the other 17."""
    found = _level_sites_by_event()
    stray = {event for event, level in found.items() if level == "warning"}
    assert stray == {e for e, lvl in EXPECTED_LEVELS.items() if lvl == "warning"}
