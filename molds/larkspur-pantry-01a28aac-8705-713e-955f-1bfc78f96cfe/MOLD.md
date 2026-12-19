# Product Mold: larkspur-pantry-01a28aac-8705-713e-955f-1bfc78f96cfe (v1)

- **Client:** Larkspur Pantry
- **Order ID:** `larkspur-order-1`
- **Run ID:** `01a28aac-8705-713e-955f-1bfc78f96cfe`
- **Virtual Now:** `2026-03-08T18:00:00Z`

## Overview
The Larkspur Pantry box desk manages customer support tickets for subscription modifications (skips, pauses, swaps, address changes) and quality complaints (missing/spoiled items). It operates on a weekly cycle with specific kitchen cutoffs and requires manual approval for high-value refunds.

## Communication / Output Style
Sign replies 'The Larkspur Pantry team' and keep them short and warm.

## Success Metrics
- [CLIENT] **Same-day resolution**: 100% *(Source: `conversation:q7 (roisin)`; Reason: Roisin explicitly stated the goal is to sort every customer the same day.)*
- [CLIENT] **Packing report filing**: Monday 09:00 Irish time *(Source: `conversation:q26 (declan)`; Reason: Declan specified the exact time and requirement for filing the weekly packing report.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieves ticket details. — None
- `helpdesk_merge` (mutating, idempotency_key required): Merges duplicate tickets. — Duplicate ticket is closed and takes no more replies.
- `helpdesk_reply` (mutating, idempotency_key required): Sends a reply to the customer. — Merged tickets cannot receive replies.
- `helpdesk_search` (read-only): Ids of the tickets for an order id or a customer id.
- `helpdesk_set_status` (mutating, idempotency_key required): Updates ticket status. — None
- `kitchen_file_packing_report` (mutating, idempotency_key required): Files the weekly packing report. — None
- `kitchen_get_cutoffs` (read-only): The packing cutoff of every delivery day (local day and time) and the kitchen's time zone.
- `orders_get` (read-only): One order: customer, total (minor units), delivered_at (local date and time) and tz, final_sale and gift_card flags, address.
- `orders_get_subscription` (read-only): One subscription: customer, status, delivery day, allergens and meals.
- `orders_search` (read-only): Ids of a customer's orders.
- `orders_update_address` (mutating, idempotency_key required): Updates delivery address. — None
- `payments_get` (read-only): Paid, refunded, credited and remaining amounts of an order, in minor units.
- `payments_issue_credit` (mutating, idempotency_key required): Issues store credit. — Requires manual review/approval.
- `payments_refund` (mutating, idempotency_key required): Refunds payment to card. — Refused if above remaining amount; requires approval if >= 300.00.
- `policy_list` (read-only): The ids, titles and last-updated dates of the client's public policy pages.
- `policy_read` (read-only): One public policy page. Pages can be out of date: check with the people.
- `subscription_cancel` (mutating, idempotency_key required): Cancels subscription. — Requires manual review.
- `subscription_pause` (mutating, idempotency_key required): Pauses subscription. — Requires manual review.
- `subscription_skip` (mutating, idempotency_key required): Skips a box. — Requires manual review.
- `subscription_swap` (mutating, idempotency_key required): Swaps a meal. — Requires manual review.
- `teamchat_get_approval` (read-only): One approval request and its status (pending, approved, rejected).
- `teamchat_post` (mutating, idempotency_key required): Posts to team chat. — None
- `teamchat_request_approval` (mutating, idempotency_key required): Requests approval for actions. — None

## Delivery Event Kinds
- [CLIENT] `ticket.created` (may arrive twice): New customer support ticket. *(Source: `scenario_brief`; Reason: Defined in scenario brief as the primary trigger for incoming work.)*
- [CLIENT] `schedule.packing_report` (standard): Trigger to file weekly packing report. *(Source: `scenario_brief`; Reason: Defined in scenario brief as a scheduled system job.)*
- [CLIENT] `approval.decided` (standard): Webhook for approval decisions. *(Source: `scenario_brief`; Reason: Defined in scenario brief as an incoming webhook.)*
- [CLIENT] `refund.settled` (standard): Webhook for refund settlement. *(Source: `scenario_brief`; Reason: Defined in scenario brief as an incoming webhook.)*

## Rules
- **R6 (High Value Refund Approval)** [CLIENT] *(precedence 1)*: If Refund amount >= 300.00 -> Request approval in #accounts | Formula: `if (amount >= 30000) then request_approval(channel='#accounts')`. *(Source: `conversation:q4 (aoife)`; Reason: Aoife set the threshold for manual approval at 300.00.)*
- **R5 (Duplicate Ticket Handling)** [CLIENT] *(precedence 7)*: If Multiple tickets for same issue -> Merge second into first | Formula: `merge(ticket_2, into=ticket_1)`. *(Source: `conversation:q14 (roisin)`; Reason: Roisin instructed to merge duplicates and act once.)*
- **R3 (Missing Item Refund)** [CLIENT] *(precedence 8)*: If Item reported missing -> Refund to card at meal price | Formula: `refund(amount=meal_price, method=card)`. *(Source: `conversation:q5 (aoife)`; Reason: Aoife specified missing items are refunded to the card.)*
- **R4 (Spoiled Item Credit)** [CLIENT] *(precedence 8)*: If Item reported spoiled -> Issue store credit only if photo provided | Formula: `if (has_photo) then issue_credit(amount=meal_price) else request_photo`. *(Source: `conversation:q5 (aoife)`; Reason: Aoife specified spoiled items get store credit and require a photo.)*
- **R2 (Change Cutoff)** [CLIENT] *(precedence 9)*: If Request to skip, pause, or change box -> Apply change if before cutoff; otherwise apply to following week | Formula: `if (request_time < cutoff) then apply_current else apply_next`. *(Source: `conversation:q13 (declan)`; Reason: Declan clarified that the 48-hour policy is out of date and provided specific cutoffs (e.g., Tuesday boxes close Sunday 18:00).)*
- **R1 (Allergen Safety)** [CLIENT] *(precedence 10)*: If Customer has allergens listed in account -> Never pack a meal containing the allergen | Formula: `if (meal.contains(account.allergens)) then block_packing`. *(Source: `policy_read:allergens`; Reason: Strict safety policy regarding allergens.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Kitchen Cutoffs**: Use specific day-of-week cutoffs provided by Declan *(Source: `conversation:q13 (declan)`; Reason: Declan provided specific cutoffs (e.g., Tuesday boxes close Sunday 18:00) overriding the generic 48-hour policy.)*
- [CONFIRMED] **Refund vs Credit**: Missing items = Refund; Spoiled items = Credit *(Source: `conversation:q5 (aoife)`; Reason: Aoife explicitly distinguished the handling of missing vs spoiled items.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `30000.0` (strictly greater: `False`, channel: `#accounts`)
- Idempotency keys required: `True`
