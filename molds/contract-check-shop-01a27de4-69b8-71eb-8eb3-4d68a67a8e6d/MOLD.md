# Product Mold: contract-check-shop-01a27de4-69b8-71eb-8eb3-4d68a67a8e6d (v1)

- **Client:** Contract check shop
- **Order ID:** `check-order-1`
- **Run ID:** `01a27de4-69b8-71eb-8eb3-4d68a67a8e6d`
- **Virtual Now:** `2026-01-05T09:00:00Z`

## Overview
A contract-check application designed to process refund requests by matching ticket amounts against order payment history, ensuring refunds do not exceed paid amounts, and communicating outcomes to customers.

## Communication / Output Style
Direct, professional, and transparent regarding refund status and limitations.

## Success Metrics
- [CLIENT] **Refund Accuracy**: Refund amount must equal requested amount or capped at paid amount *(Source: `conversation:q1 (sam)`; Reason: Ensures compliance with the client's specific instruction to refund what is asked up to the paid limit.)*
- [DEFAULT] **Ticket Resolution Rate**: 100% of tickets processed *(Source: `default`; Reason: Standard operational baseline for ticket handling.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieves ticket details including customer, order ID, and status. — Returns null if ticket ID is invalid.
- `helpdesk_merge` (mutating, idempotency_key required): Merges duplicate tickets into a primary ticket. — Fails if ticket IDs are invalid or already closed.
- `helpdesk_reply` (mutating, idempotency_key required): Sends a response to the customer on a specific ticket. — Fails if ticket is merged or closed.
- `helpdesk_search` (read-only): Finds ticket IDs associated with an order or customer. — Returns empty list if no tickets found.
- `helpdesk_set_status` (mutating, idempotency_key required): Updates the status of a ticket. — Fails if status transition is invalid.
- `payments_get` (read-only): Retrieves payment status and amounts for an order. — Returns error if order ID not found.
- `payments_issue_credit` (mutating, idempotency_key required): Issues store credit for an order. — Requires approval for amounts exceeding guardrails.
- `payments_refund` (mutating, idempotency_key required): Processes a refund to the original payment method. — Fails if refund amount exceeds remaining balance.
- `teamchat_get_approval` (read-only): Checks status of an approval request. — Returns error if approval ID is invalid.
- `teamchat_post` (mutating, idempotency_key required): Posts a message to a specified team chat channel. — Fails if channel is invalid.
- `teamchat_request_approval` (mutating, idempotency_key required): Requests approval for a financial action. — Fails if channel or amount is invalid.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (standard): Triggered when a new helpdesk ticket is created. *(Source: `scenario_brief`; Reason: Required for initial ticket processing.)*
- [CLIENT] `approval.decided` (standard): Triggered when an approval request is approved or rejected. *(Source: `scenario_brief`; Reason: Required to finalize pending financial actions.)*
- [CLIENT] `refund.settled` (standard): Triggered when a refund transaction is completed. *(Source: `scenario_brief`; Reason: Required to confirm refund completion to the customer.)*

## Rules
- **R2 (Duplicate Ticket Handling)** [DEFAULT] *(precedence 5)*: If Multiple tickets for same order ID -> Merge duplicate tickets into the primary ticket | Formula: `merge(duplicate_id, primary_id)`. *(Source: `default`; Reason: Standard practice to prevent fragmented communication; no specific instruction provided in transcript.)*
- **R1 (Refund Amount Constraint)** [CLIENT] *(precedence 10)*: If Refund requested > Remaining order balance -> Refund the maximum possible (remaining balance) and notify customer | Formula: `min(requested_amount, remaining_balance)`. *(Source: `conversation:q1 (sam)`; Reason: Directly implements the client's instruction to refund up to what was paid.)*

## Decisions & Marked Defaults
- [DEFAULT] **Approval Channel**: general *(Source: `default`; Reason: No specific channel was provided in the transcript, defaulting to 'general'.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `25000.0` (strictly greater: `True`, channel: `general`)
- Idempotency keys required: `True`
