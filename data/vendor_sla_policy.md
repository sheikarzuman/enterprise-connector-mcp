# Vendor SLA & Governance Policy

## 1. SLA Credit Rules

Credits are a percentage of the order amount (`order_amt_usd`), based on `delay_hours`.
When multiple tiers apply, only the highest tier is awarded (credits do not stack).

| Vendor      | Delay threshold | Credit |
|-------------|-----------------|--------|
| VND-APEX    | > 36 hours      | 10%    |
| VND-APEX    | > 72 hours      | 20%    |
| VND-SWIFT   | > 48 hours      | 5%     |

Orders at or below a vendor's lowest threshold are not eligible for credit.

## 2. Governance Rules

### 2.1 PII Masking
- Any role other than **ops_manager** (including **analyst**) receives masked PII:
  `cust_email` and `cust_phone` are redacted in all tool responses.
- Every redaction is counted and recorded in `audit_logs.pii_redacted_count`.

### 2.2 Human Approval
- Any credit **greater than $500** requires human approval before it is applied.
- Such requests are placed in `approval_queue` with status `pending` and must not be
  executed until approved.
- Credits of $500 or less may be auto-approved.

### 2.3 Audit
- Every tool call is written to `audit_logs` with actor role, decision, PII redaction
  count, latency, estimated cost, and a summary.
