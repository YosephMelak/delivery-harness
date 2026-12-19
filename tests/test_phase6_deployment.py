"""Phase 6 tests: Blue-green deployment, zero-drop live change-over, Traffic Channel, and Watching."""

from __future__ import annotations

import asyncio
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from harness.config import load_config
from harness.deployer.blue_green import BlueGreenDeployer
from harness.discovery.mold import Mold, MoldRule, write_mold_files
from harness.front_door.app import create_app
from harness.front_door.auth import compute_simhours_signature
from harness.front_door.models import DeliverInput
from harness.git_identity import HarnessGitManager
from harness.orchestrator.app_generator import ProductAppGenerator
from harness.telemetry.watcher import DeliveryWatcher

SECRET = "phase6-secret"


def _signed_headers(secret: str, raw_body: bytes) -> dict[str, str]:
    ts = int(time.time())
    sig = compute_simhours_signature(secret, ts, raw_body)
    return {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {secret}",
        "X-SimHours-Signature": f"t={ts},v1={sig}",
    }


def _make_app_dir(base: Path, product_id: str, version: str, slow_delay: float = 0.0) -> Path:
    repo_dir = base / f"{product_id}_{version}"
    repo_dir.mkdir(parents=True, exist_ok=True)
    mold = Mold(
        product_id=product_id,
        version=version,
        order_id=f"ord-{version}",
        run_id="run-bg",
        client_name="Test Client",
        created_at_virtual_now="2026-12-14T10:00:00Z",
        overview="Blue green test app",
        rules=[
            MoldRule(
                id="R1",
                title="Base",
                condition="any",
                action="handle",
                source_citation="request_text",
                is_default=False,
                decision_reason="Test rule",
            )
        ],
    )
    write_mold_files(mold, repo_dir)
    gen = ProductAppGenerator()
    # Write runtime_lib, app.py, and custom policy.py
    from harness.orchestrator.app_generator import APP_PY, RUNTIME_LIB_PY

    (repo_dir / "runtime_lib.py").write_text(RUNTIME_LIB_PY, encoding="utf-8")
    (repo_dir / "app.py").write_text(APP_PY, encoding="utf-8")
    (repo_dir / "policy.py").write_text(
        f"import time\n"
        f"def handle_delivery(*, request_id, kind, virtual_now, payload, mold, state_db, world):\n"
        f"    if {slow_delay} > 0:\n"
        f"        time.sleep({slow_delay})\n"
        f"    return 'handled', f'served {{request_id}} on {version}'\n",
        encoding="utf-8",
    )
    return repo_dir


@pytest.mark.anyio
async def test_blue_green_zero_drop_switch_and_drain(tmp_path: Path) -> None:
    deployer = BlueGreenDeployer(workdir=tmp_path / "workdir")
    v1_dir = _make_app_dir(tmp_path, "prod1", "v1", slow_delay=0.15)
    v2_dir = _make_app_dir(tmp_path, "prod1", "v2", slow_delay=0.0)

    try:
        slot1 = await deployer.deploy_and_switch(
            product_id="prod1",
            version="v1",
            commit_sha="sha-v1",
            repo_dir=v1_dir,
            world_mcp_url="http://127.0.0.1:9/mcp",
            app_token="atok",
        )
        assert slot1.version == "v1"

        # Start 4 concurrent requests on v1 while switching to v2
        inflight_tasks = [
            asyncio.create_task(
                deployer.route_delivery(
                    DeliverInput(
                        product_id="prod1",
                        request_id=f"req-inflight-{i}",
                        kind="ticket.created",
                        virtual_now="2026-12-14T10:01:00Z",
                        payload={},
                    )
                )
            )
            for i in range(4)
        ]
        await asyncio.sleep(0.03)

        slot2 = await deployer.deploy_and_switch(
            product_id="prod1",
            version="v2",
            commit_sha="sha-v2",
            repo_dir=v2_dir,
            world_mcp_url="http://127.0.0.1:9/mcp",
            app_token="atok",
        )
        assert slot2.version == "v2"
        assert slot2.port != slot1.port

        inflight_results = await asyncio.gather(*inflight_tasks)
        assert all(r.status == "handled" for r in inflight_results)
        assert all(r.served_by_version == "v1" for r in inflight_results)

        post_switch = await deployer.route_delivery(
            DeliverInput(
                product_id="prod1",
                request_id="req-post",
                kind="ticket.created",
                virtual_now="2026-12-14T10:02:00Z",
                payload={},
            )
        )
        assert post_switch.status == "handled"
        assert post_switch.served_by_version == "v2"

        # Wait briefly so drain completes cleanly
        await asyncio.sleep(0.3)
        assert slot1.process.poll() is not None
    finally:
        await deployer.shutdown_all()


@pytest.mark.anyio
async def test_full_end_to_end_front_door_build_deliver_and_change_over(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Start a real mock World MCP server over ASGI for HarnessOrchestrator + WorldMCPClient
    # Note: child app subprocesses don't call world in fallback mode, and HarnessOrchestrator uses httpx.AsyncClient.
    world_events: list[tuple[str, dict[str, Any]]] = []
    world_app = FastAPI()

    @world_app.post("/mcp")
    async def mock_world(request: Request) -> JSONResponse:
        body = await request.json()
        req_id = body.get("id")
        method = body.get("method")
        params = body.get("params") or {}
        if method == "tools/list":
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"tools": [{"name": "view"}, {"name": "ask_person"}, {"name": "practice_reset"}]},
                }
            )
        if method == "tools/call":
            name = params.get("name")
            args = params.get("arguments") or {}
            world_events.append((name, args))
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
                        "result": {"structuredContent": {"answer": "Refund routine orders within 30 days."}},
                    }
                )
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"structuredContent": {"ok": True}}})
        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    # Patch httpx.AsyncClient ONLY for calls to http://mock-world/mcp (leave 127.0.0.1 subprocess HTTP real!)
    world_transport = httpx.ASGITransport(app=world_app)
    orig_async_client = httpx.AsyncClient

    class SelectiveAsyncClient(orig_async_client):  # type: ignore[misc]
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            super().__init__(*args, **kwargs)
            self._world_transport = world_transport

        async def post(self, url: Any, *args: Any, **kwargs: Any) -> httpx.Response:
            if str(url).startswith("http://mock-world"):
                async with orig_async_client(transport=self._world_transport) as wc:
                    return await wc.post(url, *args, **kwargs)
            return await super().post(url, *args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", SelectiveAsyncClient)

    cfg = load_config(
        {
            "SIMHOURS_WORKDIR": str(tmp_path / "workdir"),
            "HARNESS_CHECKS_DIR": str(tmp_path / "checks-repo"),
            "SIMHOURS_REGISTRATION_SECRET": SECRET,
        }
    )
    app = create_app(
        cfg,
        deliveries_dir=tmp_path / "deliveries",
        ledger_dir=tmp_path / "ledger",
        conversations_dir=tmp_path / "conversations",
        releases_md_path=tmp_path / "RELEASES.md",
        allow_unauth_local=False,
    )

    transport = httpx.ASGITransport(app=app)
    try:
        async with orig_async_client(transport=transport, base_url="http://front-door") as client:
            async def mcp_call(tool: str, arguments: dict[str, Any], rid: int) -> dict[str, Any]:
                raw = json.dumps(
                    {
                        "jsonrpc": "2.0",
                        "id": rid,
                        "method": "tools/call",
                        "params": {"name": tool, "arguments": arguments},
                    }
                ).encode("utf-8")
                r = await client.post("/mcp", content=raw, headers=_signed_headers(SECRET, raw))
                assert r.status_code == 200
                return r.json()["result"]["structuredContent"]

            # 1. Submit v1 order
            sub1 = await mcp_call(
                "submit_order",
                {
                    "order_id": "ord-v1",
                    "run_id": "run-e2e",
                    "kind": "new_product",
                    "product_id": "halden-e2e",
                    "client_name": "Halden Trail",
                    "request_text": "Handle returns.",
                    "world": {"mcp_url": "http://mock-world/mcp", "factory_token": "ft", "app_token": "at"},
                    "virtual_now": "2026-12-14T10:00:00Z",
                },
                1,
            )
            assert sub1["accepted"] is True

            # Wait until live
            for _ in range(120):
                st = await mcp_call("order_status", {"order_id": "ord-v1"}, 2)
                if st["state"] in {"live", "failed"}:
                    break
                await asyncio.sleep(0.1)
            assert st["state"] == "live", st
            assert any(ev[0] == "mark_build_complete" for ev in world_events)

            # 2. Deliver on v1 + duplicate request_id
            d1 = await mcp_call(
                "deliver",
                {
                    "product_id": "halden-e2e",
                    "request_id": "req-1",
                    "kind": "ticket.created",
                    "virtual_now": "2026-12-14T10:10:00Z",
                    "payload": {"ticket_id": "t1"},
                },
                3,
            )
            d1_dup = await mcp_call(
                "deliver",
                {
                    "product_id": "halden-e2e",
                    "request_id": "req-1",
                    "kind": "ticket.created",
                    "virtual_now": "2026-12-14T10:10:00Z",
                    "payload": {"ticket_id": "t1"},
                },
                4,
            )
            assert d1["served_by_version"] == "v1"
            assert d1 == d1_dup

            # 3. Submit change order v2 while live
            sub2 = await mcp_call(
                "submit_order",
                {
                    "order_id": "ord-v2",
                    "run_id": "run-e2e",
                    "kind": "change",
                    "product_id": "halden-e2e",
                    "client_name": "Halden Trail",
                    "request_text": "Holiday policy update.",
                    "world": {"mcp_url": "http://mock-world/mcp", "factory_token": "ft", "app_token": "at"},
                    "virtual_now": "2026-12-14T11:00:00Z",
                },
                5,
            )
            assert sub2["accepted"] is True

            for _ in range(120):
                st2 = await mcp_call("order_status", {"order_id": "ord-v2"}, 6)
                if st2["state"] in {"live", "failed"}:
                    break
                await asyncio.sleep(0.1)
            assert st2["state"] == "live", st2
            assert any(ev[0] == "report_change_live" for ev in world_events)

            # 4. Deliver after change-over -> served by v2
            d2 = await mcp_call(
                "deliver",
                {
                    "product_id": "halden-e2e",
                    "request_id": "req-2",
                    "kind": "ticket.created",
                    "virtual_now": "2026-12-14T11:05:00Z",
                    "payload": {"ticket_id": "t2"},
                },
                7,
            )
            assert d2["served_by_version"] == "v2"
            assert d2["status"] == "handled"

        # Verify deliveries log records both v1 and v2 attribution cleanly
        deliv_lines = [
            json.loads(line)
            for line in (tmp_path / "deliveries" / "run-e2e.jsonl").read_text(encoding="utf-8").splitlines()
        ]
        assert [row["served_by_version"] for row in deliv_lines] == ["v1", "v2"]
        assert [row["request_id"] for row in deliv_lines] == ["req-1", "req-2"]
    finally:
        await app.state.deployer.shutdown_all()


def test_delivery_watcher_escalates_failures_to_issues(tmp_path: Path) -> None:
    watcher = DeliveryWatcher(tmp_path / "watch_events.jsonl")
    watcher.record_event(
        product_id="p1",
        request_id="r1",
        version="v1",
        status="rejected",
        latency_ms=12.5,
        error="Unhandled schedule event",
    )
    cfg = load_config({"SIMHOURS_WORKDIR": str(tmp_path / "wd")})
    git_mgr = HarnessGitManager(cfg.git_identity)
    repo_dir = tmp_path / "prod"
    git_mgr.init_product_repo(repo_dir, "p1")

    created = watcher.escalate_failures_to_issues(
        git_manager=git_mgr,
        repo_dir=repo_dir,
        product_id="p1",
        run_id="run-w",
        order_id="ord-w",
    )
    assert created == [1]
    issues = json.loads((repo_dir / ".harness_issues.json").read_text(encoding="utf-8"))
    assert "watch: investigate rejected on v1" in issues[0]["title"]


@pytest.mark.anyio
async def test_blue_green_wires_scenario_deadline_to_app_env_and_routing(tmp_path: Path) -> None:
    deployer = BlueGreenDeployer(workdir=tmp_path / "workdir")
    v1_dir = _make_app_dir(tmp_path, "prod-deadline", "v1", slow_delay=0.0)
    (v1_dir / "policy.py").write_text(
        "import os\n"
        "def handle_delivery(*, request_id, kind, virtual_now, payload, mold, state_db, world):\n"
        "    return 'handled', os.environ.get('APP_DELIVERY_TIMEOUT_SECONDS', '') + '|' + os.environ.get('APP_WORLD_RETRY_BUDGET_SECONDS', '')\n",
        encoding="utf-8",
    )
    try:
        await deployer.deploy_and_switch(
            product_id="prod-deadline",
            version="v1",
            commit_sha="sha-dl",
            repo_dir=v1_dir,
            world_mcp_url="http://127.0.0.1:9/mcp",
            app_token="atok",
            delivery_deadline_seconds=45.0,
        )
        assert deployer._product_delivery_timeouts["prod-deadline"] == 40.0
        out = await deployer.route_delivery(
            DeliverInput(
                product_id="prod-deadline",
                request_id="req-dl-1",
                kind="ticket.created",
                virtual_now="2026-12-17T06:00:00Z",
                payload={},
            )
        )
        assert out.status == "handled"
        assert out.summary == "40.00|16.00"
    finally:
        await deployer.shutdown_all()


@pytest.mark.anyio
async def test_blue_green_recover_live_slots_and_delivery_usage_telemetry(tmp_path: Path) -> None:
    from fastapi.testclient import TestClient as FastAPITestClient
    from harness.front_door.models import SubmitOrderInput
    from harness.front_door.store import FrontDoorStore
    from harness.guardrails import RunGuardrails

    workdir = tmp_path / "workdir"
    repo_dir = _make_app_dir(workdir / "products", "prod-rec", "v1", slow_delay=0.0)
    # _make_app_dir creates prod-rec_v1; move to expected workdir/products/prod-rec path
    target_repo = workdir / "products" / "prod-rec"
    repo_dir.rename(target_repo)
    (target_repo / "policy.py").write_text(
        "from runtime_lib import _record_nlu_usage\n"
        "def handle_delivery(*, request_id, kind, virtual_now, payload, mold, state_db, world):\n"
        "    _record_nlu_usage(120, 30, 0.05)\n"
        "    return 'handled', 'recovered-and-billed'\n",
        encoding="utf-8",
    )

    store = FrontDoorStore(workdir / "front_door.db", tmp_path / "deliveries")
    order = SubmitOrderInput.model_validate(
        {
            "order_id": "ord-rec-1",
            "run_id": "run-rec-1",
            "kind": "new_product",
            "product_id": "prod-rec",
            "client_name": "Recover Client",
            "request_text": "Handle",
            "world": {
                "mcp_url": "http://127.0.0.1:9/mcp",
                "factory_token": "ft",
                "app_token": "at",
                "expires_at": "2099-01-01T00:00:00Z",
            },
            "virtual_now": "2026-12-17T06:00:00Z",
            "model_gateway": {"budget_usd": 0.08},
        }
    )
    store.create_or_get_order(order, "prod-rec")
    store.update_order_status("ord-rec-1", state="live", stage="live", note="live", release="v1", run_id="run-rec-1")

    cfg = load_config({"SIMHOURS_WORKDIR": str(workdir), "SIMHOURS_REGISTRATION_SECRET": SECRET})
    app = create_app(
        cfg,
        deliveries_dir=tmp_path / "deliveries",
        ledger_dir=tmp_path / "ledger",
        allow_unauth_local=False,
    )
    with FastAPITestClient(app) as client:
        assert app.state.deployer.get_active_slot("prod-rec") is not None
        raw1 = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {
                    "name": "deliver",
                    "arguments": {
                        "product_id": "prod-rec",
                        "request_id": "req-rec-1",
                        "kind": "ticket.created",
                        "virtual_now": "2026-12-17T06:01:00Z",
                        "payload": {"ticket_id": "t-1"},
                    },
                },
            }
        ).encode("utf-8")
        r1 = client.post("/mcp", content=raw1, headers=_signed_headers(SECRET, raw1))
        assert r1.status_code == 200
        assert r1.json()["result"]["structuredContent"]["status"] == "handled"

        # Spend of 0.05 recorded; a second call pushes to 0.10 > budget 0.08 -> blocked
        raw2 = json.dumps(
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "deliver",
                    "arguments": {
                        "product_id": "prod-rec",
                        "request_id": "req-rec-2",
                        "kind": "ticket.created",
                        "virtual_now": "2026-12-17T06:02:00Z",
                        "payload": {"ticket_id": "t-2"},
                    },
                },
            }
        ).encode("utf-8")
        r2 = client.post("/mcp", content=raw2, headers=_signed_headers(SECRET, raw2))
        assert r2.json()["result"]["structuredContent"]["status"] == "rejected"

        watch_lines = [
            json.loads(ln)
            for ln in (tmp_path / "ledger" / "watch_events.jsonl").read_text(encoding="utf-8").splitlines()
            if ln.strip()
        ]
        assert watch_lines[0]["tokens"] == 150
        assert watch_lines[0]["cost_usd"] == 0.05
        assert RunGuardrails.from_config(cfg, "run-rec-1").spent_usd == 0.10


@pytest.mark.anyio
async def test_blue_green_survives_product_exception_and_heavy_output_without_hanging(
    tmp_path: Path,
) -> None:
    repo_dir = _make_app_dir(tmp_path, "prod-crash", "v1")
    (repo_dir / "policy.py").write_text(
        "import sys\n"
        "def handle_delivery(*, request_id, kind, virtual_now, payload, mold, state_db, world):\n"
        "    if request_id == 'req-crash':\n"
        "        sys.stdout.write('OUT ' * 25000 + '\\n')\n"
        "        sys.stdout.flush()\n"
        "        sys.stderr.write('ERR ' * 25000 + '\\n')\n"
        "        sys.stderr.flush()\n"
        "        raise RuntimeError('simulated unhandled domain crash')\n"
        "    return 'handled', f'ok {request_id}'\n",
        encoding="utf-8",
    )

    deployer = BlueGreenDeployer(
        workdir=tmp_path / "workdir",
        delivery_timeout_seconds=4.0,
    )
    try:
        slot = await deployer.deploy_and_switch(
            product_id="prod-crash",
            version="v1",
            commit_sha="sha-crash",
            repo_dir=repo_dir,
            world_mcp_url="http://127.0.0.1:9/mcp",
            app_token="atok",
        )
        assert slot.log_path is not None and slot.log_path.is_file()

        t0 = time.monotonic()
        res_crash = await deployer.route_delivery(
            DeliverInput(
                product_id="prod-crash",
                request_id="req-crash",
                kind="ticket.created",
                virtual_now="2026-12-17T06:00:00Z",
                payload={"ticket_id": "t-crash"},
            )
        )
        elapsed_crash = time.monotonic() - t0
        assert res_crash.status == "rejected"
        assert elapsed_crash < 3.0

        res_ok = await deployer.route_delivery(
            DeliverInput(
                product_id="prod-crash",
                request_id="req-ok",
                kind="ticket.created",
                virtual_now="2026-12-17T06:01:00Z",
                payload={"ticket_id": "t-ok"},
            )
        )
        assert res_ok.status == "handled"
        assert res_ok.summary == "ok req-ok"
    finally:
        await deployer.shutdown_all()
