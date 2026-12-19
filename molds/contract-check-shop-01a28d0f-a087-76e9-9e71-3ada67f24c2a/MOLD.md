# Product Mold: contract-check-shop-01a28d0f-a087-76e9-9e71-3ada67f24c2a (v2)

- **Client:** Contract check shop
- **Order ID:** `check-change-1`
- **Run ID:** `01a28d0f-a087-76e9-9e71-3ada67f24c2a`
- **Virtual Now:** `2026-01-05T09:02:30Z`

## Overview
Contract check shop automation specification for refund processing and approval routing.

## Communication / Output Style
Professional, concise, and direct, adhering to standard helpdesk support protocols.

## Success Metrics
- [CLIENT] **Refund Accuracy**: 100% of refunds match the requested or remaining balance *(Source: `previous_rules`; Reason: Ensures financial integrity by validating refund amounts against order history.)*
- [CLIENT] **Approval Routing**: 100% of refunds posted to #approvals *(Source: `request_text`; Reason: Direct client requirement to ensure visibility of all refunds in the approval channel.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieves ticket details including customer, order ID, and status. — Returns null if ticket ID is invalid.
- `helpdesk_merge` (mutating, idempotency_key required): Merges duplicate tickets into a primary ticket. — Fails if ticket IDs do not exist.
- `helpdesk_reply` (mutating, idempotency_key required): Sends a reply to the customer on a specific ticket. — Fails if ticket is merged or closed.
- `helpdesk_search` (read-only): Searches for tickets associated with an order or customer. — Returns empty list if no matches found.
- `helpdesk_set_status` (mutating, idempotency_key required): Updates the status of a helpdesk ticket. — Invalid status values will cause failure.
- `payments_get` (read-only): Retrieves payment status and balances for an order. — Fails if order ID is invalid.
- `payments_issue_credit` (mutating, idempotency_key required): Issues store credit to an order. — Requires review/approval.
- `payments_refund` (mutating, idempotency_key required): Processes a refund to the original payment method. — Fails if amount exceeds remaining balance.
- `teamchat_get_approval` (read-only): Retrieves status of an approval request. — Fails if approval ID is invalid.
- `teamchat_post` (mutating, idempotency_key required): Posts a message to a specified channel. — Fails if channel is inaccessible.
- `teamchat_request_approval` (mutating, idempotency_key required): Requests approval for a financial action. — Fails if channel or amount is invalid.

## Delivery Event Kinds
- [DEFAULT] `ticket.created` (standard): Triggered when a new helpdesk ticket is opened. *(Source: `default`; Reason: Standard event for ticket lifecycle management.)*
- [DEFAULT] `approval.decided` (standard): Triggered when an approval request is approved or rejected. *(Source: `default`; Reason: Standard event for approval workflow tracking.)*
- [CLIENT] `refund.settled` (standard): Triggered when a refund transaction is successfully processed. *(Source: `request_text`; Reason: Required to trigger the mandatory #approvals notification.)*

## Rules
- **R1 (Refund Amount Extraction)** [CLIENT] *(precedence 1)*: If Customer requests a refund in ticket text -> Extract requested amount; if no amount specified, use full remaining order balance | Formula: `amount = extract(ticket.text) || payments_get(order_id).remaining`. *(Source: `previous_rules`; Reason: Maintains consistency with existing refund logic.)*
- **R2 (Refund Limit Constraint)** [CLIENT] *(precedence 2)*: If Refund amount requested -> Cap refund at the total paid amount for the order | Formula: `min(requested_amount, payments_get(order_id).paid)`. *(Source: `previous_rules`; Reason: Prevents over-refunding beyond the original payment amount.)*
- **R3 (Refund Approval Notification)** [CLIENT] *(precedence 3)*: If Refund is processed -> Post refund details to #approvals channel | Formula: `teamchat_post(channel='#approvals', text='Refund processed: ' + order_id + ' for ' + amount)`. *(Source: `request_text`; Reason: Client explicitly requested all refunds be posted to #approvals.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Approval Channel**: #approvals *(Source: `request_text`; Reason: Explicitly requested by the client in the request text.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `None` (strictly greater: `True`, channel: `#approvals`)
- Idempotency keys required: `True`
