# Product Mold: contract-check-shop-01a27e5c-379e-77dc-8b64-e884a78c3f6f (v2)

- **Client:** Contract check shop
- **Order ID:** `check-change-1`
- **Run ID:** `01a27e5c-379e-77dc-8b64-e884a78c3f6f`
- **Virtual Now:** `2026-01-05T09:02:30Z`

## Overview
Contract check shop configuration for automated refund processing and approval notifications.

## Communication / Output Style
Professional, concise, and direct, acknowledging the test harness nature of the current interaction.

## Success Metrics
- [DEFAULT] **refund_accuracy**: 100% *(Source: `default`; Reason: Standard operational requirement for financial transactions.)*
- [DEFAULT] **approval_notification_latency**: < 5 minutes *(Source: `default`; Reason: Default SLA for internal notifications.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieves ticket details. — Returns null if ticket ID is invalid.
- `helpdesk_merge` (mutating, idempotency_key required): Merges duplicate tickets. — Fails if ticket IDs are invalid.
- `helpdesk_reply` (mutating, idempotency_key required): Sends a reply to the customer. — Fails if ticket is merged or closed.
- `helpdesk_search` (read-only): Searches for tickets by order or customer ID. — Returns empty list if no matches found.
- `helpdesk_set_status` (mutating, idempotency_key required): Updates ticket status. — Fails if status is invalid.
- `payments_get` (read-only): Retrieves payment status and amounts. — Returns error if order ID not found.
- `payments_issue_credit` (mutating, idempotency_key required): Issues store credit. — Requires manual review.
- `payments_refund` (mutating, idempotency_key required): Processes a refund. — Fails if amount exceeds paid amount.
- `teamchat_get_approval` (read-only): Retrieves approval status. — Returns error if approval ID not found.
- `teamchat_post` (mutating, idempotency_key required): Posts message to channel. — Fails if channel is invalid.
- `teamchat_request_approval` (mutating, idempotency_key required): Requests approval for an amount. — Fails if channel or amount invalid.

## Delivery Event Kinds
- [DEFAULT] `ticket.created` (standard): Triggered when a new ticket is created. *(Source: `default`; Reason: Standard event for ticket lifecycle.)*
- [DEFAULT] `approval.decided` (standard): Triggered when an approval request is decided. *(Source: `default`; Reason: Standard event for approval lifecycle.)*
- [CLIENT] `refund.settled` (standard): Triggered when a refund is successfully processed. *(Source: `request_text`; Reason: Required to support the new requirement to post refunds to #approvals.)*

## Rules
- **R5 (Refund Notification Requirement)** [CLIENT] *(precedence 6)*: If refund_processed == true -> post_to_approvals_channel | Formula: `post(channel='#approvals', message='Refund processed')`. *(Source: `request_text`; Reason: Client explicitly requested to post every refund in #approvals.)*
- **R4 (Duplicate Ticket Handling)** [DEFAULT] *(precedence 7)*: If duplicate_ticket_detected == true -> flag_for_human_review | Formula: `no_auto_merge`. *(Source: `default`; Reason: No policy provided for automatic merging; defaulting to human review.)*
- **R3 (Ticket Status Update)** [DEFAULT] *(precedence 8)*: If refund_processed == true -> set_ticket_status_solved | Formula: `status = 'solved'`. *(Source: `default`; Reason: Default behavior to close tickets upon successful resolution.)*
- **R2 (Ambiguous Request Handling)** [CLIENT] *(precedence 9)*: If requested_amount == null -> request_clarification | Formula: `if_null_ask_customer`. *(Source: `conversation:q10 (sam)`; Reason: Sam advised asking the customer to clarify the amount if the request is ambiguous.)*
- **R1 (Refund Limit Constraint)** [CLIENT] *(precedence 10)*: If requested_amount > paid_amount -> reject_refund_and_notify | Formula: `refund_amount <= paid_amount`. *(Source: `conversation:q1 (sam)`; Reason: Sam explicitly stated to refund only up to what the customer paid.)*

## Decisions & Marked Defaults
- [CONFIRMED] **refund_notification_scope**: all_refunds *(Source: `request_text`; Reason: Client requested 'every refund' be posted.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `None` (strictly greater: `True`, channel: `#approvals`)
- Idempotency keys required: `True`
