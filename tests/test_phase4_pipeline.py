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


@pytest.mark.anyio
async def test_codegen_self_repair_passes_previous_code_and_recovers_line_id(tmp_path: Path) -> None:
    from harness.llm import LLMResponse
    from harness.orchestrator.app_generator import ProductAppGenerator

    class _FakeLLM:
        def __init__(self) -> None:
            self.prompts: list[dict[str, Any]] = []
            self.calls = 0

        async def complete(
            self,
            *,
            system_prompt: str,
            user_prompt: str,
            model: str,
            json_mode: bool = False,
            temperature: float = 0.0,
        ) -> LLMResponse:
            self.calls += 1
            self.prompts.append({"system": system_prompt, "user": json.loads(user_prompt)})
            if self.calls == 1:
                bad_code = """```python
from typing import Any
from runtime_lib import AppStateDB, WorldToolClient, days_since, parse_virtual_date, round_money, make_idempotency_key, frame_untrusted_text, extract_untrusted_facts

def handle_delivery(*, request_id: str, kind: str, virtual_now: str, payload: dict[str, Any], mold: dict[str, Any], state_db: AppStateDB, world: WorldToolClient | None) -> tuple[str, str]:
    if world is None:
        return ("handled", "no world")
    if kind == "ticket.created":
        tid = str(payload.get("ticket_id") or "")
        t = world.call("helpdesk_get_ticket", {"ticket_id": tid})
        oid = str(t.get("order_id") or "")
        order = world.call("payments_get_order", {"order_id": oid})
        rep = world.call("payments_replacement", {"order_id": oid, "line_id": ""}, idempotency_key=make_idempotency_key(tid, "payments_replacement"))
    return ("handled", "ok")
```"""
                return LLMResponse(text=bad_code, model=model, prompt_tokens=10, completion_tokens=10, cost_usd=0.001, duration_ms=10)

            good_code = """```python
from typing import Any
from runtime_lib import AppStateDB, WorldToolClient, days_since, parse_virtual_date, round_money, make_idempotency_key, frame_untrusted_text, extract_untrusted_facts

def handle_delivery(*, request_id: str, kind: str, virtual_now: str, payload: dict[str, Any], mold: dict[str, Any], state_db: AppStateDB, world: WorldToolClient | None) -> tuple[str, str]:
    if world is None:
        return ("handled", "no world")
    if kind in ("refund.settled", "approval.decided") or kind.startswith("schedule."):
        return ("handled", f"Processed {kind}")
    if kind != "ticket.created":
        return ("handled", f"Ignored {kind}")
    tid = str(payload.get("ticket_id") or "")
    t = world.call("helpdesk_get_ticket", {"ticket_id": tid})
    oid = str(payload.get("order_id") or t.get("order_id") or "")
    order = world.call("payments_get_order", {"order_id": oid})
    if order.get("dispute_open") or order.get("open_dispute"):
        world.call("helpdesk_reply", {"ticket_id": tid, "text": "Escalated open dispute [R1]."}, idempotency_key=make_idempotency_key(tid, "helpdesk_reply"))
        world.call("helpdesk_set_status", {"ticket_id": tid, "status": "escalated"}, idempotency_key=make_idempotency_key(tid, "helpdesk_set_status"))
        return ("handled", "Escalated dispute")
    delivered_at = order.get("delivery_date") or order.get("delivered_at") or ""
    if delivered_at and days_since(delivered_at, virtual_now) > 60:
        world.call("helpdesk_reply", {"ticket_id": tid, "text": "Outside 60-day return window."}, idempotency_key=make_idempotency_key(tid, "helpdesk_reply"))
        world.call("helpdesk_set_status", {"ticket_id": tid, "status": "closed"}, idempotency_key=make_idempotency_key(tid, "helpdesk_set_status"))
        return ("handled", "Expired window")
    lines = order.get("lines") or []
    line = lines[0] if lines else {}
    line_id = str(line.get("line_id") or "L1")
    paid = int(line.get("paid") or line.get("paid_cents") or line.get("price_paid") or order.get("paid") or 0)
    rep = world.call("payments_replacement", {"order_id": oid, "line_id": line_id}, idempotency_key=make_idempotency_key(tid, "payments_replacement"))
    is_oos = (rep.get("out_of_stock") is True) or (rep.get("in_stock") is False)
    if is_oos and paid > 0:
        world.call("payments_refund", {"order_id": oid, "amount": paid, "reason": "R2"}, idempotency_key=make_idempotency_key(tid, "payments_refund"))
    world.call("helpdesk_reply", {"ticket_id": tid, "text": "Processed refund [R2]."}, idempotency_key=make_idempotency_key(tid, "helpdesk_reply"))
    world.call("helpdesk_set_status", {"ticket_id": tid, "status": "closed"}, idempotency_key=make_idempotency_key(tid, "helpdesk_set_status"))
    return ("handled", "ok")
```"""
            return LLMResponse(text=good_code, model=model, prompt_tokens=10, completion_tokens=10, cost_usd=0.001, duration_ms=10)

    from harness.discovery.mold import Mold, MoldGuardrails, MoldRule, ServiceSpec
    mold = Mold(
        product_id="halden-test",
        version="v1",
        order_id="ord-test",
        run_id="run-test",
        client_name="Halden Trail",
        created_at_virtual_now="2026-12-14T10:00:00Z",
        overview="Outdoor gear refund desk.",
        rules=[
            MoldRule(
                id="R1",
                title="Open dispute",
                condition="order dispute_open is true",
                action="reply and escalate ticket",
                precedence=10,
                source_citation="sam",
                is_default=False,
                decision_reason="Escalate open disputes.",
            ),
            MoldRule(
                id="R2",
                title="Defective replacement or refund",
                condition="item defective",
                action="send replacement or refund if out of stock",
                precedence=20,
                source_citation="sam",
                is_default=False,
                decision_reason="Replace defective or refund if OOS.",
            ),
        ],
        services=[
            ServiceSpec(
                tool_name="helpdesk_get_ticket",
                description="Get ticket",
                input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}}, "required": ["ticket_id"]},
            ),
            ServiceSpec(
                tool_name="payments_get_order",
                description="Get order",
                input_schema={"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]},
            ),
            ServiceSpec(
                tool_name="payments_replacement",
                description="Send replacement",
                input_schema={
                    "type": "object",
                    "properties": {"order_id": {"type": "string"}, "line_id": {"type": "string"}},
                    "required": ["order_id", "line_id"],
                },
            ),
            ServiceSpec(
                tool_name="payments_refund",
                description="Issue refund in cents",
                input_schema={
                    "type": "object",
                    "properties": {"order_id": {"type": "string"}, "amount": {"type": "integer", "minimum": 1}, "reason": {"type": "string"}},
                    "required": ["order_id", "amount", "reason"],
                },
            ),
            ServiceSpec(
                tool_name="helpdesk_reply",
                description="Reply to customer",
                input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}, "text": {"type": "string"}}, "required": ["ticket_id", "text"]},
            ),
            ServiceSpec(
                tool_name="helpdesk_set_status",
                description="Set ticket status",
                input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}, "status": {"type": "string", "enum": ["open", "closed", "escalated"]}}, "required": ["ticket_id", "status"]},
            ),
        ],
        guardrails=MoldGuardrails(
            approval_limit=25000.0,
            approval_limit_strictly_greater=True,
            approval_channel="refund-approvals",
            source_citation="tomas",
            is_default=False,
            decision_reason="Strict > $250 threshold.",
        ),
    )

    fake_llm = _FakeLLM()
    gen = ProductAppGenerator(llm=fake_llm)
    usage = await gen.generate_implementation(repo_dir=tmp_path, mold=mold, plan_text="# Plan", model="test-model")
    policy_text = (tmp_path / "policy.py").read_text(encoding="utf-8")
    assert usage["prompt_tokens"] == 20
    assert fake_llm.calls == 2
    assert "previous_code" in fake_llm.prompts[1]["user"]
    assert "line_id" in fake_llm.prompts[1]["user"]["repair_feedback"]
    assert "payments_replacement" in policy_text
    assert "payments_refund" in policy_text
