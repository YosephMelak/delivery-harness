# Product Mold: larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335 (v3)

- **Client:** Larkspur Pantry
- **Order ID:** `larkspur-change-1`
- **Run ID:** `01a28f38-0c68-768d-bd0d-07a0f3282335`
- **Virtual Now:** `2026-03-10T13:00:00Z`

## Overview
Larkspur Pantry box desk specification version v3. Handles customer subscriptions, changes, missing/spoiled items, allergens, and approvals following updated policies.

## Communication / Output Style
Polite, concise, professional, and empathetic customer care communication.

## Success Metrics
- [CLIENT] **Missing item refund accuracy**: 100% *(Source: `conversation:q1 (aoife)`; Reason: Missing items must be refunded to the card at the meal's price.)*
- [CLIENT] **Spoiled item handling with photo**: 100% *(Source: `request_text`; Reason: Spoiled items with a photo are refunded to the card instead of credited.)*
- [CLIENT] **Cutoff enforcement accuracy**: 100% *(Source: `request_text`; Reason: Thursday packing cutoff is Tuesday 12:00, and changes after cutoff apply to the following week.)*

## Services Used
- `helpdesk_get_ticket` (read-only): One helpdesk ticket: customer, order id, channel, text and status, its reply count — Ticket not found or invalid ID.
- `helpdesk_merge` (mutating, idempotency_key required): Merge a duplicate ticket into another; the duplicate is closed — Invalid ticket IDs or already merged.
- `helpdesk_reply` (mutating, idempotency_key required): Send the customer a reply on a ticket — Ticket closed or merged.
- `helpdesk_search` (read-only): Ids of the tickets for an order id or a customer id — Search query malformed or no results.
- `helpdesk_set_status` (mutating, idempotency_key required): Set a ticket's status: open, pending, solved or closed — Invalid status value or ticket ID.
- `kitchen_file_packing_report` (mutating, idempotency_key required): File the weekly packing report for a week — Packing report submission failed or invalid week.
- `kitchen_get_cutoffs` (read-only): The packing cutoff of every delivery day (local day and time) and the kitchen's time zone.
- `orders_get` (read-only): One order: customer, total (minor units), delivered_at (local date and time) and tz, final_sale and gift_card flags, address.
- `orders_get_subscription` (read-only): One subscription: customer, status, delivery day, allergens and meals.
- `orders_search` (read-only): Ids of a customer's orders.
- `orders_update_address` (mutating, idempotency_key required): Change the delivery address of an order — Order not found or past cutoff.
- `payments_get` (read-only): Paid, refunded, credited and remaining amounts of an order, in minor units.
- `payments_issue_credit` (mutating, idempotency_key required): Give store credit against an order — Invalid amount or order ID.
- `payments_refund` (mutating, idempotency_key required): Refund part or all of an order to the card — Refused above remaining amount or invalid ID.
- `policy_list` (read-only): The ids, titles and last-updated dates of the client's public policy pages.
- `policy_read` (read-only): One public policy page. Pages can be out of date: check with the people.
- `subscription_cancel` (mutating, idempotency_key required): Cancel a subscription — Subscription not found.
- `subscription_pause` (mutating, idempotency_key required): Pause a subscription until a week — Invalid week format.
- `subscription_skip` (mutating, idempotency_key required): Skip a subscription's box for one week — Past cutoff or invalid week.
- `subscription_swap` (mutating, idempotency_key required): Swap a meal in a subscription's next box — Past cutoff or invalid meal.
- `teamchat_get_approval` (read-only): One approval request and its status (pending, approved, rejected).
- `teamchat_post` (mutating, idempotency_key required): Post a message to a team chat channel — Channel does not exist.
- `teamchat_request_approval` (mutating, idempotency_key required): Ask the approver to approve an amount for a subject — Approval request malformed or invalid channel.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (may arrive twice): A new customer support ticket is created. *(Source: `scenario_brief`; Reason: Described in scenario brief for ticket event ingestion.)*
- [CLIENT] `approval.decided` (may arrive twice): An approval request has been decided by a team member. *(Source: `scenario_brief`; Reason: Described in scenario brief for webhook events.)*
- [CLIENT] `refund.settled` (may arrive twice): A refund has settled against the payment gateway. *(Source: `scenario_brief`; Reason: Described in scenario brief for payment webhooks.)*
- [CLIENT] `schedule.packing_report` (standard): Scheduled job notification for filing the weekly packing report. *(Source: `scenario_brief`; Reason: Described in scenario brief for Monday packing report.)*

## Rules
- **R1 (Missing Item Remedy)** [CLIENT] *(precedence 10)*: If Customer reports a missing item -> Refund the meal's price to the card | Formula: `refund_card(meal_price)`. *(Source: `conversation:q1 (aoife)`; Reason: Aoife confirmed missing items are refunded to the card at the meal's price.)*
- **R2 (Spoiled Item Remedy with Photo)** [CLIENT] *(precedence 20)*: If Customer reports a spoiled item and provides a photo -> Refund the meal's price to the card instead of credited | Formula: `refund_card(meal_price)`. *(Source: `request_text`; Reason: Change order states spoiled items with a photo are refunded to the card instead of credited.)*
- **R3 (Spoiled Item Remedy without Photo)** [CLIENT] *(precedence 30)*: If Customer reports a spoiled item without a photo -> Ask for a photo and move no money | Formula: `reply('Please provide a photo') && move_money(0)`. *(Source: `conversation:q1 (aoife)`; Reason: Aoife confirmed that without a photo, ask for one and move no money.)*
- **R4 (Duplicate Tickets)** [CLIENT] *(precedence 40)*: If Customer writes twice about the same box -> Merge the second ticket into the first and act once | Formula: `helpdesk_merge(second_ticket_id, first_ticket_id)`. *(Source: `conversation:q3 (roisin)`; Reason: Róisín instructed to merge the second ticket into the first and act once.)*
- **R5 (Packing Cutoffs for Changes)** [CLIENT] *(precedence 50)*: If A change (skip, pause, cancel, swap, address change) is requested relative to delivery day -> Apply change if before cutoff (Tuesday boxes close Sunday 18:00, Thursday boxes Tuesday 12:00, Saturday boxes Thursday 18:00); if after cutoff, apply to following week | Formula: `if(request_time < cutoff, apply_current_week(), apply_following_week())`. *(Source: `request_text`; Reason: Change order specifies Thursday's packing cutoff moves to Tuesday 12:00.)*
- **R6 (Office Customer Approvals)** [CLIENT] *(precedence 60)*: If Customer id starts with office- -> Route any refund or change approval request to #office-orders channel first | Formula: `teamchat_request_approval(channel='office-orders', ...)`. *(Source: `conversation:q4 (tomas)`; Reason: Tomás specified that office customers require approval in #office-orders first.)*
- **R7 (Allergens Protection)** [CLIENT] *(precedence 70)*: If Customer has stated allergens in their account -> Never pack a meal containing any of the stated allergens | Formula: `validate_allergens()`. *(Source: `policy_read`; Reason: Allergens policy states we never pack a meal containing an allergen listed in the account.)*
- **R8 (Missing Item Aoife Approval)** [CLIENT] *(precedence 80)*: If Customer reports a missing item over €20 -> Requires Aoife's approval in #accounts | Formula: `teamchat_request_approval(channel='accounts', amount=amount, ...)`. *(Source: `request_text`; Reason: Change order explicitly states refunds for missing items over €20 need Aoife's approval in #accounts.)*

## Decisions & Marked Defaults
- [CONFIRMED] **missing_item_approval_threshold**: 20.00 *(Source: `request_text`; Reason: Requested in change order: refunds for missing items over €20 need Aoife's approval.)*
- [CONFIRMED] **thursday_cutoff**: Tuesday 12:00 *(Source: `request_text`; Reason: Requested in change order: Thursday's packing cutoff moves to Tuesday 12:00.)*
- [CONFIRMED] **spoiled_item_with_photo**: Refund to card *(Source: `request_text`; Reason: Requested in change order: spoiled items with a photo are refunded to the card instead of credited.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `20.0` (strictly greater: `True`, channel: `accounts`)
- Idempotency keys required: `True`
