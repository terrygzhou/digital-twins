"""Platform logging Phase 3 polish (PL-08, PL-14, PL-19, PL-20, PL-23).

- One structured ``http.request`` record per web/MCP request: method,
  path only (no query string — tokens never land in the log), status,
  duration_ms.
- Every log call site's first argument is a dotted event name and no
  bare ``logging.*`` call sites remain (module loggers only).
- Docker sinks are bounded (``20m x 5``).
"""
from __future__ import annotations

import ast
import io
import json
import pathlib

import pytest
import yaml

from digital_twins import log_setup

_ROOT = pathlib.Path(__file__).resolve().parents[2]


def _logging_cfg():
    return {"logging": {"level": "INFO", "format": "json", "file": "",
                        "max_bytes": 10_000_000, "backup_count": 3}}


@pytest.fixture(autouse=True)
def _reset_logging():
    import logging
    root = logging.getLogger()
    for handler in list(root.handlers):
        root.removeHandler(handler)
    log_setup.clear_log_context()
    yield
    for handler in list(root.handlers):
        root.removeHandler(handler)
        handler.close()
    log_setup.clear_log_context()


def _json_lines(capsys):
    return [json.loads(line) for line in
            capsys.readouterr().err.splitlines() if line.strip()]


def _make_web_handler():
    from digital_twins.web import app as web_app
    import threading
    from types import SimpleNamespace

    class _SocketFile:
        def __init__(self, data=b""):
            self._rfile = io.BytesIO(data)
            self._wfile = io.BytesIO()

        def makefile(self, *a, **k):
            return self._rfile

        def sendall(self, data):
            self._wfile.write(data)

        def close(self):
            self._rfile.close()
            self._wfile.close()

    class _Handler(web_app._WebAppHandler):
        def __init__(self, server):
            super().__init__(_SocketFile(), ("127.0.0.1", 0), server)
            self.request_version = "HTTP/1.1"
            self.close_connection = True

    server = SimpleNamespace(db=None, _db_lock=threading.Lock(),
                             config={})
    handler = _Handler(server)
    handler.command = "GET"
    handler.path = "/api/audit/recent?token=secret123&limit=5"
    return handler


def test_web_http_request_record_is_path_only(capsys):
    log_setup.configure_logging(_logging_cfg())
    handler = _make_web_handler()
    import time
    handler._request_started_at = time.monotonic() - 0.042
    # Real stdlib call: send_response() invokes log_request(code).
    handler.log_request(200)
    records = _json_lines(capsys)
    assert len(records) == 1
    assert records[0]["event"] == "http.request"
    assert records[0]["method"] == "GET"
    assert records[0]["path"] == "/api/audit/recent"
    assert "secret123" not in json.dumps(records[0])
    assert records[0]["status"] == 200
    assert records[0]["duration_ms"] >= 42


def test_mcp_http_request_record(capsys):
    import time
    from digital_twins.mcp.http import _build_handler_cls

    handler_cls = _build_handler_cls(None, "system")
    handler = handler_cls.__new__(handler_cls)
    handler.command = "POST"
    handler.path = "/mcp"
    handler._request_started_at = time.monotonic()
    log_setup.configure_logging(_logging_cfg())
    # Real stdlib call: send_response() invokes log_request(code).
    handler.log_request(401)
    records = _json_lines(capsys)
    assert len(records) == 1
    assert records[0]["event"] == "http.request"
    assert records[0]["method"] == "POST"
    assert records[0]["status"] == 401
    assert records[0]["duration_ms"] >= 0


def test_mcp_http_request_carries_auth_tenant_context(capsys):
    # dispatch() clears contextvars before _send, so log_request falls
    # back to the tenant/caller resolved at the auth gate.
    import time
    from digital_twins.mcp.http import _build_handler_cls

    handler_cls = _build_handler_cls(None, "system")
    handler = handler_cls.__new__(handler_cls)
    handler.command = "POST"
    handler.path = "/mcp"
    handler._request_started_at = time.monotonic()
    handler._request_tenant_id = 2
    handler._request_tenant_slug = "personal-kb"
    handler._request_caller = "caller@example.org"
    log_setup.configure_logging(_logging_cfg())
    handler.log_request(200)
    records = _json_lines(capsys)
    assert len(records) == 1
    assert records[0]["tenant_id"] == 2
    assert records[0]["tenant_slug"] == "personal-kb"
    assert records[0]["caller"] == "caller@example.org"


def test_every_log_site_uses_dotted_event_and_module_logger():
    offenders = []
    for path in (_ROOT / "digital_twins").rglob("*.py"):
        if path.name == "log_setup.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or not node.args:
                continue
            func = node.func
            if not isinstance(func, ast.Attribute):
                continue
            if func.attr not in ("debug", "info", "warning", "error",
                                 "exception", "critical"):
                continue
            if isinstance(func.value, ast.Name) and func.value.id == "logging":
                offenders.append(f"{path.relative_to(_ROOT)}:{node.lineno}: bare logging.*")
            first = node.args[0]
            if not (isinstance(first, ast.Constant)
                    and isinstance(first.value, str)):
                offenders.append(f"{path.relative_to(_ROOT)}:{node.lineno}: non-literal first arg")
            elif "." not in first.value:
                offenders.append(f"{path.relative_to(_ROOT)}:{node.lineno}: {first.value!r} not dotted")
    assert offenders == [], offenders


def test_log_messages_carry_ids_not_secret_values():
    # PL-14: no log call site interpolates a credential value — secrets
    # appear only as knob names ("neo4j.url/user/password"), never as
    # %s args bound to a token/password variable.
    offenders = []
    for path in (_ROOT / "digital_twins").rglob("*.py"):
        if path.name == "log_setup.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call) or len(node.args) < 2:
                continue
            func = node.func
            if not (isinstance(func, ast.Attribute) and func.attr in
                    ("debug", "info", "warning", "error", "exception",
                     "critical")):
                continue
            for arg in node.args[1:]:
                if (isinstance(arg, ast.Name) and arg.id in
                        ("api_key", "password", "token", "credential")):
                    offenders.append(
                        f"{path.relative_to(_ROOT)}:{node.lineno}: {arg.id}")
    assert offenders == [], offenders


def test_no_print_in_shipped_sources():
    hits = [f"{p.relative_to(_ROOT)}:{i}" for p in
            (_ROOT / "digital_twins" / "sources").glob("*.py")
            for i, line in enumerate(p.read_text().splitlines(), 1)
            if line.strip().startswith("print(")]
    assert hits == [], hits


def test_docker_sinks_bounded():
    compose = yaml.safe_load(
        (_ROOT / "docker-compose.yml").read_text(encoding="utf-8"))
    logging_cfg = compose["services"]["digital-twins"]["logging"]
    assert logging_cfg["driver"] == "json-file"
    assert logging_cfg["options"]["max-size"] == "20m"
    assert logging_cfg["options"]["max-file"] == "5"
    redeploy = (_ROOT / "scripts" / "redeploy.sh").read_text(encoding="utf-8")
    assert "--log-opt max-size=20m" in redeploy
    assert "--log-opt max-file=5" in redeploy
