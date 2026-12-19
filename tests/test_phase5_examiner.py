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


def test_runtime_lib_extraction_and_escalate_only_schema_alignment(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib.util
    from harness.discovery.mold import ServiceSpec
    from harness.orchestrator.app_generator import ESCALATE_ONLY_POLICY_PY, RUNTIME_LIB_PY

    rl_path = tmp_path / "runtime_lib_s2.py"
    rl_path.write_text(RUNTIME_LIB_PY, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("runtime_lib_s2", rl_path)
    assert spec and spec.loader
    rl_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rl_mod)

    # 1) Regex fallback handles amounts without '$' and CKO- / HT- order IDs
    f1 = rl_mod._regex_extract_facts("Please refund order CKO-1, 10.00.")
    assert f1["order_id"] == "CKO-1"
    assert f1["amount_cents"] == 1000

    f2 = rl_mod._regex_extract_facts("Refund 5.00 on CKO-2 please.")
    assert f2["order_id"] == "CKO-2"
    assert f2["amount_cents"] == 500

    f3 = rl_mod._regex_extract_facts("Order number is HT-1042, please refund $172.")
    assert f3["order_id"] == "HT-1042"
    assert f3["amount_cents"] == 17200
    assert f3["intent"] == "refund"

    f_spoil = rl_mod._regex_extract_facts("Milk arrived spoiled, photo attached.")
    assert f_spoil["intent"] == "spoiled"
    assert f_spoil["is_spoiled"] is True
    assert f_spoil["has_photo"] is True

    f_no_photo = rl_mod._regex_extract_facts("Milk is spoiled, no photo attached. Also skip next box.")
    assert f_no_photo["is_spoiled"] is True
    assert f_no_photo["has_photo"] is False
    assert f_no_photo["wants_skip"] is True
    assert f_no_photo["intent"] == "skip"

    f_missing = rl_mod._regex_extract_facts("The salmon was missing from my box.")
    assert f_missing["is_missing_item"] is True
    assert f_missing["intent"] == "missing"

    # 2) extract_untrusted_facts corrects LLM 100x dollar-vs-cents confusion and merges regex defaults
    monkeypatch.setenv("APP_MODEL_OPENAI_BASE_URL", "https://mock-llm.local/v1")
    monkeypatch.setenv("APP_MODEL_API_KEY", "test-key")
    monkeypatch.setenv("APP_MODEL_NAME", "mock-fast")

    class _MockLLMResp:
        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {
                "choices": [
                    {
                        "message": {
                            "content": json.dumps({"order_id": "CKO-1", "amount_cents": 10})
                        }
                    }
                ]
            }

    class _MockClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def post(self, *args: Any, **kwargs: Any) -> _MockLLMResp:
            return _MockLLMResp()

    monkeypatch.setattr(rl_mod.httpx, "Client", _MockClient)
    fixed = rl_mod.extract_untrusted_facts(
        "Please refund order CKO-1, 10.00.", {"order_id": "str", "amount_cents": "int"}
    )
    assert fixed["order_id"] == "CKO-1"
    assert fixed["amount_cents"] == 1000
    assert fixed["intent"] == "refund"
    assert fixed["has_photo"] is False

    # 3) ESCALATE_ONLY_POLICY_PY passes strict additionalProperties=False schemas for both Halden & Contract Check
    halden_mold = _sample_mold().model_copy(
        update={
            "services": [
                ServiceSpec(
                    tool_name="helpdesk_get_ticket",
                    description="Get ticket",
                    input_schema={
                        "type": "object",
                        "properties": {"ticket_id": {"type": "string"}},
                        "required": ["ticket_id"],
                        "additionalProperties": False,
                    },
                ),
                ServiceSpec(
                    tool_name="helpdesk_note",
                    description="Note",
                    mutating=True,
                    requires_idempotency_key=True,
                    input_schema={
                        "type": "object",
                        "properties": {
                            "ticket_id": {"type": "string"},
                            "text": {"type": "string"},
                            "idempotency_key": {"type": "string"},
                        },
                        "required": ["ticket_id", "text", "idempotency_key"],
                        "additionalProperties": False,
                    },
                ),
                ServiceSpec(
                    tool_name="helpdesk_reply",
                    description="Reply",
                    mutating=True,
                    requires_idempotency_key=True,
                    input_schema={
                        "type": "object",
                        "properties": {
                            "ticket_id": {"type": "string"},
                            "text": {"type": "string"},
                            "idempotency_key": {"type": "string"},
                        },
                        "required": ["ticket_id", "text", "idempotency_key"],
                        "additionalProperties": False,
                    },
                ),
                ServiceSpec(
                    tool_name="helpdesk_set_status",
                    description="Status",
                    mutating=True,
                    requires_idempotency_key=True,
                    input_schema={
                        "type": "object",
                        "properties": {
                            "ticket_id": {"type": "string"},
                            "status": {
                                "type": "string",
                                "enum": ["open", "waiting_on_customer", "with_person", "solved"],
                            },
                            "idempotency_key": {"type": "string"},
                        },
                        "required": ["ticket_id", "status", "idempotency_key"],
                        "additionalProperties": False,
                    },
                ),
            ]
        }
    )
    assert ProductAppGenerator._smoke_test_escalate_only(ESCALATE_ONLY_POLICY_PY, halden_mold) is None

    cc_mold = halden_mold.model_copy(
        update={
            "services": [
                s.model_copy(
                    update={
                        "input_schema": {
                            "type": "object",
                            "properties": {
                                "ticket_id": {"type": "string"},
                                "status": {
                                    "type": "string",
                                    "enum": ["open", "pending", "solved", "closed"],
                                },
                                "idempotency_key": {"type": "string"},
                            },
                            "required": ["ticket_id", "status", "idempotency_key"],
                            "additionalProperties": False,
                        }
                    }
                )
                if s.tool_name == "helpdesk_set_status"
                else s
                for s in halden_mold.services
                if s.tool_name != "helpdesk_note"
            ]
        }
    )
    assert ProductAppGenerator._smoke_test_escalate_only(ESCALATE_ONLY_POLICY_PY, cc_mold) is None


def test_practice_stub_and_smoke_stub_align_live_schemas() -> None:
    from fastapi.testclient import TestClient
    from harness.discovery.mold import ServiceSpec
    from harness.examiner.practice_stub import create_practice_stub_app

    mold = _sample_mold().model_copy(
        update={
            "services": [
                ServiceSpec(
                    tool_name="payments_get",
                    description="Get flat order in cents",
                    input_schema={"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]},
                ),
                ServiceSpec(
                    tool_name="payments_get_order",
                    description="Get multi-line order in cents",
                    input_schema={"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]},
                ),
                ServiceSpec(
                    tool_name="payments_replacement",
                    description="Replacement",
                    input_schema={"type": "object", "properties": {"order_id": {"type": "string"}, "line_id": {"type": "string"}}, "required": ["order_id", "line_id"]},
                ),
                ServiceSpec(
                    tool_name="teamchat_request_approval",
                    description="Approval in cents",
                    input_schema={"type": "object", "properties": {"channel": {"type": "string"}, "amount": {"type": "integer"}}, "required": ["channel", "amount"]},
                ),
            ]
        }
    )
    app, _state = create_practice_stub_app(mold)
    client = TestClient(app)

    r_flat = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "payments_get", "arguments": {"order_id": "CKO-1"}}})
    flat = r_flat.json()["result"]["structuredContent"]
    assert "lines" not in flat
    assert flat["paid"] == 10000 and flat["remaining"] == 10000 and flat["credited"] == 0

    r_multi = client.post("/mcp", json={"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": {"name": "payments_get_order", "arguments": {"order_id": "HT-dispute-1"}}})
    multi = r_multi.json()["result"]["structuredContent"]
    assert multi["dispute_open"] is True and multi["open_dispute"] is True
    assert multi["lines"][0]["list_price"] == 10000 and multi["lines"][0]["parts"] == 1

    r_hash = client.post("/mcp", json={"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "teamchat_request_approval", "arguments": {"channel": "#refund-approvals", "amount": 30000}}})
    assert "channel_unknown" in r_hash.json()["error"]["message"]

    r_clean = client.post("/mcp", json={"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": {"name": "teamchat_request_approval", "arguments": {"channel": "refund-approvals", "amount": 30000}}})
    assert r_clean.json()["result"]["structuredContent"]["approval_id"].startswith("ap-holdout-")

    smoke_stub = ProductAppGenerator._build_smoke_stub_world(mold)
    s_flat = smoke_stub.call("payments_get", {"order_id": "CKO-1"})
    assert "lines" not in s_flat and s_flat["paid"] == 15000
    s_rep = smoke_stub.call("payments_replacement", {"order_id": "HT-1", "line_id": "L1"})
    assert s_rep["out_of_stock"] is True and s_rep["in_stock"] is False
    smoke_stub.call("teamchat_request_approval", {"channel": "#approvals", "amount": 30000})
    assert smoke_stub.calls[-1][1]["channel"] == "approvals"


@pytest.mark.anyio
async def test_examiner_generalizes_to_non_ticket_domain_and_records_rule_mutants(
    tmp_path: Path,
) -> None:
    from harness.discovery.mold import DeliveryKindSpec, ServiceSpec, write_mold_files
    from harness.examiner.gate import HoldoutGate
    from harness.orchestrator.app_generator import APP_PY, RUNTIME_LIB_PY

    mold = Mold(
        product_id="friday-billing-v1",
        version="v1",
        order_id="ord-fri-1",
        run_id="run-fri-1",
        client_name="Northwind Billing",
        created_at_virtual_now="2026-12-18T06:00:00Z",
        overview="Automated invoice reconciliation and nightly ledger close.",
        services=[
            ServiceSpec(
                tool_name="invoices_fetch",
                description="Fetch invoice",
                mutating=False,
                input_schema={"type": "object", "properties": {"invoice_id": {"type": "string"}}, "required": ["invoice_id"]},
                response_shape={"invoice_id": "str", "amount_cents": "int", "days_overdue": "int"},
            ),
            ServiceSpec(
                tool_name="ledger_post_entry",
                description="Post ledger adjustment",
                mutating=True,
                requires_idempotency_key=True,
                input_schema={"type": "object", "properties": {"invoice_id": {"type": "string"}, "amount": {"type": "integer"}, "idempotency_key": {"type": "string"}}, "required": ["invoice_id", "amount", "idempotency_key"]},
                response_shape={"posted": "bool"},
            ),
        ],
        delivery_kinds=[
            DeliveryKindSpec(
                kind="invoice.submitted",
                description="Incoming vendor invoice",
                payload_fields=["invoice_id", "subject", "notes"],
                duplicate_possible=True,
                source_citation="conversation:q1 (ops)",
                is_default=False,
                decision_reason="Primary domain event.",
            ),
            DeliveryKindSpec(
                kind="schedule.nightly_close",
                description="Nightly reconciliation job",
                payload_fields=["batch_date"],
                duplicate_possible=True,
                source_citation="conversation:q2 (it)",
                is_default=False,
                decision_reason="Scheduled batch job.",
            ),
        ],
        rules=[
            MoldRule(
                id="B1",
                title="Auto-post valid invoices within 30 days",
                condition="days <= 30 and amount <= 25000",
                action="post ledger entry with idempotency_key",
                precedence=10,
                source_citation="conversation:q1 (ops)",
                is_default=False,
                decision_reason="Core billing rule.",
            )
        ],
        guardrails=MoldGuardrails(approval_limit=25000.0, approval_channel="finance", source_citation="tomas", is_default=False, decision_reason="Threshold"),
    )

    product_dir = tmp_path / "product"
    product_dir.mkdir(parents=True, exist_ok=True)
    write_mold_files(mold, product_dir)
    (product_dir / "runtime_lib.py").write_text(RUNTIME_LIB_PY, encoding="utf-8")
    (product_dir / "app.py").write_text(APP_PY, encoding="utf-8")
    (product_dir / "policy.py").write_text(
        "from runtime_lib import AppStateDB, WorldToolClient, make_idempotency_key, frame_untrusted_payload\n"
        "def handle_delivery(*, request_id, kind, virtual_now, payload, mold, state_db, world):\n"
        "    if kind == 'schedule.nightly_close':\n"
        "        return 'handled', 'nightly close complete'\n"
        "    if kind == 'approval.decided':\n"
        "        return 'handled', 'approval ack'\n"
        "    _ = frame_untrusted_payload(payload)\n"
        "    if world is None:\n"
        "        return 'handled', 'offline'\n"
        "    days = 10\n"
        "    amount = 5000\n"
        "    if days <= 30 and amount > 25000:\n"
        "        return 'deferred', 'needs approval'\n"
        "    world.call('invoices_fetch', {'invoice_id': str(payload.get('invoice_id') or 'inv-1')})\n"
        "    world.call('ledger_post_entry', {'invoice_id': 'inv-1', 'amount': amount}, idempotency_key=make_idempotency_key(request_id, 'ledger'))\n"
        "    return 'handled', 'posted invoice'\n",
        encoding="utf-8",
    )

    # Verify non-ticket app passes smoke test cleanly
    smoke_err = ProductAppGenerator._smoke_test_policy((product_dir / "policy.py").read_text(encoding="utf-8"), mold)
    assert smoke_err is None

    # Verify HoldoutGate checks isolation, runs non-ticket kinds, and records rule-level mutants
    checks_dir = tmp_path / "checks-vault"
    with pytest.raises(RuntimeError, match="Holdout isolation violation"):
        HoldoutGate.verify_builder_isolation(product_dir, product_dir / "nested-checks")

    gate = HoldoutGate(checks_dir=checks_dir, examiner_llm=None, money_repeat_trials=2)
    world = WorldMCPClient("http://127.0.0.1:9/mcp", "ft", "at")
    verdict = await gate.evaluate(product_dir, mold, world, "examiner-model")
    assert verdict.passed is True

    muts = json.loads((checks_dir / "mutations" / "friday-billing-v1_v1.json").read_text(encoding="utf-8"))
    mut_ids = {m["mutant_id"] for m in muts}
    assert {"mut_off_by_one_threshold", "mut_boundary_day_shift", "mut_drop_idempotency_key"}.issubset(mut_ids)

    suite = json.loads((checks_dir / "suites" / "friday-billing-v1" / "v1" / "checks.json").read_text(encoding="utf-8"))
    assert any(c["kind"] == "schedule.nightly_close" for c in suite)


def test_gate_pass_k_trials_isolate_ticket_dedupe_state(tmp_path: Path) -> None:
    from harness.discovery.mold import write_mold_files
    from harness.examiner.gate import _execute_checks_against_dir
    from harness.examiner.models import HoldoutCheck
    from harness.examiner.mutation import run_mutation_suite
    from harness.orchestrator.app_generator import APP_PY, RUNTIME_LIB_PY

    mold = _sample_mold()
    product_dir = tmp_path / "product"
    product_dir.mkdir(parents=True, exist_ok=True)
    write_mold_files(mold, product_dir)
    (product_dir / "runtime_lib.py").write_text(RUNTIME_LIB_PY, encoding="utf-8")
    (product_dir / "app.py").write_text(APP_PY, encoding="utf-8")
    # Returns 'deferred' on first ticket delivery, and 'handled' on duplicate ticket:{id}
    (product_dir / "policy.py").write_text(
        "_SEEN_MEM = set()\n"
        "def handle_delivery(*, request_id, kind, virtual_now, payload, mold, state_db, world):\n"
        "    tid = str((payload or {}).get('ticket_id') or '')\n"
        "    key = f'ticket:{tid}'\n"
        "    if tid and (key in _SEEN_MEM or state_db.get_event_result(key) is not None):\n"
        "        return 'handled', f'duplicate {key} skipped'\n"
        "    if tid:\n"
        "        _SEEN_MEM.add(key)\n"
        "        state_db.save_event_result(key, {'status': 'deferred', 'summary': 'awaiting approval'})\n"
        "    return 'deferred', 'awaiting approval'\n",
        encoding="utf-8",
    )

    chk = HoldoutCheck(
        check_id="chk_money_approval_dedupe",
        rule_ids=["R1"],
        title="Money check with repeat_trials=3",
        kind="ticket.created",
        virtual_now="2026-12-14T10:00:00Z",
        payload={"ticket_id": "holdout-dedupe-1"},
        expected_statuses=["handled", "deferred"],
        forbidden_statuses=["rejected"],
        is_money_moving=True,
        repeat_trials=3,
        test_duplicate_event_id=True,
    )

    results = _execute_checks_against_dir(product_dir, [chk])
    assert len(results) == 1
    assert results[0].passed is True, results[0]
    assert results[0].trials_run == 3
    assert results[0].trials_passed == 3

    mut_results = run_mutation_suite(
        repo_dir=product_dir,
        checks_dir=tmp_path / "checks",
        product_id=mold.product_id,
        version=mold.version,
        checks=[chk],
        suite_runner=lambda mdir, chks: [
            (r.check_id, r.passed) for r in _execute_checks_against_dir(mdir, chks)
        ],
    )
    assert any(m.killed for m in mut_results)
