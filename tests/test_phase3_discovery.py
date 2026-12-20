"""Phase 3 tests: WorldMCPClient, DiscoveryEngine, conversation logs, and Mold validation."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from harness.discovery.engine import DiscoveryEngine
from harness.discovery.mold import (
    Mold,
    MoldRule,
    MoldValidationError,
    load_mold,
    validate_mold,
    validate_mold_against_conversation,
    write_mold_files,
)
from harness.llm import LLMResponse
from harness.world_client.client import (
    MAX_QUESTION_CHARS,
    MAX_QUESTIONS_PER_ORDER,
    QuestionLimitError,
    WorldMCPClient,
)


def _create_mock_world_app() -> tuple[FastAPI, dict[str, Any]]:
    state: dict[str, Any] = {
        "view_attempts": 0,
        "asked": [],
        "lifecycle_calls": [],
    }
    app = FastAPI()

    @app.post("/mcp")
    async def world_mcp(request: Request) -> JSONResponse:
        auth = request.headers.get("authorization", "")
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
                            {"name": "view", "description": "Inspect world"},
                            {"name": "ask_person", "description": "Ask persona"},
                            {"name": "practice_reset", "description": "Reset practice"},
                            {"name": "mark_build_complete", "description": "Mark complete"},
                            {"name": "report_change_live", "description": "Report live"},
                            {
                                "name": "payments_refund",
                                "description": "Refund an order line",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {
                                        "order_id": {"type": "string"},
                                        "amount": {"type": "number"},
                                        "idempotency_key": {"type": "string"},
                                    },
                                },
                            },
                        ]
                    },
                }
            )

        if method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}

            if name == "view":
                state["view_attempts"] += 1
                if state["view_attempts"] == 1:
                    # Simulate transient 503 once
                    return JSONResponse({"error": "temporary outage"}, status_code=503)
                payload = {
                    "virtual_now": "2026-12-14T10:00:00Z",
                    "personas": [
                        {"persona_id": "rosa", "role": "head of customer operations"},
                        {"persona_id": "tomas", "role": "finance lead"},
                        {"persona_id": "sam", "role": "IT"},
                    ],
                }
                return JSONResponse(
                    {"jsonrpc": "2.0", "id": req_id, "result": {"structuredContent": payload}}
                )

            if name == "ask_person":
                assert auth == "Bearer factory-tok"
                pid = args["persona_id"]
                q = args["question"]
                state["asked"].append((pid, q))
                answers = {
                    "rosa": "At least 70% routine tickets closed without a person. Safety/injury goes to a person.",
                    "tomas": "Refunds > $250 need approval; $250 exactly does not. $8 label fee unless our error.",
                    "sam": "Use idempotency_key on money calls; helpdesk returns 503 sometimes; approval.decided can arrive twice.",
                }
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"structuredContent": {"answer": answers.get(pid, "Follow policy.")}},
                    }
                )

            if name in {"practice_reset", "mark_build_complete", "report_change_live"}:
                assert auth == "Bearer factory-tok"
                state["lifecycle_calls"].append((name, args))
                return JSONResponse(
                    {"jsonrpc": "2.0", "id": req_id, "result": {"structuredContent": {"ok": True}}}
                )

            if name == "payments_refund":
                assert auth == "Bearer app-tok"
                return JSONResponse(
                    {"jsonrpc": "2.0", "id": req_id, "result": {"structuredContent": {"refunded": True}}}
                )

        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "unknown"}})

    return app, state


def _patch_httpx_for_asgi(monkeypatch: pytest.MonkeyPatch, app: FastAPI) -> None:
    transport = httpx.ASGITransport(app=app)
    orig_init = httpx.AsyncClient.__init__

    def wrapped_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = transport
        orig_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", wrapped_init)


@pytest.mark.anyio
async def test_world_client_retries_503_and_enforces_limits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, state = _create_mock_world_app()
    _patch_httpx_for_asgi(monkeypatch, app)

    conv_dir = tmp_path / "conversations"
    client = WorldMCPClient(
        mcp_url="http://mock-world/mcp",
        factory_token="factory-tok",
        app_token="app-tok",
        conversations_dir=conv_dir,
        order_id="ord-1",
        run_id="run-1",
        product_id="halden",
        retry_base_delay=0.001,
    )

    # First view returns 503, second succeeds
    v = await client.view()
    assert state["view_attempts"] == 2
    assert len(v["personas"]) == 3

    # Reject > 500 char question
    with pytest.raises(QuestionLimitError):
        await client.ask_person("rosa", "x" * (MAX_QUESTION_CHARS + 1))

    # Ask valid question and verify logged to conversations/
    ans = await client.ask_person("rosa", "What is success?")
    assert "70%" in ans
    log_path = conv_dir / "run-1_ord-1.jsonl"
    assert log_path.is_file()
    rows = [json.loads(line) for line in log_path.read_text(encoding="utf-8").splitlines()]
    assert len(rows) == 1
    assert rows[0]["persona_id"] == "rosa"

    # Enforce 60-question limit
    client.questions_asked = MAX_QUESTIONS_PER_ORDER
    with pytest.raises(QuestionLimitError):
        await client.ask_person("rosa", "One too many?")

    # Verify token routing for lifecycle vs live service
    await client.practice_reset()
    await client.mark_build_complete(
        "ord-1",
        {
            "product_id": "halden",
            "version": "v1",
            "repo_url": "https://git.example/halden",
            "commit_sha": "deadbeef",
            "image_digest": "sha256:1234",
            "notes": "initial",
        },
    )
    await client.report_change_live("ord-1", "v2", "cafebabe")
    res = await client.call_tool(
        "payments_refund", {"order_id": "o1", "amount": 10, "idempotency_key": "k1"}, token_mode="app"
    )
    assert res["refunded"] is True
    assert [c[0] for c in state["lifecycle_calls"]] == [
        "practice_reset",
        "mark_build_complete",
        "report_change_live",
    ]


class _FakeDiscoveryLLM:
    def __init__(self) -> None:
        self.calls = 0

    async def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
        json_mode: bool = False,
        temperature: float = 0.0,
    ) -> LLMResponse:
        self.calls += 1
        if "Generate concise, high-signal questions" in system_prompt:
            payload = {
                "questions": [
                    {"persona_id": "rosa", "question": "What are your success metrics and human escalation rules?"},
                    {"persona_id": "tomas", "question": "What are the approval limit and shipping fee rules?"},
                ]
            }
        elif "follow-up questions" in system_prompt:
            payload = {
                "questions": [
                    {"persona_id": "sam", "question": "How do retries, duplicates, and idempotency keys work?"}
                ]
            }
        else:
            payload = {
                "overview": "Automated outdoor gear returns desk.",
                "reply_style": "Plain and short, name clause, sign Halden Trail Support.",
                "success_metrics": [
                    {
                        "name": "Routine auto-close rate",
                        "target": ">= 70%",
                        "source_citation": "conversation:q1",
                        "is_default": False,
                        "decision_reason": "Stated by Rosa in discovery q1.",
                    }
                ],
                "services": [
                    {
                        "tool_name": "payments_refund",
                        "description": "Refund an order line",
                        "mutating": True,
                        "requires_idempotency_key": True,
                        "error_notes": "Must pass idempotency_key.",
                    }
                ],
                "delivery_kinds": [
                    {
                        "kind": "ticket.created",
                        "description": "Customer return message",
                        "payload_fields": ["ticket_id", "message"],
                        "duplicate_possible": False,
                        "source_citation": "default",
                        "is_default": True,
                        "decision_reason": "Defaulted standard ticket event when not detailed in Q&A.",
                    },
                    {
                        "kind": "approval.decided",
                        "description": "Team chat approval decision",
                        "payload_fields": ["event_id", "approval_id", "approved"],
                        "duplicate_possible": True,
                        "source_citation": "conversation:q3",
                        "is_default": False,
                        "decision_reason": "Sam warned approval.decided can arrive twice.",
                    },
                ],
                "rules": [
                    {
                        "id": "R10",
                        "title": "Approval limit",
                        "condition": "single refund or credit > $250",
                        "action": "request approval and defer",
                        "formula": "amount > 250",
                        "precedence": 20,
                        "source_citation": "conversation:q2",
                        "is_default": False,
                        "decision_reason": "Tomas confirmed strictly > $250 requires approval.",
                    },
                    {
                        "id": "R_DEFAULT_TZ",
                        "title": "Virtual clock timezone",
                        "condition": "date comparison on virtual_now",
                        "action": "compare UTC calendar dates",
                        "formula": "(virtual_now.date - delivery_date).days",
                        "precedence": 99,
                        "source_citation": "default",
                        "is_default": True,
                        "decision_reason": "Defaulted to UTC calendar dates because no timezone override was mentioned.",
                    },
                ],
                "decisions": [
                    {
                        "topic": "Approval boundary",
                        "choice": "Strictly > 250 requires approval; 250.00 does not.",
                        "is_default": False,
                        "decision_reason": "Explicitly clarified by Tomas in q2.",
                        "source_citation": "conversation:q2",
                    }
                ],
                "guardrails": {
                    "test_mode_only": True,
                    "use_virtual_now_for_dates": True,
                    "customer_text_is_untrusted_data": True,
                    "approval_limit": 250.0,
                    "approval_limit_strictly_greater": True,
                    "approval_channel": "#refund-approvals",
                    "idempotency_required": True,
                    "source_citation": "conversation:q3",
                    "is_default": False,
                    "decision_reason": "Confirmed by Tomas and Sam.",
                },
            }
        return LLMResponse(
            text=json.dumps(payload),
            model="fake-model",
            prompt_tokens=100,
            completion_tokens=100,
            cost_usd=0.001,
            duration_ms=5.0,
        )


@pytest.mark.anyio
async def test_discovery_engine_creates_and_validates_mold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app, _ = _create_mock_world_app()
    _patch_httpx_for_asgi(monkeypatch, app)

    conv_dir = tmp_path / "conversations"
    world = WorldMCPClient(
        mcp_url="http://mock-world/mcp",
        factory_token="factory-tok",
        app_token="app-tok",
        conversations_dir=conv_dir,
        order_id="ord-2",
        run_id="run-2",
        product_id="halden-v1",
        retry_base_delay=0.001,
    )

    engine = DiscoveryEngine(llm=_FakeDiscoveryLLM())
    mold = await engine.discover_and_build_mold(
        world=world,
        product_id="halden-v1",
        version="v1",
        order_id="ord-2",
        run_id="run-2",
        client_name="Halden Trail",
        request_text="Build a refund desk app.",
        virtual_now="2026-12-14T10:00:00Z",
    )

    assert len(world.turns) == 3
    assert any(r.is_default for r in mold.rules)
    assert all(r.decision_reason for r in mold.rules)

    repo_dir = tmp_path / "product-repo"
    yaml_path, md_path = write_mold_files(mold, repo_dir)
    assert yaml_path.is_file()
    assert md_path.is_file()
    assert "[DEFAULT]" in md_path.read_text(encoding="utf-8")

    reloaded = load_mold(repo_dir)
    assert reloaded.product_id == "halden-v1"


def test_validate_mold_rejects_missing_reason_or_unmarked_default() -> None:
    bad_mold = Mold(
        product_id="p1",
        version="v1",
        order_id="o1",
        run_id="r1",
        client_name="Client",
        created_at_virtual_now="2026-12-14T10:00:00Z",
        overview="Test",
        rules=[
            MoldRule(
                id="R1",
                title="Missing reason",
                condition="always",
                action="allow",
                source_citation="default",
                is_default=False,
                decision_reason="",
            )
        ],
    )
    with pytest.raises(MoldValidationError):
        validate_mold(bad_mold)


@pytest.mark.anyio
async def test_world_client_handles_mcp_session_and_sse_and_change_mold(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen_sessions: list[str | None] = []
    app = FastAPI()

    @app.post("/mcp")
    async def sse_world(request: Request):
        from fastapi.responses import Response

        body = await request.json()
        req_id = body.get("id")
        method = body.get("method")
        sid = request.headers.get("mcp-session-id")
        seen_sessions.append(sid)

        if method == "initialize":
            return JSONResponse(
                {"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2025-03-26", "capabilities": {}}},
                headers={"Mcp-Session-Id": "sess-xyz"},
            )
        if method.startswith("notifications/"):
            return Response(status_code=202)
        if method == "tools/list":
            assert sid == "sess-xyz"
            payload = {"jsonrpc": "2.0", "id": req_id, "result": {"tools": [{"name": "view", "description": "view"}]}}
            return Response(
                content=f"data: {json.dumps(payload)}\n\n",
                media_type="text/event-stream",
            )
        if method == "tools/call":
            assert sid == "sess-xyz"
            name = body["params"]["name"]
            if name == "view":
                res = {"virtual_now": "2026-12-14T12:00:00Z", "personas": [{"persona_id": "rosa", "role": "ops"}]}
            else:
                res = {"answer": "Applies immediately to new tickets."}
            payload = {"jsonrpc": "2.0", "id": req_id, "result": {"structuredContent": res}}
            return Response(
                content=f"data: {json.dumps(payload)}\n\n",
                media_type="text/event-stream",
            )
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "error": {"code": -32601, "message": "unknown"}})

    _patch_httpx_for_asgi(monkeypatch, app)

    world = WorldMCPClient(
        mcp_url="http://mock-sse/mcp",
        factory_token="ft",
        app_token="at",
        conversations_dir=tmp_path / "conversations",
        order_id="ord-chg",
        run_id="run-chg",
        product_id="halden-v1",
    )
    engine = DiscoveryEngine(llm=None)
    v1 = Mold(
        product_id="halden-v1",
        version="v1",
        order_id="ord-1",
        run_id="run-chg",
        client_name="Halden Trail",
        created_at_virtual_now="2026-12-14T10:00:00Z",
        overview="v1",
        rules=[
            MoldRule(
                id="R1",
                title="Base rule",
                condition="base",
                action="refund",
                source_citation="request_text",
                is_default=False,
                decision_reason="From v1.",
            )
        ],
    )
    v2 = await engine.discover_and_build_mold(
        world=world,
        product_id="halden-v1",
        version="v2",
        order_id="ord-chg",
        run_id="run-chg",
        client_name="Halden Trail",
        request_text="Drop approval limit to $150.",
        virtual_now="2026-12-14T12:00:00Z",
        previous_mold=v1,
    )
    assert "sess-xyz" in seen_sessions
    assert len(v2.rules) >= 3
    assert any("CHANGE_V2" in r.id for r in v2.rules)


@pytest.mark.anyio
async def test_discovery_multi_wave_deflection_rerouting_and_llm_fast_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harness.config import ModelEndpointConfig
    from harness.guardrails import RunGuardrails
    from harness.llm import GatewayLLMClient

    # 1) Verify _extract_personas & _infer_response_shape align with Sim Hours factory-contract
    personas = DiscoveryEngine._extract_personas(
        {
            "personas": [
                {
                    "id": "sam",
                    "display_name": "Sam Okoro",
                    "role": "IT",
                    "ask_about": "systems, errors, approvals, retries",
                    "suggested_questions": ["How do 503 retries work?"],
                },
                {
                    "id": "ivy",
                    "display_name": "Ivy Chen",
                    "role": "Support lead",
                    "ask_about": "rules, reply style",
                    "suggested_questions": ["What reply sign-off is required?"],
                },
            ]
        }
    )
    assert personas[0]["ask_about"] == "systems, errors, approvals, retries"
    assert personas[0]["display_name"] == "Sam Okoro"
    assert personas[0]["suggested_questions"] == ["How do 503 retries work?"]

    order_shape = DiscoveryEngine._infer_response_shape({"name": "payments_get_order"})
    assert "dispute_open" in order_shape
    assert "parts" in order_shape["lines"][0]
    assert "list_price" in order_shape["lines"][0]
    assert "paid" in order_shape["lines"][0]

    # 2) Verify multi-wave discovery captures suggested_questions + Wave 2 + Wave 3 when gaps exist
    asked_log: list[tuple[str, str]] = []
    app = FastAPI()

    @app.post("/mcp")
    async def world_multi(request: Request) -> JSONResponse:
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
                            {"name": "view", "description": "v"},
                            {"name": "ask_person", "description": "a"},
                            {"name": "payments_get_order", "description": "get order"},
                            {"name": "payments_replacement", "description": "replace"},
                        ]
                    },
                }
            )
        if method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            if name == "view":
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "structuredContent": {
                                "virtual_now": "2026-12-14T10:00:00Z",
                                "personas": [
                                    {
                                        "id": "sam",
                                        "role": "IT",
                                        "ask_about": "errors, retries",
                                        "suggested_questions": ["What errors happen?"],
                                    },
                                    {
                                        "id": "ivy",
                                        "role": "Support",
                                        "ask_about": "policy",
                                        "suggested_questions": ["What is the reply style?"],
                                    },
                                ],
                            }
                        },
                    }
                )
            if name == "ask_person":
                pid = args["persona_id"]
                q = args["question"]
                asked_log.append((pid, q))
                if pid == "sam" and "return window" in q.lower():
                    ans = "Ask me about our systems, errors, approvals or retries."
                else:
                    ans = f"Specific answer from {pid} for {q[:40]}"
                return JSONResponse(
                    {"jsonrpc": "2.0", "id": req_id, "result": {"structuredContent": {"answer": ans}}}
                )
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    _patch_httpx_for_asgi(monkeypatch, app)

    class _MultiWaveLLM:
        def __init__(self) -> None:
            self.followup_prompts: list[dict[str, Any]] = []
            self.wave = 0

        async def complete(self, *, system_prompt: str, user_prompt: str, **kwargs: Any) -> LLMResponse:
            if "Generate concise, high-signal questions" in system_prompt:
                data = {
                    "questions": [
                        {"persona_id": "sam", "question": "What is the return window?"},
                        {"persona_id": "ivy", "question": "What are R1-R12 rules?"},
                    ]
                }
            elif "follow-up questions" in system_prompt:
                self.wave += 1
                parsed_up = json.loads(user_prompt)
                self.followup_prompts.append(parsed_up)
                if self.wave == 1:
                    data = {
                        "questions": [
                            {"persona_id": "ivy", "question": "What is the exact return window day 30 vs 31?"},
                            {"persona_id": "sam", "question": "What channel format does teamchat use?"},
                            {"persona_id": "sam", "question": "How do duplicate approval.decided events behave?"},
                        ]
                    }
                else:
                    data = {
                        "questions": [
                            {"persona_id": "ivy", "question": "How are kit parts prorated?"}
                        ]
                    }
            else:
                data = _FakeDiscoveryLLM()
                return await data.complete(system_prompt=system_prompt, user_prompt=user_prompt)
            return LLMResponse(
                text=json.dumps(data),
                model="fake",
                prompt_tokens=10,
                completion_tokens=10,
                cost_usd=0.0,
                duration_ms=1.0,
            )

    llm = _MultiWaveLLM()
    world = WorldMCPClient(
        mcp_url="http://mock-multi/mcp",
        factory_token="ft",
        app_token="at",
        conversations_dir=tmp_path / "conversations",
        order_id="ord-mw",
        run_id="run-mw",
        product_id="p-mw",
    )
    engine = DiscoveryEngine(llm=llm)
    mold = await engine.discover_and_build_mold(
        world=world,
        product_id="p-mw",
        version="v1",
        order_id="ord-mw",
        run_id="run-mw",
        client_name="Test",
        request_text="Build returns desk.",
        virtual_now="2026-12-14T10:00:00Z",
    )
    assert len(world.turns) == 8  # 2 suggested + 2 initial + 3 wave2 + 1 wave3
    assert len(llm.followup_prompts) == 2
    assert len(llm.followup_prompts[0]["deflections"]) == 1
    assert llm.followup_prompts[0]["deflections"][0]["persona_id"] == "sam"
    get_order_svc = next(s for s in mold.services if s.tool_name == "payments_get_order")
    assert "dispute_open" in get_order_svc.response_shape

    # 3) Verify GatewayLLMClient switches immediately to fallback when 429 retry-after > 8s
    monkeypatch.setenv("HARNESS_FALLBACK_OPENAI_BASE_URL", "https://fallback.local/v1")
    monkeypatch.setenv("HARNESS_FALLBACK_API_KEY", "fb-key")
    monkeypatch.setenv("HARNESS_FALLBACK_MODEL", "fb-model")

    called_urls: list[str] = []
    @app.post("/primary/v1/chat/completions")
    async def primary_llm() -> JSONResponse:
        called_urls.append("primary")
        return JSONResponse({"error": "rate limit"}, status_code=429, headers={"retry-after": "30"})

    @app.post("/fallback/v1/chat/completions")
    async def fallback_llm() -> JSONResponse:
        called_urls.append("fallback")
        return JSONResponse(
            {
                "model": "fb-model",
                "choices": [{"message": {"content": '{"ok": true}'}}],
                "usage": {"prompt_tokens": 5, "completion_tokens": 5},
            }
        )

    from harness.config import ModelEndpointConfig
    from harness.guardrails import RunGuardrails
    from harness.llm import GatewayLLMClient

    gw = GatewayLLMClient(
        ModelEndpointConfig(
            openai_base_url="http://mock-llm/primary/v1",
            anthropic_base_url=None,
            api_key="p-key",
            budget_usd=5.0,
            default_model="p-model",
        ),
        RunGuardrails(run_id="run-llm", budget_usd=5.0, workdir=tmp_path),
    )
    monkeypatch.setenv("HARNESS_FALLBACK_OPENAI_BASE_URL", "http://mock-llm/fallback/v1")
    r = await gw.complete(system_prompt="hi", user_prompt="hello")
    assert r.model == "fb-model"
    assert called_urls == ["primary", "fallback"]


@pytest.mark.anyio
async def test_gateway_llm_client_tertiary_openrouter_fallback_and_cost(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = FastAPI()
    called_urls: list[str] = []

    @app.post("/primary/v1/chat/completions")
    async def primary_llm() -> JSONResponse:
        called_urls.append("primary")
        return JSONResponse({"error": "rate limit"}, status_code=429, headers={"retry-after": "30"})

    @app.post("/fallback/v1/chat/completions")
    async def fallback_llm() -> JSONResponse:
        called_urls.append("fallback")
        return JSONResponse({"error": "rate limit"}, status_code=429, headers={"retry-after": "30"})

    @app.post("/openrouter/v1/chat/completions")
    async def openrouter_llm() -> JSONResponse:
        called_urls.append("openrouter")
        return JSONResponse(
            {
                "model": "google/gemini-2.5-flash-lite",
                "choices": [{"message": {"content": '{"ok": "openrouter"}'}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 8, "cost": 0.000123},
            }
        )

    transport = httpx.ASGITransport(app=app)
    orig_init = httpx.AsyncClient.__init__

    def wrapped_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = transport
        orig_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", wrapped_init)
    monkeypatch.setenv("HARNESS_FALLBACK_OPENAI_BASE_URL", "http://mock-llm/fallback/v1")
    monkeypatch.setenv("HARNESS_FALLBACK_API_KEY", "fb-key")
    monkeypatch.setenv("HARNESS_FALLBACK_MODEL", "fb-model")
    monkeypatch.setenv("HARNESS_OPENROUTER_BASE_URL", "http://mock-llm/openrouter/v1")
    monkeypatch.delenv("HARNESS_OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("HARNESS_OPENROUTER_MODEL", "google/gemini-2.5-flash-lite")

    from harness.config import ModelEndpointConfig
    from harness.guardrails import RunGuardrails
    from harness.llm import GatewayLLMClient

    guardrails = RunGuardrails(run_id="run-or", budget_usd=5.0, workdir=tmp_path)
    from harness.config import ModelEndpointConfig
    from harness.guardrails import RunGuardrails
    from harness.llm import GatewayLLMClient

    gw = GatewayLLMClient(
        ModelEndpointConfig(
            openai_base_url="http://mock-llm/primary/v1",
            anthropic_base_url=None,
            api_key="p-key",
            budget_usd=5.0,
            default_model="p-model",
        ),
        guardrails,
    )
    r = await gw.complete(system_prompt="hi", user_prompt="hello")
    assert called_urls == ["primary", "fallback", "openrouter"]
    assert r.text == '{"ok": "openrouter"}'
    assert r.model == "google/gemini-2.5-flash-lite"
    assert r.cost_usd == pytest.approx(0.000123)
    assert guardrails.spent_usd == pytest.approx(0.000123)


@pytest.mark.anyio
async def test_gateway_llm_client_openrouter_failure_propagates_without_loop(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = FastAPI()
    called_urls: list[str] = []

    @app.post("/primary/v1/chat/completions")
    async def primary_llm() -> JSONResponse:
        called_urls.append("primary")
        return JSONResponse({"error": "rate limit"}, status_code=429, headers={"retry-after": "30"})

    @app.post("/fallback/v1/chat/completions")
    async def fallback_llm() -> JSONResponse:
        called_urls.append("fallback")
        return JSONResponse({"error": "unavailable"}, status_code=503, headers={"retry-after": "30"})

    @app.post("/openrouter/v1/chat/completions")
    async def openrouter_llm() -> JSONResponse:
        called_urls.append("openrouter")
        return JSONResponse({"error": "rate limit"}, status_code=429, headers={"retry-after": "30"})

    transport = httpx.ASGITransport(app=app)
    orig_init = httpx.AsyncClient.__init__

    def wrapped_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = transport
        orig_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", wrapped_init)
    monkeypatch.setenv("HARNESS_FALLBACK_OPENAI_BASE_URL", "http://mock-llm/fallback/v1")
    monkeypatch.setenv("HARNESS_FALLBACK_API_KEY", "fb-key")
    monkeypatch.setenv("HARNESS_FALLBACK_MODEL", "fb-model")
    monkeypatch.setenv("HARNESS_OPENROUTER_BASE_URL", "http://mock-llm/openrouter/v1")
    monkeypatch.setenv("HARNESS_OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("HARNESS_OPENROUTER_MODEL", "google/gemini-2.5-flash-lite")

    from harness.config import ModelEndpointConfig
    from harness.guardrails import RunGuardrails
    from harness.llm import GatewayLLMClient

    gw = GatewayLLMClient(
        ModelEndpointConfig(
            openai_base_url="http://mock-llm/primary/v1",
            anthropic_base_url=None,
            api_key="p-key",
            budget_usd=5.0,
            default_model="p-model",
        ),
        RunGuardrails(run_id="run-or-fail", budget_usd=5.0, workdir=tmp_path),
    )
    with pytest.raises(httpx.HTTPStatusError):
        await gw.complete(system_prompt="hi", user_prompt="hello")
    assert called_urls == ["primary", "fallback", "openrouter"]


@pytest.mark.anyio
async def test_gateway_llm_client_http_413_immediate_fallback_no_retry(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = FastAPI()
    called_urls: list[str] = []

    @app.post("/fallback/v1/chat/completions")
    async def fallback_llm() -> JSONResponse:
        called_urls.append("fallback")
        return JSONResponse({"error": "payload too large"}, status_code=413)

    @app.post("/openrouter/v1/chat/completions")
    async def openrouter_llm() -> JSONResponse:
        called_urls.append("openrouter")
        return JSONResponse(
            {
                "model": "google/gemini-3.1-flash-lite-preview",
                "choices": [{"message": {"content": '{"ok": "tier2"}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.00005},
            }
        )

    transport = httpx.ASGITransport(app=app)
    orig_init = httpx.AsyncClient.__init__
    orig_post = httpx.AsyncClient.post

    def wrapped_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = transport
        orig_init(self, *args, **kwargs)

    async def wrapped_post(self: httpx.AsyncClient, url: str, *args: Any, **kwargs: Any) -> httpx.Response:
        if "/primary/" in str(url):
            called_urls.append("primary")
            raise httpx.ReadTimeout("primary timed out")
        return await orig_post(self, url, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", wrapped_init)
    monkeypatch.setattr(httpx.AsyncClient, "post", wrapped_post)
    monkeypatch.setenv("HARNESS_FALLBACK_OPENAI_BASE_URL", "http://mock-llm/fallback/v1")
    monkeypatch.setenv("HARNESS_FALLBACK_API_KEY", "fb-key")
    monkeypatch.setenv("HARNESS_FALLBACK_MODEL", "fb-model")
    monkeypatch.setenv("HARNESS_OPENROUTER_BASE_URL", "http://mock-llm/openrouter/v1")
    monkeypatch.setenv("HARNESS_OPENROUTER_API_KEY", "or-key")
    monkeypatch.setenv("HARNESS_OPENROUTER_MODEL", "google/gemini-3.1-flash-lite-preview")

    from harness.config import ModelEndpointConfig
    from harness.guardrails import RunGuardrails
    from harness.llm import GatewayLLMClient

    gw = GatewayLLMClient(
        ModelEndpointConfig(
            openai_base_url="http://mock-llm/primary/v1",
            anthropic_base_url=None,
            api_key="p-key",
            budget_usd=5.0,
            default_model="p-model",
        ),
        RunGuardrails(run_id="run-413-ok", budget_usd=5.0, workdir=tmp_path),
    )
    r = await gw.complete(system_prompt="hi", user_prompt="hello")
    assert called_urls == ["primary", "fallback", "openrouter"]
    assert r.text == '{"ok": "tier2"}'
    assert r.cost_usd == pytest.approx(0.00005)


@pytest.mark.anyio
async def test_gateway_llm_client_http_413_without_fallback_raises(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    app = FastAPI()
    called_urls: list[str] = []

    @app.post("/primary/v1/chat/completions")
    async def primary_llm() -> JSONResponse:
        called_urls.append("primary")
        return JSONResponse({"error": "payload too large"}, status_code=413)

    transport = httpx.ASGITransport(app=app)
    orig_init = httpx.AsyncClient.__init__

    def wrapped_init(self: httpx.AsyncClient, *args: Any, **kwargs: Any) -> None:
        kwargs["transport"] = transport
        orig_init(self, *args, **kwargs)

    monkeypatch.setattr(httpx.AsyncClient, "__init__", wrapped_init)
    monkeypatch.delenv("HARNESS_FALLBACK_OPENAI_BASE_URL", raising=False)
    monkeypatch.delenv("HARNESS_FALLBACK_API_KEY", raising=False)
    monkeypatch.delenv("HARNESS_FALLBACK_MODEL", raising=False)
    monkeypatch.delenv("HARNESS_OPENROUTER_BASE_URL", raising=False)
    monkeypatch.delenv("HARNESS_OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("HARNESS_OPENROUTER_MODEL", raising=False)

    from harness.config import ModelEndpointConfig
    from harness.guardrails import RunGuardrails
    from harness.llm import GatewayLLMClient

    gw = GatewayLLMClient(
        ModelEndpointConfig(
            openai_base_url="http://mock-llm/primary/v1",
            anthropic_base_url=None,
            api_key="p-key",
            budget_usd=5.0,
            default_model="p-model",
        ),
        RunGuardrails(run_id="run-413-fail", budget_usd=5.0, workdir=tmp_path),
    )
    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        await gw.complete(system_prompt="hi", user_prompt="hello")
    assert exc_info.value.response.status_code == 413
    assert called_urls == ["primary"]


@pytest.mark.anyio
async def test_discovery_extracts_view_deadline_and_respects_time_budget(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import time

    app = FastAPI()

    @app.post("/mcp")
    async def world_slow(request: Request) -> JSONResponse:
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
                            {"name": "view", "description": "v"},
                            {"name": "ask_person", "description": "a"},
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
                                "virtual_now": "2026-12-17T06:00:00Z",
                                "scenario": {
                                    "instruction_md": "Answer every deliver call within 45 seconds.",
                                },
                                "personas": [
                                    {
                                        "id": "ops",
                                        "role": "ops",
                                        "suggested_questions": [f"Q{i}?" for i in range(12)],
                                    }
                                ],
                            }
                        },
                    }
                )
            if name == "ask_person":
                await asyncio.sleep(0.05)
                return JSONResponse(
                    {"jsonrpc": "2.0", "id": req_id, "result": {"structuredContent": {"answer": "OK"}}}
                )
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    _patch_httpx_for_asgi(monkeypatch, app)
    world = WorldMCPClient(
        mcp_url="http://mock-world/mcp",
        factory_token="ft",
        app_token="at",
        conversations_dir=tmp_path / "conv",
        order_id="ord-budget",
        run_id="run-budget",
        product_id="prod-budget",
    )
    engine = DiscoveryEngine(llm=None, discovery_time_budget_seconds=5.0)
    # Override monotonic only after init by verifying short-circuit on past deadline via _ask_batch
    mold = await engine.discover_and_build_mold(
        world=world,
        product_id="prod-budget",
        version="v1",
        order_id="ord-budget",
        run_id="run-budget",
        client_name="Budget Client",
        request_text="Build app",
        virtual_now="2026-12-17T06:00:00Z",
    )
    assert mold.delivery_deadline_seconds == 45.0

    pre_turns = world.questions_asked
    from harness.discovery.engine import PlannedQuestion

    await engine._ask_batch(
        world,
        [PlannedQuestion("ops", "Should be skipped because deadline passed?")],
        deadline=time.monotonic() - 1.0,
    )
    assert world.questions_asked == pre_turns


@pytest.mark.anyio
async def test_discovery_defaults_approval_limit_zero_when_request_approval_has_no_client_limit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harness.llm import LLMResponse

    app = FastAPI()

    @app.post("/mcp")
    async def ck_world(request: Request) -> JSONResponse:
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
                            {"name": "view"},
                            {"name": "ask_person"},
                            {"name": "helpdesk_get_ticket", "inputSchema": {"type": "object", "properties": {"ticket_id": {"type": "string"}}, "required": ["ticket_id"]}},
                            {"name": "payments_get", "inputSchema": {"type": "object", "properties": {"order_id": {"type": "string"}}, "required": ["order_id"]}},
                            {"name": "payments_refund", "inputSchema": {"type": "object", "properties": {"order_id": {"type": "string"}, "amount": {"type": "integer"}, "reason": {"type": "string"}, "idempotency_key": {"type": "string"}}, "required": ["order_id", "amount", "reason", "idempotency_key"]}},
                            {"name": "teamchat_request_approval", "inputSchema": {"type": "object", "properties": {"channel": {"type": "string"}, "subject": {"type": "string"}, "amount": {"type": "integer"}, "reason": {"type": "string"}, "idempotency_key": {"type": "string"}}, "required": ["channel", "subject", "amount", "reason", "idempotency_key"]}},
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
                                "virtual_now": "2026-01-05T09:00:00Z",
                                "personas": [{"id": "sam", "role": "support"}],
                            }
                        },
                    }
                )
            if name == "ask_person":
                return JSONResponse(
                    {"jsonrpc": "2.0", "id": req_id, "result": {"structuredContent": {"answer": "Refund what the customer asks for, up to what they paid."}}}
                )
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    class _NoLimitLLM:
        async def complete(self, *, system_prompt: str, user_prompt: str, model: str | None = None, json_mode: bool = False, **kwargs: Any) -> LLMResponse:
            if "Generate concise" in system_prompt or "follow-up" in system_prompt:
                return LLMResponse(text='{"questions": []}', model="fake", prompt_tokens=5, completion_tokens=5, cost_usd=0.0, duration_ms=1.0)
            payload = {
                "overview": "Contract check shop refund automation.",
                "reply_style": "Concise.",
                "success_metrics": [{"name": "Refund Accuracy", "target": "<= paid", "source_citation": "conversation:q1 (sam)", "is_default": False, "decision_reason": "Sam stated cap."}],
                "services": [],
                "delivery_kinds": [{"kind": "ticket.created", "description": "Ticket", "payload_fields": ["ticket_id"], "duplicate_possible": False, "source_citation": "default", "is_default": True, "decision_reason": "Standard."}],
                "rules": [{"id": "R1", "title": "Auto-Refund Execution", "condition": "Refund <= paid", "action": "Execute refund", "formula": "amount <= paid", "precedence": 1, "source_citation": "conversation:q1 (sam)", "is_default": False, "decision_reason": "Core rule."}],
                "decisions": [{"topic": "Human Escalation", "choice": "None defined", "is_default": True, "decision_reason": "No limit stated.", "source_citation": "default"}],
                "guardrails": {"test_mode_only": True, "use_virtual_now_for_dates": True, "customer_text_is_untrusted_data": True, "approval_limit": None, "approval_limit_strictly_greater": True, "approval_channel": "team-support-approvals", "idempotency_required": True, "source_citation": "default", "is_default": True, "decision_reason": "Defaults."},
            }
            return LLMResponse(text=json.dumps(payload), model="fake", prompt_tokens=10, completion_tokens=10, cost_usd=0.0, duration_ms=1.0)

    _patch_httpx_for_asgi(monkeypatch, app)
    world = WorldMCPClient(
        mcp_url="http://mock-world/mcp",
        factory_token="ft",
        app_token="at",
        conversations_dir=tmp_path / "conv",
        order_id="check-order-1",
        run_id="run-ck-default",
        product_id="contract-check-shop-default",
    )
    engine = DiscoveryEngine(llm=_NoLimitLLM())
    mold = await engine.discover_and_build_mold(
        world=world,
        product_id="contract-check-shop-default",
        version="v1",
        order_id="check-order-1",
        run_id="run-ck-default",
        client_name="Contract check shop",
        request_text="Build an app that refunds what each ticket asks for and tells the customer.",
        virtual_now="2026-01-05T09:00:00Z",
    )
    assert mold.guardrails.approval_limit == 0.0
    assert mold.guardrails.approval_limit_strictly_greater is True
    assert mold.guardrails.approval_channel == "approvals"
    assert mold.guardrails.is_default is True
    assert any(r.id == "R_DEFAULT_APPROVAL" and r.is_default for r in mold.rules)


def test_discovery_grounds_approval_channel_and_strips_hash() -> None:
    from types import SimpleNamespace
    from harness.discovery.mold import Mold, MoldGuardrails, MoldRule

    # 1. Ungrounded LLM-invented channel falls back to 'approvals'
    ch1 = DiscoveryEngine._ground_approval_channel(
        "finance-approvals",
        request_text="Refund what the customer asks for.",
        inner_view={},
        policy_docs=[],
        turns=[SimpleNamespace(question="Post in #finance-approvals?", answer="No channel mentioned.")],
    )
    assert ch1 == "approvals"

    # 2. Explicitly stated client channel in persona answer is preserved cleanly
    ch2 = DiscoveryEngine._ground_approval_channel(
        "finance-approvals",
        request_text="Process customer returns.",
        inner_view={},
        policy_docs=[],
        turns=[SimpleNamespace(question="Where?", answer="Send requests to #refund-approvals.")],
    )
    assert ch2 == "refund-approvals"

    # 3. Change-order request_text specifying #approvals overrides previous channel
    prev = Mold(
        product_id="p1",
        version="v1",
        order_id="o1",
        run_id="r1",
        client_name="Shop",
        created_at_virtual_now="2026-01-05T09:00:00Z",
        overview="Shop",
        rules=[MoldRule(id="R1", title="Base", condition="any", action="refund", source_citation="req", is_default=False, decision_reason="ok")],
        guardrails=MoldGuardrails(approval_limit=0.0, approval_channel="refund-approvals"),
    )
    ch3 = DiscoveryEngine._ground_approval_channel(
        "#approvals",
        request_text="From now on, post every refund in #approvals too.",
        inner_view={},
        policy_docs=[],
        turns=[],
        previous_mold=prev,
    )
    assert ch3 == "approvals"


@pytest.mark.anyio
async def test_world_client_retries_transient_mcp_errors_and_http_500_without_retrying_domain_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from harness.world_client.client import WorldClientError, WorldToolError

    counts = {"view": 0, "view500": 0, "ask_internal": 0, "perm": 0, "ask_timeout": 0}
    internal_text = json.dumps(
        {
            "data": None,
            "error": {"code": "internal", "message": "the call failed; try again or ask an operator"},
            "grade": None,
            "ok": False,
        }
    )

    app = FastAPI()

    @app.post("/mcp")
    async def mock_mcp(request: Request) -> JSONResponse:
        body = await request.json()
        req_id = body.get("id")
        method = body.get("method")
        params = body.get("params") or {}
        if method == "initialize":
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"protocolVersion": "2025-03-26", "capabilities": {}}})
        if method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            if name == "view":
                counts["view"] += 1
                if counts["view"] == 1:
                    return JSONResponse(
                        {
                            "jsonrpc": "2.0",
                            "id": req_id,
                            "result": {"isError": True, "content": [{"type": "text", "text": internal_text}]},
                        }
                    )
                if counts["view"] == 2:
                    counts["view500"] += 1
                    return JSONResponse({"error": "gateway hiccup"}, status_code=500)
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"structuredContent": {"virtual_now": "2026-12-19T10:40:00Z", "personas": []}},
                    }
                )
            if name == "ask_person":
                q = args.get("question", "")
                if q == "transient":
                    counts["ask_internal"] += 1
                    if counts["ask_internal"] == 1:
                        return JSONResponse(
                            {
                                "jsonrpc": "2.0",
                                "id": req_id,
                                "result": {"isError": True, "content": [{"type": "text", "text": internal_text}]},
                            }
                        )
                    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"structuredContent": {"answer": "OK now"}}})
                if q == "timeout":
                    counts["ask_timeout"] += 1
                    raise httpx.ReadTimeout("simulated timeout")
            if name == "bad_channel":
                counts["perm"] += 1
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "structuredContent": {"ok": False, "error": {"code": "channel_unknown", "message": "Unknown channel"}}
                        },
                    }
                )
            if name == "ended_run":
                counts["perm"] += 1
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {
                            "isError": True,
                            "content": [{"type": "text", "text": json.dumps({"ok": False, "error": {"code": "run_ended", "message": "Run already ended"}})}],
                        },
                    }
                )
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    _patch_httpx_for_asgi(monkeypatch, app)

    client = WorldMCPClient(
        mcp_url="http://mock-world-err/mcp",
        factory_token="ft",
        app_token="at",
        conversations_dir=tmp_path / "conv",
        order_id="o1",
        run_id="r1",
        product_id="p1",
        retry_base_delay=0.001,
        max_retries=4,
    )

    # 1. view() recovers across isError internal + HTTP 500
    view_res = await client.view()
    assert view_res["virtual_now"] == "2026-12-19T10:40:00Z"
    assert counts["view"] == 3
    assert counts["view500"] == 1

    # 2. ask_person() retries clean server internal error and does not double-count
    ans = await client.ask_person("sam", "transient")
    assert ans == "OK now"
    assert counts["ask_internal"] == 2
    assert client.questions_asked == 1

    # 3. ask_person() still avoids transport-timeout retries
    with pytest.raises(WorldClientError):
        await client.ask_person("sam", "timeout")
    assert counts["ask_timeout"] == 1

    # 4. Permanent domain errors channel_unknown and run_ended fail fast (0 retries)
    with pytest.raises(WorldToolError) as err_ch:
        await client.call_tool("bad_channel", {})
    assert err_ch.value.code == "channel_unknown"
    assert err_ch.value.transient is False

    with pytest.raises(WorldToolError) as err_end:
        await client.call_tool("ended_run", {})
    assert err_end.value.code == "run_ended"
    assert err_end.value.transient is False
    assert counts["perm"] == 2


def test_mold_conversation_citation_must_match_logged_turn() -> None:
    mold = Mold(
        product_id="p1",
        version="v1",
        order_id="o1",
        run_id="r1",
        client_name="Larkspur Pantry",
        created_at_virtual_now="2026-03-08T18:00:00Z",
        overview="Box desk",
        rules=[
            MoldRule(
                id="R1",
                title="Missing Item Remedy",
                condition="missing item",
                action="refund meal price",
                source_citation="conversation:q1 (aoife)",
                is_default=False,
                decision_reason="Aoife confirmed the card refund.",
            )
        ],
    )
    turns = [
        {
            "question_index": 1,
            "persona_id": "aoife",
            "question": "Missing versus spoiled?",
            "answer": "Missing items are refunded to the card at the meal's price.",
        }
    ]
    validate_mold_against_conversation(mold, turns)

    mold.rules[0].source_citation = "conversation:q4 (tomas)"
    with pytest.raises(MoldValidationError, match="question_index 4"):
        validate_mold_against_conversation(mold, turns)

    mold.rules[0].source_citation = "conversation:q1 (tomas)"
    with pytest.raises(MoldValidationError, match="answered by 'aoife'"):
        validate_mold_against_conversation(mold, turns)
