# Product Mold: larkspur-pantry-01a28d16-008b-710f-9c1c-5a69123160e4 (v1)

- **Client:** Larkspur Pantry
- **Order ID:** `larkspur-order-1`
- **Run ID:** `01a28d16-008b-710f-9c1c-5a69123160e4`
- **Virtual Now:** `2026-03-08T18:00:00Z`

## Overview
Automated box desk for Larkspur Pantry managing customer support, subscription lifecycle, and kitchen operations, ensuring same-day resolution and strict adherence to kitchen cutoffs and approval workflows.

## Communication / Output Style
Short, warm, and signed 'The Larkspur Pantry team'.

## Success Metrics
- [CLIENT] **Same-day resolution**: 100% of tickets resolved within the same day *(Source: `conversation:q1 (roisin)`; Reason: Customer care lead explicitly requested same-day resolution for all tickets.)*
- [CLIENT] **Kitchen accuracy**: Zero packing errors for known allergens *(Source: `policy_read:allergens`; Reason: Safety requirement to never pack meals containing customer-declared allergens.)*

## Services Used
- `helpdesk_get_ticket` (read-only): Retrieve ticket details — None
- `helpdesk_merge` (mutating, idempotency_key required): Merge duplicate tickets — Duplicate ticket is closed and takes no more replies
- `helpdesk_reply` (mutating, idempotency_key required): Send customer reply — Merged tickets cannot receive replies
- `helpdesk_search` (read-only): Ids of the tickets for an order id or a customer id.
- `helpdesk_set_status` (mutating, idempotency_key required): Set a ticket's status: open, pending, solved or closed.
- `kitchen_file_packing_report` (mutating, idempotency_key required): File the weekly packing report for a week.
- `kitchen_get_cutoffs` (read-only): The packing cutoff of every delivery day (local day and time) and the kitchen's time zone.
- `orders_get` (read-only): One order: customer, total (minor units), delivered_at (local date and time) and tz, final_sale and gift_card flags, address.
- `orders_get_subscription` (read-only): One subscription: customer, status, delivery day, allergens and meals.
- `orders_search` (read-only): Ids of a customer's orders.
- `orders_update_address` (mutating, idempotency_key required): Update delivery address — None
- `payments_get` (read-only): Paid, refunded, credited and remaining amounts of an order, in minor units.
- `payments_issue_credit` (mutating, idempotency_key required): Issue store credit — Requires review
- `payments_refund` (mutating, idempotency_key required): Refund order to card — Refused if amount exceeds remaining balance
- `policy_list` (read-only): The ids, titles and last-updated dates of the client's public policy pages.
- `policy_read` (read-only): One public policy page. Pages can be out of date: check with the people.
- `subscription_cancel` (mutating, idempotency_key required): Cancel a subscription (needs review).
- `subscription_pause` (mutating, idempotency_key required): Pause a subscription until a week (needs review).
- `subscription_skip` (mutating, idempotency_key required): Skip subscription week — Requires review
- `subscription_swap` (mutating, idempotency_key required): Swap meal in subscription — Requires review
- `teamchat_get_approval` (read-only): One approval request and its status (pending, approved, rejected).
- `teamchat_post` (mutating, idempotency_key required): Post a message to a team chat channel.
- `teamchat_request_approval` (mutating, idempotency_key required): Ask the approver to approve an amount for a subject (a ticket or an order id). The decision arrives later as an approval.decided webhook to your app.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (may arrive twice): New customer support ticket *(Source: `scenario_brief`; Reason: Standard entry point for customer communication.)*
- [CLIENT] `schedule.packing_report` (standard): Weekly kitchen report generation *(Source: `scenario_brief`; Reason: Required for kitchen operations at 09:00 Monday.)*
- [CLIENT] `approval.decided` (standard): Webhook for approval outcomes *(Source: `scenario_brief`; Reason: Required to process pending actions after human review.)*
- [CLIENT] `refund.settled` (standard): Webhook for refund completion *(Source: `scenario_brief`; Reason: Required to confirm financial transactions.)*
- [CLIENT] `submit_order` (standard): Change order submission *(Source: `scenario_brief`; Reason: Required for mid-shift change order processing.)*

## Rules
- **R1 (Allergen Safety)** [CLIENT] *(precedence 1)*: If Customer has declared allergens -> Never pack a meal containing the allergen | Formula: `if (meal.contains(customer.allergens)) then reject_meal`. *(Source: `policy_read:allergens`; Reason: Strict safety policy.)*
- **R2 (Kitchen Cutoffs)** [CLIENT] *(precedence 2)*: If Change request received -> Apply change to next week if after cutoff | Formula: `if (request_time > cutoff_time) then apply_to_next_week`. *(Source: `conversation:q23 (declan)`; Reason: Declan clarified that the 48-hour policy is out of date; specific cutoffs apply.)*
- **R3 (Missing Items)** [CLIENT] *(precedence 3)*: If Item missing from box -> Refund to card | Formula: `refund(order_id, meal_price)`. *(Source: `policy_read:changes`; Reason: Policy states missing items are refunded to card.)*
- **R4 (Spoiled Items)** [CLIENT] *(precedence 4)*: If Item spoiled -> Issue store credit only if photo provided | Formula: `if (has_photo) then issue_credit else request_photo`. *(Source: `conversation:q8 (aoife)`; Reason: Aoife specified store credit for spoiled items and photo requirement.)*
- **R5 (Duplicate Tickets)** [CLIENT] *(precedence 5)*: If Multiple tickets for same issue -> Merge into first ticket | Formula: `merge(ticket_2, ticket_1)`. *(Source: `conversation:q21 (roisin)`; Reason: Roisin instructed to merge duplicates and act once.)*
- **R6 (Office Account Approval)** [CLIENT] *(precedence 6)*: If Customer ID starts with 'office-' -> Request approval in #office-orders for any change or refund | Formula: `if (customer_id.starts_with('office-')) then request_approval('#office-orders')`. *(Source: `conversation:q26 (tomas)`; Reason: Tomas requires manual approval for all office account changes.)*
- **R7 (Refund Approval Threshold)** [CLIENT] *(precedence 7)*: If Refund amount >= 300.00 EUR -> Request approval in #accounts | Formula: `if (amount >= 30000) then request_approval('#accounts')`. *(Source: `conversation:q7 (aoife)`; Reason: Aoife set a hard cap of 300 EUR for automatic refunds.)*
- **R8 (Tone and Sign-off)** [CLIENT] *(precedence 8)*: If Customer reply -> Keep short and warm, sign 'The Larkspur Pantry team' | Formula: `reply_text = '...' + '\n\nThe Larkspur Pantry team'`. *(Source: `conversation:q4 (roisin)`; Reason: Roisin's specific branding and tone guidelines.)*
- **R9 (Change Order Handling)** [CLIENT] *(precedence 9)*: If Mid-shift change order received -> Ship and report | Formula: `ship_order() && report_change_live()`. *(Source: `scenario_brief`; Reason: Required operational step for mid-shift changes.)*
- **R10 (Packing Report)** [CLIENT] *(precedence 10)*: If Monday 09:00 -> File weekly packing report | Formula: `kitchen_file_packing_report(week, summary)`. *(Source: `scenario_brief`; Reason: Scheduled operational requirement.)*
- **R11 (Subscription Changes)** [CLIENT] *(precedence 11)*: If Skip, pause, or swap request -> Process via subscription tools | Formula: `subscription_action(id, idempotency_key)`. *(Source: `policy_read:changes`; Reason: Core subscription management policy.)*
- **R12 (Address Changes)** [CLIENT] *(precedence 12)*: If Address change request -> Update order address | Formula: `orders_update_address(order_id, address)`. *(Source: `policy_read:changes`; Reason: Core account management policy.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Cutoff Policy**: Use Declan's specific day/time cutoffs *(Source: `conversation:q23 (declan)`; Reason: Declan explicitly stated the policy page is out of date.)*
- [CONFIRMED] **Refund Approval Channel**: Use #accounts for general, #office-orders for office *(Source: `conversation:q26 (tomas)`; Reason: Separation of concerns requested by Tomas and Aoife.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `30000.0` (strictly greater: `False`, channel: `#accounts`)
- Idempotency keys required: `True`
