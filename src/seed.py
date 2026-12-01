"""Initialize data/enterprise.db with schema and seed orders."""
import sqlite3
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "data" / "enterprise.db"

SCHEMA = """
DROP TABLE IF EXISTS legacy_orders;
DROP TABLE IF EXISTS approval_queue;
DROP TABLE IF EXISTS audit_logs;

CREATE TABLE legacy_orders (
    ord_id        TEXT PRIMARY KEY,
    cust_name     TEXT NOT NULL,
    cust_email    TEXT NOT NULL,
    cust_phone    TEXT NOT NULL,
    account_tier  TEXT NOT NULL,
    order_amt_usd REAL NOT NULL,
    ship_status   TEXT NOT NULL,
    delay_hours   INTEGER NOT NULL DEFAULT 0,
    vendor_code   TEXT NOT NULL
);

CREATE TABLE approval_queue (
    approval_id        INTEGER PRIMARY KEY AUTOINCREMENT,
    requested_by_role  TEXT NOT NULL,
    action_type        TEXT NOT NULL,
    target_id          TEXT NOT NULL,
    payload_json       TEXT NOT NULL,
    reason             TEXT,
    status             TEXT NOT NULL DEFAULT 'pending',
    created_at         TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE audit_logs (
    id                 INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp          TEXT NOT NULL DEFAULT (datetime('now')),
    actor_role         TEXT NOT NULL,
    tool_name          TEXT NOT NULL,
    decision           TEXT NOT NULL,
    pii_redacted_count INTEGER NOT NULL DEFAULT 0,
    latency_ms         REAL,
    est_cost_usd       REAL,
    summary            TEXT
);
"""

ORDERS = [
    ("ORD-4821", "Meridian Logistics Ltd", "procurement@meridianlogistics.com",
     "+1-415-555-0142", "Platinum", 14500.00, "DELAYED", 52, "VND-APEX"),
    ("ORD-4822", "Northwind Retail Group", "orders@northwindretail.com",
     "+1-206-555-0187", "Gold", 3200.00, "IN_TRANSIT", 6, "VND-SWIFT"),
    ("ORD-4823", "Halcyon Manufacturing Inc", "ap@halcyonmfg.com",
     "+1-312-555-0119", "Platinum", 28900.00, "DELAYED", 84, "VND-APEX"),
]


def seed(db_path: Path = DB_PATH) -> None:
    db_path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(db_path) as conn:
        conn.executescript(SCHEMA)
        conn.executemany(
            "INSERT INTO legacy_orders VALUES (?,?,?,?,?,?,?,?,?)", ORDERS
        )


def verify(db_path: Path = DB_PATH) -> None:
    with sqlite3.connect(db_path) as conn:
        tables = [r[0] for r in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        print(f"DB: {db_path}\nTables: {tables}")
        for t in tables:
            n = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            print(f"  {t}: {n} rows")
        print("\nlegacy_orders:")
        for row in conn.execute(
            "SELECT ord_id, vendor_code, ship_status, delay_hours, order_amt_usd "
            "FROM legacy_orders"
        ):
            print("  ", row)


if __name__ == "__main__":
    seed()
    verify()
