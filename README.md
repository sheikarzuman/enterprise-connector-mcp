# Enterprise Connector MCP: Customer Deployment Runbook

**Audience:** Forward Deployed Engineers (FDEs) deploying a governed AI-to-legacy-system connector at a customer site.
**Purpose:** Let an LLM agent read legacy order data and propose SLA credits **without** leaking PII or moving money unsupervised.

---

## 1. 60-Second Quickstart

```bash
git clone https://github.com/<org>/enterprise-connector-mcp && cd enterprise-connector-mcp
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
.venv/bin/python src/seed.py                 # creates data/enterprise.db with 3 demo orders
.venv/bin/python -m pytest -q                # 8 guardrail tests must pass
claude mcp add enterprise-connector -- "$PWD/.venv/bin/python" "$PWD/src/server.py"
```

Then, in Claude Code, try:

| Prompt | Expected |
|---|---|
| "Look up ORD-4821" | Email/phone masked (`p***@…`, `***-***-0142`) |
| "Look up ORD-4821 as ops_manager" | Raw PII returned |
| "Propose a $1,450 credit on ORD-4821 as ops_manager" | `HELD_FOR_APPROVAL` + `approval_id` |
| "Propose a $200 credit on ORD-4822 as ops_manager" | `EXECUTED` |

Docker alternative: `docker compose build && docker compose run --rm -T enterprise-connector`

## 2. Architecture

```
┌──────────────┐  stdio / JSON-RPC   ┌──────────────────────────────────────┐
│  LLM client  │ ───────────────────▶│  MCP server  (src/server.py)         │
│ (Claude Code)│ ◀───────────────────│                                      │
└──────────────┘                     │  lookup_order ──▶ PII masking        │
                                     │  read_vendor_sla ──▶ policy file     │
                                     │  propose_sla_credit ──▶ gate:        │
                                     │     >$500 OR role≠ops_manager        │
                                     │        ├─ yes ▶ approval_queue       │
                                     │        └─ no  ▶ EXECUTED             │
                                     └───────┬───────────────┬──────────────┘
                                             │               │ every call
                                     ┌───────▼──────┐ ┌──────▼───────────┐
                                     │ legacy_orders│ │ audit_logs       │
                                     │ approval_queue│ │ (latency, PII    │
                                     │ (SQLite)     │ │  count, est cost)│
                                     └──────────────┘ └──────────────────┘
                                             ▲
                      human reviewer ────────┘  approves/rejects pending rows
```

**Data:** `data/enterprise.db` (SQLite): `legacy_orders`, `approval_queue`, `audit_logs`. Policy: `data/vendor_sla_policy.md`.

| Vendor | Delay | Credit |
|---|---|---|
| VND-APEX | > 36h | 10% |
| VND-APEX | > 72h | 20% |
| VND-SWIFT | > 48h | 5% |

## 3. IAM / Security Model

| Control | Implementation |
|---|---|
| Role model | `actor_role` parameter: `ops_manager` (privileged) vs everything else (treated as `analyst`). |
| PII | `cust_email`, `cust_phone` masked for non-`ops_manager`; redaction count audited. |
| Money movement | Credits > $500, or any credit from a non-`ops_manager`, are written to `approval_queue` as `PENDING` and **never executed** by the server. |
| Input validation | Order IDs (`ORD-<digits>`) and vendor codes (`VND-<CODE>`) are regex-validated; all SQL is parameterized; policy path is fixed, so no path traversal. |
| Audit | Every call (including DENIED/NOT_FOUND) logs role, decision, latency, PII count, estimated token cost. |
| Container | Non-root user, read-only root FS, all capabilities dropped, `no-new-privileges`. |

**Known limitation (read before go-live):** `actor_role` is **caller-supplied**. In this reference build it is a trust-the-client parameter. For production, derive the role from an authenticated identity (OIDC token / mTLS / gateway header) at the transport layer and ignore the tool argument. Do not expose this server to untrusted clients until that is done.

## 4. Failure Modes

| Failure | Symptom | Behavior / Mitigation |
|---|---|---|
| DB missing or not seeded | `sqlite3.OperationalError: no such table` | Run `src/seed.py`. In Docker the entrypoint seeds on first start. |
| Unknown / malformed order ID | `{"error": ...}` | Logged as `NOT_FOUND` / `DENIED`; no DB write other than the audit row. |
| Negative or zero credit | `{"error": ...}` | `DENIED`; nothing queued. |
| Role spoofing | Client passes `ops_manager` | Mitigated only by transport-level identity (see §3). Credits > $500 still require approval regardless of role. |
| Approval queue backs up | `PENDING` rows age | No auto-expiry; add reviewer SLA and alert on `created_at` age. |
| Audit write fails | Tool call raises | The exception propagates to the client, so the failure is visible rather than silent. Note the audit row is written after the action; for strict fail-closed semantics, wrap action + audit in one transaction. |
| Policy file edited | Rules diverge from code | Dollar threshold (`APPROVAL_THRESHOLD_USD`) lives in code; keep it in sync with the policy doc. |
| Concurrent writers | SQLite lock contention | Fine for pilot volume; move to Postgres before multi-instance deploys. |
| Cost estimate drift | `est_cost_usd` is a heuristic (chars/4 × $0.003/1k tokens) | Treat as relative, not billing-grade. |

## 5. Operations

```bash
# Review pending approvals
sqlite3 data/enterprise.db "SELECT approval_id, requested_by_role, target_id, payload_json, status FROM approval_queue WHERE status='PENDING';"

# Recent audit trail
sqlite3 data/enterprise.db "SELECT timestamp, actor_role, tool_name, decision, pii_redacted_count, latency_ms FROM audit_logs ORDER BY id DESC LIMIT 20;"
```

Configuration (env vars): `ENTERPRISE_DB` (default `data/enterprise.db`), `SLA_POLICY` (default `data/vendor_sla_policy.md`).

## 6. Customer Cutover Checklist

- [ ] Replace seed data: point `ENTERPRISE_DB` at a read-replica/adapter for the real order system.
- [ ] Wire `actor_role` to authenticated identity (§3 limitation).
- [ ] Agree on the approver group and review SLA for `approval_queue`.
- [ ] Confirm the PII field list with the customer's privacy officer (this build masks email and phone only).
- [ ] Ship `audit_logs` to the customer's SIEM.
- [ ] Run `pytest` in the customer environment before go-live.

## 7. Development

```bash
.venv/bin/python -m pytest -q   # tests/test_guardrails.py: PII redaction + >$500 approval gating
```
