"""Formal logic verification of numeric/policy invariants using the Z3 SMT solver."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

import z3

from harness.discovery.mold import Mold


@dataclass(frozen=True)
class InvariantProofResult:
    name: str
    passed: bool
    detail: str


def verify_mold_invariants_with_z3(mold: Mold) -> dict[str, Any]:
    """Check provable financial and threshold invariants from the Mold using Z3."""
    results: list[InvariantProofResult] = []

    # 1. Refund/credit cap invariant:
    # For any paid >= 0, already_refunded in [0, paid], deduction >= 0,
    # capped_amount = min(max(0, raw_amount - deduction), paid - already_refunded)
    # Prove it is impossible for capped_amount > paid - already_refunded or capped_amount < 0.
    paid = z3.Real("paid")
    already_refunded = z3.Real("already_refunded")
    raw_amount = z3.Real("raw_amount")
    deduction = z3.Real("deduction")
    remaining = paid - already_refunded
    net = z3.If(raw_amount - deduction > 0, raw_amount - deduction, z3.RealVal(0))
    capped = z3.If(net <= remaining, net, remaining)

    s1 = z3.Solver()
    s1.add(paid >= 0, already_refunded >= 0, already_refunded <= paid, raw_amount >= 0, deduction >= 0)
    s1.add(z3.Or(capped > remaining, capped < 0))
    res1 = s1.check()
    results.append(
        InvariantProofResult(
            name="cap_never_exceeds_remaining_paid",
            passed=(res1 == z3.unsat),
            detail="Proved unsat for refund > paid - already_refunded or refund < 0."
            if res1 == z3.unsat
            else f"Counterexample found: {s1.model()}",
        )
    )

    # 2. Approval threshold boundary invariant (if approval_limit is set):
    # Verify strictly-greater vs >= boundary has no ambiguity: exact threshold never triggers strictly-greater approval.
    limit_val = mold.guardrails.approval_limit
    if limit_val is not None:
        amt = z3.Real("amount")
        limit = z3.RealVal(str(limit_val))
        needs_approval = (
            amt > limit if mold.guardrails.approval_limit_strictly_greater else amt >= limit
        )
        s2 = z3.Solver()
        s2.add(amt == limit)
        if mold.guardrails.approval_limit_strictly_greater:
            s2.add(needs_approval)
            expected_unsat = True
            desc = f"Proved exact amount == {limit_val} does not trigger strictly-greater approval."
        else:
            s2.add(z3.Not(needs_approval))
            expected_unsat = True
            desc = f"Proved exact amount == {limit_val} triggers >= approval."
        res2 = s2.check()
        results.append(
            InvariantProofResult(
                name="approval_threshold_boundary",
                passed=(res2 == z3.unsat) if expected_unsat else (res2 == z3.sat),
                detail=desc if res2 == z3.unsat else f"Counterexample: {s2.model()}",
            )
        )

    # 3. Partial kit proration conservation invariant:
    # For part_list > 0, other_list > 0, kit_price >= 0:
    # part_share + other_share == kit_price (exact arithmetic before rounding/deductions).
    kit_price = z3.Real("kit_price")
    part_list = z3.Real("part_list")
    other_list = z3.Real("other_list")
    total_list = part_list + other_list
    part_share = kit_price * part_list / total_list
    other_share = kit_price * other_list / total_list
    s3 = z3.Solver()
    s3.add(kit_price >= 0, part_list > 0, other_list > 0)
    s3.add(part_share + other_share != kit_price)
    res3 = s3.check()
    results.append(
        InvariantProofResult(
            name="kit_proration_conservation",
            passed=(res3 == z3.unsat),
            detail="Proved kit part shares sum exactly to kit_price."
            if res3 == z3.unsat
            else f"Counterexample: {s3.model()}",
        )
    )

    all_passed = all(r.passed for r in results)
    return {
        "passed": all_passed,
        "proofs": [asdict(r) for r in results],
    }
