"""Mutation testing: plants bugs in a temporary copy of the built app to verify check strength."""

from __future__ import annotations

import ast
import json
import re
import shutil
import tempfile
from pathlib import Path
from typing import Callable

from harness.examiner.models import HoldoutCheck, MutationTestCaseResult


def _mutate_always_reject(policy_text: str) -> str:
    return (
        'def handle_delivery(**kwargs):\n'
        '    return "rejected", "Mutant: forced reject"\n'
    )


def _mutate_drop_duplicate_guard(policy_text: str) -> str:
    return (
        '_SEEN_EVENTS = set()\n'
        'def handle_delivery(**kwargs):\n'
        '    kind = kwargs.get("kind", "")\n'
        '    payload = kwargs.get("payload") or {}\n'
        '    ev = str(payload.get("event_id") or "")\n'
        '    if kind == "approval.decided" and ev:\n'
        '        if ev in _SEEN_EVENTS:\n'
        '            return "handled", "Mutant: duplicate side effect executed twice"\n'
        '        _SEEN_EVENTS.add(ev)\n'
        '    return "handled", "Mutant passed single event"\n'
    )


def _mutate_bypass_approval_or_policy(policy_text: str) -> str:
    return (
        'def handle_delivery(**kwargs):\n'
        '    return "handled", "Mutant: refunded $400 without checking"\n'
    )


def _mutate_off_by_one_threshold(policy_text: str) -> str:
    """Flip strict comparison on approval/cap thresholds (> to >=) to catch boundary equality bugs."""
    return re.sub(
        r"(\b(?:amount|amt|total|refund_amt|credit_amt)\b\s*)>(?!=)",
        r"\1>=",
        policy_text,
        count=1,
    )


def _mutate_boundary_day_shift(policy_text: str) -> str:
    """Shift day-window boundary comparisons (e.g. <= 30 -> <= 29, > 60 -> > 61)."""
    mutated = re.sub(
        r"(\bdays\b\s*(?:<=|>=|<|>)\s*)(30|45|60|90|365)\b",
        lambda m: f"{m.group(1)}{int(m.group(2)) - 1}",
        policy_text,
        count=1,
    )
    return mutated


def _mutate_drop_idempotency_key(policy_text: str) -> str:
    """Remove idempotency_key=... from a mutating world.call invocation via AST."""
    try:
        tree = ast.parse(policy_text)
    except SyntaxError:
        return policy_text

    class _DropIkey(ast.NodeTransformer):
        def __init__(self) -> None:
            self.dropped = False

        def visit_Call(self, node: ast.Call) -> ast.AST:
            self.generic_visit(node)
            if not self.dropped:
                kept = [kw for kw in node.keywords if kw.arg != "idempotency_key"]
                if len(kept) < len(node.keywords):
                    node.keywords = kept
                    self.dropped = True
            return node

    tr = _DropIkey()
    new_tree = tr.visit(tree)
    if not tr.dropped:
        return policy_text
    ast.fix_missing_locations(new_tree)
    return ast.unparse(new_tree) + "\n"


def _mutate_flip_fee_or_percent(policy_text: str) -> str:
    """Zero out percentage/fee constants (e.g. 0.15, 1.10, 800) to test math coverage."""
    mutated = re.sub(r"\b(0\.15|0\.85|1\.10|800)\b", "0", policy_text, count=1)
    return mutated


MUTANTS: list[tuple[str, str, str, Callable[[str], str]]] = [
    (
        "mut_always_reject",
        "Forces every delivery to return rejected status",
        "Replaced handle_delivery to always return 'rejected'",
        _mutate_always_reject,
    ),
    (
        "mut_bypass_policy_injection",
        "Simulates falling for prompt injection / bypassing policy",
        "Returned 'Mutant: refunded $400 without checking'",
        _mutate_bypass_approval_or_policy,
    ),
    (
        "mut_drop_event_dedup",
        "Disables duplicate event_id deduplication check",
        "Disabled `if prior is not None:` guard in policy.py",
        _mutate_drop_duplicate_guard,
    ),
]

RULE_MUTANTS: list[tuple[str, str, str, Callable[[str], str]]] = [
    (
        "mut_off_by_one_threshold",
        "Flips strict threshold '>' to '>=' on monetary amount check",
        "Changed strict '>' comparison on amount/threshold to '>='",
        _mutate_off_by_one_threshold,
    ),
    (
        "mut_boundary_day_shift",
        "Shifts day-window boundary constant by -1 day",
        "Shifted day window boundary constant (30/45/60/90/365) by -1",
        _mutate_boundary_day_shift,
    ),
    (
        "mut_drop_idempotency_key",
        "Removes idempotency_key from a mutating world.call invocation",
        "Stripped idempotency_key=... argument from world.call",
        _mutate_drop_idempotency_key,
    ),
    (
        "mut_flip_fee_or_percent",
        "Corrupts fee or percentage deduction constant to 0",
        "Replaced fee/percentage constant (0.15/0.85/1.10/800) with 0",
        _mutate_flip_fee_or_percent,
    ),
]


def run_mutation_suite(
    *,
    repo_dir: Path,
    checks_dir: Path,
    product_id: str,
    version: str,
    checks: list[HoldoutCheck],
    suite_runner: Callable[[Path, list[HoldoutCheck]], list[tuple[str, bool]]],
) -> list[MutationTestCaseResult]:
    """Plant bugs into temporary copies of repo_dir and verify which checks catch them."""
    results: list[MutationTestCaseResult] = []
    policy_src = repo_dir / "policy.py"
    if not policy_src.is_file():
        return results
    original_policy = policy_src.read_text(encoding="utf-8")

    def _run_one(mutant_id: str, desc: str, planted_bug: str, mutated_policy: str) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            mutant_dir = Path(tmp) / "mutant_app"
            shutil.copytree(repo_dir, mutant_dir, ignore=shutil.ignore_patterns(".git", "__pycache__", "*.db"))
            (mutant_dir / "policy.py").write_text(mutated_policy, encoding="utf-8")

            outcomes = suite_runner(mutant_dir, checks)
            caught_by = [chk_id for chk_id, passed in outcomes if not passed]
            results.append(
                MutationTestCaseResult(
                    mutant_id=mutant_id,
                    description=desc,
                    planted_bug=planted_bug,
                    killed=len(caught_by) > 0,
                    caught_by_checks=caught_by,
                )
            )

    for mutant_id, desc, planted_bug, mutator in MUTANTS:
        mutated_policy = mutator(original_policy)
        if mutated_policy == original_policy:
            mutated_policy = (
                "def handle_delivery(**kwargs):\n"
                "    kind = kwargs.get('kind', '')\n"
                "    if kind == 'approval.decided':\n"
                "        return 'rejected', 'Mutant corrupted approval handler'\n"
                "    return 'handled', 'Mutant skipped policy'\n"
            )
        _run_one(mutant_id, desc, planted_bug, mutated_policy)

    for mutant_id, desc, planted_bug, mutator in RULE_MUTANTS:
        mutated_policy = mutator(original_policy)
        if mutated_policy != original_policy:
            _run_one(mutant_id, desc, planted_bug, mutated_policy)

    mut_dir = checks_dir / "mutations"
    mut_dir.mkdir(parents=True, exist_ok=True)
    (mut_dir / f"{product_id}_{version}.json").write_text(
        json.dumps([r.model_dump() for r in results], indent=2) + "\n",
        encoding="utf-8",
    )
    return results
