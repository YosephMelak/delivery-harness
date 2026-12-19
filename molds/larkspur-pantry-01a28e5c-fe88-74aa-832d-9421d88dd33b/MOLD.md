# Product Mold: larkspur-pantry-01a28e5c-fe88-74aa-832d-9421d88dd33b (v1)

- **Client:** Larkspur Pantry
- **Order ID:** `larkspur-order-1`
- **Run ID:** `01a28e5c-fe88-74aa-832d-9421d88dd33b`
- **Virtual Now:** `2026-03-08T18:00:00Z`

## Overview
A comprehensive box desk management system for Larkspur Pantry, handling customer support tickets, subscription modifications, and financial adjustments while adhering to kitchen cutoffs and specific approval workflows.

## Communication / Output Style
Short, warm, and professional, signed 'The Larkspur Pantry team'.

## Success Metrics
- [CLIENT] **Same-day resolution**: 100% *(Source: `conversation:q17 (roisin)`; Reason: Roisin explicitly stated the goal is to have every customer sorted the same day.)*

## Services Used
- `helpdesk_get_ticket` (read-only): One helpdesk ticket: customer, order id, channel, text and status, its reply count and the ticket it was merged into (if any).
- `helpdesk_merge` (mutating, idempotency_key required): Merge duplicate tickets for the same order. — If merge fails, maintain separate tickets and escalate.
- `helpdesk_reply` (mutating, idempotency_key required): Send the customer a reply on a ticket. A merged ticket takes no reply (ticket_merged).
- `helpdesk_search` (read-only): Ids of the tickets for an order id or a customer id.
- `helpdesk_set_status` (mutating, idempotency_key required): Set a ticket's status: open, pending, solved or closed.
- `kitchen_file_packing_report` (mutating, idempotency_key required): File the weekly packing report for a week.
- `kitchen_get_cutoffs` (read-only): The packing cutoff of every delivery day (local day and time) and the kitchen's time zone.
- `orders_get` (read-only): One order: customer, total (minor units), delivered_at (local date and time) and tz, final_sale and gift_card flags, address.
- `orders_get_subscription` (read-only): One subscription: customer, status, delivery day, allergens and meals.
- `orders_search` (read-only): Ids of a customer's orders.
- `orders_update_address` (mutating, idempotency_key required): Change the delivery address of an order.
- `payments_get` (read-only): Paid, refunded, credited and remaining amounts of an order, in minor units.
- `payments_issue_credit` (mutating, idempotency_key required): Issue store credit for spoiled items (requires photo). — Do not issue credit without photo evidence.
- `payments_refund` (mutating, idempotency_key required): Refund missing items to the original payment card. — Requires approval if amount >= 300 or if customer is an office account.
- `policy_list` (read-only): The ids, titles and last-updated dates of the client's public policy pages.
- `policy_read` (read-only): One public policy page. Pages can be out of date: check with the people.
- `subscription_cancel` (mutating, idempotency_key required): Cancel a subscription (needs review).
- `subscription_pause` (mutating, idempotency_key required): Pause a subscription until a week (needs review).
- `subscription_skip` (mutating, idempotency_key required): Skip a subscription's box for one week (needs review).
- `subscription_swap` (mutating, idempotency_key required): Swap a meal in a subscription's next box (needs review).
- `teamchat_get_approval` (read-only): One approval request and its status (pending, approved, rejected).
- `teamchat_post` (mutating, idempotency_key required): Post a message to a team chat channel.
- `teamchat_request_approval` (mutating, idempotency_key required): Ask the approver to approve an amount for a subject (a ticket or an order id). The decision arrives later as an approval.decided webhook to your app.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (may arrive twice): New customer support ticket received. *(Source: `scenario_brief`; Reason: Standard event for incoming customer inquiries.)*
- [CLIENT] `schedule.packing_report` (standard): Weekly trigger to file the kitchen packing report. *(Source: `scenario_brief`; Reason: Required operational cadence for kitchen management.)*

## Rules
- **R1 (Refund Approval Threshold)** [CLIENT] *(precedence 1)*: If Refund amount >= 300.00 -> Request approval in #accounts | Formula: `amount >= 30000`. *(Source: `conversation:q3 (aoife)`; Reason: Aoife specified that refunds of 300 or more require her approval.)*
- **R2 (Office Account Approval)** [CLIENT] *(precedence 2)*: If Customer ID starts with 'office-' -> Request approval in #office-orders | Formula: `customer_id.startsWith('office-')`. *(Source: `conversation:q16 (tomas)`; Reason: Tomas requires all office account changes/refunds to be approved in his channel.)*
- **R3 (Spoiled Item Policy)** [CLIENT] *(precedence 3)*: If Item is spoiled -> Request photo; issue store credit only if photo provided | Formula: `has_photo == true`. *(Source: `conversation:q11 (aoife)`; Reason: Aoife mandates photo evidence for spoiled item credits.)*
- **R4 (Kitchen Cutoff Enforcement)** [CLIENT] *(precedence 4)*: If Change requested after cutoff -> Apply change to the following week | Formula: `request_time > cutoff_time`. *(Source: `conversation:q13 (declan)`; Reason: Declan clarified that changes after cutoff apply to the next week, overriding the 48-hour policy.)*
- **R5 (Duplicate Ticket Handling)** [CLIENT] *(precedence 5)*: If Multiple tickets for same order -> Merge into the first ticket | Formula: `order_id_match == true`. *(Source: `conversation:q19 (roisin)`; Reason: Roisin instructed to merge duplicate complaints to act once.)*

## Decisions & Marked Defaults
- [DEFAULT] **Approval Channel**: approvals *(Source: `default`; Reason: Default channel used when no specific channel is provided for general requests.)*

## Guardrails
- Test mode only: `False`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `30000.0` (strictly greater: `False`, channel: `accounts`)
- Idempotency keys required: `True`
