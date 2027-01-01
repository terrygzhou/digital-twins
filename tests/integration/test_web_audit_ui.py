"""EYWA-429 T6: run history renders all rows (static contract)."""
from pathlib import Path

HTML = (Path(__file__).resolve().parents[2]
        / "digital_twins" / "web" / "static" / "index.html").read_text()


def test_no_rows_zero_only_render():
    assert "rows[0]" not in HTML
    assert "runs.forEach" in HTML


def test_history_limit_and_tenant_filter_controls():
    assert 'id="history-limit"' in HTML
    assert 'id="history-tenant"' in HTML
    assert "/api/audit/recent?limit=" in HTML


def test_per_source_counts_chips():
    assert "per_source_counts" in HTML
