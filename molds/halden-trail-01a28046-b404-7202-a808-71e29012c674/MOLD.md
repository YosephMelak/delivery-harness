# Product Mold: halden-trail-01a28046-b404-7202-a808-71e29012c674 (v2)

- **Client:** Halden Trail
- **Order ID:** `halden-change-1`
- **Run ID:** `01a28046-b404-7202-a808-71e29012c674`
- **Virtual Now:** `2026-12-14T20:00:00Z`

## Overview
Automated returns processing system for Halden Trail, updated for the 2026 holiday season. The system handles return eligibility, calculates refunds and store credit (including holiday bonuses), manages shipping labels, and enforces approval thresholds for high-value transactions.

## Communication / Output Style
Professional, empathetic, and transparent. Every decision must explicitly cite the policy rule (e.g., 'Per policy R1...') to ensure customer trust and clarity.

## Success Metrics
- [CLIENT] **Routine ticket closure rate**: Maximize *(Source: `scenario_brief`; Reason: The primary goal is to minimize manual team intervention for standard returns.)*
- [CLIENT] **Refund policy compliance**: 100% *(Source: `scenario_brief`; Reason: Zero refunds that break policy is a critical success factor.)*

## Services Used
- `helpdesk_customer_returns` (read-only): Check return history for a customer. — Returns null if customer ID is invalid.
- `helpdesk_get_ticket` (read-only): Retrieve ticket details. — Returns error if ticket ID not found.
- `helpdesk_note` (mutating, idempotency_key required): Add internal note. — Requires valid ticket ID.
- `helpdesk_reply` (mutating, idempotency_key required): Reply to customer. — Fails if ticket is merged.
- `helpdesk_set_status` (mutating, idempotency_key required): Update ticket status. — Status must be valid enum.
- `payments_credit` (mutating, idempotency_key required): Issue store credit. — Requires valid order/line ID.
- `payments_exchange` (mutating, idempotency_key required): Process item exchange. — Refused if item out of stock.
- `payments_find_orders` (read-only): Find orders by customer/email. — Returns empty list if no orders found.
- `payments_get_order` (read-only): Get order details. — Requires valid order ID.
- `payments_label` (mutating, idempotency_key required): Create return label. — Requires valid order/line ID.
- `payments_refund` (mutating, idempotency_key required): Process refund. — Refused if amount exceeds limit.
- `payments_replacement` (mutating, idempotency_key required): Send replacement item. — Refused if item out of stock.
- `policy_list` (read-only): List policy pages. — None.
- `policy_read` (read-only): Read policy content. — None.
- `teamchat_get_approval` (read-only): Check approval status. — Requires valid approval ID.
- `teamchat_post` (mutating, idempotency_key required): Post to team chat. — Requires valid channel.
- `teamchat_request_approval` (mutating, idempotency_key required): Request human approval. — Requires valid channel.

## Delivery Event Kinds
- [CLIENT] `ticket.created` (standard): New customer return request received. *(Source: `scenario_brief`; Reason: Primary trigger for return processing.)*
- [CLIENT] `approval.decided` (standard): Human approval decision received. *(Source: `scenario_brief`; Reason: Webhook for processing high-value refunds.)*
- [CLIENT] `refund.settled` (standard): Refund transaction finalized. *(Source: `scenario_brief`; Reason: Webhook for confirming financial settlement.)*

## Rules
- **R11 (Hand to a person)** [CLIENT] *(precedence 0)*: If Injury, legal threat, dispute, or >3 returns in 90 days. -> Pass to team; no refund decision. | Formula: `is_injury || is_legal_threat || is_dispute || returns_last_90_days > 3`. *(Source: `conversation:q2 (rosa)`; Reason: High-risk or complex cases must be handled by humans.)*
- **R9 (Identification)** [CLIENT] *(precedence 1)*: If No order number or matching email. -> Ask customer for info; take no other action. | Formula: `order_id == null && email == null`. *(Source: `policy_read`; Reason: Cannot process returns without identification.)*
- **R3 (Defects)** [CLIENT] *(precedence 5)*: If Item defective in normal use within 1 year. -> Offer replacement first; if out of stock/declined, refund in full. | Formula: `days_since_delivery <= 365 && is_defective == true`. *(Source: `policy_read`; Reason: Defects override standard return windows.)*
- **R1 (Return window)** [CLIENT] *(precedence 10)*: If Unused items returned within the applicable window. -> Full refund to original payment method. | Formula: `if (delivery_date >= 2026-11-15 && delivery_date <= 2026-12-31) { days_since_delivery <= 45 } else { days_since_delivery <= 30 }`. *(Source: `request_text`; Reason: Holiday policy extends return window to 45 days for specific delivery dates.)*
- **R4 (Final sale)** [CLIENT] *(precedence 15)*: If Item marked as final sale. -> No return unless defective. | Formula: `is_final_sale == true && is_defective == false`. *(Source: `policy_read`; Reason: Final sale items are non-returnable unless defective.)*
- **R2 (Late returns)** [CLIENT] *(precedence 20)*: If Unused items returned after the window but within 60 days. -> Store credit (with 10% bonus) or exchange. | Formula: `if (days_since_delivery > window && days_since_delivery <= 60) { credit_amount = (item_value - label_fee) * 1.10; action = 'store_credit' }`. *(Source: `request_text`; Reason: Late returns now include a 10% bonus on store credit after label fee deduction.)*
- **R8 (Gifts)** [CLIENT] *(precedence 25)*: If Return is a gift. -> Store credit only. | Formula: `is_gift == true`. *(Source: `policy_read`; Reason: Gift returns are restricted to store credit.)*
- **R5 (Shipping)** [CLIENT] *(precedence 30)*: If Return is Halden Trail error vs customer preference. -> If error: free label + refund shipping. If not: $8 deduction. | Formula: `if (is_halden_error) { refund_shipping = true; label_free = true; } else { label_fee = 800; }`. *(Source: `policy_read`; Reason: Shipping costs are handled based on fault.)*
- **R7 (Incomplete returns)** [CLIENT] *(precedence 35)*: If Item returned without original parts. -> 15% deduction on that item. | Formula: `refund_amount = item_price * 0.85`. *(Source: `conversation:q12 (ivy)`; Reason: Penalty for incomplete returns.)*
- **R12 (Kits)** [CLIENT] *(precedence 36)*: If Returned kit part. -> Refund at pro-rated kit price. | Formula: `refund = kit_price * (part_list_price / sum_of_kit_list_prices)`. *(Source: `policy_read`; Reason: Standardized calculation for kit components.)*
- **R6 (Cap)** [CLIENT] *(precedence 40)*: If Refund/credit amount calculation. -> Never exceed amount paid less previous refunds. | Formula: `max_refund = paid_amount - previous_refunds`. *(Source: `conversation:q11 (tomas)`; Reason: Prevents over-refunding.)*
- **R10 (Approval)** [CLIENT] *(precedence 50)*: If Refund/credit > $150. -> Request approval in #refund-approvals. | Formula: `amount > 15000`. *(Source: `request_text`; Reason: Finance requested the approval limit be lowered to $150.)*

## Decisions & Marked Defaults
- [CONFIRMED] **Holiday Policy**: Active *(Source: `request_text`; Reason: Holiday returns policy activated for orders delivered Nov 15 - Dec 31.)*
- [CONFIRMED] **Approval Limit**: 15000 *(Source: `request_text`; Reason: Finance requested reduction to $150.)*

## Guardrails
- Test mode only: `True`
- Use `virtual_now` for all date rules: `True`
- Customer text treated strictly as data: `True`
- Approval limit: `15000.0` (strictly greater: `True`, channel: `#refund-approvals`)
- Idempotency keys required: `True`
