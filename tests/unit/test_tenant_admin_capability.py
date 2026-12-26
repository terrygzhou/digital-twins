"""EYWA-400 T2 / FR-11: ``tenant-admin`` must be able to ``trigger_run``.

Per-tenant service tokens resolve to role ``tenant-admin``
(``digital_twins/mcp/http.py``). Before this fix ``tenant-admin`` was
absent from ``ROLE_CAPS``, so ``guard()`` degraded it to ``reader``
and ``kb_ingest_folder`` was denied ``permission_denied``.

Fixtures are synthesized in-test (role strings only) — no live mint,
no install-admin issuance.
"""
import pytest

from digital_twins.accounts import ROLE_CAPS, RoleDenied, require_capability
from digital_twins.mcp import dispatch
from digital_twins.mcp.dispatch import MCPContext


def test_tenant_admin_has_trigger_run():
    require_capability("tenant-admin", "trigger_run", "trigger a run")


def test_tenant_admin_has_read_caps():
    for cap in ("sign_in", "query_status", "view_own_history"):
        require_capability("tenant-admin", cap, cap)


def test_tenant_admin_denied_admin_only_caps():
    with pytest.raises(RoleDenied):
        require_capability("tenant-admin", "schedule_crud", "schedule")
    with pytest.raises(RoleDenied):
        require_capability("tenant-admin", "manage_accounts", "manage")


def test_reader_still_denied_trigger_run():
    with pytest.raises(RoleDenied):
        require_capability("reader", "trigger_run", "trigger a run")


def test_install_admin_deliberately_not_in_matrix():
    # No code path resolves a caller to install-admin; adding it would
    # broaden the matrix with no consumer (design.md LLD-3).
    assert "install-admin" not in ROLE_CAPS


class _FakeDb:
    def execute(self, *a, **kw):
        class _C:
            def fetchone(self):
                return ("", "", "active")
            def fetchall(self):
                return []
            def close(self):
                pass
        return _C()
    def commit(self):
        pass


def _ctx(role):
    return MCPContext(db=_FakeDb(), caller_email=None, caller_role=role,
                      agent_kind="hermes", config={"sources": {}})


def test_kb_ingest_folder_tenant_admin_not_denied(tmp_path, monkeypatch):
    folder = tmp_path / "staging"
    folder.mkdir()
    (folder / "a.txt").write_text("alpha")

    def fake_run_pipeline(*a, **kw):
        from digital_twins.ingest.pipeline import RunSummary
        return RunSummary(run_id="run-eywa400", counts={"folder": 1},
                          points=1, status="ok")

    monkeypatch.setattr(dispatch, "run_pipeline", fake_run_pipeline)
    out = dispatch.dispatch(_ctx("tenant-admin"), "kb_ingest_folder",
                            {"path": str(folder)})
    assert out["ok"] is True, out


def test_kb_ingest_folder_reader_still_denied(tmp_path, monkeypatch):
    folder = tmp_path / "staging"
    folder.mkdir()
    (folder / "a.txt").write_text("alpha")
    called = []

    def fake_run_pipeline(*a, **kw):
        called.append(1)
        raise AssertionError("pipeline must not run for denied role")

    monkeypatch.setattr(dispatch, "run_pipeline", fake_run_pipeline)
    out = dispatch.dispatch(_ctx("reader"), "kb_ingest_folder",
                            {"path": str(folder)})
    assert out["ok"] is False
    assert out["error"]["code"] == "permission_denied"
    assert called == []
