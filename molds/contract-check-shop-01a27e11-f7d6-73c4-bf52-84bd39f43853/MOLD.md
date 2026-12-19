# Product Mold: contract-check-shop-01a27e11-f7d6-73c4-bf52-84bd39f43853 (v2)

- **Client:** Contract check shop
- **Order ID:** `check-change-1`
- **Run ID:** `01a27e11-f7d6-73c4-bf52-84bd39f43853`
- **Virtual Now:** `2026-01-05T09:02:30Z`

## Overview
Contract check shop configuration for automated refund processing and team notifications.

## Communication / Output Style
Professional, concise, and action-oriented, prioritizing clarity in team chat notifications.

## Success Metrics
- [CLIENT] **Refund Accuracy**: 100% of refunds match the requested amount or remaining balance *(Source: `previous_rules`; Reason: Ensures financial integrity by strictly adhering to payment limits.)*
- [DEFAULT] **Notification Latency**: Refund notifications posted to #approvals within 1 minute of processing *(Source: `default`; Reason: Standard operational latency for real-time team communication.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieves ticket details for order verification. — Returns null if ticket ID is invalid.
- `helpdesk_merge` (mutating, idempotency_key required): Consolidates duplicate tickets. — Fails if ticket IDs do not exist.
- `helpdesk_reply` (mutating, idempotency_key required): Sends customer-facing updates. — Fails if ticket is merged or closed.
- `helpdesk_search` (read-only): Finds tickets associated with an order or customer. — Returns empty list if no tickets found.
- `helpdesk_set_status` (mutating, idempotency_key required): Updates ticket lifecycle status. — Fails if status transition is invalid.
- `payments_get` (read-only): Retrieves financial state of an order. — Returns error if order ID is invalid.
- `payments_issue_credit` (mutating, idempotency_key required): Issues store credit. — Requires manual review.
- `payments_refund` (mutating, idempotency_key required): Processes monetary refunds. — Fails if amount exceeds remaining balance.
- `teamchat_get_approval` (read-only): Checks status of approval requests. — Returns null if approval ID is invalid.
- `teamchat_post` (mutating, idempotency_key required): Posts messages to team channels. — Fails if channel is inaccessible.
- `teamchat_request_approval` (mutating, idempotency_key required): Initiates approval workflow. — Fails if channel is invalid.

## Delivery Event Kinds
- [DEFAULT] `ticket.created` (standard): Triggered when a new customer ticket is opened. *(Source: `default`; Reason: Standard event for ticket lifecycle management.)*
- [DEFAULT] `approval.decided` (standard): Triggered when an approval request is approved or rejected. *(Source: `default`; Reason: Standard event for approval workflow tracking.)*
- [CLIENT] `refund.settled` (standard): Triggered when a refund transaction is successfully processed. *(Source: `request_text`; Reason: Required to trigger the new notification rule in #approvals.)*

## Rules
- **R2 (Ambiguous Refund Request)** [DEFAULT] *(precedence 5)*: If Request does not specify an amount -> Default to full refund of remaining balance | Formula: `refund_amount = remaining_balance`. *(Source: `default`; Reason: Client was unsure; defaulting to full refund of remaining balance to minimize friction.)*
- **R4 (Ticket Resolution)** [DEFAULT] *(precedence 7)*: If Refund successfully processed -> Set ticket status to 'solved' | Formula: `helpdesk_set_status(ticket_id, 'solved')`. *(Source: `default`; Reason: Client was unsure; defaulting to immediate resolution upon successful refund.)*
- **R3 (Duplicate Ticket Handling)** [DEFAULT] *(precedence 8)*: If Multiple tickets detected for same order ID -> Flag for manual review | Formula: `status = 'manual_review'`. *(Source: `default`; Reason: Client was unsure; defaulting to manual review to prevent accidental double-refunds.)*
- **R5 (Refund Failure Handling)** [DEFAULT] *(precedence 9)*: If Refund transaction fails -> Post error to team chat and alert agent | Formula: `teamchat_post('general', 'Refund failed for order')`. *(Source: `default`; Reason: Client was unsure; defaulting to team chat notification for visibility.)*
- **R1 (Refund Amount Validation)** [CLIENT] *(precedence 10)*: If Refund request amount > 0 -> Refund amount must be <= original paid amount | Formula: `min(requested_amount, paid_amount)`. *(Source: `conversation:q1 (sam)`; Reason: Explicitly confirmed by client to refund what is asked up to what was paid.)*
- **R6 (Refund Notification)** [CLIENT] *(precedence 11)*: If Refund successfully processed -> Post notification to #approvals | Formula: `teamchat_post('#approvals', 'Refund processed for order')`. *(Source: `request_text`; Reason: Client explicitly requested all refunds be posted to #approvals.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Refund Notification Timing**: Post-processing notification *(Source: `conversation:q1 (sam)`; Reason: Since the client was unsure, we default to post-processing notification to ensure the audit trail reflects actual settled transactions rather than pending requests.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `None` (strictly greater: `True`, channel: `#approvals`)
- Idempotency keys required: `True`
