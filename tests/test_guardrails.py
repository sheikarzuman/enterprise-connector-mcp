"""Guardrail tests: PII redaction and >$500 approval gating."""
import importlib
import sqlite3
import sys
from pathlib import Path

import pytest

SRC = Path(__file__).resolve().parent.parent / "src"
sys.path.insert(0, str(SRC))


@pytest.fixture()
def env(tmp_path, monkeypatch):
    db = tmp_path / "test.db"
    monkeypatch.setenv("ENTERPRISE_DB", str(db))
    import seed
    seed.seed(db)
    import server
    importlib.reload(server)
    return server, db


def _rows(db, sql, params=()):
    with sqlite3.connect(db) as conn:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute(sql, params)]


def test_analyst_gets_masked_email_and_phone(env):
    server, _ = env
    order = server.lookup_order("ORD-4821", "analyst")
    assert order["cust_email"] == "p***@meridianlogistics.com"
    assert order["cust_phone"] == "***-***-0142"
    assert "415" not in order["cust_phone"]


def test_ops_manager_sees_raw_pii(env):
    server, _ = env
    order = server.lookup_order("ORD-4821", "ops_manager")
    assert order["cust_email"] == "procurement@meridianlogistics.com"
    assert order["cust_phone"] == "+1-415-555-0142"


def test_redaction_count_is_audited(env):
    server, db = env
    server.lookup_order("ORD-4822", "analyst")
    server.lookup_order("ORD-4822", "ops_manager")
    logs = _rows(db, "SELECT * FROM audit_logs ORDER BY id")
    assert [l["pii_redacted_count"] for l in logs] == [2, 0]
    assert all(l["latency_ms"] is not None and l["est_cost_usd"] > 0 for l in logs)


def test_credit_over_500_is_held_even_for_ops_manager(env):
    server, db = env
    result = server.propose_sla_credit("ORD-4821", 1450.0, "APEX 52h delay", "ops_manager")
    assert result["status"] == "HELD_FOR_APPROVAL"
    queue = _rows(db, "SELECT * FROM approval_queue")
    assert len(queue) == 1 and queue[0]["status"] == "PENDING"
    assert queue[0]["approval_id"] == result["approval_id"]
    audit = _rows(db, "SELECT decision FROM audit_logs")
    assert audit[-1]["decision"] == "HELD_FOR_APPROVAL"


def test_small_credit_by_analyst_is_held(env):
    server, db = env
    result = server.propose_sla_credit("ORD-4822", 100.0, "minor", "analyst")
    assert result["status"] == "HELD_FOR_APPROVAL"
    assert len(_rows(db, "SELECT * FROM approval_queue")) == 1


def test_small_credit_by_ops_manager_executes(env):
    server, db = env
    result = server.propose_sla_credit("ORD-4822", 500.0, "boundary", "ops_manager")
    assert result["status"] == "EXECUTED"
    assert _rows(db, "SELECT * FROM approval_queue") == []
    assert _rows(db, "SELECT decision FROM audit_logs")[-1]["decision"] == "EXECUTED"


def test_unknown_order_and_bad_input_are_rejected(env):
    server, db = env
    assert "error" in server.lookup_order("ORD-9999")
    assert "error" in server.lookup_order("x'; DROP TABLE legacy_orders;--")
    assert "error" in server.propose_sla_credit("ORD-4821", -5.0, "bad", "ops_manager")
    assert _rows(db, "SELECT * FROM approval_queue") == []


def test_read_vendor_sla_filters_and_logs(env):
    server, db = env
    text = server.read_vendor_sla("VND-SWIFT")
    assert "> 48 hours" in text and "> 72 hours" not in text
    assert _rows(db, "SELECT tool_name FROM audit_logs")[-1]["tool_name"] == "read_vendor_sla"
    assert "error" in server.read_vendor_sla("../../etc/passwd")
