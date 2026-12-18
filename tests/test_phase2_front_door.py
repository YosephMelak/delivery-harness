"""Phase 2 tests: RFC 2104 HMAC auth, MCP protocol, and Factory contract v1 tools."""

from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from harness.config import load_config
from harness.front_door.app import create_app
from harness.front_door.auth import (
    compute_simhours_signature,
    compute_standard_webhook_signature,
)
from harness.front_door.models import DeliverInput, DeliverOutput, SubmitOrderInput
from harness.front_door.relay import SimHoursRelayWorker
from harness.front_door.store import FrontDoorStore

SECRET = "test-registration-secret-123"


def _signed_post(
    client: TestClient,
    path: str,
    payload: dict,
    *,
    secret: str = SECRET,
    timestamp: int | None = None,
    override_sig: str | None = None,
    override_bearer: str | None = None,
):
    raw_body = json.dumps(payload).encode("utf-8")
    ts = int(time.time()) if timestamp is None else timestamp
    sig = override_sig or compute_simhours_signature(secret, ts, raw_body)
    bearer = override_bearer if override_bearer is not None else f"Bearer {secret}"
    headers = {
        "Content-Type": "application/json",
        "Authorization": bearer,
        "X-SimHours-Signature": f"t={ts},v1={sig}",
    }
    return client.post(path, content=raw_body, headers=headers)


def test_auth_rejects_missing_bad_or_stale_signatures(tmp_path: Path) -> None:
    cfg = load_config(
        {"SIMHOURS_WORKDIR": str(tmp_path), "SIMHOURS_REGISTRATION_SECRET": SECRET}
    )
    app = create_app(cfg, deliveries_dir=tmp_path / "deliveries", allow_unauth_local=False)
    client = TestClient(app)

    body = {"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}}

    # Missing auth headers
    assert client.post("/mcp", json=body).status_code == 401
    # Wrong Bearer
    assert _signed_post(client, "/mcp", body, override_bearer="Bearer wrong").status_code == 401
    # Tampered signature
    assert _signed_post(client, "/mcp", body, override_sig="deadbeef").status_code == 401
    # Stale timestamp
    assert _signed_post(client, "/mcp", body, timestamp=int(time.time()) - 1000).status_code == 401
    # Valid auth
    resp = _signed_post(client, "/mcp", body)
    assert resp.status_code == 200
    tool_names = [t["name"] for t in resp.json()["result"]["tools"]]
    assert tool_names == ["describe", "submit_order", "order_status", "deliver"]


def test_mcp_initialize_and_describe_contract(tmp_path: Path) -> None:
    cfg = load_config(
        {
            "SIMHOURS_WORKDIR": str(tmp_path),
            "SIMHOURS_REGISTRATION_SECRET": SECRET,
            "HARNESS_NAME": "halden-harness",
            "HARNESS_VERSION": "0.1.0",
        }
    )
    app = create_app(cfg, deliveries_dir=tmp_path / "deliveries", allow_unauth_local=False)
    client = TestClient(app)

    init_resp = _signed_post(
        client, "/", {"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}
    )
    assert init_resp.status_code == 200
    assert "tools" in init_resp.json()["result"]["capabilities"]

    desc_resp = _signed_post(
        client,
        "/mcp",
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {"name": "describe", "arguments": {}},
        },
    )
    assert desc_resp.status_code == 200
    data = desc_resp.json()["result"]["structuredContent"]
    assert data["contract_version"] == "1"
    assert data["name"] == "halden-harness"
    assert isinstance(data["harnesses"], list)
    assert isinstance(data["models"], list)


def test_submit_order_is_idempotent_and_runs_in_background(tmp_path: Path) -> None:
    cfg = load_config(
        {"SIMHOURS_WORKDIR": str(tmp_path), "SIMHOURS_REGISTRATION_SECRET": SECRET}
    )
    runner_calls: list[str] = []

    async def fake_runner(
        order: SubmitOrderInput, product_id: str, store: FrontDoorStore
    ) -> None:
        runner_calls.append(order.order_id)
        store.update_order_status(
            order.order_id,
            state="live",
            stage="deployed",
            note="ready",
            release={"product_id": product_id, "version": "v1", "commit_sha": "abc123"},
        )

    app = create_app(
        cfg,
        order_runner=fake_runner,
        deliveries_dir=tmp_path / "deliveries",
        allow_unauth_local=False,
    )
    with TestClient(app) as client:
        order_args = {
            "order_id": "ord-1",
            "run_id": "run-7",
            "kind": "new_product",
            "client_name": "Halden Trail",
            "request_text": "Build a refund app.",
            "world": {
                "mcp_url": "https://world.example/mcp",
                "factory_token": "ftok",
                "app_token": "atok",
                "expires_at": "2026-12-20T00:00:00Z",
            },
            "virtual_now": "2026-12-14T10:00:00Z",
        }

        first = _signed_post(
            client,
            "/mcp",
            {
                "jsonrpc": "2.0",
                "id": 10,
                "method": "tools/call",
                "params": {"name": "submit_order", "arguments": order_args},
            },
        )
        second = _signed_post(
            client,
            "/mcp",
            {
                "jsonrpc": "2.0",
                "id": 11,
                "method": "tools/call",
                "params": {"name": "submit_order", "arguments": order_args},
            },
        )
        assert first.status_code == 200
        assert second.status_code == 200
        out1 = first.json()["result"]["structuredContent"]
        out2 = second.json()["result"]["structuredContent"]
        assert out1 == out2
        assert out1["accepted"] is True

        # Wait briefly for background task inside TestClient event loop
        status_resp = _signed_post(
            client,
            "/mcp",
            {
                "jsonrpc": "2.0",
                "id": 12,
                "method": "tools/call",
                "params": {"name": "order_status", "arguments": {"order_id": "ord-1"}},
            },
        )
        assert status_resp.status_code == 200
        st = status_resp.json()["result"]["structuredContent"]
        assert st["state"] in {"queued", "discovering", "building", "testing", "deploying", "live"}
        assert len(runner_calls) == 1

        # Same order_id in a DIFFERENT run_id must start a fresh build rather than returning prior run's product_id
        new_run_args = {**order_args, "run_id": "run-8"}
        third = _signed_post(
            client,
            "/mcp",
            {
                "jsonrpc": "2.0",
                "id": 13,
                "method": "tools/call",
                "params": {"name": "submit_order", "arguments": new_run_args},
            },
        )
        assert third.status_code == 200
        out3 = third.json()["result"]["structuredContent"]
        assert out3["product_id"] != out1["product_id"]
        assert len(runner_calls) == 2


def test_deliver_is_idempotent_and_logs_deliveries(tmp_path: Path) -> None:
    cfg = load_config(
        {"SIMHOURS_WORKDIR": str(tmp_path), "SIMHOURS_REGISTRATION_SECRET": SECRET}
    )
    deliver_calls: list[str] = []

    async def fake_router(inp: DeliverInput) -> DeliverOutput:
        deliver_calls.append(inp.request_id)
        await asyncio.sleep(0.02)
        return DeliverOutput(
            request_id=inp.request_id,
            status="handled",
            served_by_version="v1",
            summary=f"Handled {inp.kind}",
        )

    deliveries_dir = tmp_path / "deliveries"
    app = create_app(
        cfg,
        delivery_router=fake_router,
        deliveries_dir=deliveries_dir,
        allow_unauth_local=False,
    )
    client = TestClient(app)

    # First register a product->run mapping via submit_order
    _signed_post(
        client,
        "/mcp",
        {
            "jsonrpc": "2.0",
            "id": 20,
            "method": "tools/call",
            "params": {
                "name": "submit_order",
                "arguments": {
                    "order_id": "ord-2",
                    "run_id": "run-99",
                    "kind": "new_product",
                    "product_id": "halden-v1",
                    "client_name": "Halden Trail",
                    "request_text": "Refunds",
                    "world": {
                        "mcp_url": "https://world.example/mcp",
                        "factory_token": "ft",
                        "app_token": "at",
                    },
                    "virtual_now": "2026-12-14T10:00:00Z",
                },
            },
        },
    )

    deliver_req = {
        "jsonrpc": "2.0",
        "id": 21,
        "method": "tools/call",
        "params": {
            "name": "deliver",
            "arguments": {
                "product_id": "halden-v1",
                "request_id": "req-abc",
                "kind": "ticket.created",
                "virtual_now": "2026-12-14T10:05:00Z",
                "payload": {"ticket_id": "t-1"},
            },
        },
    }

    r1 = _signed_post(client, "/mcp", deliver_req)
    r2 = _signed_post(client, "/mcp", deliver_req)
    assert r1.status_code == 200
    assert r2.status_code == 200
    out1 = r1.json()["result"]["structuredContent"]
    out2 = r2.json()["result"]["structuredContent"]
    assert out1 == out2
    assert out1["served_by_version"] == "v1"
    assert out1["status"] == "handled"
    assert len(deliver_calls) == 1

    # Verify delivery log file written
    log_file = deliveries_dir / "run-99.jsonl"
    assert log_file.is_file()
    lines = [json.loads(line) for line in log_file.read_text(encoding="utf-8").splitlines()]
    assert len(lines) == 1
    assert lines[0]["request_id"] == "req-abc"
    assert lines[0]["served_by_version"] == "v1"
    assert lines[0]["status"] == "handled"


def test_standard_webhooks_whsec_auth_and_world_webhook_route(tmp_path: Path) -> None:
    import base64

    whsec = "whsec_" + base64.b64encode(b"super-secret-signing-bytes-32len").decode("ascii")
    world_whsec = "whsec_" + base64.b64encode(b"world-webhook-secret-bytes-32len").decode("ascii")

    cfg = load_config({"SIMHOURS_WORKDIR": str(tmp_path), "SIMHOURS_SIGNING_SECRET": whsec})
    routed: list[DeliverInput] = []

    async def fake_router(inp: DeliverInput) -> DeliverOutput:
        routed.append(inp)
        return DeliverOutput(
            request_id=inp.request_id,
            status="handled",
            served_by_version="v1",
            summary="x" * 2500,  # verify truncated to <= 2000 chars
        )

    app = create_app(
        cfg,
        delivery_router=fake_router,
        deliveries_dir=tmp_path / "deliveries",
        allow_unauth_local=False,
    )
    client = TestClient(app)

    # Signed Standard Webhooks MCP submit_order
    order_req = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {
            "name": "submit_order",
            "arguments": {
                "order_id": "ord-sw",
                "run_id": "run-sw",
                "kind": "new_product",
                "product_id": "prod-sw",
                "client_name": "Halden Trail",
                "request_text": "Refunds",
                "world": {
                    "mcp_url": "https://world.example/mcp",
                    "factory_token": "ft",
                    "app_token": "at",
                    "webhook_secret": world_whsec,
                },
                "virtual_now": "2026-12-15T10:00:00Z",
            },
        },
    }
    raw_order = json.dumps(order_req).encode("utf-8")
    ts = int(time.time())
    sig = compute_standard_webhook_signature(whsec, "msg-order-1", ts, raw_order)
    r_ord = client.post(
        "/mcp",
        content=raw_order,
        headers={
            "Content-Type": "application/json",
            "webhook-id": "msg-order-1",
            "webhook-timestamp": str(ts),
            "webhook-signature": sig,
        },
    )
    assert r_ord.status_code == 200

    # Signed Standard Webhooks world approval.decided -> /webhook/prod-sw
    wh_body = json.dumps(
        {
            "type": "approval.decided",
            "timestamp": "2026-12-15T10:05:00Z",
            "data": {"approval_id": "ap-1", "amount": 300, "decision": "approved", "by": "tomas"},
        }
    ).encode("utf-8")
    wh_sig = compute_standard_webhook_signature(world_whsec, "wh-ev-1", ts, wh_body)
    r_wh1 = client.post(
        "/webhook/prod-sw",
        content=wh_body,
        headers={
            "Content-Type": "application/json",
            "webhook-id": "wh-ev-1",
            "webhook-timestamp": str(ts),
            "webhook-signature": wh_sig,
        },
    )
    r_wh2 = client.post(
        "/webhook/prod-sw",
        content=wh_body,
        headers={
            "Content-Type": "application/json",
            "webhook-id": "wh-ev-1",
            "webhook-timestamp": str(ts),
            "webhook-signature": wh_sig,
        },
    )
    assert r_wh1.status_code == 200
    assert r_wh2.status_code == 200
    assert len(r_wh1.json()["summary"]) <= 2000
    assert len(routed) == 1
    assert routed[0].payload["approved"] is True


def test_relay_worker_dispatches_health_call_and_webhook(tmp_path: Path) -> None:
    import asyncio

    cfg = load_config({"SIMHOURS_WORKDIR": str(tmp_path)})
    app = create_app(cfg, deliveries_dir=tmp_path / "deliveries", allow_unauth_local=True)
    worker = SimHoursRelayWorker(service=app.state.service, relay_key="swrelay.v1.test")

    health_out = asyncio.run(worker.process_one_message({"kind": "health"}))
    assert health_out["ok"] is True
    assert health_out["contract_version"] == "1"

    call_out = asyncio.run(
        worker.process_one_message(
            {"kind": "call", "payload": {"method": "tools/call", "params": {"name": "describe", "arguments": {}}}}
        )
    )
    assert call_out["contract_version"] == "1"

    # Exact Sim Hours relay envelope format (`tool` + `args`)
    simhours_msg = {
        "kind": "call",
        "message_id": "msg_123",
        "tool": "order_status",
        "args": {"order_id": "missing-ord"},
    }
    st_out = asyncio.run(worker.process_one_message(simhours_msg))
    assert st_out["state"] == "failed"


def test_relay_webhook_resolves_missing_product_id_and_strips_channel_hash(tmp_path: Path) -> None:
    import importlib.util
    from harness.orchestrator.app_generator import RUNTIME_LIB_PY

    routed: list[DeliverInput] = []

    async def fake_router(inp: DeliverInput) -> DeliverOutput:
        routed.append(inp)
        return DeliverOutput(
            request_id=inp.request_id,
            status="handled",
            served_by_version="v1",
            summary="Webhook handled",
        )

    cfg = load_config({"SIMHOURS_WORKDIR": str(tmp_path)})
    app = create_app(
        cfg,
        delivery_router=fake_router,
        deliveries_dir=tmp_path / "deliveries",
        allow_unauth_local=True,
    )
    app.state.store.create_or_get_order(
        SubmitOrderInput.model_validate(
            {
                "order_id": "ord-rel-1",
                "run_id": "run-rel-1",
                "kind": "new_product",
                "product_id": "prod-rel-1",
                "client_name": "Halden Trail",
                "request_text": "Returns",
                "world": {
                    "mcp_url": "https://world.example/mcp",
                    "factory_token": "ft",
                    "app_token": "at",
                },
                "virtual_now": "2026-12-16T09:00:00Z",
            }
        ),
        "prod-rel-1",
    )

    worker = SimHoursRelayWorker(service=app.state.service, relay_key="swrelay.v1.test")

    # 1) Webhook with run_id but no product_id
    out1 = asyncio.run(
        worker.process_one_message(
            {
                "kind": "webhook",
                "message_id": "wh-msg-1",
                "run_id": "run-rel-1",
                "payload": {
                    "type": "approval.decided",
                    "timestamp": "2026-12-16T09:20:00Z",
                    "data": {"approval_id": "ap-1", "decision": "approved"},
                },
            }
        )
    )
    assert out1["status"] == "handled"
    assert routed[0].product_id == "prod-rel-1"
    assert routed[0].payload["approved"] is True

    # 2) Webhook with neither product_id nor run_id -> falls back to latest registered product
    out2 = asyncio.run(
        worker.process_one_message(
            {
                "kind": "webhook",
                "message_id": "wh-msg-2",
                "payload": {
                    "type": "refund.settled",
                    "timestamp": "2026-12-16T09:30:00Z",
                    "data": {"refund_id": "rf-1", "order_id": "o-1", "status": "settled"},
                },
            }
        )
    )
    assert out2["status"] == "handled"
    assert routed[1].product_id == "prod-rel-1"

    # 3) WorldToolClient strips leading '#' on teamchat_* channel names
    rl_path = tmp_path / "runtime_lib_test.py"
    rl_path.write_text(RUNTIME_LIB_PY, encoding="utf-8")
    spec = importlib.util.spec_from_file_location("runtime_lib_step1", rl_path)
    assert spec and spec.loader
    rl_mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(rl_mod)

    db = rl_mod.AppStateDB(tmp_path / "app_state.db")
    wt = rl_mod.WorldToolClient("http://127.0.0.1:9/mcp", "tok", db)
    sent_args: list[dict] = []

    class _FakeResp:
        status_code = 200
        headers = {"content-type": "application/json"}

        def raise_for_status(self) -> None:
            return None

        def json(self) -> dict:
            return {"jsonrpc": "2.0", "id": "1", "result": {"structuredContent": {"ok": True}}}

    class _FakeClient:
        is_closed = False

        def post(self, url: str, headers: dict, json: dict) -> _FakeResp:
            if json.get("method") == "tools/call":
                sent_args.append(json["params"]["arguments"])
            return _FakeResp()

    wt._initialized = True
    wt._local.client = _FakeClient()
    res = wt.call(
        "teamchat_request_approval",
        {"channel": "#refund-approvals", "subject": "S", "amount": 30000, "reason": "R10"},
        idempotency_key="ik-1",
    )
    assert res["ok"] is True
    assert sent_args[0]["channel"] == "refund-approvals"


@pytest.mark.anyio
async def test_relay_survives_connect_timeout_on_ack_and_reply(tmp_path: Path) -> None:
    import httpx

    cfg = load_config({"SIMHOURS_WORKDIR": str(tmp_path)})
    app = create_app(cfg, deliveries_dir=tmp_path / "deliveries", allow_unauth_local=True)
    worker = SimHoursRelayWorker(service=app.state.service, relay_key="swrelay.v1.test")

    ack_calls = 0
    reply_calls = 0
    replied_outputs: list[dict[str, Any]] = []
    seen_client_keys: set[str] = set()

    assert worker._get_client("poll-0") is not worker._get_client("poll-1")

    async def fake_relay_call(
        tool_name: str,
        arguments: dict[str, Any],
        *,
        wall_timeout: float | None = None,
        client_key: str = "default",
    ) -> Any:
        nonlocal ack_calls, reply_calls
        seen_client_keys.add(client_key)
        if tool_name == "endpoint_inbox_ack":
            ack_calls += 1
            if ack_calls == 1:
                raise httpx.ConnectTimeout("simulated ack connect timeout")
            return {"ok": True}
        if tool_name == "endpoint_reply":
            reply_calls += 1
            if reply_calls <= 2:
                raise httpx.ConnectTimeout("simulated reply connect timeout")
            replied_outputs.append(arguments["output"])
            return {"status": "accepted"}
        return {}

    worker._relay_call = fake_relay_call  # type: ignore[method-assign]

    msg = {
        "kind": "call",
        "message_id": "msg-timeout-1",
        "tool": "describe",
        "args": {},
    }
    ack_task = asyncio.create_task(worker._ack_message("msg-timeout-1"))
    await worker._handle_and_reply("msg-timeout-1", msg, ack_task=ack_task)

    assert ack_calls == 2
    assert reply_calls == 3
    assert seen_client_keys == {"ack", "reply"}
    assert len(replied_outputs) == 1
    assert replied_outputs[0]["contract_version"] == "1"


def test_front_door_persists_orders_and_cached_deliveries_across_restart(tmp_path: Path) -> None:
    cfg = load_config({"SIMHOURS_WORKDIR": str(tmp_path), "SIMHOURS_REGISTRATION_SECRET": SECRET})
    calls_before_restart: list[str] = []

    async def router_v1(inp: DeliverInput) -> DeliverOutput:
        calls_before_restart.append(inp.request_id)
        return DeliverOutput(
            request_id=inp.request_id,
            status="handled",
            served_by_version="v1",
            summary="Processed before restart",
        )

    app1 = create_app(
        cfg,
        delivery_router=router_v1,
        deliveries_dir=tmp_path / "deliveries",
        allow_unauth_local=False,
    )
    c1 = TestClient(app1)
    _signed_post(
        c1,
        "/mcp",
        {
            "jsonrpc": "2.0",
            "id": 1,
            "method": "tools/call",
            "params": {
                "name": "submit_order",
                "arguments": {
                    "order_id": "ord-rst-1",
                    "run_id": "run-rst-1",
                    "kind": "new_product",
                    "product_id": "prod-rst-1",
                    "client_name": "Restart Shop",
                    "request_text": "Handle requests",
                    "world": {"mcp_url": "https://world.example/mcp", "factory_token": "ft", "app_token": "at"},
                    "virtual_now": "2026-12-16T10:00:00Z",
                },
            },
        },
    )
    d1 = _signed_post(
        c1,
        "/mcp",
        {
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "deliver",
                "arguments": {
                    "product_id": "prod-rst-1",
                    "request_id": "req-rst-1",
                    "kind": "ticket.created",
                    "virtual_now": "2026-12-16T10:01:00Z",
                    "payload": {"ticket_id": "t-1"},
                },
            },
        },
    )
    assert d1.status_code == 200
    assert d1.json()["result"]["structuredContent"]["status"] == "handled"
    assert calls_before_restart == ["req-rst-1"]

    # Simulate Front Door process restart pointing to same SQLite front_door.db
    calls_after_restart: list[str] = []

    async def router_v2(inp: DeliverInput) -> DeliverOutput:
        calls_after_restart.append(inp.request_id)
        return DeliverOutput(
            request_id=inp.request_id,
            status="rejected",
            served_by_version="v1",
            summary="Should not run for cached request_id",
        )

    app2 = create_app(
        cfg,
        delivery_router=router_v2,
        deliveries_dir=tmp_path / "deliveries",
        allow_unauth_local=False,
    )
    c2 = TestClient(app2)

    st = _signed_post(
        c2,
        "/mcp",
        {
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "order_status", "arguments": {"order_id": "ord-rst-1"}},
        },
    )
    assert st.status_code == 200
    assert st.json()["result"]["structuredContent"]["state"] in {"queued", "live"}

    d2 = _signed_post(
        c2,
        "/mcp",
        {
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {
                "name": "deliver",
                "arguments": {
                    "product_id": "prod-rst-1",
                    "request_id": "req-rst-1",
                    "kind": "ticket.created",
                    "virtual_now": "2026-12-16T10:01:00Z",
                    "payload": {"ticket_id": "t-1"},
                },
            },
        },
    )
    assert d2.status_code == 200
    assert d2.json()["result"]["structuredContent"]["summary"] == "Processed before restart"
    assert calls_after_restart == []


def test_deliver_enforces_world_expires_at_and_live_guardrails(tmp_path: Path) -> None:
    from harness.guardrails import RunGuardrails

    cfg = load_config({"SIMHOURS_WORKDIR": str(tmp_path), "SIMHOURS_REGISTRATION_SECRET": SECRET})
    routed: list[str] = []

    async def fake_router(inp: DeliverInput) -> DeliverOutput:
        routed.append(inp.request_id)
        return DeliverOutput(
            request_id=inp.request_id,
            status="handled",
            served_by_version="v1",
            summary="ok",
        )

    app = create_app(
        cfg,
        delivery_router=fake_router,
        deliveries_dir=tmp_path / "deliveries",
        allow_unauth_local=False,
    )
    client = TestClient(app)

    # 1) Expired world.expires_at blocks live deliver
    _signed_post(
        client,
        "/mcp",
        {
            "jsonrpc": "2.0",
            "id": 10,
            "method": "tools/call",
            "params": {
                "name": "submit_order",
                "arguments": {
                    "order_id": "ord-exp-1",
                    "run_id": "run-exp-1",
                    "kind": "new_product",
                    "product_id": "prod-exp-1",
                    "client_name": "Expired Shop",
                    "request_text": "Handle",
                    "world": {
                        "mcp_url": "https://world.example/mcp",
                        "factory_token": "ft",
                        "app_token": "at",
                        "expires_at": "2020-01-01T00:00:00Z",
                    },
                    "virtual_now": "2026-12-17T06:00:00Z",
                },
            },
        },
    )
    exp_deliv = _signed_post(
        client,
        "/mcp",
        {
            "jsonrpc": "2.0",
            "id": 11,
            "method": "tools/call",
            "params": {
                "name": "deliver",
                "arguments": {
                    "product_id": "prod-exp-1",
                    "request_id": "req-exp-1",
                    "kind": "ticket.created",
                    "virtual_now": "2026-12-17T06:05:00Z",
                    "payload": {"ticket_id": "t-1"},
                },
            },
        },
    )
    exp_out = exp_deliv.json()["result"]["structuredContent"]
    assert exp_out["status"] == "rejected"
    assert "expired" in exp_out["summary"].lower()

    # 2) Active kill switch / exceeded budget blocks live deliver
    _signed_post(
        client,
        "/mcp",
        {
            "jsonrpc": "2.0",
            "id": 12,
            "method": "tools/call",
            "params": {
                "name": "submit_order",
                "arguments": {
                    "order_id": "ord-kill-1",
                    "run_id": "run-kill-1",
                    "kind": "new_product",
                    "product_id": "prod-kill-1",
                    "client_name": "Guarded Shop",
                    "request_text": "Handle",
                    "world": {
                        "mcp_url": "https://world.example/mcp",
                        "factory_token": "ft",
                        "app_token": "at",
                        "expires_at": "2099-01-01T00:00:00Z",
                    },
                    "virtual_now": "2026-12-17T06:00:00Z",
                },
            },
        },
    )
    RunGuardrails.from_config(cfg, "run-kill-1").trigger_kill_switch()
    kill_deliv = _signed_post(
        client,
        "/mcp",
        {
            "jsonrpc": "2.0",
            "id": 13,
            "method": "tools/call",
            "params": {
                "name": "deliver",
                "arguments": {
                    "product_id": "prod-kill-1",
                    "request_id": "req-kill-1",
                    "kind": "ticket.created",
                    "virtual_now": "2026-12-17T06:05:00Z",
                    "payload": {"ticket_id": "t-2"},
                },
            },
        },
    )
    kill_out = kill_deliv.json()["result"]["structuredContent"]
    assert kill_out["status"] == "rejected"
    assert "guardrail" in kill_out["summary"].lower()
    assert routed == []
