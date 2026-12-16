"""Phase 4 tests: product repo creation, stage loop, routing, repair loop, and ledger reconciliation."""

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
from harness.front_door.models import SubmitOrderInput, WorldTarget
from harness.git_identity import HarnessGitManager
from harness.orchestrator.pipeline import GateVerdict, StagePipeline
from harness.orchestrator.router import StageRouter
from harness.telemetry.ledger import LedgerStore


def _create_world_app() -> FastAPI:
    app = FastAPI()

    @app.post("/mcp")
    async def world(request: Request) -> JSONResponse:
        body = await request.json()
        req_id = body.get("id")
        method = body.get("method")
        params = body.get("params") or {}
        if method == "tools/list":
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {
                        "tools": [
                            {"name": "view", "description": "view"},
                            {"name": "ask_person", "description": "ask"},
                            {"name": "payments_refund", "description": "refund"},
                        ]
                    },
                }
            )
        if method == "tools/call":
            name = params.get("name")
            if name == "view":
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "structuredContent": {
                                "virtual_now": "2026-12-14T10:00:00Z",
                                "personas": [{"persona_id": "rosa", "role": "ops"}],
                            }
                        },
                    }
                )
            if name == "ask_person":
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "structuredContent": {"answer": "Close routine tickets cleanly."}
                        },
                    }
                )
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    return app


@pytest.mark.anyio
async def test_stage_pipeline_executes_stages_repairs_and_reconciles_ledger(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    world_app = _create_world_app()
    transport = httpx.ASGITransport(app=world_app)
    orig_init = httpx.AsyncClient.__init__

    def wrapped_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = transport
        orig_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", wrapped_init)

    bare_remote = tmp_path / "remote.git"
    subprocess.run(["git", "init", "--bare", str(bare_remote)], check=True, capture_output=True)

    cfg = load_config(
        {
            "SIMHOURS_WORKDIR": str(tmp_path / "workdir"),
            "SIMHOURS_GIT_REMOTE": str(bare_remote),
            "HARNESS_GIT_AUTHOR_NAME": "harness-bot",
            "HARNESS_GIT_AUTHOR_EMAIL": "harness-bot@example.invalid",
        }
    )
    ledger = LedgerStore(
        ledger_dir=tmp_path / "ledger",
        releases_md_path=tmp_path / "RELEASES.md",
    )
    router = StageRouter(policy_name="all-strong", ledger=ledger)
    routing_change = router.switch_policy(
        "balanced",
        change_id="rc-1",
        reason="Route implement to fast model after plan freezes deterministic boundary.",
        measured_effect="Reduced implement latency and cost while preserving rule accuracy.",
    )
    assert routing_change.to_policy == "balanced"

    gate_calls = 0

    async def fake_gate(repo_dir: Path, mold: Any, world: Any, model: str) -> GateVerdict:
        nonlocal gate_calls
        gate_calls += 1
        # Verify product-local tests actually pass inside repo_dir
        from harness.orchestrator.app_generator import ProductAppGenerator

        ok, out = ProductAppGenerator().run_local_unit_tests(repo_dir)
        assert ok, out
        if gate_calls == 1:
            return GateVerdict(
                passed=False,
                summary="Simulated gate symptom on attempt 1",
                cost_usd=0.002,
                prompt_tokens=50,
                completion_tokens=20,
            )
        return GateVerdict(
            passed=True,
            summary="All checks passed",
            cost_usd=0.002,
            prompt_tokens=50,
            completion_tokens=20,
        )

    pipeline = StagePipeline(
        config=cfg,
        git_manager=HarnessGitManager(cfg.git_identity),
        ledger=ledger,
        router=router,
        conversations_dir=tmp_path / "conversations",
        gate_evaluator=fake_gate,
        push_remote=True,
    )

    order = SubmitOrderInput(
        order_id="ord-1",
        run_id="run-1",
        kind="new_product",
        client_name="Halden Trail",
        request_text="Build a return and refund app.",
        world=WorldTarget(
            mcp_url="http://mock-world/mcp",
            factory_token="ft",
            app_token="at",
        ),
        virtual_now="2026-12-14T10:00:00Z",
    )

    result = await pipeline.execute_order(order, "halden-v1")
    assert result.version == "v1"
    assert (result.repo_dir / "MOLD.yaml").is_file()
    assert (result.repo_dir / "PLAN.md").is_file()
    assert (result.repo_dir / "app.py").is_file()
    assert (result.repo_dir / "policy.py").is_file()
    assert (result.repo_dir / "runtime_lib.py").is_file()

    # Check ledger entries: analyse + plan + (implement + evaluate) x 2 = 6 entries
    entries = ledger.read_product_entries("halden-v1")
    assert len(entries) == 6
    assert [e.stage for e in entries] == [
        "analyse",
        "plan",
        "implement",
        "evaluate",
        "implement",
        "evaluate",
    ]
    assert entries[3].outcome == "failed"
    assert entries[5].outcome == "passed"

    summary = ledger.summarize()
    assert summary["entry_count"] == 6
    assert result.commit_sha in summary["commits"]
    assert summary["total_cost"] == pytest.approx(sum(e.cost for e in entries))
    assert summary["total_tokens"] == sum(e.tokens for e in entries)

    # Verify release commit exists in RELEASES.md and in pushed remote git log
    releases_txt = (tmp_path / "RELEASES.md").read_text(encoding="utf-8")
    assert result.commit_sha in releases_txt
    remote_sha = subprocess.run(
        ["git", "--git-dir", str(bare_remote), "rev-parse", "main"],
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    assert remote_sha == result.commit_sha

    # Verify routing change logged
    changes = ledger.read_routing_changes()
    assert len(changes) == 1
    assert changes[0].change_id == "rc-1"

    # Verify full commit + issue + run + RELEASES.md traceability
    trace = ledger.verify_product_traceability("halden-v1", result.repo_dir)
    assert trace["ok"] is True, trace


def test_copperline_pi_route_and_model_alias_resolution(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("HARNESS_REASONING_MODEL", "gemini-2.5-pro")
    monkeypatch.setenv("HARNESS_FAST_MODEL", "gpt-4o-mini")
    router = StageRouter(policy_name="balanced")
    assert router.route_for("analyse").model == "gemini-2.5-pro"
    assert router.route_for("implement").model == "gpt-4o-mini"

    pi_router = StageRouter(policy_name="copperline-pi")
    impl = pi_router.route_for("implement")
    assert impl.harness == "copperline-pi-router"
