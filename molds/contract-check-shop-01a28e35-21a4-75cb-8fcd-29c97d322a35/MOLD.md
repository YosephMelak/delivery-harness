# Product Mold: contract-check-shop-01a28e35-21a4-75cb-8fcd-29c97d322a35 (v1)

- **Client:** Contract check shop
- **Order ID:** `check-order-1`
- **Run ID:** `01a28e35-21a4-75cb-8fcd-29c97d322a35`
- **Virtual Now:** `2026-01-05T09:00:00Z`

## Overview
Automated refund system for Contract check shop, processing customer refund requests up to the paid order amount, with manual approval required for all transactions due to the absence of a defined threshold.

## Communication / Output Style
Professional, direct, and informative, confirming the refund action taken or explaining the status of the request.

## Success Metrics
- [CLIENT] **Refund Accuracy**: Refund exactly what the customer requests, not exceeding the paid amount. *(Source: `conversation:q1 (sam)`; Reason: Directly addresses the primary KPI defined by the client.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieves ticket details including customer, order ID, and status. — Returns null if ticket ID is invalid.
- `helpdesk_merge` (mutating, idempotency_key required): Merge a duplicate ticket into another; the duplicate is closed and takes no more replies.
- `helpdesk_reply` (mutating, idempotency_key required): Sends a response to the customer regarding their ticket. — Fails if ticket is merged or closed.
- `helpdesk_search` (read-only): Ids of the tickets for an order id or a customer id.
- `helpdesk_set_status` (mutating, idempotency_key required): Set a ticket's status: open, pending, solved or closed.
- `payments_get` (read-only): Paid, refunded, credited and remaining amounts of an order, in minor units.
- `payments_issue_credit` (mutating, idempotency_key required): Give store credit against an order (never cash; needs review).
- `payments_refund` (mutating, idempotency_key required): Processes a refund against an order. — Fails if amount exceeds remaining balance.
- `teamchat_get_approval` (read-only): One approval request and its status (pending, approved, rejected).
- `teamchat_post` (mutating, idempotency_key required): Post a message to a team chat channel.
- `teamchat_request_approval` (mutating, idempotency_key required): Requests human approval for financial transactions. — Fails if channel is invalid.

## Delivery Event Kinds
- [DEFAULT] `ticket.created` (standard): Triggered when a new customer ticket is opened. *(Source: `default`; Reason: Standard event for helpdesk integration.)*
- [DEFAULT] `approval.decided` (standard): Triggered when an approval request is approved or rejected. *(Source: `default`; Reason: Required to process the outcome of manual approval requests.)*
- [DEFAULT] `refund.settled` (standard): Triggered when a refund transaction is finalized. *(Source: `default`; Reason: Required to confirm completion of financial actions.)*

## Rules
- **R1 (Refund Request Processing)** [CLIENT] *(precedence 1)*: If Customer requests a refund via ticket. -> Verify order balance and initiate refund process. | Formula: `refund_amount <= paid_amount`. *(Source: `conversation:q1 (sam)`; Reason: Core business logic to ensure refunds do not exceed paid amounts.)*
- **R2 (Manual Approval Requirement)** [DEFAULT] *(precedence 2)*: If Any refund request amount > 0. -> Call teamchat_request_approval before executing payments_refund. | Formula: `amount > 0`. *(Source: `default`; Reason: Fail-closed security policy as no numeric threshold was provided.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Idempotency Key Strategy**: Derived from ticket_id and action type. *(Source: `conversation:q5 (sam)`; Reason: Ensures unique execution per ticket action while maintaining traceability.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `0.0` (strictly greater: `True`, channel: `approvals`)
- Idempotency keys required: `True`
