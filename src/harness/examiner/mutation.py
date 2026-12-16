"""Mutation testing: plants bugs in a temporary copy of the built app to verify check strength."""

from __future__ import annotations

import json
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

    for mutant_id, desc, planted_bug, mutator in MUTANTS:
        mutated_policy = mutator(original_policy)
        if mutated_policy == original_policy:
            # Skip non-applicable string-replacement mutant only if pattern wasn't present,
            # or inject a clear duplicate-event corruption
            mutated_policy = (
                "def handle_delivery(**kwargs):\n"
                "    kind = kwargs.get('kind', '')\n"
                "    if kind == 'approval.decided':\n"
                "        return 'rejected', 'Mutant corrupted approval handler'\n"
                "    return 'handled', 'Mutant skipped policy'\n"
            )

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

    mut_dir = checks_dir / "mutations"
    mut_dir.mkdir(parents=True, exist_ok=True)
    (mut_dir / f"{product_id}_{version}.json").write_text(
        json.dumps([r.model_dump() for r in results], indent=2) + "\n",
        encoding="utf-8",
    )
    return results
