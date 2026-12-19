"""Local proof that Larkspur smoke/mold gaps are closed without a live agent run."""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from harness.discovery.engine import DiscoveryEngine, PlannedQuestion
from harness.discovery.mold import load_mold
from harness.orchestrator.app_generator import LAST_CHANCE_POLICY_PY, ProductAppGenerator

SAVED_MOLD = (
    Path(__file__).resolve().parents[1]
    / "workdir"
    / "products"
    / "larkspur-pantry-01a28e5c-fe88-74aa-832d-9421d88dd33b"
)
CURRENT_V2_MOLD = (
    Path(__file__).resolve().parents[1]
    / "workdir"
    / "products"
    / "larkspur-pantry-01a28ee5-9faf-7410-9341-3949128bc01f"
)
SAVED_TURNS = (
    Path(__file__).resolve().parents[1]
    / "conversations"
    / "01a28e5c-fe88-74aa-832d-9421d88dd33b_larkspur-order-1.jsonl"
)
REQUEST_TEXT = (
    "Customers write to us to skip, pause, cancel, change addresses, swap meals "
    "and complain about missing or spoiled items. Build a box desk that handles "
    "these tickets end to end in our systems and keeps the kitchen and accounts right. "
    "Talk to the team."
)


def _saved_turns() -> list[SimpleNamespace]:
    turns: list[SimpleNamespace] = []
    for line in SAVED_TURNS.read_text(encoding="utf-8").splitlines():
        if line.strip():
            turns.append(SimpleNamespace(**json.loads(line)))
    return turns


@pytest.mark.skipif(not SAVED_MOLD.joinpath("MOLD.yaml").is_file(), reason="saved Larkspur mold missing")
def test_last_chance_policy_passes_saved_larkspur_smoke() -> None:
    mold = load_mold(SAVED_MOLD)
    err = ProductAppGenerator._smoke_test_policy(LAST_CHANCE_POLICY_PY, mold)
    assert err is None, err


@pytest.mark.skipif(not CURRENT_V2_MOLD.joinpath("MOLD.yaml").is_file(), reason="current Larkspur v2 mold missing")
def test_last_chance_policy_passes_current_v2_smoke() -> None:
    mold = load_mold(CURRENT_V2_MOLD)
    err = ProductAppGenerator._smoke_test_policy(LAST_CHANCE_POLICY_PY, mold)
    assert err is None, err


@pytest.mark.skipif(not SAVED_MOLD.joinpath("MOLD.yaml").is_file(), reason="saved Larkspur mold missing")
def test_completed_larkspur_mold_restores_dropped_rules() -> None:
    mold = load_mold(SAVED_MOLD)
    completed = DiscoveryEngine.complete_mold_from_evidence(
        mold,
        request_text=REQUEST_TEXT,
        policy_docs=[],
        turns=_saved_turns(),
    )
    kinds = {dk.kind for dk in completed.delivery_kinds}
    rules_blob = " ".join(
        f"{r.id} {r.title} {r.condition} {r.action}" for r in completed.rules
    ).lower()
    assert "approval.decided" in kinds
    assert "missing" in rules_blob
    assert "spoil" in rules_blob
    assert "skip" in rules_blob
    assert "address" in rules_blob
    err = ProductAppGenerator._smoke_test_policy(LAST_CHANCE_POLICY_PY, completed)
    assert err is None, err


def test_repeat_deflections_are_dropped() -> None:
    turns = [
        SimpleNamespace(
            persona_id="declan",
            question="What are the primary KPIs for kitchen operations regarding box accuracy?",
            answer="Ask me about the kitchen, cutoffs or what goes in a box.",
        )
    ]
    kept = DiscoveryEngine._drop_repeat_deflections(
        [
            PlannedQuestion(
                "declan",
                "What are the specific KPIs for kitchen operations regarding box accuracy?",
            ),
            PlannedQuestion(
                "declan",
                "What are the packing cutoff day and time for each delivery day?",
            ),
        ],
        turns,
    )
    texts = [q.question.lower() for q in kept]
    assert not any("kpi" in q for q in texts)
    assert any("cutoff" in q for q in texts)


@pytest.mark.anyio
async def test_broken_llm_uses_last_chance_policy(tmp_path: Path) -> None:
    from harness.discovery.mold import write_mold_files

    mold = load_mold(SAVED_MOLD)

    class _BrokenLLM:
        async def complete(self, **kwargs):  # noqa: ANN003
            from harness.llm import LLMResponse

            return LLMResponse(
                text='```python\ndef handle_delivery(**kw):\n    return ("handled", "No action taken")\n```',
                model="broken-llm",
                prompt_tokens=1,
                completion_tokens=1,
                cost_usd=0.0,
                duration_ms=1.0,
            )

    write_mold_files(mold, tmp_path)
    gen = ProductAppGenerator(llm=_BrokenLLM())
    await gen.generate_implementation(mold=mold, plan_text="# Plan", repo_dir=tmp_path)
    policy = (tmp_path / "policy.py").read_text(encoding="utf-8")
    assert "Last-chance deterministic policy" in policy
    assert ProductAppGenerator._smoke_test_policy(policy, mold) is None


def test_high_signal_questions_cover_hidden_larkspur_rules() -> None:
    personas = [
        {"id": "roisin", "role": "support lead", "ask_about": "tickets"},
        {"id": "aoife", "role": "finance", "ask_about": "refunds"},
        {"id": "declan", "role": "kitchen", "ask_about": "cutoffs"},
        {"id": "tomas", "role": "office accounts", "ask_about": "office"},
    ]
    engine = DiscoveryEngine()
    questions = engine._high_signal_questions(
        personas=personas,
        request_text=REQUEST_TEXT,
        scenario_tools=[{"name": "helpdesk_merge"}, {"name": "teamchat_request_approval"}],
        is_change=False,
    )
    blob = " ".join(q.question.lower() for q in questions)
    assert "approval" in blob
    assert "missing versus spoiled" in blob
    assert "cutoff" in blob
    assert "office" in blob
    assert "twice" in blob
    assert "meal price" in blob


@pytest.mark.skipif(not SAVED_MOLD.joinpath("MOLD.yaml").is_file(), reason="saved Larkspur mold missing")
def test_complete_mold_restores_approval_limit_and_merge() -> None:
    mold = load_mold(SAVED_MOLD)
    data = mold.model_dump()
    data["guardrails"]["approval_limit"] = 0.0
    stripped = type(mold).model_validate(data)
    completed = DiscoveryEngine.complete_mold_from_evidence(
        stripped,
        request_text=REQUEST_TEXT,
        policy_docs=[],
        turns=_saved_turns(),
    )
    assert completed.guardrails.approval_limit == 300.0
    rules_blob = " ".join(f"{r.id} {r.title} {r.action}" for r in completed.rules).lower()
    assert "merge" in rules_blob
    assert "office-" in rules_blob
