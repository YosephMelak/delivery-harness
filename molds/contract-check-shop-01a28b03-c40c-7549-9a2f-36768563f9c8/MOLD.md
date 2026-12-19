# Product Mold: contract-check-shop-01a28b03-c40c-7549-9a2f-36768563f9c8 (v1)

- **Client:** Contract check shop
- **Order ID:** `check-order-1`
- **Run ID:** `01a28b03-c40c-7549-9a2f-36768563f9c8`
- **Virtual Now:** `2026-01-05T09:00:00Z`

## Overview
A contract-check application designed to process customer refund requests by validating against paid amounts and communicating outcomes via helpdesk tickets.

## Communication / Output Style
Direct, professional, and transparent, confirming the refund amount processed or explaining why a request could not be fulfilled.

## Success Metrics
- [CLIENT] **Refund Accuracy**: Refund amount must equal the customer request, capped at the total paid amount. *(Source: `conversation:q3 (sam)`; Reason: The policy explicitly states to refund what the customer asks for, up to what they paid.)*
- [DEFAULT] **Communication Latency**: Customer notified within 1 hour of refund processing. *(Source: `default`; Reason: Standard SLA for customer support responsiveness.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieves ticket details including customer, order ID, and status. — Returns null if ticket_id is invalid.
- `helpdesk_merge` (mutating, idempotency_key required): Merges duplicate tickets into a primary ticket. — Fails if tickets are already closed or invalid.
- `helpdesk_reply` (mutating, idempotency_key required): Sends a response to the customer on a specific ticket. — Fails if ticket is merged or closed.
- `helpdesk_search` (read-only): Finds ticket IDs associated with an order or customer. — Returns empty list if no matches found.
- `helpdesk_set_status` (mutating, idempotency_key required): Updates the status of a helpdesk ticket. — Fails if status transition is invalid.
- `payments_get` (read-only): Retrieves payment status and amounts for an order. — Returns error if order_id not found.
- `payments_issue_credit` (mutating, idempotency_key required): Issues store credit to an order. — Requires manual review.
- `payments_refund` (mutating, idempotency_key required): Refunds payment to the original card. — Fails if refund amount exceeds remaining paid amount.
- `teamchat_get_approval` (read-only): Checks status of an approval request. — Returns null if approval_id is invalid.
- `teamchat_post` (mutating, idempotency_key required): Posts a message to a team channel. — Fails if channel is invalid.
- `teamchat_request_approval` (mutating, idempotency_key required): Requests approval for a financial action. — Fails if parameters are invalid.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (standard): Triggered when a new helpdesk ticket is opened. *(Source: `scenario_brief`; Reason: Required for processing incoming customer requests.)*
- [CLIENT] `approval.decided` (standard): Triggered when an approval request is approved or rejected. *(Source: `scenario_brief`; Reason: Required to finalize actions requiring human oversight.)*
- [CLIENT] `refund.settled` (standard): Triggered when a refund transaction is completed. *(Source: `scenario_brief`; Reason: Required to confirm financial settlement to the customer.)*

## Rules
- **R1 (Refund Processing Limit)** [CLIENT] *(precedence 1)*: If Refund amount requested <= Total paid amount -> Execute refund via payments_refund | Formula: `refund_amount <= paid_amount`. *(Source: `conversation:q3 (sam)`; Reason: Policy explicitly limits refunds to what the customer paid.)*
- **R2 (Refund Exceeds Paid Amount)** [CLIENT] *(precedence 2)*: If Refund amount requested > Total paid amount -> Deny refund and notify customer | Formula: `refund_amount > paid_amount`. *(Source: `conversation:q3 (sam)`; Reason: Implicitly derived from the limit constraint.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Idempotency Key Generation**: Use ticket_id + timestamp *(Source: `conversation:q15 (sam)`; Reason: Ensures uniqueness per ticket operation while maintaining traceability.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `None` (strictly greater: `True`, channel: `finance-approvals`)
- Idempotency keys required: `True`
