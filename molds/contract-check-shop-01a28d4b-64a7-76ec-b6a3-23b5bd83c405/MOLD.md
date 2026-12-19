# Product Mold: contract-check-shop-01a28d4b-64a7-76ec-b6a3-23b5bd83c405 (v1)

- **Client:** Contract check shop
- **Order ID:** `check-order-1`
- **Run ID:** `01a28d4b-64a7-76ec-b6a3-23b5bd83c405`
- **Virtual Now:** `2026-01-05T09:00:00Z`

## Overview
Automated refund processing system for the Contract Check Shop, designed to fulfill customer refund requests up to the total paid amount per order.

## Communication / Output Style
Professional, concise, and transparent, confirming the refund amount and status to the customer.

## Success Metrics
- [CLIENT] **Refund Accuracy**: Refund amount must equal requested amount, not exceeding total paid. *(Source: `conversation:q1 (sam)`; Reason: Directly addresses the core requirement to refund what the customer asks for up to the paid amount.)*

## Services Used
- `helpdesk_get_ticket` (read-only): One helpdesk ticket: customer, order id, channel, text and status, its reply count and the ticket it was merged into (if any).
- `helpdesk_merge` (mutating, idempotency_key required): Merge a duplicate ticket into another; the duplicate is closed and takes no more replies.
- `helpdesk_reply` (mutating, idempotency_key required): Sends a response to the customer regarding their ticket. — Fails if ticket is merged or closed.
- `helpdesk_search` (read-only): Ids of the tickets for an order id or a customer id.
- `helpdesk_set_status` (mutating, idempotency_key required): Set a ticket's status: open, pending, solved or closed.
- `payments_get` (read-only): Paid, refunded, credited and remaining amounts of an order, in minor units.
- `payments_issue_credit` (mutating, idempotency_key required): Give store credit against an order (never cash; needs review).
- `payments_refund` (mutating, idempotency_key required): Processes a refund to the original payment method. — Fails if refund amount exceeds remaining order balance.
- `teamchat_get_approval` (read-only): One approval request and its status (pending, approved, rejected).
- `teamchat_post` (mutating, idempotency_key required): Post a message to a team chat channel.
- `teamchat_request_approval` (mutating, idempotency_key required): Ask the approver to approve an amount for a subject (a ticket or an order id). The decision arrives later as an approval.decided webhook to your app.

## Delivery Event Kinds
- [DEFAULT] `ticket.created` (standard): Triggered when a new customer support ticket is opened. *(Source: `default`; Reason: Standard event for initiating support workflows.)*
- [DEFAULT] `approval.decided` (standard): Triggered when a human approver makes a decision on a request. *(Source: `default`; Reason: Standard event for handling asynchronous human intervention.)*
- [DEFAULT] `refund.settled` (standard): Triggered when a refund transaction is successfully processed. *(Source: `default`; Reason: Standard event for confirming financial state changes.)*

## Rules
- **R1 (Auto-Refund Execution)** [CLIENT] *(precedence 1)*: If Customer requests a refund and amount <= paid amount -> Execute payments_refund and notify customer via helpdesk_reply | Formula: `refund_amount <= paid_amount`. *(Source: `conversation:q1 (sam)`; Reason: Core business logic defined by the client.)*

## Decisions & Marked Defaults
- [DEFAULT] **Human Escalation**: None defined *(Source: `conversation:q2 (sam)`; Reason: Client explicitly declined to define high-value thresholds in conversation:q2.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `None` (strictly greater: `True`, channel: `team-support-approvals`)
- Idempotency keys required: `True`
