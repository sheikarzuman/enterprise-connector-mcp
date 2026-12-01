"""Governed enterprise MCP connector: PII masking, SLA lookup, approval gating."""
import json
import os
import re
import sqlite3
import time
from pathlib import Path

from mcp.server.mcpserver import MCPServer

ROOT = Path(__file__).resolve().parent.parent
DB_PATH = Path(os.environ.get("ENTERPRISE_DB", ROOT / "data" / "enterprise.db"))
POLICY_PATH = Path(os.environ.get("SLA_POLICY", ROOT / "data" / "vendor_sla_policy.md"))

PRIVILEGED_ROLE = "ops_manager"
APPROVAL_THRESHOLD_USD = 500.0
CHARS_PER_TOKEN = 4
COST_PER_1K_TOKENS_USD = 0.003
VENDOR_RE = re.compile(r"^VND-[A-Z0-9]{2,16}$")
ORDER_RE = re.compile(r"^ORD-\d{1,10}$")
EMAIL_RE = re.compile(r"^([^@])[^@]*(@.+)$")

mcp = MCPServer("enterprise-connector")


def mask_email(value: str) -> str:
    return EMAIL_RE.sub(r"\1***\2", value)


def mask_phone(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    return f"***-***-{digits[-4:]}" if len(digits) >= 4 else "***"


def _connect() -> sqlite3.Connection:
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _estimate_cost(payload: str) -> float:
    return round(len(payload) / CHARS_PER_TOKEN / 1000 * COST_PER_1K_TOKENS_USD, 6)


def _audit(actor_role: str, tool_name: str, decision: str, started: float,
           payload: str, summary: str, pii_redacted: int = 0) -> None:
    latency_ms = round((time.perf_counter() - started) * 1000, 3)
    with _connect() as conn:
        conn.execute(
            "INSERT INTO audit_logs (actor_role, tool_name, decision, "
            "pii_redacted_count, latency_ms, est_cost_usd, summary) "
            "VALUES (?,?,?,?,?,?,?)",
            (actor_role, tool_name, decision, pii_redacted, latency_ms,
             _estimate_cost(payload), summary),
        )


@mcp.tool()
def lookup_order(order_id: str, actor_role: str = "analyst") -> dict:
    """Look up an order. PII (email, phone) is masked unless actor_role is ops_manager."""
    started = time.perf_counter()
    if not ORDER_RE.match(order_id):
        _audit(actor_role, "lookup_order", "DENIED", started, order_id,
               "invalid order id format")
        return {"error": "invalid order_id format, expected ORD-<digits>"}
    with _connect() as conn:
        row = conn.execute(
            "SELECT * FROM legacy_orders WHERE ord_id = ?", (order_id,)
        ).fetchone()
    if row is None:
        _audit(actor_role, "lookup_order", "NOT_FOUND", started, order_id,
               f"{order_id} not found")
        return {"error": f"order {order_id} not found"}

    order = dict(row)
    redacted = 0
    if actor_role != PRIVILEGED_ROLE:
        order["cust_email"] = mask_email(order["cust_email"])
        order["cust_phone"] = mask_phone(order["cust_phone"])
        redacted = 2
    _audit(actor_role, "lookup_order", "ALLOWED", started, json.dumps(order),
           f"looked up {order_id}", pii_redacted=redacted)
    return order


@mcp.tool()
def read_vendor_sla(vendor_code: str, actor_role: str = "analyst") -> str:
    """Return SLA credit rules for a vendor plus the governance section."""
    started = time.perf_counter()
    if not VENDOR_RE.match(vendor_code):
        _audit(actor_role, "read_vendor_sla", "DENIED", started, vendor_code,
               "invalid vendor code format")
        return "error: invalid vendor_code format, expected VND-<CODE>"
    text = POLICY_PATH.read_text(encoding="utf-8")
    vendor_rows = [ln for ln in text.splitlines() if f"| {vendor_code} " in ln]
    governance = text.split("## 2. Governance Rules", 1)[-1]
    result = (
        f"SLA rules for {vendor_code}:\n" + ("\n".join(vendor_rows) or "(none defined)")
        + "\n\n## Governance Rules" + governance
    )
    _audit(actor_role, "read_vendor_sla", "ALLOWED", started, result,
           f"read SLA policy for {vendor_code}")
    return result


@mcp.tool()
def propose_sla_credit(order_id: str, credit_usd: float, reason: str,
                       actor_role: str = "analyst") -> dict:
    """Propose an SLA credit. >$500 or non-ops_manager callers are held for human approval."""
    started = time.perf_counter()
    if not ORDER_RE.match(order_id) or credit_usd <= 0:
        _audit(actor_role, "propose_sla_credit", "DENIED", started, order_id,
               "invalid order id or non-positive credit")
        return {"error": "invalid order_id or credit_usd must be > 0"}
    with _connect() as conn:
        exists = conn.execute(
            "SELECT 1 FROM legacy_orders WHERE ord_id = ?", (order_id,)
        ).fetchone()
    if exists is None:
        _audit(actor_role, "propose_sla_credit", "NOT_FOUND", started, order_id,
               f"{order_id} not found")
        return {"error": f"order {order_id} not found"}

    summary = f"credit ${credit_usd:.2f} on {order_id}"
    if credit_usd > APPROVAL_THRESHOLD_USD or actor_role != PRIVILEGED_ROLE:
        payload = json.dumps({"credit_usd": credit_usd})
        with _connect() as conn:
            cur = conn.execute(
                "INSERT INTO approval_queue (requested_by_role, action_type, "
                "target_id, payload_json, reason, status) VALUES (?,?,?,?,?,'PENDING')",
                (actor_role, "sla_credit", order_id, payload, reason),
            )
            approval_id = cur.lastrowid
        _audit(actor_role, "propose_sla_credit", "HELD_FOR_APPROVAL", started,
               payload + reason, f"{summary} held, approval_id={approval_id}")
        return {"status": "HELD_FOR_APPROVAL", "approval_id": approval_id}

    _audit(actor_role, "propose_sla_credit", "EXECUTED", started, reason,
           f"{summary} auto-approved")
    return {"status": "EXECUTED", "order_id": order_id, "credit_usd": credit_usd}


if __name__ == "__main__":
    mcp.run()
