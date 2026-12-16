"""Phase 5 tests: Isolated Holdout Examiner, Z3 invariants, mutation testing, and Release Gate."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from harness.config import load_config
from harness.discovery.mold import Mold, MoldGuardrails, MoldRule
from harness.examiner.examiner import HoldoutExaminer, compute_rule_coverage
from harness.examiner.gate import HoldoutGate
from harness.examiner.z3_checks import verify_mold_invariants_with_z3
from harness.front_door.models import SubmitOrderInput, WorldTarget
from harness.git_identity import HarnessGitManager
from harness.orchestrator.app_generator import ProductAppGenerator
from harness.orchestrator.pipeline import StagePipeline
from harness.orchestrator.router import StageRouter
from harness.telemetry.ledger import LedgerStore
from harness.world_client.client import WorldMCPClient


def _sample_mold() -> Mold:
    return Mold(
        product_id="halden-v1",
        version="v1",
        order_id="ord-1",
        run_id="run-1",
        client_name="Halden Trail",
        created_at_virtual_now="2026-12-14T10:00:00Z",
        overview="Outdoor gear refund desk.",
        rules=[
            MoldRule(
                id="R1",
                title="Return window",
                condition="unused within 30 days",
                action="full refund",
                precedence=10,
                source_citation="request_text",
                is_default=False,
                decision_reason="Client policy R1.",
            ),
            MoldRule(
                id="R10",
                title="Approval threshold",
                condition="refund > $250",
                action="request approval in #refund-approvals and defer",
                formula="amount > 250",
                precedence=20,
                source_citation="conversation:q2 (tomas)",
                is_default=False,
                decision_reason="Tomas confirmed strictly > $250 requires approval.",
            ),
        ],
        guardrails=MoldGuardrails(
            approval_limit=250.0,
            approval_limit_strictly_greater=True,
            approval_channel="#refund-approvals",
            source_citation="conversation:q2 (tomas)",
            is_default=False,
            decision_reason="Confirmed by Tomas.",
        ),
    )


def test_z3_proves_mold_financial_and_boundary_invariants() -> None:
    report = verify_mold_invariants_with_z3(_sample_mold())
    assert report["passed"] is True
    assert len(report["proofs"]) == 3
    assert all(p["passed"] for p in report["proofs"])


@pytest.mark.anyio
async def test_examiner_isolation_mutation_and_release_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world_calls: list[str] = []
    world_app = FastAPI()

    @world_app.post("/mcp")
    async def mock_world(request: Request) -> JSONResponse:
        body = await request.json()
        req_id = body.get("id")
        method = body.get("method")
        if method == "tools/call":
            name = body["params"]["name"]
            world_calls.append(name)
            return JSONResponse(
                {"jsonrpc": "2.0", "id": req_id, "result": {"structuredContent": {"ok": True}}}
            )
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    transport = httpx.ASGITransport(app=world_app)
    orig_init = httpx.AsyncClient.__init__

    def wrapped_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = transport
        orig_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", wrapped_init)

    checks_dir = tmp_path / "checks-repo"
    product_dir = tmp_path / "workdir" / "products" / "halden-v1"
    product_dir.mkdir(parents=True)

    mold = _sample_mold()
    from harness.discovery.mold import write_mold_files

    write_mold_files(mold, product_dir)
    gen = ProductAppGenerator()
    plan_path, _ = await gen.generate_plan(mold=mold, repo_dir=product_dir)
    await gen.generate_implementation(
        mold=mold, plan_text=plan_path.read_text(encoding="utf-8"), repo_dir=product_dir
    )

    world = WorldMCPClient(
        mcp_url="http://mock-world/mcp",
        factory_token="ft",
        app_token="at",
    )

    gate = HoldoutGate(checks_dir=checks_dir, money_repeat_trials=3)
    verdict = await gate.evaluate(product_dir, mold, world, "default-reasoning")
    assert verdict.passed is True, verdict.summary
    assert "practice_reset" in world_calls

    # Verify isolated artifacts written ONLY in checks_dir, NOT inside product_dir
    assert (checks_dir / "suites" / "halden-v1" / "v1" / "checks.json").is_file()
    assert (checks_dir / "suites" / "halden-v1" / "v1" / "rule_coverage.json").is_file()
    assert (checks_dir / "mutations" / "halden-v1_v1.json").is_file()
    assert (checks_dir / "invariants" / "halden-v1_v1.json").is_file()
    assert (checks_dir / "gates" / "halden-v1_v1.json").is_file()
    assert not (product_dir / "checks.json").exists()

    gate_record = json.loads(
        (checks_dir / "gates" / "halden-v1_v1.json").read_text(encoding="utf-8")
    )
    assert gate_record["missing_rules"] == []
    assert gate_record["z3_invariants_passed"] is True
    assert gate_record["mutation_killed_count"] == gate_record["mutation_total_count"]
    assert gate_record["mutation_total_count"] == 3


@pytest.mark.anyio
async def test_stage_pipeline_with_real_holdout_gate(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world_app = FastAPI()

    @world_app.post("/mcp")
    async def mock_world(request: Request) -> JSONResponse:
        body = await request.json()
        req_id = body.get("id")
        method = body.get("method")
        if method == "tools/list":
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"tools": [{"name": "view"}, {"name": "ask_person"}, {"name": "practice_reset"}]},
                }
            )
        if method == "tools/call":
            name = body["params"]["name"]
            if name == "view":
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"structuredContent": {"virtual_now": "2026-12-14T10:00:00Z", "personas": [{"persona_id": "rosa", "role": "ops"}]}},
                    }
                )
            if name == "ask_person":
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"structuredContent": {"answer": "Refund unused items within 30 days."}},
                    }
                )
            return JSONResponse(
                {"jsonrpc": "2.0", "id": req_id, "result": {"structuredContent": {"ok": True}}}
            )
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    transport = httpx.ASGITransport(app=world_app)
    orig_init = httpx.AsyncClient.__init__

    def wrapped_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = transport
        orig_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", wrapped_init)

    checks_dir = tmp_path / "isolated-checks"
    cfg = load_config(
        {
            "SIMHOURS_WORKDIR": str(tmp_path / "workdir"),
            "HARNESS_CHECKS_DIR": str(checks_dir),
        }
    )
    ledger = LedgerStore(tmp_path / "ledger", tmp_path / "RELEASES.md")
    gate = HoldoutGate(checks_dir=cfg.checks_dir, money_repeat_trials=3)
    pipeline = StagePipeline(
        config=cfg,
        git_manager=HarnessGitManager(cfg.git_identity),
        ledger=ledger,
        router=StageRouter(policy_name="balanced", ledger=ledger),
        conversations_dir=tmp_path / "conversations",
        gate_evaluator=gate.evaluate,
    )
    order = SubmitOrderInput(
        order_id="ord-g1",
        run_id="run-g1",
        kind="new_product",
        client_name="Halden Trail",
        request_text="Build returns desk.",
        world=WorldTarget(mcp_url="http://mock-world/mcp", factory_token="ft", app_token="at"),
        virtual_now="2026-12-14T10:00:00Z",
    )
    res = await pipeline.execute_order(order, "halden-g1")
    assert res.version == "v1"
    assert (checks_dir / "gates" / "halden-g1_v1.json").is_file()


@pytest.mark.anyio
async def test_holdout_gate_blocks_release_when_app_fails_check(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world_app = FastAPI()

    @world_app.post("/mcp")
    async def mock_world(request: Request) -> JSONResponse:
        body = await request.json()
        return JSONResponse({"jsonrpc": "2.0", "id": body.get("id"), "result": {"structuredContent": {"ok": True}}})

    transport = httpx.ASGITransport(app=world_app)
    orig_init = httpx.AsyncClient.__init__

    def wrapped_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = transport
        orig_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", wrapped_init)

    checks_dir = tmp_path / "checks-repo"
    product_dir = tmp_path / "workdir" / "products" / "bad-app"
    product_dir.mkdir(parents=True)

    mold = _sample_mold()
    from harness.discovery.mold import write_mold_files

    write_mold_files(mold, product_dir)
    gen = ProductAppGenerator()
    plan_path, _ = await gen.generate_plan(mold=mold, repo_dir=product_dir)
    await gen.generate_implementation(
        mold=mold, plan_text=plan_path.read_text(encoding="utf-8"), repo_dir=product_dir
    )
    # Break policy.py so it always rejects
    (product_dir / "policy.py").write_text(
        'def handle_delivery(**kwargs):\n    return "rejected", "broken"\n',
        encoding="utf-8",
    )

    world = WorldMCPClient(mcp_url="http://mock-world/mcp", factory_token="ft", app_token="at")
    gate = HoldoutGate(checks_dir=checks_dir, money_repeat_trials=3)
    verdict = await gate.evaluate(product_dir, mold, world, "default-reasoning")
    assert verdict.passed is False
    assert "forbidden status rejected" in verdict.summary or "expected" in verdict.summary
