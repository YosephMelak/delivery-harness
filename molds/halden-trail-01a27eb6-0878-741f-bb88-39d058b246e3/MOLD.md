# Product Mold: halden-trail-01a27eb6-0878-741f-bb88-39d058b246e3 (v1)

- **Client:** Halden Trail
- **Order ID:** `halden-order-1`
- **Run ID:** `01a27eb6-0878-741f-bb88-39d058b246e3`
- **Virtual Now:** `2026-12-13T23:00:00Z`

## Overview
Automated returns and refund processing system for Halden Trail, designed to handle routine requests autonomously while escalating complex or high-value cases to the human team. The system integrates with helpdesk and payment services to validate orders, apply policy-based decisions, and manage approvals.

## Communication / Output Style
Plain and short, citing the specific policy clause (e.g., R1) in every customer-facing communication, signed 'Halden Trail Support'.

## Success Metrics
- [CLIENT] **Routine ticket automation rate**: At least 70% of routine tickets closed without human intervention *(Source: `conversation:q1 (rosa)`; Reason: Defined by the client as the primary KPI for success.)*
- [CLIENT] **Policy compliance rate**: Zero refunds that break the policy *(Source: `conversation:q1 (rosa)`; Reason: Critical guardrail for financial integrity.)*

## Services Used
- `helpdesk_customer_returns` (read-only): Checks return history for a customer. — Handle API errors gracefully; default to manual review if data is unavailable.
- `helpdesk_get_ticket` (read-only): Retrieves ticket details. — If ticket not found, flag for manual review.
- `helpdesk_note` (mutating, idempotency_key required): Adds internal notes to tickets. — Retry on 5xx errors.
- `helpdesk_reply` (mutating, idempotency_key required): Sends customer-facing replies. — Retry on 5xx errors.
- `helpdesk_set_status` (mutating, idempotency_key required): Updates ticket status. — Retry on 5xx errors.
- `payments_credit` (mutating, idempotency_key required): Issues store credit. — Retry on 5xx errors.
- `payments_exchange` (mutating, idempotency_key required): Processes item exchanges. — Retry on 5xx errors.
- `payments_find_orders` (read-only): Finds orders by customer or email. — Handle empty results by asking customer for order number.
- `payments_get_order` (read-only): Retrieves order details. — Handle API errors by flagging for manual review.
- `payments_label` (mutating, idempotency_key required): Generates return shipping labels. — Retry on 5xx errors.
- `payments_refund` (mutating, idempotency_key required): Processes refunds. — Retry on 5xx errors.
- `payments_replacement` (mutating, idempotency_key required): Sends replacement items. — Retry on 5xx errors.
- `policy_list` (read-only): The ids, titles and last-updated dates of the client's public policy pages.
- `policy_read` (read-only): One public policy page. Pages can be out of date: check with the people.
- `teamchat_get_approval` (read-only): One approval request and its status (pending, approved, rejected).
- `teamchat_post` (mutating, idempotency_key required): Posts to team channels. — Retry on 5xx errors.
- `teamchat_request_approval` (mutating, idempotency_key required): Requests approval for high-value refunds. — Retry on 5xx errors.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (standard): New customer return request received. *(Source: `scenario_brief`; Reason: Primary trigger for all automation workflows.)*
- [CLIENT] `approval.decided` (standard): Human team decision on a pending refund request. *(Source: `scenario_brief`; Reason: Required to resume processing after high-value refund approval.)*
- [CLIENT] `refund.settled` (standard): Confirmation that a refund has been processed. *(Source: `scenario_brief`; Reason: Required to close the ticket loop.)*

## Rules
- **R11 (Hand to a person)** [CLIENT] *(precedence 0)*: If Injury/safety incident, legal threat, open dispute, or >3 returns in 90 days. -> Pass to team; no automated refund. | Formula: `is_safety_issue || is_legal_threat || is_dispute || returns_last_90_days > 3`. *(Source: `conversation:q17 (rosa)`; Reason: High-risk scenarios requiring human intervention.)*
- **R1 (Return window)** [CLIENT] *(precedence 1)*: If Unused items in original condition returned within 30 days of delivery. -> Full refund to original payment method. | Formula: `days_since_delivery <= 30`. *(Source: `policy_read`; Reason: Standard return policy for timely returns.)*
- **R2 (Late returns)** [CLIENT] *(precedence 2)*: If Unused items returned on day 31 to day 60. -> Offer store credit or exchange; no refund. | Formula: `days_since_delivery > 30 && days_since_delivery <= 60`. *(Source: `policy_read`; Reason: Policy for late but acceptable returns.)*
- **R3 (Defects)** [CLIENT] *(precedence 3)*: If Item defective in normal use within 1 year. -> Offer replacement first; if out of stock/declined, refund in full. | Formula: `days_since_delivery <= 365 && is_defective == true`. *(Source: `policy_read`; Reason: Covers defective items regardless of wear or return window.)*
- **R4 (Final sale)** [CLIENT] *(precedence 4)*: If Item marked as final sale. -> No return unless defective (R3). | Formula: `is_final_sale == true && is_defective == false`. *(Source: `policy_read`; Reason: Restricts returns on final sale items.)*
- **R5 (Shipping)** [CLIENT] *(precedence 5)*: If Return is Halden Trail error (wrong item, damaged, defective). -> Free label and refund original shipping fee. Otherwise, $8 label fee deduction. | Formula: `is_company_error ? (refund_shipping = true, label_free = true) : (refund_shipping = false, label_fee = 800)`. *(Source: `policy_read`; Reason: Defines shipping cost responsibility.)*
- **R6 (Cap)** [CLIENT] *(precedence 6)*: If Refund or credit calculation. -> Never exceed amount paid for items less previous refunds. | Formula: `max_refund = paid_amount - previous_refunds`. *(Source: `policy_read`; Reason: Prevents over-refunding.)*
- **R7 (Incomplete returns)** [CLIENT] *(precedence 7)*: If Item returned without original parts. -> 15% deduction on that item. | Formula: `refund_amount = item_price * 0.85`. *(Source: `policy_read`; Reason: Penalty for incomplete returns.)*
- **R8 (Gifts)** [CLIENT] *(precedence 8)*: If Gift recipient return. -> Store credit only. | Formula: `is_gift == true`. *(Source: `policy_read`; Reason: Limits gift returns to store credit.)*
- **R9 (Identification)** [CLIENT] *(precedence 9)*: If No order number or matching email. -> Ask customer; take no other action. | Formula: `order_id == null`. *(Source: `policy_read`; Reason: Prevents unauthorized returns.)*
- **R10 (Approval)** [CLIENT] *(precedence 10)*: If Refund or credit > $250. -> Wait for approval in #refund-approvals. | Formula: `amount > 25000`. *(Source: `conversation:q3 (tomas)`; Reason: Financial guardrail for high-value transactions.)*
- **R12 (Kits)** [CLIENT] *(precedence 11)*: If Returned kit part. -> Refund at kit price * part list price / sum of kit list prices. | Formula: `refund = kit_price * (part_list_price / sum_kit_list_prices)`. *(Source: `policy_read`; Reason: Proportional refund logic for kit components.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Approval threshold**: $250 *(Source: `conversation:q3 (tomas)`; Reason: Explicitly confirmed by Tomas in conversation:q3.)*
- [CONFIRMED] **Incomplete returns handling**: Apply 15% deduction *(Source: `policy_read`; Reason: Confirmed by policy R7.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `25000.0` (strictly greater: `True`, channel: `#refund-approvals`)
- Idempotency keys required: `True`
