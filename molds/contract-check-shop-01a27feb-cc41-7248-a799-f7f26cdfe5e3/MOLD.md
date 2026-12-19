# Product Mold: contract-check-shop-01a27feb-cc41-7248-a799-f7f26cdfe5e3 (v1)

- **Client:** Contract check shop
- **Order ID:** `check-order-1`
- **Run ID:** `01a27feb-cc41-7248-a799-f7f26cdfe5e3`
- **Virtual Now:** `2026-01-05T09:00:00Z`

## Overview
A contract check harness for the Contract check shop, focusing on refund processing based on customer requests up to the paid amount.

## Communication / Output Style
Direct, professional, and confirming the action taken on the ticket.

## Success Metrics
- [CLIENT] **Refund Accuracy**: Refund amount must equal customer request amount, capped at total paid. *(Source: `conversation:q3 (sam)`; Reason: Directly derived from the refund policy provided in the transcript.)*
- [DEFAULT] **Idempotency Compliance**: All mutating operations must use unique idempotency keys. *(Source: `default`; Reason: Standard requirement for robust API integration to prevent duplicate actions.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieves ticket details including customer, order, and status. — Returns null if ticket_id is invalid.
- `helpdesk_merge` (mutating, idempotency_key required): Merges duplicate tickets. — Fails if ticket_id or into_ticket_id does not exist.
- `helpdesk_reply` (mutating, idempotency_key required): Sends a reply to the customer. — Fails if ticket is merged or closed.
- `helpdesk_search` (read-only): Finds tickets by order or customer ID. — Returns empty list if no matches found.
- `helpdesk_set_status` (mutating, idempotency_key required): Updates ticket status. — Fails if status is invalid.
- `payments_get` (read-only): Retrieves payment status and amounts. — Returns 0 for amounts if order not found.
- `payments_issue_credit` (mutating, idempotency_key required): Issues store credit. — Requires manual review.
- `payments_refund` (mutating, idempotency_key required): Refunds payment to original card. — Fails if amount exceeds remaining balance.
- `teamchat_get_approval` (read-only): Checks status of an approval request. — Returns null if approval_id invalid.
- `teamchat_post` (mutating, idempotency_key required): Posts message to team chat. — Fails if channel is invalid.
- `teamchat_request_approval` (mutating, idempotency_key required): Requests approval for an action. — Fails if channel is invalid.

## Delivery Event Kinds
- [DEFAULT] `ticket.created` (standard): Triggered when a new ticket is opened. *(Source: `default`; Reason: Standard event for helpdesk systems.)*
- [DEFAULT] `approval.decided` (standard): Triggered when an approval request is approved or rejected. *(Source: `default`; Reason: Standard event for approval workflows.)*
- [DEFAULT] `refund.settled` (standard): Triggered when a refund transaction is completed. *(Source: `default`; Reason: Standard event for payment processing.)*

## Rules
- **R1 (Refund Request Fulfillment)** [CLIENT] *(precedence 1)*: If Customer requests a refund for an order. -> Refund the requested amount, provided it does not exceed the total paid amount. | Formula: `min(requested_amount, total_paid)`. *(Source: `conversation:q3 (sam)`; Reason: Explicitly defined in the transcript as the primary business rule.)*
- **R2 (Idempotency Requirement)** [DEFAULT] *(precedence 2)*: If Any mutating tool call. -> Must include a unique idempotency key. | Formula: `key = hash(order_id + action_type + timestamp)`. *(Source: `default`; Reason: Ensures system stability and prevents duplicate processing.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Refund Limit**: Capped at total paid amount *(Source: `conversation:q3 (sam)`; Reason: Explicitly stated in conversation:q3 (sam).)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `None` (strictly greater: `True`, channel: `approvals-channel`)
- Idempotency keys required: `True`
