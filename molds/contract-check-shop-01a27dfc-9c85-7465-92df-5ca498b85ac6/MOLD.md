# Product Mold: contract-check-shop-01a27dfc-9c85-7465-92df-5ca498b85ac6 (v1)

- **Client:** Contract check shop
- **Order ID:** `check-order-1`
- **Run ID:** `01a27dfc-9c85-7465-92df-5ca498b85ac6`
- **Virtual Now:** `2026-01-05T09:00:00Z`

## Overview
An automated refund processing system that parses customer ticket requests, validates against order payment history, and executes refunds up to the paid amount, notifying the customer upon completion.

## Communication / Output Style
Direct and functional; confirm the refund amount processed or explain if the request exceeded the paid amount.

## Success Metrics
- [CLIENT] **refund_accuracy**: 100% of refunds match requested amount or capped at paid amount *(Source: `conversation:q3 (sam)`; Reason: The user explicitly instructed to refund what the customer asks for, up to what they paid.)*
- [DEFAULT] **ticket_resolution_rate**: 100% of processed refunds result in ticket closure *(Source: `default`; Reason: Standard operational efficiency metric for helpdesk automation.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieves ticket details including customer, order id, and text. — Returns null if ticket_id is invalid.
- `helpdesk_merge` (mutating, idempotency_key required): Merges duplicate tickets. — Fails if ticket_id or into_ticket_id does not exist.
- `helpdesk_reply` (mutating, idempotency_key required): Sends a reply to the customer. — Fails if ticket is merged or closed.
- `helpdesk_search` (read-only): Finds tickets by order or customer ID. — Returns empty list if no matches found.
- `helpdesk_set_status` (mutating, idempotency_key required): Updates ticket status. — Fails if status is invalid.
- `payments_get` (read-only): Retrieves payment status and amounts for an order. — Returns error if order_id is invalid.
- `payments_issue_credit` (mutating, idempotency_key required): Issues store credit. — Requires manual review.
- `payments_refund` (mutating, idempotency_key required): Refunds payment to original method. — Refused if amount exceeds remaining balance.
- `teamchat_get_approval` (read-only): Checks status of approval request. — Returns error if approval_id is invalid.
- `teamchat_post` (mutating, idempotency_key required): Posts message to team chat. — Fails if channel is invalid.
- `teamchat_request_approval` (mutating, idempotency_key required): Requests manual approval. — Fails if parameters are invalid.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (standard): Triggered when a new ticket is created. *(Source: `scenario_brief`; Reason: Required for initial ticket processing.)*
- [CLIENT] `approval.decided` (standard): Triggered when an approval request is resolved. *(Source: `scenario_brief`; Reason: Required for handling manual review outcomes.)*
- [CLIENT] `refund.settled` (standard): Triggered when a refund transaction completes. *(Source: `scenario_brief`; Reason: Required for final confirmation of refund.)*

## Rules
- **R1 (Refund Amount Cap)** [CLIENT] *(precedence 1)*: If Refund request amount > paid amount -> Refund only the paid amount | Formula: `min(requested_amount, paid_amount)`. *(Source: `conversation:q4 (sam)`; Reason: Explicit instruction to refund up to the amount paid.)*
- **R2 (Ambiguous Request Handling)** [DEFAULT] *(precedence 2)*: If Refund request amount is missing or ambiguous -> Do not process refund; request clarification | Formula: `if amount == null then reply_clarification`. *(Source: `default`; Reason: Safety default to prevent unauthorized refunds when intent is unclear.)*
- **R3 (Duplicate Ticket Handling)** [DEFAULT] *(precedence 3)*: If Multiple tickets for same order -> Process first ticket found | Formula: `process(first_ticket); ignore_others`. *(Source: `default`; Reason: Default behavior when merge logic is undefined.)*
- **R4 (Refund Failure Notification)** [DEFAULT] *(precedence 4)*: If Refund fails after retries -> Notify human agent via team chat | Formula: `post_to_channel(error_message)`. *(Source: `default`; Reason: Standard operational safety rule.)*

## Decisions & Marked Defaults
- [DEFAULT] **Approval Channel**: general-alerts *(Source: `default`; Reason: No channel specified in transcript; defaulting to a generic alerts channel.)*
- [DEFAULT] **Duplicate Ticket Strategy**: process_first_found *(Source: `conversation:q12 (sam)`; Reason: User explicitly stated they do not know whether to merge or process first.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `None` (strictly greater: `True`, channel: `general-alerts`)
- Idempotency keys required: `True`
