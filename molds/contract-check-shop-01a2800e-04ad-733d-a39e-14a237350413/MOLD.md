# Product Mold: contract-check-shop-01a2800e-04ad-733d-a39e-14a237350413 (v1)

- **Client:** Contract check shop
- **Order ID:** `check-order-1`
- **Run ID:** `01a2800e-04ad-733d-a39e-14a237350413`
- **Virtual Now:** `2026-01-05T09:00:00Z`

## Overview
Automated refund processing system for Contract Check Shop, designed to handle customer refund requests by validating against payment history and issuing refunds directly to the original payment method.

## Communication / Output Style
Direct, professional, and informative, confirming the refund amount and status of the ticket.

## Success Metrics
- [CLIENT] **Refund Accuracy**: Refund amount must equal the requested amount, capped at the total paid amount. *(Source: `conversation:q3 (sam)`; Reason: The policy explicitly mandates refunding what the customer asks for, up to the paid amount.)*
- [DEFAULT] **Ticket Resolution Rate**: 100% of processed refund requests must result in a ticket status update. *(Source: `default`; Reason: Standard operational requirement for helpdesk automation to ensure closure.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieves ticket details including customer, order ID, and status. — Returns null if ticket ID is invalid.
- `helpdesk_merge` (mutating, idempotency_key required): Merges duplicate tickets into a primary ticket. — Fails if tickets are already closed or IDs are invalid.
- `helpdesk_reply` (mutating, idempotency_key required): Sends a response to the customer on a ticket. — Fails if ticket is merged or closed.
- `helpdesk_search` (read-only): Finds tickets associated with an order or customer. — Returns empty list if no matches found.
- `helpdesk_set_status` (mutating, idempotency_key required): Updates the status of a ticket. — Fails if status transition is invalid.
- `payments_get` (read-only): Retrieves payment status and amounts for an order. — Returns error if order ID not found.
- `payments_issue_credit` (mutating, idempotency_key required): Issues store credit to a customer. — Requires manual review.
- `payments_refund` (mutating, idempotency_key required): Refunds payment to the original card. — Fails if amount exceeds remaining paid balance.
- `teamchat_get_approval` (read-only): Checks status of an approval request. — Returns error if approval ID invalid.
- `teamchat_post` (mutating, idempotency_key required): Posts a message to a team channel. — Fails if channel is invalid.
- `teamchat_request_approval` (mutating, idempotency_key required): Requests approval for a financial action. — Fails if amount is invalid.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (may arrive twice): Triggered when a new ticket is opened. *(Source: `scenario_brief`; Reason: Required to initiate the refund workflow.)*
- [CLIENT] `approval.decided` (standard): Triggered when an approval request is approved or rejected. *(Source: `scenario_brief`; Reason: Required to finalize actions requiring human oversight.)*
- [CLIENT] `refund.settled` (standard): Triggered when a refund transaction is completed. *(Source: `scenario_brief`; Reason: Required to confirm the refund to the customer.)*

## Rules
- **R1 (Refund Validation)** [CLIENT] *(precedence 1)*: If Customer requests a refund. -> Verify payment amount via payments_get and refund via payments_refund. | Formula: `refund_amount <= paid_amount`. *(Source: `conversation:q3 (sam)`; Reason: Policy mandates refunding what the customer asks for, up to what they paid.)*
- **R2 (Ticket Status Update)** [DEFAULT] *(precedence 2)*: If Refund successfully processed. -> Set ticket status to solved. | Formula: `status = 'solved'`. *(Source: `default`; Reason: Standard practice to close tickets after resolution.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Refund Logic**: Direct refund to card *(Source: `request_text`; Reason: The request explicitly asks to refund what the ticket asks for.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `None` (strictly greater: `True`, channel: `finance-approvals`)
- Idempotency keys required: `True`
