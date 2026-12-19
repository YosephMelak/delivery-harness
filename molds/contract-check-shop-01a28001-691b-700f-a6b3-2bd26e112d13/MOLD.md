# Product Mold: contract-check-shop-01a28001-691b-700f-a6b3-2bd26e112d13 (v1)

- **Client:** Contract check shop
- **Order ID:** `check-order-1`
- **Run ID:** `01a28001-691b-700f-a6b3-2bd26e112d13`
- **Virtual Now:** `2026-01-05T09:00:00Z`

## Overview
Automated refund processing system that parses customer helpdesk tickets for refund requests, executes the corresponding refund via the payments service, and notifies the customer of the resolution.

## Communication / Output Style
Professional, concise, and action-oriented, confirming the refund amount and status directly to the customer.

## Success Metrics
- [CLIENT] **refund_accuracy**: 100% of requested amounts match processed refunds *(Source: `request_text`; Reason: The core requirement is to refund exactly what the ticket asks for.)*
- [DEFAULT] **ticket_resolution_rate**: 100% of processed refunds result in ticket closure *(Source: `default`; Reason: Standard operational hygiene requires closing tickets once the requested action is completed.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieves ticket details including customer, order ID, and status. — Returns null if ticket ID is invalid.
- `helpdesk_merge` (mutating, idempotency_key required): Merges duplicate tickets into a primary ticket. — Fails if ticket IDs are identical or invalid.
- `helpdesk_reply` (mutating, idempotency_key required): Sends a response to the customer on a specific ticket. — Fails if ticket is merged or closed.
- `helpdesk_search` (read-only): Finds ticket IDs associated with an order or customer. — Returns empty list if no tickets found.
- `helpdesk_set_status` (mutating, idempotency_key required): Updates the status of a ticket. — Fails if status transition is invalid.
- `payments_get` (read-only): Retrieves payment status and amounts for an order. — Returns error if order ID not found.
- `payments_issue_credit` (mutating, idempotency_key required): Issues store credit for an order. — Requires manual review.
- `payments_refund` (mutating, idempotency_key required): Processes a refund to the original payment method. — Fails if amount exceeds remaining balance.
- `teamchat_get_approval` (read-only): Checks status of an approval request. — Returns error if approval ID invalid.
- `teamchat_post` (mutating, idempotency_key required): Posts a message to a team channel. — Fails if channel is invalid.
- `teamchat_request_approval` (mutating, idempotency_key required): Requests approval for a specific amount. — Fails if channel or amount invalid.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (standard): Triggered when a new ticket is opened. *(Source: `scenario_brief`; Reason: Required to initiate the refund workflow.)*
- [CLIENT] `approval.decided` (standard): Triggered when an approval request is approved or rejected. *(Source: `scenario_brief`; Reason: Required to handle credit issuance workflows.)*
- [CLIENT] `refund.settled` (standard): Triggered when a refund transaction is finalized. *(Source: `scenario_brief`; Reason: Required to confirm completion to the customer.)*

## Rules
- **R3 (Duplicate Ticket Handling)** [DEFAULT] *(precedence 5)*: If Multiple tickets exist for the same order ID. -> Merge duplicates into the oldest ticket. | Formula: `count(tickets) > 1`. *(Source: `default`; Reason: Prevents redundant processing and confusion.)*
- **R1 (Refund Request Processing)** [CLIENT] *(precedence 10)*: If Ticket text contains a valid refund request and order ID. -> Execute payments_refund for the requested amount. | Formula: `refund_amount <= payments_get(order_id).remaining`. *(Source: `request_text`; Reason: Primary business logic for the requested app.)*
- **R2 (Customer Notification)** [CLIENT] *(precedence 20)*: If Refund successfully processed. -> Send helpdesk_reply confirming the refund. | Formula: `status == 'success'`. *(Source: `request_text`; Reason: Requirement to tell the customer.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Refund Method**: Direct refund to payment method *(Source: `request_text`; Reason: The request specifically asks to refund what the ticket asks for, implying direct refund rather than credit.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `None` (strictly greater: `True`, channel: `finance-approvals`)
- Idempotency keys required: `True`
