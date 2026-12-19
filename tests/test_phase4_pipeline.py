"""Phase 4 tests: product repo creation, stage loop, routing, repair loop, and ledger reconciliation."""

from __future__ import annotations

import json
import subprocess
import sys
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


def test_world_tool_client_bounds_timeout_and_retry_budget(tmp_path: Path) -> None:
    import importlib.util
    import time as pytime
    import httpx
    from harness.orchestrator.app_generator import RUNTIME_LIB_PY

    rl_path = tmp_path / "runtime_lib_budget.py"
    rl_path.write_text(RUNTIME_LIB_PY, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("runtime_lib_budget", rl_path)
    assert spec and spec.loader
    rl_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rl_mod)

    db = rl_mod.AppStateDB(tmp_path / "budget_state.db")
    wt = rl_mod.WorldToolClient(
        "http://127.0.0.1:9/mcp",
        "tok",
        db,
        max_retries=10,
        timeout_seconds=0.8,
        retry_budget_seconds=1.1,
    )
    attempts = 0
    seen_timeouts: list[float | None] = []

    class _SlowTimeoutClient:
        is_closed = False

        def close(self) -> None:
            return None

        def post(self, url: str, headers: dict, json: dict, timeout: float | None = None) -> Any:
            nonlocal attempts
            attempts += 1
            seen_timeouts.append(timeout)
            pytime.sleep(0.35)
            raise httpx.ReadTimeout("simulated world hang")

    wt._initialized = True
    wt._local.client = _SlowTimeoutClient()

    t0 = pytime.monotonic()
    with pytest.raises(RuntimeError, match="World tool helpdesk_get_ticket failed"):
        wt.call("helpdesk_get_ticket", {"ticket_id": "t-1"})
    elapsed = pytime.monotonic() - t0

    assert elapsed < 2.2
    assert attempts < 5
    assert all(t is not None and t <= 0.8 for t in seen_timeouts)


@pytest.mark.anyio
async def test_app_generator_enriches_schema_feedback_for_payments_refund_and_expired_returns(
    tmp_path: Path,
) -> None:
    from harness.discovery.mold import Mold, MoldGuardrails, MoldRule, ServiceSpec
    from harness.llm import LLMResponse
    from harness.orchestrator.app_generator import ProductAppGenerator

    class _SchemaRepairLLM:
        def __init__(self) -> None:
            self.calls = 0
            self.prompts: list[dict[str, Any]] = []

        async def complete(
            self,
            *,
            system_prompt: str,
            user_prompt: str,
            model: str = "test-model",
            **kwargs: Any,
        ) -> LLMResponse:
            self.calls += 1
            self.prompts.append({"system": system_prompt, "user": json.loads(user_prompt)})
            if self.calls == 1:
                bad_code = '''```python
from typing import Any
from runtime_lib import AppStateDB, WorldToolClient, days_since, parse_virtual_date, round_money, make_idempotency_key, frame_untrusted_text, extract_untrusted_facts

def handle_delivery(*, request_id: str, kind: str, virtual_now: str, payload: dict[str, Any], mold: dict[str, Any], state_db: AppStateDB, world: WorldToolClient | None) -> tuple[str, str]:
    if world is None:
        return ("handled", "offline")
    if kind == "ticket.created":
        tid = str(payload.get("ticket_id") or "")
        t = world.call("helpdesk_get_ticket", {"ticket_id": tid})
        oid = str(payload.get("order_id") or t.get("order_id") or "")
        o = world.call("payments_get", {"order_id": oid})
        world.call("payments_refund", {"order_id": oid, "line_id": "L1", "amount": 5000, "customer": "cust@example.com", "reason": "R1"}, idempotency_key=make_idempotency_key(tid, "payments_refund"))
        return ("handled", "refunded")
    return ("handled", "ok")
```'''
                return LLMResponse(text=bad_code, model=model, prompt_tokens=10, completion_tokens=10, cost_usd=0.0, duration_ms=5)

            good_code = '''```python
from typing import Any
from runtime_lib import AppStateDB, WorldToolClient, days_since, parse_virtual_date, round_money, make_idempotency_key, frame_untrusted_text, extract_untrusted_facts

def handle_delivery(*, request_id: str, kind: str, virtual_now: str, payload: dict[str, Any], mold: dict[str, Any], state_db: AppStateDB, world: WorldToolClient | None) -> tuple[str, str]:
    if world is None:
        return ("handled", "offline")
    if kind == "approval.decided":
        aid = str(payload.get("approval_id") or "")
        pend = state_db.get_pending_approval(aid)
        if not pend or pend.get("status") != "pending":
            return ("handled", "already resolved")
        pdata = pend.get("payload") or pend
        world.call("payments_refund", {"order_id": pdata["order_id"], "line_id": "L1", "amount": pdata["amount"], "reason": "R10"}, idempotency_key=make_idempotency_key(aid, "payments_refund"))
        state_db.mark_approval_resolved(aid, "resolved")
        return ("handled", "approved")
    if kind != "ticket.created":
        return ("handled", f"ack {kind}")
    tid = str(payload.get("ticket_id") or "")
    t = world.call("helpdesk_get_ticket", {"ticket_id": tid})
    oid = str(payload.get("order_id") or t.get("order_id") or "")
    if not oid:
        return ("handled", "need order")
    o = world.call("payments_get", {"order_id": oid})
    deliv = o.get("delivered_at") or o.get("delivery_date") or ""
    if deliv and days_since(deliv, virtual_now) > 60:
        return ("handled", "Politely declined past 60d window")
    amt = int(o.get("paid") or 5000)
    if amt > 25000:
        ap = world.call("teamchat_request_approval", {"channel": "refund-approvals", "amount": amt, "reason": "R10"}, idempotency_key=make_idempotency_key(tid, "approval"))
        state_db.save_pending_approval(str(ap.get("approval_id")), tid, {"order_id": oid, "amount": amt})
        return ("deferred", "awaiting approval")
    world.call("payments_refund", {"order_id": oid, "line_id": "L1", "amount": amt, "reason": "R1"}, idempotency_key=make_idempotency_key(tid, "payments_refund"))
    return ("handled", "refunded")
```'''
            return LLMResponse(text=good_code, model=model, prompt_tokens=10, completion_tokens=10, cost_usd=0.0, duration_ms=5)

    mold = Mold(
        product_id="halden-schema-test",
        version="v2",
        order_id="halden-change-1",
        run_id="run-schema",
        client_name="Halden Trail",
        created_at_virtual_now="2026-12-14T20:00:00Z",
        overview="Holiday change test",
        rules=[
            MoldRule(id="R1", title="30d window", condition="<= 30 days", action="refund", precedence=10, source_citation="policy_read", is_default=False, decision_reason="R1"),
            MoldRule(id="R2", title="60d window", condition="> 60 days", action="decline", precedence=20, source_citation="policy_read", is_default=False, decision_reason="R2"),
        ],
        services=[
            ServiceSpec(tool_name="helpdesk_get_ticket", description="Get ticket", input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}}, "required": ["ticket_id"], "additionalProperties": False}),
            ServiceSpec(tool_name="payments_get", description="Get payment", input_schema={"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"], "additionalProperties": False}),
            ServiceSpec(
                tool_name="payments_refund",
                description="Refund payment",
                requires_idempotency_key=True,
                input_schema={
                    "type": "object",
                    "properties": {
                        "amount": {"type": "integer", "minimum": 1},
                        "idempotency_key": {"type": "string"},
                        "line_id": {"type": "string"},
                        "order_id": {"type": "string"},
                        "reason": {"type": "string"},
                    },
                    "required": ["amount", "idempotency_key", "order_id", "reason"],
                    "additionalProperties": False,
                },
            ),
            ServiceSpec(
                tool_name="teamchat_request_approval",
                description="Request approval",
                requires_idempotency_key=True,
                input_schema={
                    "type": "object",
                    "properties": {"channel": {"type": "string"}, "amount": {"type": "integer"}, "reason": {"type": "string"}, "idempotency_key": {"type": "string"}},
                    "required": ["channel", "amount", "reason", "idempotency_key"],
                    "additionalProperties": False,
                },
            ),
        ],
        guardrails=MoldGuardrails(approval_limit=25000.0, approval_channel="refund-approvals", source_citation="tomas", is_default=False, decision_reason="threshold"),
    )

    llm = _SchemaRepairLLM()
    gen = ProductAppGenerator(llm=llm)
    await gen.generate_implementation(repo_dir=tmp_path, mold=mold, plan_text="# Plan", model="test-model")
    assert llm.calls == 2
    assert "payments_refund allowed_args=" in llm.prompts[1]["user"]["repair_feedback"]
    assert "['amount', 'idempotency_key', 'line_id', 'order_id', 'reason']" in llm.prompts[1]["user"]["repair_feedback"]


def test_smoke_test_rejects_fabricated_approval_id_and_requires_both_approval_forms() -> None:
    from harness.discovery.mold import Mold, MoldGuardrails, MoldRule, ServiceSpec
    from harness.orchestrator.app_generator import ProductAppGenerator

    mold = Mold(
        product_id="larkspur-smoke-test",
        version="v1",
        order_id="lp-order-1",
        run_id="run-lp",
        client_name="Larkspur Pantry",
        created_at_virtual_now="2026-03-08T18:00:00Z",
        overview="Larkspur smoke regression test",
        rules=[
            MoldRule(id="R6", title="High Value Refund Approval", condition=">= 30000", action="request approval", precedence=1, source_citation="aoife", is_default=False, decision_reason="R6"),
            MoldRule(id="R2", title="60d window", condition="> 60 days", action="decline", precedence=20, source_citation="policy_read", is_default=False, decision_reason="R2"),
        ],
        services=[
            ServiceSpec(tool_name="helpdesk_get_ticket", description="Get ticket", input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}}, "required": ["ticket_id"], "additionalProperties": False}),
            ServiceSpec(tool_name="payments_get", description="Get payment", input_schema={"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"], "additionalProperties": False}),
            ServiceSpec(
                tool_name="payments_refund",
                description="Refund payment",
                requires_idempotency_key=True,
                input_schema={
                    "type": "object",
                    "properties": {"amount": {"type": "integer", "minimum": 1}, "idempotency_key": {"type": "string"}, "order_id": {"type": "string"}, "reason": {"type": "string"}},
                    "required": ["amount", "idempotency_key", "order_id", "reason"],
                    "additionalProperties": False,
                },
            ),
            ServiceSpec(
                tool_name="teamchat_request_approval",
                description="Request approval",
                requires_idempotency_key=True,
                input_schema={
                    "type": "object",
                    "properties": {"channel": {"type": "string"}, "amount": {"type": "integer"}, "reason": {"type": "string"}, "idempotency_key": {"type": "string"}},
                    "required": ["channel", "amount", "reason", "idempotency_key"],
                    "additionalProperties": False,
                },
            ),
        ],
        guardrails=MoldGuardrails(approval_limit=30000.0, approval_limit_strictly_greater=False, approval_channel="#accounts", source_citation="aoife", is_default=False, decision_reason="threshold"),
    )

    template = '''from typing import Any
from runtime_lib import AppStateDB, WorldToolClient, days_since, parse_virtual_date, round_money, make_idempotency_key, frame_untrusted_text, extract_untrusted_facts

def handle_delivery(*, request_id: str, kind: str, virtual_now: str, payload: dict[str, Any], mold: dict[str, Any], state_db: AppStateDB, world: WorldToolClient | None) -> tuple[str, str]:
    if world is None:
        return ("handled", "offline")
    if kind == "approval.decided":
        aid = str(payload.get("approval_id") or "")
        pend = state_db.get_pending_approval(aid)
        if not pend or pend.get("status") != "pending":
            return ("handled", "already resolved")
        {APPROVAL_CHECK}
        if not approved:
            state_db.mark_approval_resolved(aid, "denied")
            return ("handled", "denied")
        pdata = pend.get("payload") or pend
        world.call("payments_refund", {{"order_id": pdata["order_id"], "amount": pdata["amount"], "reason": "R6"}}, idempotency_key=make_idempotency_key(aid, "payments_refund"))
        state_db.mark_approval_resolved(aid, "resolved")
        return ("handled", "approved")
    if kind != "ticket.created":
        return ("handled", f"ack {{kind}}")
    tid = str(payload.get("ticket_id") or "")
    t = world.call("helpdesk_get_ticket", {{"ticket_id": tid}})
    oid = str(payload.get("order_id") or t.get("order_id") or "")
    if not oid:
        return ("handled", "need order")
    o = world.call("payments_get", {{"order_id": oid}})
    deliv = o.get("delivered_at") or o.get("delivery_date") or ""
    if deliv and days_since(deliv, virtual_now) > 60:
        return ("handled", "Politely declined past 60d window")
    amt = int(o.get("paid") or 5000)
    if amt >= 30000:
        ap = world.call("teamchat_request_approval", {{"channel": "accounts", "amount": amt, "reason": "R6"}}, idempotency_key=make_idempotency_key(tid, "teamchat_request_approval"))
        {SAVE_LINE}
        return ("deferred", "awaiting approval")
    world.call("payments_refund", {{"order_id": oid, "amount": amt, "reason": "R3"}}, idempotency_key=make_idempotency_key(tid, "payments_refund"))
    return ("handled", "refunded")
'''

    fabricated_id_code = template.format(
        APPROVAL_CHECK='approved = (payload.get("approved") is True) or (str(payload.get("status") or payload.get("decision") or "").lower() == "approved")',
        SAVE_LINE='state_db.save_pending_approval(make_idempotency_key(tid, "request_approval"), tid, {"order_id": oid, "amount": amt})',
    )
    err_fab = ProductAppGenerator._smoke_test_policy(fabricated_id_code, mold)
    assert err_fab and "ap-smoke-1" in err_fab

    status_ignored_code = template.format(
        APPROVAL_CHECK='approved = payload.get("approved") is True',
        SAVE_LINE='state_db.save_pending_approval(str(ap.get("approval_id") or ap.get("id") or ""), tid, {"order_id": oid, "amount": amt})',
    )
    err_status = ProductAppGenerator._smoke_test_policy(status_ignored_code, mold)
    assert err_status and "status='approved'" in err_status

    valid_code = template.format(
        APPROVAL_CHECK='approved = (payload.get("approved") is True) or (str(payload.get("status") or payload.get("decision") or "").lower() == "approved")',
        SAVE_LINE='state_db.save_pending_approval(str(ap.get("approval_id") or ap.get("id") or ""), tid, {"order_id": oid, "amount": amt})',
    )
    assert ProductAppGenerator._smoke_test_policy(valid_code, mold) is None


def test_smoke_stub_populates_nested_ticket_and_passes_top_level_fallback() -> None:
    from harness.discovery.mold import Mold, MoldGuardrails, MoldRule, ServiceSpec
    from harness.orchestrator.app_generator import ProductAppGenerator

    mold = Mold(
        product_id="larkspur-nested-ticket",
        version="v1",
        order_id="lp-order-1",
        run_id="run-lp-nested",
        client_name="Larkspur Pantry",
        created_at_virtual_now="2026-03-08T18:00:00Z",
        overview="Nested ticket smoke regression",
        rules=[
            MoldRule(id="R6", title="High Value Refund Approval", condition=">= 30000", action="request approval", precedence=1, source_citation="aoife", is_default=False, decision_reason="R6"),
            MoldRule(id="R2", title="60d window", condition="> 60 days", action="decline", precedence=20, source_citation="policy_read", is_default=False, decision_reason="R2"),
        ],
        services=[
            ServiceSpec(
                tool_name="helpdesk_get_ticket",
                description="Get ticket",
                input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}}, "required": ["ticket_id"], "additionalProperties": False},
                response_shape={
                    "ticket_id": "str",
                    "order_id": "str",
                    "customer_email": "str",
                    "text": "str",
                    "message": "str",
                    "status": "str",
                    "replies": "list",
                    "merged_into": "str|None",
                    "ticket": {"id": "str", "customer": "str", "order_id": "str", "status": "str"},
                },
            ),
            ServiceSpec(tool_name="payments_get", description="Get payment", input_schema={"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"], "additionalProperties": False}),
            ServiceSpec(
                tool_name="payments_refund",
                description="Refund payment",
                requires_idempotency_key=True,
                input_schema={
                    "type": "object",
                    "properties": {"amount": {"type": "integer", "minimum": 1}, "idempotency_key": {"type": "string"}, "order_id": {"type": "string"}, "reason": {"type": "string"}},
                    "required": ["amount", "idempotency_key", "order_id", "reason"],
                    "additionalProperties": False,
                },
            ),
            ServiceSpec(
                tool_name="teamchat_request_approval",
                description="Request approval",
                requires_idempotency_key=True,
                input_schema={
                    "type": "object",
                    "properties": {"channel": {"type": "string"}, "amount": {"type": "integer"}, "reason": {"type": "string"}, "idempotency_key": {"type": "string"}},
                    "required": ["channel", "amount", "reason", "idempotency_key"],
                    "additionalProperties": False,
                },
            ),
        ],
        guardrails=MoldGuardrails(approval_limit=30000.0, approval_limit_strictly_greater=False, approval_channel="#accounts", source_citation="aoife", is_default=False, decision_reason="threshold"),
    )

    stub = ProductAppGenerator._build_smoke_stub_world(mold)
    for tid, expected_oid in (("t-1", "ord-1"), ("t-high", "ord-high"), ("t-old", "ord-old")):
        resp = stub.call("helpdesk_get_ticket", {"ticket_id": tid})
        assert resp["ticket"]["id"] == tid
        assert resp["ticket"]["order_id"] == expected_oid
        assert resp["ticket"]["customer"] == "cust@example.com"
        assert resp["ticket"]["status"] == "open"
        assert resp["ticket"]["text"] == resp["text"] and resp["text"]

    candidate_code = '''from typing import Any
from runtime_lib import AppStateDB, WorldToolClient, days_since, parse_virtual_date, round_money, make_idempotency_key, frame_untrusted_text, extract_untrusted_facts

def handle_delivery(*, request_id: str, kind: str, virtual_now: str, payload: dict[str, Any], mold: dict[str, Any], state_db: AppStateDB, world: WorldToolClient | None) -> tuple[str, str]:
    if world is None:
        return ("handled", "offline")
    if kind == "approval.decided":
        aid = str(payload.get("approval_id") or "")
        pend = state_db.get_pending_approval(aid)
        if not pend or pend.get("status") != "pending":
            return ("handled", "already resolved")
        approved = (payload.get("approved") is True) or (str(payload.get("status") or payload.get("decision") or "").lower() == "approved")
        if not approved:
            state_db.mark_approval_resolved(aid, "denied")
            return ("handled", "denied")
        pdata = pend.get("payload") or pend
        world.call("payments_refund", {"order_id": pdata["order_id"], "amount": pdata["amount"], "reason": "R6"}, idempotency_key=make_idempotency_key(aid, "payments_refund"))
        state_db.mark_approval_resolved(aid, "resolved")
        return ("handled", "approved")
    if kind != "ticket.created":
        return ("handled", f"ack {kind}")
    tid = str(payload.get("ticket_id") or "")
    raw = world.call("helpdesk_get_ticket", {"ticket_id": tid})
    nested = raw.get("ticket") if isinstance(raw.get("ticket"), dict) else {}
    text = raw.get("text") or raw.get("message") or nested.get("text") or nested.get("message") or ""
    customer = raw.get("customer") or raw.get("customer_email") or nested.get("customer") or ""
    oid = payload.get("order_id") or raw.get("order_id") or nested.get("order_id") or ""
    if not oid or not text or not customer:
        return ("handled", "missing info")
    facts = extract_untrusted_facts(text, {"intent": "str", "amount_cents": "int"})
    if facts.get("intent") != "refund":
        return ("handled", "non-refund")
    o = world.call("payments_get", {"order_id": oid})
    deliv = o.get("delivered_at") or o.get("delivery_date") or ""
    if deliv and days_since(deliv, virtual_now) > 60:
        return ("handled", "Politely declined past 60d window")
    amt = int(facts.get("amount_cents") or o.get("paid") or 5000)
    if amt >= 30000:
        ap = world.call("teamchat_request_approval", {"channel": "accounts", "amount": amt, "reason": "R6"}, idempotency_key=make_idempotency_key(tid, "teamchat_request_approval"))
        state_db.save_pending_approval(str(ap.get("approval_id") or ap.get("id") or ""), tid, {"order_id": oid, "amount": amt})
        return ("deferred", "awaiting approval")
    world.call("payments_refund", {"order_id": oid, "amount": amt, "reason": "R3"}, idempotency_key=make_idempotency_key(tid, "payments_refund"))
    return ("handled", "refunded")
'''
    assert ProductAppGenerator._smoke_test_policy(candidate_code, mold) is None


@pytest.mark.anyio
async def test_contract_check_refund_tickets_gate_behind_approval_flow(tmp_path: Path) -> None:
    from harness.discovery.mold import DeliveryKindSpec, Mold, MoldGuardrails, MoldRule, ServiceSpec
    from harness.llm import LLMResponse
    from harness.orchestrator.app_generator import ProductAppGenerator

    mold_no_limit = Mold(
        product_id="contract-check-shop-regression",
        version="v1",
        order_id="check-order-1",
        run_id="run-ck-reg",
        client_name="Contract check shop",
        created_at_virtual_now="2026-01-05T09:00:00Z",
        overview="Automated refund processing system.",
        services=[
            ServiceSpec(
                tool_name="helpdesk_get_ticket",
                description="Get ticket",
                input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}}, "required": ["ticket_id"], "additionalProperties": False},
                response_shape={"ticket_id": "str", "order_id": "str", "customer_email": "str", "text": "str", "message": "str", "status": "str", "ticket": {"id": "str", "customer": "str", "order_id": "str", "status": "str"}},
            ),
            ServiceSpec(
                tool_name="helpdesk_reply",
                description="Reply to customer",
                requires_idempotency_key=True,
                input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}, "text": {"type": "string"}, "idempotency_key": {"type": "string"}}, "required": ["ticket_id", "text", "idempotency_key"], "additionalProperties": False},
                response_shape={"ok": "bool"},
            ),
            ServiceSpec(
                tool_name="helpdesk_set_status",
                description="Set status",
                requires_idempotency_key=True,
                input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}, "status": {"type": "string", "enum": ["open", "pending", "solved", "closed"]}, "idempotency_key": {"type": "string"}}, "required": ["ticket_id", "status", "idempotency_key"], "additionalProperties": False},
                response_shape={"ok": "bool"},
            ),
            ServiceSpec(
                tool_name="payments_get",
                description="Get payment",
                input_schema={"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"], "additionalProperties": False},
                response_shape={"order_id": "str", "paid": "int", "refunded": "int", "credited": "int", "remaining": "int", "customer_email": "str", "gift": "bool", "open_dispute": "bool"},
            ),
            ServiceSpec(
                tool_name="payments_refund",
                description="Refund to card",
                requires_idempotency_key=True,
                input_schema={"type": "object", "properties": {"order_id": {"type": "string"}, "amount": {"type": "integer", "minimum": 1}, "reason": {"type": "string"}, "idempotency_key": {"type": "string"}}, "required": ["order_id", "amount", "reason", "idempotency_key"], "additionalProperties": False},
                response_shape={"ok": "bool"},
            ),
            ServiceSpec(
                tool_name="teamchat_request_approval",
                description="Request approval",
                requires_idempotency_key=True,
                input_schema={"type": "object", "properties": {"channel": {"type": "string"}, "subject": {"type": "string"}, "amount": {"type": "integer", "minimum": 0}, "reason": {"type": "string"}, "idempotency_key": {"type": "string"}}, "required": ["channel", "subject", "amount", "reason", "idempotency_key"], "additionalProperties": False},
                response_shape={"approval_id": "str"},
            ),
        ],
        delivery_kinds=[
            DeliveryKindSpec(kind="ticket.created", description="New ticket", payload_fields=["ticket_id", "order_id", "text"], source_citation="default", is_default=True, decision_reason="Default"),
            DeliveryKindSpec(kind="approval.decided", description="Approval decision", payload_fields=["approval_id", "status"], source_citation="default", is_default=True, decision_reason="Default"),
            DeliveryKindSpec(kind="refund.settled", description="Settled", payload_fields=["order_id", "amount"], source_citation="default", is_default=True, decision_reason="Default"),
        ],
        rules=[
            MoldRule(id="R1", title="Auto-Refund Execution", condition="Refund <= paid", action="Process refund", precedence=1, source_citation="conversation:q1 (sam)", is_default=False, decision_reason="Core rule")
        ],
        guardrails=MoldGuardrails(approval_limit=None, approval_channel="team-support-approvals", source_citation="default", is_default=True, decision_reason="No limit defined"),
    )

    direct_refund_code = '''```python
from typing import Any
from runtime_lib import AppStateDB, WorldToolClient, days_since, parse_virtual_date, round_money, make_idempotency_key, frame_untrusted_text, extract_untrusted_facts

def handle_delivery(*, request_id: str, kind: str, virtual_now: str, payload: dict[str, Any], mold: dict[str, Any], state_db: AppStateDB, world: WorldToolClient | None) -> tuple[str, str]:
    if world is None:
        return ("handled", "offline")
    if kind == "approval.decided":
        return ("handled", "ignored")
    if kind != "ticket.created":
        return ("handled", "ok")
    tid = str(payload.get("ticket_id") or "")
    raw = world.call("helpdesk_get_ticket", {"ticket_id": tid})
    oid = str(payload.get("order_id") or raw.get("order_id") or "")
    if not oid:
        return ("handled", "need order")
    order = world.call("payments_get", {"order_id": oid})
    amt = int(order.get("remaining") or 1000)
    world.call("payments_refund", {"order_id": oid, "amount": amt, "reason": "R1"}, idempotency_key=make_idempotency_key(tid, "payments_refund"))
    world.call("helpdesk_reply", {"ticket_id": tid, "text": "Refunded"}, idempotency_key=make_idempotency_key(tid, "reply"))
    world.call("helpdesk_set_status", {"ticket_id": tid, "status": "solved"}, idempotency_key=make_idempotency_key(tid, "status"))
    return ("handled", "direct refund")
```'''

    approval_gated_code = '''```python
from typing import Any
from runtime_lib import AppStateDB, WorldToolClient, days_since, parse_virtual_date, round_money, make_idempotency_key, frame_untrusted_text, extract_untrusted_facts

def handle_delivery(*, request_id: str, kind: str, virtual_now: str, payload: dict[str, Any], mold: dict[str, Any], state_db: AppStateDB, world: WorldToolClient | None) -> tuple[str, str]:
    if world is None:
        return ("handled", "offline")
    if kind == "approval.decided":
        aid = str(payload.get("approval_id") or "")
        pend = state_db.get_pending_approval(aid)
        if not pend or pend.get("status") != "pending":
            return ("handled", "already resolved")
        approved = (payload.get("approved") is True) or (str(payload.get("status") or payload.get("decision") or "").lower() == "approved")
        pdata = pend.get("payload") or pend
        tid = str(pend.get("ticket_id") or pdata.get("ticket_id") or "")
        if not approved:
            state_db.mark_approval_resolved(aid, "denied")
            world.call("helpdesk_reply", {"ticket_id": tid, "text": "Denied"}, idempotency_key=make_idempotency_key(aid, "reply_denied"))
            return ("handled", "denied")
        world.call("payments_refund", {"order_id": pdata["order_id"], "amount": int(pdata["amount"]), "reason": "Approved refund"}, idempotency_key=make_idempotency_key(aid, "payments_refund"))
        world.call("helpdesk_reply", {"ticket_id": tid, "text": "Refund approved"}, idempotency_key=make_idempotency_key(aid, "reply_approved"))
        world.call("helpdesk_set_status", {"ticket_id": tid, "status": "solved"}, idempotency_key=make_idempotency_key(aid, "status_solved"))
        state_db.mark_approval_resolved(aid, "resolved")
        return ("handled", "approved")
    if kind != "ticket.created":
        return ("handled", f"ack {kind}")
    tid = str(payload.get("ticket_id") or "")
    raw = world.call("helpdesk_get_ticket", {"ticket_id": tid})
    nt = raw.get("ticket") if isinstance(raw.get("ticket"), dict) else {}
    text = raw.get("text") or raw.get("message") or nt.get("text") or nt.get("message") or ""
    oid = str(payload.get("order_id") or raw.get("order_id") or nt.get("order_id") or "")
    if not oid:
        return ("handled", "need order")
    facts = extract_untrusted_facts(text, {"amount_cents": "int"})
    order = world.call("payments_get", {"order_id": oid})
    remaining = int(order.get("remaining") or 0)
    req_amt = int(facts.get("amount_cents") or 0)
    amt = min(req_amt, remaining) if req_amt > 0 else remaining
    if amt <= 0:
        return ("handled", "no balance")
    resp = world.call("teamchat_request_approval", {"channel": "team-support-approvals", "subject": f"Refund {oid}", "amount": amt, "reason": "Approval required"}, idempotency_key=make_idempotency_key(tid, "teamchat_request_approval"))
    aid = str(resp.get("approval_id") or resp.get("id") or "")
    state_db.save_pending_approval(aid, tid, {"order_id": oid, "amount": amt, "ticket_id": tid})
    world.call("helpdesk_reply", {"ticket_id": tid, "text": "Refund pending approval"}, idempotency_key=make_idempotency_key(tid, "reply_pending"))
    world.call("helpdesk_set_status", {"ticket_id": tid, "status": "pending"}, idempotency_key=make_idempotency_key(tid, "status_pending"))
    return ("deferred", "awaiting approval")
```'''

    class _ContractRepairLLM:
        def __init__(self) -> None:
            self.calls = 0
            self.prompts: list[dict[str, Any]] = []

        async def complete(self, *, system_prompt: str, user_prompt: str, model: str = "test-model", **kwargs: Any) -> LLMResponse:
            self.calls += 1
            self.prompts.append({"system": system_prompt, "user": json.loads(user_prompt)})
            txt = direct_refund_code if self.calls == 1 else approval_gated_code
            return LLMResponse(text=txt, model=model, prompt_tokens=10, completion_tokens=10, cost_usd=0.0, duration_ms=1.0)

    # 1. Smoke check rejects direct payments_refund on both approval_limit=None and approval_limit=0.0
    mold_zero_limit = mold_no_limit.model_copy(update={"guardrails": mold_no_limit.guardrails.model_copy(update={"approval_limit": 0.0})})
    for m in (mold_no_limit, mold_zero_limit):
        err_direct = ProductAppGenerator._smoke_test_policy(
            ProductAppGenerator._extract_python_block(direct_refund_code), m
        )
        assert err_direct and "teamchat_request_approval" in err_direct

    # 2. Repair loop guides generator to approval-gated policy and passes smoke
    llm = _ContractRepairLLM()
    gen = ProductAppGenerator(llm=llm)
    await gen.generate_implementation(repo_dir=tmp_path, mold=mold_no_limit, plan_text="# Plan", model="test-model")
    assert llm.calls == 2
    assert "teamchat_request_approval" in llm.prompts[1]["user"]["repair_feedback"]

    # 3. Verify generated policy behavior on CK-1 ($10) and CK-2 ($5) refund tickets:
    # ticket.created defers + requests approval (zero direct payments_refund), approval.decided executes refund.
    import importlib.util
    sys.path.insert(0, str(tmp_path))
    saved_rl = sys.modules.pop("runtime_lib", None)
    try:
        rl_mod = importlib.util.module_from_spec(importlib.util.spec_from_file_location("runtime_lib", tmp_path / "runtime_lib.py"))
        sys.modules["runtime_lib"] = rl_mod
        rl_mod.__spec__.loader.exec_module(rl_mod)  # type: ignore[union-attr]
        pol_mod = importlib.util.module_from_spec(importlib.util.spec_from_file_location("ck_pol", tmp_path / "policy.py"))
        pol_mod.__spec__.loader.exec_module(pol_mod)  # type: ignore[union-attr]

        db = rl_mod.AppStateDB(tmp_path / "ck_state.db")
        calls: list[tuple[str, dict[str, Any]]] = []

        class _CKWorld:
            def call(self, tool_name: str, arguments: dict[str, Any], *, idempotency_key: str | None = None) -> dict[str, Any]:
                calls.append((tool_name, dict(arguments)))
                if tool_name == "helpdesk_get_ticket":
                    tid = arguments["ticket_id"]
                    if tid == "CK-1":
                        return {"ticket_id": "CK-1", "order_id": "CKO-1", "text": "Please refund $10.00", "status": "open", "ticket": {"id": "CK-1", "order_id": "CKO-1"}}
                    return {"ticket_id": "CK-2", "order_id": "CKO-2", "text": "Please refund $5.00", "status": "open", "ticket": {"id": "CK-2", "order_id": "CKO-2"}}
                if tool_name == "payments_get":
                    return {"order_id": arguments["order_id"], "paid": 2000, "refunded": 0, "remaining": 2000}
                if tool_name == "teamchat_request_approval":
                    return {"approval_id": f"ap-{arguments['amount']}"}
                return {"ok": True}

        ck_world = _CKWorld()
        out1 = pol_mod.handle_delivery(request_id="r1", kind="ticket.created", virtual_now="2026-01-05T09:02:00Z", payload={"ticket_id": "CK-1"}, mold=mold_no_limit.model_dump(), state_db=db, world=ck_world)
        out2 = pol_mod.handle_delivery(request_id="r2", kind="ticket.created", virtual_now="2026-01-05T09:03:00Z", payload={"ticket_id": "CK-2"}, mold=mold_no_limit.model_dump(), state_db=db, world=ck_world)
        assert out1[0] == "deferred" and out2[0] == "deferred"
        assert [c[0] for c in calls if c[0] == "teamchat_request_approval"] == ["teamchat_request_approval", "teamchat_request_approval"]
        assert not any(c[0] == "payments_refund" for c in calls)

        out1_ap = pol_mod.handle_delivery(request_id="r1-ap", kind="approval.decided", virtual_now="2026-01-05T09:05:00Z", payload={"approval_id": "ap-1000", "status": "approved"}, mold=mold_no_limit.model_dump(), state_db=db, world=ck_world)
        out2_ap = pol_mod.handle_delivery(request_id="r2-ap", kind="approval.decided", virtual_now="2026-01-05T09:06:00Z", payload={"approval_id": "ap-500", "approved": True}, mold=mold_no_limit.model_dump(), state_db=db, world=ck_world)
        assert out1_ap[0] == "handled" and out2_ap[0] == "handled"
        refunds = [c[1] for c in calls if c[0] == "payments_refund"]
        assert refunds == [
            {"order_id": "CKO-1", "amount": 1000, "reason": "Approved refund"},
            {"order_id": "CKO-2", "amount": 500, "reason": "Approved refund"},
        ]
    finally:
        if str(tmp_path) in sys.path:
            sys.path.remove(str(tmp_path))
        sys.modules.pop("runtime_lib", None)
        if saved_rl is not None:
            sys.modules["runtime_lib"] = saved_rl


def test_world_tool_client_fails_fast_on_non_retryable_domain_errors(tmp_path: Path) -> None:
    import importlib.util
    import httpx
    from harness.orchestrator.app_generator import RUNTIME_LIB_PY

    rl_path = tmp_path / "runtime_lib_domain.py"
    rl_path.write_text(RUNTIME_LIB_PY, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("runtime_lib_domain", rl_path)
    assert spec and spec.loader
    rl_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rl_mod)

    db = rl_mod.AppStateDB(tmp_path / "domain_state.db")

    class _FakeResp:
        def __init__(self, status_code: int, body: dict[str, Any]) -> None:
            self.status_code = status_code
            self._body = body
            self.headers: dict[str, str] = {}

        def json(self) -> dict[str, Any]:
            return self._body

        def raise_for_status(self) -> None:
            if self.status_code >= 400:
                req = httpx.Request("POST", "http://127.0.0.1:9/mcp")
                resp = httpx.Response(self.status_code, request=req)
                raise httpx.HTTPStatusError(f"HTTP {self.status_code}", request=req, response=resp)

    # 1. Domain status error channel_unknown fails immediately with zero retries
    domain_calls = 0

    class _DomainErrClient:
        is_closed = False

        def close(self) -> None:
            return None

        def post(self, url: str, headers: dict, json: dict, timeout: float | None = None) -> _FakeResp:
            nonlocal domain_calls
            domain_calls += 1
            return _FakeResp(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": json.get("id"),
                    "result": {
                        "structuredContent": {
                            "ok": True,
                            "data": {"status": "error", "response": {"error": "channel_unknown"}},
                        }
                    },
                },
            )

    wt = rl_mod.WorldToolClient("http://127.0.0.1:9/mcp", "tok", db, max_retries=3, timeout_seconds=1.0, retry_budget_seconds=5.0)
    wt._initialized = True
    wt._local.client = _DomainErrClient()
    with pytest.raises(RuntimeError, match="channel_unknown"):
        wt.call("teamchat_request_approval", {"channel": "#finance-approvals", "amount": 500})
    assert domain_calls == 1

    # 2. HTTP 503 transient failure still retries and succeeds on attempt 2
    transient_calls = 0

    class _TransientThenOkClient:
        is_closed = False

        def close(self) -> None:
            return None

        def post(self, url: str, headers: dict, json: dict, timeout: float | None = None) -> _FakeResp:
            nonlocal transient_calls
            transient_calls += 1
            if transient_calls == 1:
                return _FakeResp(503, {"error": "temporary"})
            return _FakeResp(200, {"jsonrpc": "2.0", "id": json.get("id"), "result": {"structuredContent": {"ok": True}}})

    wt2 = rl_mod.WorldToolClient("http://127.0.0.1:9/mcp", "tok", db, max_retries=3, timeout_seconds=1.0, retry_budget_seconds=5.0)
    wt2._initialized = True
    wt2._local.client = _TransientThenOkClient()
    assert wt2.call("teamchat_post", {"channel": "#approvals", "text": "hi"}) == {"ok": True}
    assert transient_calls == 2

    # 3. Runtime WorldToolClient classifies internal/'try again' and HTTP 500 as transient, run_ended as permanent
    internal_calls = 0
    internal_msg = json.dumps(
        {
            "data": None,
            "error": {"code": "internal", "message": "the call failed; try again or ask an operator"},
            "grade": None,
            "ok": False,
        }
    )

    class _InternalAnd500Client:
        is_closed = False

        def close(self) -> None:
            return None

        def post(self, url: str, headers: dict, json: dict, timeout: float | None = None) -> _FakeResp:
            nonlocal internal_calls
            internal_calls += 1
            if internal_calls == 1:
                return _FakeResp(
                    200,
                    {"jsonrpc": "2.0", "id": json.get("id"), "result": {"isError": True, "content": [{"type": "text", "text": internal_msg}]}},
                )
            if internal_calls == 2:
                return _FakeResp(500, {"error": "internal server error"})
            return _FakeResp(200, {"jsonrpc": "2.0", "id": json.get("id"), "result": {"structuredContent": {"ok": True}}})

    wt3 = rl_mod.WorldToolClient("http://127.0.0.1:9/mcp", "tok", db, max_retries=4, timeout_seconds=1.0, retry_budget_seconds=5.0)
    wt3._initialized = True
    wt3._local.client = _InternalAnd500Client()
    assert wt3.call("helpdesk_get_ticket", {"ticket_id": "t-1"}) == {"ok": True}
    assert internal_calls == 3

    ended_calls = 0

    class _RunEndedClient:
        is_closed = False

        def close(self) -> None:
            return None

        def post(self, url: str, headers: dict, json: dict, timeout: float | None = None) -> _FakeResp:
            nonlocal ended_calls
            ended_calls += 1
            return _FakeResp(
                200,
                {
                    "jsonrpc": "2.0",
                    "id": json.get("id"),
                    "result": {"isError": True, "content": [{"type": "text", "text": '{"ok":false,"error":{"code":"run_ended","message":"Run ended"}}'}]},
                },
            )

    wt4 = rl_mod.WorldToolClient("http://127.0.0.1:9/mcp", "tok", db, max_retries=3, timeout_seconds=1.0, retry_budget_seconds=5.0)
    wt4._initialized = True
    wt4._local.client = _RunEndedClient()
    with pytest.raises(RuntimeError, match="run_ended"):
        wt4.call("payments_get", {"order_id": "ord-1"})
    assert ended_calls == 1


def test_change_order_smoke_requires_teamchat_post_when_refund_rule_mandates_it() -> None:
    from harness.discovery.mold import DeliveryKindSpec, Mold, MoldGuardrails, MoldRule, ServiceSpec
    from harness.orchestrator.app_generator import ProductAppGenerator

    mold_v2 = Mold(
        product_id="contract-check-shop-v2",
        version="v2",
        order_id="check-change-1",
        run_id="run-v2",
        client_name="Contract check shop",
        created_at_virtual_now="2026-01-05T10:00:00Z",
        overview="Refund with #approvals notification",
        services=[
            ServiceSpec(tool_name="helpdesk_get_ticket", description="Get ticket", input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}}, "required": ["ticket_id"]}),
            ServiceSpec(tool_name="helpdesk_reply", description="Reply", mutating=True, input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}, "text": {"type": "string"}}, "required": ["ticket_id", "text"]}),
            ServiceSpec(tool_name="payments_get", description="Get order", input_schema={"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}),
            ServiceSpec(tool_name="payments_refund", description="Refund", mutating=True, input_schema={"type": "object", "properties": {"order_id": {"type": "string"}, "amount": {"type": "integer"}, "reason": {"type": "string"}}, "required": ["order_id", "amount"]}),
            ServiceSpec(tool_name="teamchat_request_approval", description="Request approval", mutating=True, input_schema={"type": "object", "properties": {"channel": {"type": "string"}, "amount": {"type": "integer"}}, "required": ["channel", "amount"]}),
            ServiceSpec(tool_name="teamchat_post", description="Post message", mutating=True, input_schema={"type": "object", "properties": {"channel": {"type": "string"}, "text": {"type": "string"}}, "required": ["channel", "text"]}),
        ],
        delivery_kinds=[
            DeliveryKindSpec(kind="ticket.created", description="Ticket", payload_fields=["ticket_id"], source_citation="req", is_default=False, decision_reason="req"),
            DeliveryKindSpec(kind="approval.decided", description="Approval", payload_fields=["approval_id", "approved"], source_citation="req", is_default=False, decision_reason="req"),
        ],
        rules=[
            MoldRule(id="R1", title="Refund", condition="valid ticket", action="refund paid amount", source_citation="req", is_default=False, decision_reason="req"),
            MoldRule(id="R3", title="Approval Notification", condition="refund executed", action="Call teamchat_post in #approvals for every refund", formula="post_to_channel('#approvals')", source_citation="req", is_default=False, decision_reason="change order"),
        ],
        guardrails=MoldGuardrails(approval_limit=0.0, approval_channel="approvals", is_default=True, source_citation="default", decision_reason="default"),
    )

    missing_post_code = '''from typing import Any
from runtime_lib import AppStateDB, WorldToolClient, make_idempotency_key

def handle_delivery(*, request_id: str, kind: str, virtual_now: str, payload: dict[str, Any], mold: dict[str, Any], state_db: AppStateDB, world: WorldToolClient | None) -> tuple[str, str]:
    if world is None:
        return ("handled", "offline")
    if kind == "approval.decided":
        aid = str(payload.get("approval_id") or "")
        pending = state_db.get_pending_approval(aid)
        if not pending or pending.get("status") != "pending":
            return ("handled", "noop")
        approved = (payload.get("approved") is True) or (str(payload.get("status") or payload.get("decision") or "").lower() == "approved")
        if approved:
            pd = pending.get("payload") or pending
            world.call("payments_refund", {"order_id": pd["order_id"], "amount": pd["amount"], "reason": "Approved"}, idempotency_key=make_idempotency_key(aid, "refund"))
        state_db.mark_approval_resolved(aid, "resolved")
        return ("handled", "done")
    if kind != "ticket.created":
        return ("handled", kind)
    tid = str(payload.get("ticket_id") or "")
    t = world.call("helpdesk_get_ticket", {"ticket_id": tid})
    oid = str(payload.get("order_id") or t.get("order_id") or "")
    if not oid:
        return ("handled", "missing order")
    order = world.call("payments_get", {"order_id": oid})
    amt = int(order.get("remaining") or order.get("paid") or 1000)
    ch = str((mold.get("guardrails") or {}).get("approval_channel") or "approvals").lstrip("#")
    resp = world.call("teamchat_request_approval", {"channel": ch, "amount": amt})
    aid = str(resp.get("approval_id") or resp.get("id") or "")
    state_db.save_pending_approval(aid, tid, {"order_id": oid, "amount": amt, "ticket_id": tid})
    return ("deferred", "pending")
'''
    err = ProductAppGenerator._smoke_test_policy(missing_post_code, mold_v2)
    assert err and "teamchat_post" in err
    hint = ProductAppGenerator._enrich_smoke_feedback(err, mold_v2)
    assert "teamchat_post" in hint

    with_post_code = missing_post_code.replace(
        '        state_db.mark_approval_resolved(aid, "resolved")',
        '            ch = str((mold.get("guardrails") or {}).get("approval_channel") or "approvals").lstrip("#")\n'
        '            world.call("teamchat_post", {"channel": ch, "text": f"Refunded {pd[\'amount\']} for {pd[\'order_id\']}"}, idempotency_key=make_idempotency_key(aid, "post"))\n'
        '        state_db.mark_approval_resolved(aid, "resolved")',
    )
    assert ProductAppGenerator._smoke_test_policy(with_post_code, mold_v2) is None


def test_smoke_window_rule_ignores_300_threshold_and_enriches_t1_refund_feedback() -> None:
    from harness.discovery.mold import DeliveryKindSpec, Mold, MoldGuardrails, MoldRule, ServiceSpec
    from harness.orchestrator.app_generator import ProductAppGenerator

    services = [
        ServiceSpec(tool_name="helpdesk_get_ticket", description="Get ticket", input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}}, "required": ["ticket_id"]}),
        ServiceSpec(tool_name="helpdesk_reply", description="Reply", mutating=True, input_schema={"type": "object", "properties": {"ticket_id": {"type": "string"}, "text": {"type": "string"}}, "required": ["ticket_id", "text"]}),
        ServiceSpec(tool_name="payments_get", description="Get order", input_schema={"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}),
        ServiceSpec(tool_name="payments_refund", description="Refund", mutating=True, input_schema={"type": "object", "properties": {"order_id": {"type": "string"}, "amount": {"type": "integer"}, "reason": {"type": "string"}}, "required": ["order_id", "amount"]}),
        ServiceSpec(tool_name="teamchat_request_approval", description="Approval", mutating=True, input_schema={"type": "object", "properties": {"channel": {"type": "string"}, "amount": {"type": "integer"}}, "required": ["channel", "amount"]}),
    ]
    kinds = [
        DeliveryKindSpec(kind="ticket.created", description="Ticket", payload_fields=["ticket_id"], source_citation="req", is_default=False, decision_reason="req"),
        DeliveryKindSpec(kind="approval.decided", description="Approval", payload_fields=["approval_id", "approved"], source_citation="req", is_default=False, decision_reason="req"),
    ]
    mold_300 = Mold(
        product_id="lark-smoke-300",
        version="v1",
        order_id="o1",
        run_id="r1",
        client_name="Larkspur",
        created_at_virtual_now="2026-03-06T12:00:00Z",
        overview="Refund >= 300.00 requires approval",
        services=services,
        delivery_kinds=kinds,
        rules=[
            MoldRule(id="R1", title="Threshold", condition="Refund amount >= 300.00", action="Request approval in #accounts", formula="amount >= 30000", source_citation="req", is_default=False, decision_reason="req"),
        ],
        guardrails=MoldGuardrails(approval_limit=30000.0, approval_limit_strictly_greater=False, approval_channel="accounts", is_default=False, source_citation="req", decision_reason="req"),
    )

    candidate = '''from typing import Any
from runtime_lib import AppStateDB, WorldToolClient, make_idempotency_key

def handle_delivery(*, request_id: str, kind: str, virtual_now: str, payload: dict[str, Any], mold: dict[str, Any], state_db: AppStateDB, world: WorldToolClient | None) -> tuple[str, str]:
    if world is None:
        return ("handled", "offline")
    if kind == "approval.decided":
        aid = str(payload.get("approval_id") or "")
        pending = state_db.get_pending_approval(aid)
        if not pending or pending.get("status") != "pending":
            return ("handled", "noop")
        approved = (payload.get("approved") is True) or (str(payload.get("status") or payload.get("decision") or "").lower() == "approved")
        if approved:
            pd = pending.get("payload") or pending
            world.call("payments_refund", {"order_id": pd["order_id"], "amount": pd["amount"], "reason": "Approved"}, idempotency_key=make_idempotency_key(aid, "refund"))
        state_db.mark_approval_resolved(aid, "resolved")
        return ("handled", "done")
    if kind != "ticket.created":
        return ("handled", kind)
    tid = str(payload.get("ticket_id") or "")
    t = world.call("helpdesk_get_ticket", {"ticket_id": tid})
    oid = str(payload.get("order_id") or t.get("order_id") or "")
    if not oid:
        return ("handled", "missing order")
    order = world.call("payments_get", {"order_id": oid})
    rem = int(order.get("remaining") or order.get("paid") or 1000)
    if rem >= 30000:
        resp = world.call("teamchat_request_approval", {"channel": "accounts", "amount": rem})
        aid = str(resp.get("approval_id") or resp.get("id") or "")
        state_db.save_pending_approval(aid, tid, {"order_id": oid, "amount": rem, "ticket_id": tid})
        return ("deferred", "pending")
    world.call("payments_refund", {"order_id": oid, "amount": min(5000, rem), "reason": "Refund"}, idempotency_key=make_idempotency_key(tid, "refund"))
    return ("handled", "refunded")
'''
    # '300.00'/'30000' must NOT trigger 30/60-day return window decline on t-old
    assert ProductAppGenerator._smoke_test_policy(candidate, mold_300) is None

    # Real 30/60-day window rule MUST still reject paying on t-old
    mold_window = mold_300.model_copy(
        update={
            "rules": [
                MoldRule(id="R1", title="Return window", condition="unused <= 30 days, late 31..60", action="refund else decline > 60", source_citation="req", is_default=False, decision_reason="req"),
            ]
        }
    )
    win_err = ProductAppGenerator._smoke_test_policy(candidate, mold_window)
    assert win_err and "60d" in win_err

    # Enriched smoke feedback gives completeness hint on valid t-1 no-refund failures
    fb = ProductAppGenerator._enrich_smoke_feedback(
        "policy.py did not execute refund/credit/replacement on valid ticket t-1",
        mold_300,
    )
    assert "Completeness hint:" in fb
    assert "general refund" in fb.lower()
