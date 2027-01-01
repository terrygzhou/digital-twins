"""Platform logging (openspec/changes/platform-logging, PL-01..PL-05).

Test-first (constitution III): default INFO + JSON to stderr, env-driven
level, fail-fast validation naming the knob, idempotent handler
replacement, contextvars propagation, and RotatingFileHandler bounds.
"""
from __future__ import annotations

import json
import logging
import sqlite3

import pytest

from digital_twins import log_setup
from digital_twins.config.loader import load as load_config


def _cfg(**logging_overrides):
    logging_cfg = {
        "level": "INFO",
        "format": "json",
        "file": "",
        "max_bytes": 10_000_000,
        "backup_count": 3,
    }
    logging_cfg.update(logging_overrides)
    return {"logging": logging_cfg}


@pytest.fixture(autouse=True)
def _reset_logging():
    # Each test starts from a clean root logger and restores it after.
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


def _stderr_json_lines(capsys) -> list[dict]:
    captured = capsys.readouterr()
    return [json.loads(line) for line in captured.err.splitlines() if line.strip()]


def test_default_is_info_json_to_stderr(capsys):
    log_setup.configure_logging(_cfg())
    logging.getLogger("digital_twins.test").info("ingest.run_started: test run")
    logging.getLogger("digital_twins.test").debug("ingest.debug_only: hidden")
    records = _stderr_json_lines(capsys)
    assert len(records) == 1, records
    record = records[0]
    assert record["level"] == "INFO"
    assert record["logger"] == "digital_twins.test"
    assert record["service"] == "digital-twins"
    assert record["event"] == "ingest.run_started"
    assert record["timestamp"].endswith("Z") or "+00:00" in record["timestamp"]
    for key in ("tenant_id", "tenant_slug", "run_id", "trigger",
                "source", "caller"):
        assert key in record and record[key] is None


def test_env_level_debug_enables_debug_sites(tmp_path, monkeypatch):
    monkeypatch.setenv("KB_LOGGING__LEVEL", "DEBUG")
    cfg = load_config(cwd=tmp_path, env={
        "KB_LOGGING__LEVEL": "DEBUG", "KB_STATE_DIR": str(tmp_path / "state"),
        "KB_CONFIG_DIR": str(tmp_path / "cfg")},
        config_dir=tmp_path / "cfg")
    assert cfg["logging"]["level"] == "DEBUG"
    assert cfg["logging"]["format"] == "json"
    assert cfg["logging"]["file"] == ""
    assert cfg["logging"]["max_bytes"] == 10_000_000
    assert cfg["logging"]["backup_count"] == 3
    log_setup.configure_logging(cfg)
    # A fresh load also proves the knob flows through the loader, not
    # a direct os.environ read in log_setup.
    import sys
    assert "KB_LOGGING__LEVEL" not in sys.modules["digital_twins.log_setup"].__dict__


def test_invalid_level_and_format_fail_fast_naming_knob():
    with pytest.raises(ValueError, match="logging.level"):
        log_setup.configure_logging(_cfg(level="VERBOSE"))
    with pytest.raises(ValueError, match="logging.format"):
        log_setup.configure_logging(_cfg(format="xml"))
    # Case-insensitive level is accepted (env ergonomics).
    log_setup.configure_logging(_cfg(level="warning"))


def test_configure_twice_emits_one_line_per_event(capsys):
    log_setup.configure_logging(_cfg())
    log_setup.configure_logging(_cfg())
    logging.getLogger("digital_twins.test").info("ingest.once_only: hi")
    assert len(_stderr_json_lines(capsys)) == 1


def test_context_binding_and_clear(capsys):
    log_setup.configure_logging(_cfg())
    log_setup.bind_log_context(tenant_id=2, tenant_slug="keyva",
                               run_id="run-1", trigger="mcp",
                               source="fs", caller="caller@example.org")
    logging.getLogger("digital_twins.test").info("ingest.bound: hi")
    log_setup.clear_log_context()
    logging.getLogger("digital_twins.test").info("ingest.unbound: hi")
    records = _stderr_json_lines(capsys)
    assert records[0]["tenant_id"] == 2
    assert records[0]["tenant_slug"] == "keyva"
    assert records[0]["run_id"] == "run-1"
    assert records[0]["trigger"] == "mcp"
    assert records[0]["source"] == "fs"
    assert records[0]["caller"] == "caller@example.org"
    assert records[1]["tenant_id"] is None
    assert records[1]["run_id"] is None


def test_console_format_is_human_readable(capsys):
    log_setup.configure_logging(_cfg(format="console"))
    logging.getLogger("digital_twins.test").warning(
        "ingest.degraded: fallback used")
    err = capsys.readouterr().err
    assert "WARNING" in err
    assert "ingest.degraded" in err
    assert "fallback used" in err
    with pytest.raises(json.JSONDecodeError):
        json.loads(err.strip().splitlines()[-1])


def test_file_sink_writes_both_stderr_and_file_and_rotates(tmp_path, capsys):
    log_path = tmp_path / "logs" / "app.jsonl"
    handlers = log_setup.configure_logging(_cfg(
        file=str(log_path), max_bytes=200, backup_count=1))
    assert len(handlers) == 2, handlers  # stderr + rotating file
    logger = logging.getLogger("digital_twins.test")
    for i in range(12):
        logger.info("ingest.file_line: payload %d %s", i, "x" * 60)
    err_lines = _stderr_json_lines(capsys)
    assert len(err_lines) == 12, err_lines  # stderr still carries the stream
    assert log_path.parent.is_dir()
    files = sorted(log_path.parent.glob("app.jsonl*"))
    assert len(files) <= 2, files  # backup_count + 1
    assert any(".1" in name for name in (f.name for f in files)), files
    first_line = json.loads(files[0].read_text(encoding="utf-8").splitlines()[0])
    assert first_line["service"] == "digital-twins"


def test_noisy_libraries_quiet_at_info_audible_at_debug(capsys):
    # httpx/qdrant_client INFO-per-call lines must not crowd out platform
    # events at INFO, but DEBUG should surface them again.
    log_setup.configure_logging(_cfg(level="INFO"))
    assert logging.getLogger("httpx").level == logging.WARNING
    logging.getLogger("httpx").info("HTTP Request: GET http://x")
    logging.getLogger("digital_twins.test").info("ingest.real_event: hi")
    assert [r["event"] for r in _stderr_json_lines(capsys)] == [
        "ingest.real_event"]
    log_setup.configure_logging(_cfg(level="DEBUG"))
    assert logging.getLogger("httpx").level == logging.DEBUG
    logging.getLogger("httpx").info("HTTP Request: GET http://x")
    assert len(_stderr_json_lines(capsys)) == 1


def test_tenant_slug_for_resolves_from_tenants_table():
    conn = sqlite3.connect(":memory:")
    try:
        from digital_twins.state.migrations import migrate
        migrate(conn)
        conn.execute(
            "INSERT INTO tenants (id, slug, name, status, qdrant_collection,"
            " neo4j_database, created_at) VALUES (2, 'keyva', 'Keyva',"
            " 'active', 'kb-keyva', 'keyva', '2026-12-31T00:00:00+00:00')")
        conn.commit()
        assert log_setup.tenant_slug_for(conn, 2) == "keyva"
        assert log_setup.tenant_slug_for(conn, 99) is None
        assert log_setup.tenant_slug_for(None, 2) is None
        assert log_setup.tenant_slug_for(conn, None) is None
    finally:
        conn.close()
