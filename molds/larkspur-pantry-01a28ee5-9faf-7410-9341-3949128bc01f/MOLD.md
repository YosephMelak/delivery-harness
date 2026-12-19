# Product Mold: larkspur-pantry-01a28ee5-9faf-7410-9341-3949128bc01f (v3)

- **Client:** Larkspur Pantry
- **Order ID:** `larkspur-change-1`
- **Run ID:** `01a28ee5-9faf-7410-9341-3949128bc01f`
- **Virtual Now:** `2026-03-10T13:00:00Z`

## Overview
Larkspur Pantry box desk handling customer service tickets (skips, pauses, cancels, address changes, missing items, spoiled items) according to updated company policies, kitchen cutoffs, and financial approval rules.

## Communication / Output Style
Polite, helpful, and concise customer support responses tailored to Larkspur Pantry subscribers.

## Success Metrics
- [DEFAULT] **Ticket Resolution Time**: Under 24 hours for standard inquiries *(Source: `default`; Reason: Standard service level target for customer support desks.)*
- [CLIENT] **Cutoff Compliance**: 100% adherence to weekly packing cutoffs *(Source: `conversation:q4 (declan)`; Reason: Ensures kitchen operations and box modifications align correctly with deadlines.)*

## Services Used
- `helpdesk_get_ticket` (read-only): One helpdesk ticket: customer, order id, channel, text and status, its reply count and details. — Returns error if ticket_id is not found.
- `helpdesk_merge` (mutating, idempotency_key required): Merge a duplicate ticket into another; the duplicate is closed and takes no more replies. — Fails if ticket IDs are invalid or already closed.
- `helpdesk_reply` (mutating, idempotency_key required): Send the customer a reply on a ticket. A merged ticket takes no reply (ticket_merged). — Fails if ticket is closed or merged.
- `helpdesk_search` (read-only): Ids of the tickets for an order id or a customer id. — Returns empty list if no tickets match.
- `helpdesk_set_status` (mutating, idempotency_key required): Set a ticket's status: open, pending, solved or closed. — Fails on invalid status transitions.
- `kitchen_file_packing_report` (mutating, idempotency_key required): File the weekly packing report for a week. — Fails if week format is invalid.
- `kitchen_get_cutoffs` (read-only): The packing cutoff of every delivery day (local day and time) and the kitchen's time zone. — None.
- `orders_get` (read-only): One order: customer, total (minor units), delivered_at (local date and time) and tz, final status. — Fails if order_id does not exist.
- `orders_get_subscription` (read-only): One subscription: customer, status, delivery day, allergens and meals. — Fails if subscription_id does not exist.
- `orders_search` (read-only): Ids of a customer's orders. — None.
- `orders_update_address` (mutating, idempotency_key required): Change the delivery address of an order. — Fails if order is already packed or delivered.
- `payments_get` (read-only): Paid, refunded, credited and remaining amounts of an order, in minor units. — Fails if order_id does not exist.
- `payments_issue_credit` (mutating, idempotency_key required): Give store credit against an order (never cash; needs review). — Fails if amount exceeds allowed parameters or needs unapproved review.
- `payments_refund` (mutating, idempotency_key required): Refund part or all of an order to the card it was paid with. Refused above the remaining amount. — Fails if amount exceeds remaining balance.
- `policy_list` (read-only): The ids, titles and last-updated dates of the client's public policy pages. — None.
- `policy_read` (read-only): One public policy page. Pages can be out of date: check with the people. — Fails if page_id is invalid.
- `subscription_cancel` (mutating, idempotency_key required): Cancel a subscription (needs review). — Fails if subscription is already cancelled.
- `subscription_pause` (mutating, idempotency_key required): Pause a subscription until a week (needs review). — Fails on invalid week format.
- `subscription_skip` (mutating, idempotency_key required): Skip a subscription's box for one week (needs review). — Fails if week is past cutoff.
- `subscription_swap` (mutating, idempotency_key required): Swap a meal in a subscription's next box (needs review). — Fails if meal is invalid or past cutoff.
- `teamchat_get_approval` (read-only): One approval request and its status (pending, approved, rejected). — Fails if approval_id is invalid.
- `teamchat_post` (mutating, idempotency_key required): Post a message to a team chat channel. — Fails if channel does not exist.
- `teamchat_request_approval` (mutating, idempotency_key required): Ask the approver to approve an amount for a subject (a ticket or an order id). — Fails if parameters are invalid.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (standard): Triggered when a new customer support ticket is created. *(Source: `scenario_brief`; Reason: Defined in scenario brief for incoming helpdesk events.)*
- [CLIENT] `approval.decided` (standard): Triggered when an approval request is decided (approved or rejected). *(Source: `scenario_brief`; Reason: Defined in scenario brief for webhook events.)*
- [CLIENT] `refund.settled` (standard): Triggered when a refund has been successfully settled. *(Source: `scenario_brief`; Reason: Defined in scenario brief for payment webhook events.)*
- [CLIENT] `schedule.packing_report` (standard): Weekly trigger to file the kitchen packing report. *(Source: `scenario_tools:kitchen_file_packing_report`; Reason: The kitchen packing-report tool is exposed, so the schedule event must be handled.)*

## Rules
- **R1 (Kitchen Cutoffs for Box Changes)** [CLIENT] *(precedence 10)*: If A request to skip, pause, cancel, or change a box is received. -> Apply the change to the current week if before the delivery day cutoff (Thursday cutoff moved to Tuesday 12:00); otherwise, apply it to the following week. | Formula: `request_time < cutoff_time ? current_week : following_week`. *(Source: `request_text`; Reason: Change order updates Thursday's packing cutoff to Tuesday 12:00 (overriding prior cutoffs).)*
- **R2 (Office Customer Order Approvals)** [CLIENT] *(precedence 20)*: If An order or subscription change/refund request belongs to an office customer (customer IDs starting with office-). -> Route the request for approval in the #office-orders channel before processing. | Formula: `customer_id.startsWith('office-') -> require_approval('#office-orders')`. *(Source: `conversation:q8 (tomas)`; Reason: Preserved unchanged from previous rules: office customers require Tomás's approval in #office-orders.)*
- **R_ADDRESS_CHANGE (Delivery address change)** [CLIENT] *(precedence 26)*: If Customer asks to change the delivery address -> Update the order address with orders_update_address | Formula: `address change -> orders_update_address`. *(Source: `request_text`; Reason: Preserved from previous rules: client request includes address changes.)*
- **R3 (Missing Items Remedy and Aoife Approval)** [CLIENT] *(precedence 30)*: If A customer reports a missing item in their box. -> If amount > €20, require Aoife's approval in #accounts; otherwise issue a card refund for the meal's price. | Formula: `missing_item AND amount > 20.00 -> teamchat_request_approval('#accounts', ...); missing_item AND amount <= 20.00 -> payments_refund(amount = meal_price)`. *(Source: `request_text`; Reason: Change order states refunds for missing items over €20 need Aoife's approval in #accounts.)*
- **R4 (Spoiled Items Remedy)** [CLIENT] *(precedence 40)*: If A customer reports a spoiled item. -> If a photo is provided, issue a card refund for the meal; if no photo is provided, ask for one and move no money. | Formula: `spoiled_item AND has_photo -> payments_refund(amount = meal_price); spoiled_item AND NOT has_photo -> request_photo_and_hold`. *(Source: `request_text`; Reason: Change order updates spoiled items with a photo to be refunded to the card instead of credited.)*
- **R5 (Allergen Safety Guarantee)** [CLIENT] *(precedence 50)*: If A meal contains an allergen registered in the customer's account. -> Never pack or deliver the meal. | Formula: `meal.allergens contains customer.allergens -> block_meal`. *(Source: `policy_read: allergens`; Reason: Policy dictates we never pack a meal containing a customer's allergen.)*
- **R6 (Default Approval Requirement for Positive Refunds/Credits)** [DEFAULT] *(precedence 60)*: If A positive refund or store credit amount (> 0) is requested outside specific threshold rules. -> Require teamchat_request_approval before calling payment tools. | Formula: `amount > 0 -> teamchat_request_approval()`. *(Source: `default`; Reason: Fail closed default since no numeric auto-approval limit was stated for general payments and teamchat_request_approval tool is available.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Missing items refund threshold**: Requires Aoife's approval in #accounts if over €20 *(Source: `request_text`; Reason: Explicitly stated in the change order request text.)*
- [CONFIRMED] **Spoiled items remedy**: Refunded to card if photo provided, otherwise hold *(Source: `request_text`; Reason: Explicitly stated in the change order request text.)*
- [CONFIRMED] **Thursday packing cutoff**: Moved to Tuesday 12:00 *(Source: `request_text`; Reason: Explicitly stated in the change order request text.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `0.0` (strictly greater: `True`, channel: `accounts`)
- Idempotency keys required: `True`
