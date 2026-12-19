# Product Mold: contract-check-shop-01a28d75-5bd4-7682-99da-9d481a3cc20a (v2)

- **Client:** Contract check shop
- **Order ID:** `check-change-1`
- **Run ID:** `01a28d75-5bd4-7682-99da-9d481a3cc20a`
- **Virtual Now:** `2026-01-05T09:03:00Z`

## Overview
Contract check shop policy configuration for automated refund processing and team communication.

## Communication / Output Style
Professional, concise, and strictly compliant with internal approval workflows.

## Success Metrics
- [CLIENT] **Refund Approval Coverage**: 100% of refunds > 0 must be routed to #approvals *(Source: `request_text`; Reason: User explicitly requested all refunds to be posted to #approvals.)*

## Services Used
- `helpdesk_get_ticket` (read-only): One helpdesk ticket: customer, order id, channel, text and status, its reply count and the ticket it was merged into (if any).
- `helpdesk_merge` (mutating, idempotency_key required): Merge a duplicate ticket into another; the duplicate is closed and takes no more replies.
- `helpdesk_reply` (mutating, idempotency_key required): Send the customer a reply on a ticket. A merged ticket takes no reply (ticket_merged).
- `helpdesk_search` (read-only): Ids of the tickets for an order id or a customer id.
- `helpdesk_set_status` (mutating, idempotency_key required): Set a ticket's status: open, pending, solved or closed.
- `payments_get` (read-only): Paid, refunded, credited and remaining amounts of an order, in minor units.
- `payments_issue_credit` (mutating, idempotency_key required): Give store credit against an order (never cash; needs review).
- `payments_refund` (mutating, idempotency_key required): Refunds part or all of an order to the original payment method. — Fails if amount exceeds remaining balance.
- `teamchat_get_approval` (read-only): One approval request and its status (pending, approved, rejected).
- `teamchat_post` (mutating, idempotency_key required): Post a message to a team chat channel.
- `teamchat_request_approval` (mutating, idempotency_key required): Requests human approval for financial transactions. — Requires valid channel and amount.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (standard): Triggered when a new customer support ticket is opened. *(Source: `scenario_brief`; Reason: Standard lifecycle event for helpdesk tickets.)*
- [CLIENT] `approval.decided` (standard): Triggered when an approval request is approved or rejected. *(Source: `scenario_brief`; Reason: Required to track the outcome of refund requests.)*
- [CLIENT] `refund.settled` (standard): Triggered when a refund transaction is successfully processed. *(Source: `scenario_brief`; Reason: Required to confirm financial settlement.)*

## Rules
- **R1 (Auto-Refund Limit)** [DEFAULT] *(precedence 1)*: If amount > 0 -> teamchat_request_approval | Formula: `amount > 0.0`. *(Source: `default`; Reason: No explicit auto-approval limit provided; defaulting to human approval for all refunds to ensure safety.)*
- **R2 (Refund Cap)** [CLIENT] *(precedence 2)*: If requested_amount > paid_amount -> refund_only_paid_amount | Formula: `min(requested_amount, paid_amount)`. *(Source: `conversation:q1 (sam)`; Reason: Ensures refunds do not exceed the total amount paid by the customer.)*
- **R3 (Approval Notification)** [CLIENT] *(precedence 3)*: If refund_initiated -> teamchat_post | Formula: `post_to_channel('#approvals')`. *(Source: `request_text`; Reason: User requirement to post every refund in #approvals.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Approval Channel**: #approvals *(Source: `request_text`; Reason: Explicitly requested by the client in the request_text.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `0.0` (strictly greater: `True`, channel: `#approvals`)
- Idempotency keys required: `True`
