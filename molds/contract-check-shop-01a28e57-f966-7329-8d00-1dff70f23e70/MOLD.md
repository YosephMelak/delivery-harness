# Product Mold: contract-check-shop-01a28e57-f966-7329-8d00-1dff70f23e70 (v2)

- **Client:** Contract check shop
- **Order ID:** `check-change-1`
- **Run ID:** `01a28e57-f966-7329-8d00-1dff70f23e70`
- **Virtual Now:** `2026-01-05T09:02:30Z`

## Overview
Contract check shop refund and communication policy management.

## Communication / Output Style
Professional, concise, and informative.

## Success Metrics
- [DEFAULT] **Refund Approval Rate**: 100% of refunds > 0 must be approved *(Source: `default`; Reason: No explicit auto-approval limit provided, requiring manual review for all refunds.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieves ticket details. — Returns null if ticket not found.
- `helpdesk_merge` (mutating, idempotency_key required): Merges duplicate tickets. — Fails if ticket IDs are invalid.
- `helpdesk_reply` (mutating, idempotency_key required): Sends a reply to the customer. — Fails if ticket is closed or merged.
- `helpdesk_search` (read-only): Searches for tickets by order or customer ID. — Returns empty list if no matches.
- `helpdesk_set_status` (mutating, idempotency_key required): Updates ticket status. — Fails if status is invalid.
- `payments_get` (read-only): Retrieves payment status and amounts. — Fails if order ID is invalid.
- `payments_issue_credit` (mutating, idempotency_key required): Issues store credit. — Requires review.
- `payments_refund` (mutating, idempotency_key required): Processes a refund. — Fails if amount exceeds remaining balance.
- `teamchat_get_approval` (read-only): Checks status of an approval request. — Fails if approval ID is invalid.
- `teamchat_post` (mutating, idempotency_key required): Posts a message to a channel. — Fails if channel is invalid.
- `teamchat_request_approval` (mutating, idempotency_key required): Requests approval for a transaction. — Fails if parameters are invalid.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (standard): Triggered when a new ticket is created. *(Source: `scenario_brief`; Reason: Standard lifecycle event for helpdesk.)*
- [CLIENT] `approval.decided` (standard): Triggered when an approval request is resolved. *(Source: `scenario_brief`; Reason: Standard lifecycle event for teamchat.)*
- [CLIENT] `refund.settled` (standard): Triggered when a refund is successfully processed. *(Source: `scenario_brief`; Reason: Standard lifecycle event for payments.)*

## Rules
- **R3 (Approval Notification)** [CLIENT] *(precedence 1)*: If refund_requested == true -> teamchat_post to #approvals | Formula: `post_text = 'Refund request for order {order_id} of {amount} pending.'`. *(Source: `request_text`; Reason: Explicit request to post every refund in #approvals.)*
- **R2 (Customer Communication)** [CLIENT] *(precedence 5)*: If refund_processed == true -> helpdesk_reply with confirmation | Formula: `reply_text = 'Your refund of {amount} has been processed.'`. *(Source: `request_text`; Reason: Requirement to inform the customer of the refund status.)*
- **R1 (Refund Limit Constraint)** [DEFAULT] *(precedence 10)*: If requested_amount > 0 -> Request approval via teamchat_request_approval | Formula: `amount <= paid_amount`. *(Source: `default`; Reason: Safety guardrail: No explicit auto-approval limit provided, so all refunds require human review.)*

## Decisions & Marked Defaults
- [CONFIRMED] **approval_channel**: approvals *(Source: `request_text`; Reason: User requested posting to #approvals, which maps to the 'approvals' channel.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `0.0` (strictly greater: `True`, channel: `approvals`)
- Idempotency keys required: `True`
