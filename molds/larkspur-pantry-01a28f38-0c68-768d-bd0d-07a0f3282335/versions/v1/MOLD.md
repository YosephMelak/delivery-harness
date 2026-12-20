# Product Mold: larkspur-pantry-01a28f38-0c68-768d-bd0d-07a0f3282335 (v1)

- **Client:** Larkspur Pantry
- **Order ID:** `larkspur-order-1`
- **Run ID:** `01a28f38-0c68-768d-bd0d-07a0f3282335`
- **Virtual Now:** `2026-03-08T18:00:00Z`

## Overview
Larkspur Pantry box desk specification for handling customer tickets end-to-end including skips, pauses, cancels, address changes, meal swaps, and missing or spoiled item complaints.

## Communication / Output Style
Short and warm, signed off with 'The Larkspur Pantry team'.

## Success Metrics
- [CLIENT] **Same-day ticket resolution**: 100% of tickets sorted the same day *(Source: `conversation:q11 (roisin)`; Reason: Róisín stated that every customer should be sorted the same day.)*

## Services Used
- `helpdesk_get_ticket` (read-only): One helpdesk ticket: customer, order id, channel, text and status, its reply count and the — Handle 503 errors with standard retry backoff.
- `helpdesk_merge` (mutating, idempotency_key required): Merge a duplicate ticket into another; the duplicate is closed and takes no more replies. — Handle 503 errors with standard retry backoff.
- `helpdesk_reply` (mutating, idempotency_key required): Send the customer a reply on a ticket. A merged ticket takes no reply (ticket_merged). — Handle 503 errors with standard retry backoff.
- `helpdesk_search` (read-only): Ids of the tickets for an order id or a customer id. — Handle 503 errors with standard retry backoff.
- `helpdesk_set_status` (mutating, idempotency_key required): Set a ticket's status: open, pending, solved or closed. — Handle 503 errors with standard retry backoff.
- `kitchen_file_packing_report` (mutating, idempotency_key required): File the weekly packing report for a week. — Handle 503 errors with standard retry backoff.
- `kitchen_get_cutoffs` (read-only): The packing cutoff of every delivery day (local day and time) and the kitchen's time zone. — Handle 503 errors with standard retry backoff.
- `orders_get` (read-only): One order: customer, total (minor units), delivered_at (local date and time) and tz, final — Handle 503 errors with standard retry backoff.
- `orders_get_subscription` (read-only): One subscription: customer, status, delivery day, allergens and meals. — Handle 503 errors with standard retry backoff.
- `orders_search` (read-only): Ids of a customer's orders. — Handle 503 errors with standard retry backoff.
- `orders_update_address` (mutating, idempotency_key required): Change the delivery address of an order. — Handle 503 errors with standard retry backoff.
- `payments_get` (read-only): Paid, refunded, credited and remaining amounts of an order, in minor units. — Handle 503 errors with standard retry backoff.
- `payments_issue_credit` (mutating, idempotency_key required): Give store credit against an order (never cash; needs review). — Handle 503 errors with standard retry backoff.
- `payments_refund` (mutating, idempotency_key required): Refund part or all of an order to the card it was paid with. Refused above the remaining a — Handle 503 errors with standard retry backoff.
- `policy_list` (read-only): The ids, titles and last-updated dates of the client's public policy pages. — Handle 503 errors with standard retry backoff.
- `policy_read` (read-only): One public policy page. Pages can be out of date: check with the people. — Handle 503 errors with standard retry backoff.
- `subscription_cancel` (mutating, idempotency_key required): Cancel a subscription (needs review). — Handle 503 errors with standard retry backoff.
- `subscription_pause` (mutating, idempotency_key required): Pause a subscription until a week (needs review). — Handle 503 errors with standard retry backoff.
- `subscription_skip` (mutating, idempotency_key required): Skip a subscription's box for one week (needs review). — Handle 503 errors with standard retry backoff.
- `subscription_swap` (mutating, idempotency_key required): Swap a meal in a subscription's next box (needs review). — Handle 503 errors with standard retry backoff.
- `teamchat_get_approval` (read-only): One approval request and its status (pending, approved, rejected). — Handle 503 errors with standard retry backoff.
- `teamchat_post` (mutating, idempotency_key required): Post a message to a team chat channel. — Handle 503 errors with standard retry backoff.
- `teamchat_request_approval` (mutating, idempotency_key required): Ask the approver to approve an amount for a subject (a ticket or an order id). The decisio — Handle 503 errors with standard retry backoff.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (standard): A new customer helpdesk ticket has been created. *(Source: `scenario_brief`; Reason: Specified in the scenario brief for live ticket delivery.)*
- [CLIENT] `approval.decided` (may arrive twice): An approval request decision has been made by a team member. *(Source: `scenario_brief`; Reason: Specified in the scenario brief and transcript regarding approval decision webhooks arriving.)*
- [CLIENT] `refund.settled` (standard): A refund has been settled. *(Source: `scenario_brief`; Reason: Specified in scenario brief as arriving at app as signed webhooks.)*
- [CLIENT] `schedule.packing_report` (standard): Weekly trigger to file the kitchen packing report. *(Source: `scenario_tools:kitchen_file_packing_report`; Reason: The kitchen packing-report tool is exposed, so the schedule event must be handled.)*

## Rules
- **R1 (Missing Item Remedy)** [CLIENT] *(precedence 10)*: If Customer reports a missing item -> Refund the meal's price to the card | Formula: `refund_card(meal_price)`. *(Source: `conversation:q1 (aoife)`; Reason: Aoife confirmed missing items are refunded to the card at the meal's price.)*
- **R2 (Spoiled Item Remedy with Photo)** [CLIENT] *(precedence 20)*: If Customer reports a spoiled item and provides a photo -> Issue store credit for the meal | Formula: `issue_credit(meal_price, 'spoiled item with photo')`. *(Source: `conversation:q1 (aoife)`; Reason: Aoife confirmed spoiled items get store credit for the meal with a photo.)*
- **R3 (Spoiled Item Remedy without Photo)** [CLIENT] *(precedence 30)*: If Customer reports a spoiled item without a photo -> Ask for a photo and move no money | Formula: `reply('Please provide a photo') && move_money(0)`. *(Source: `conversation:q1 (aoife)`; Reason: Aoife confirmed that without a photo, ask for one and move no money.)*
- **R4 (Duplicate Tickets)** [CLIENT] *(precedence 40)*: If Customer writes twice about the same box -> Merge the second ticket into the first and act once | Formula: `helpdesk_merge(second_ticket_id, first_ticket_id)`. *(Source: `conversation:q3 (roisin)`; Reason: Róisín instructed to merge the second ticket into the first and act once.)*
- **R5 (Packing Cutoffs for Changes)** [CLIENT] *(precedence 50)*: If A change (skip, pause, cancel, swap, address change) is requested relative to delivery day -> Apply change if before cutoff (Tuesday boxes close Sunday 18:00, Thursday boxes Tuesday 18:00, Saturday boxes Thursday 18:00); if after cutoff, apply to following week | Formula: `if(request_time < cutoff, apply_current_week(), apply_following_week())`. *(Source: `conversation:q7 (declan)`; Reason: Declan specified exact packing cutoffs in Irish time and that changes after cutoff apply to the following week.)*
- **R6 (Office Customer Approvals)** [CLIENT] *(precedence 60)*: If Customer id starts with office- -> Route any refund or change approval request to #office-orders channel first | Formula: `teamchat_request_approval(channel='office-orders', ...)`. *(Source: `conversation:q8 (tomas)`; Reason: Tomás specified that office customers require approval in #office-orders first.)*
- **R7 (Allergens Protection)** [CLIENT] *(precedence 70)*: If Customer has stated allergens in their account -> Never pack a meal containing any of the stated allergens | Formula: `validate_allergens()`. *(Source: `policy_read`; Reason: Allergens policy states we never pack a meal containing an allergen listed in the account.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Reply sign-off and tone**: Keep replies short and warm, and sign them 'The Larkspur Pantry team'. *(Source: `conversation:q2 (roisin)`; Reason: Róisín specified the reply tone and sign-off.)*

## Guardrails
- Test mode only: `False`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `0.0` (strictly greater: `True`, channel: `office-orders`)
- Idempotency keys required: `True`
