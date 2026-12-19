"""FastAPI MCP server exposing Factory contract v1 over HTTP/HTTPS."""

from __future__ import annotations

import json
import os
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response
from fastapi.responses import JSONResponse

from harness.config import HarnessConfig, load_config
from harness.deployer.blue_green import BlueGreenDeployer
from harness.front_door.auth import (
    AuthError,
    WebhookDeduplicator,
    verify_simhours_request,
    verify_standard_webhook,
)
from harness.front_door.handler import DeliveryRouter, FrontDoorService, OrderRunner
from harness.front_door.models import (
    DeliverInput,
    DeliverOutput,
    OrderStatusInput,
    SubmitOrderInput,
    WorldTarget,
)
from harness.front_door.store import FrontDoorStore
from harness.guardrails import GuardrailError, RunGuardrails
from harness.orchestrator.runner import HarnessOrchestrator
from harness.telemetry.watcher import DeliveryWatcher

MCP_PROTOCOL_VERSION = "2025-03-26"

TOOL_DEFINITIONS: list[dict[str, Any]] = [
    {
        "name": "describe",
        "description": "Describe the harness contract version, registered harnesses, and models.",
        "inputSchema": {
            "type": "object",
            "properties": {},
            "additionalProperties": False,
        },
    },
    {
        "name": "submit_order",
        "description": "Accept a new_product or change order and run it in the background.",
        "inputSchema": SubmitOrderInput.model_json_schema(),
    },
    {
        "name": "order_status",
        "description": "Return current build/deployment state for an order_id.",
        "inputSchema": OrderStatusInput.model_json_schema(),
    },
    {
        "name": "deliver",
        "description": "Route a live delivery event idempotently to the product's active version.",
        "inputSchema": DeliverInput.model_json_schema(),
    },
]


def _jsonrpc_result(req_id: Any, result: dict[str, Any]) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": result})


def _jsonrpc_error(
    req_id: Any, code: int, message: str, status_code: int = 200
) -> JSONResponse:
    return JSONResponse(
        {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}},
        status_code=status_code,
    )


def create_app(
    config: HarnessConfig | None = None,
    *,
    order_runner: OrderRunner | None = None,
    delivery_router: DeliveryRouter | None = None,
    deliveries_dir: Path | None = None,
    ledger_dir: Path | None = None,
    conversations_dir: Path | None = None,
    releases_md_path: Path | None = None,
    allow_unauth_local: bool | None = None,
) -> FastAPI:
    """Construct the FastAPI MCP Front Door application."""
    cfg = config or load_config()
    repo_root = Path(__file__).resolve().parents[3]
    logs_in_workdir = os.environ.get("HARNESS_LOGS_IN_WORKDIR", "").strip().lower() in {"1", "true", "yes"}
    base_log_root = cfg.workdir if (logs_in_workdir or not os.access(repo_root, os.W_OK)) else repo_root
    resolved_deliveries = deliveries_dir or (
        Path(os.environ["HARNESS_DELIVERIES_DIR"])
        if os.environ.get("HARNESS_DELIVERIES_DIR")
        else (base_log_root / "deliveries")
    )
    resolved_ledger = ledger_dir or (
        Path(os.environ["HARNESS_LEDGER_DIR"])
        if os.environ.get("HARNESS_LEDGER_DIR")
        else (base_log_root / "ledger")
    )
    resolved_conversations = conversations_dir or (
        Path(os.environ["HARNESS_CONVERSATIONS_DIR"])
        if os.environ.get("HARNESS_CONVERSATIONS_DIR")
        else (base_log_root / "conversations")
    )
    resolved_releases = releases_md_path or (
        Path(os.environ["HARNESS_RELEASES_PATH"])
        if os.environ.get("HARNESS_RELEASES_PATH")
        else (base_log_root / "RELEASES.md")
    )

    store = FrontDoorStore(
        db_path=cfg.workdir / "front_door.db",
        deliveries_dir=resolved_deliveries,
    )
    deployer = BlueGreenDeployer(workdir=cfg.workdir)
    watcher = DeliveryWatcher(resolved_ledger / "watch_events.jsonl")

    if order_runner is None:
        orchestrator = HarnessOrchestrator(
            config=cfg,
            deployer=deployer,
            ledger_dir=resolved_ledger,
            conversations_dir=resolved_conversations,
            releases_md_path=resolved_releases,
        )
        effective_runner = orchestrator.handle_order
    else:
        effective_runner = order_runner

    if delivery_router is None:
        async def _watched_route(delivery: DeliverInput) -> DeliverOutput:
            import time

            t0 = time.perf_counter()
            out = await deployer.route_delivery(delivery)
            metrics = deployer.pop_delivery_metrics(delivery.product_id, delivery.request_id)
            prompt_toks = int(metrics.get("prompt_tokens", 0) or 0)
            comp_toks = int(metrics.get("completion_tokens", 0) or 0)
            cost_usd = float(metrics.get("cost_usd", 0.0) or 0.0)
            if cost_usd > 0:
                run_id = store.get_run_id_for_product(delivery.product_id)
                if run_id and run_id != "unknown-run":
                    try:
                        guard = RunGuardrails.from_config(
                            cfg,
                            run_id,
                            budget_override_usd=store.get_budget_for_product(delivery.product_id),
                        )
                        guard.record_spend(cost_usd)
                    except GuardrailError as exc:
                        out = DeliverOutput(
                            request_id=out.request_id,
                            status="rejected",
                            served_by_version=out.served_by_version,
                            summary=f"Delivery budget exceeded: {exc}",
                        )
            watcher.record_event(
                product_id=delivery.product_id,
                request_id=delivery.request_id,
                version=out.served_by_version,
                status=out.status,
                latency_ms=(time.perf_counter() - t0) * 1000.0,
                error=out.summary if out.status == "rejected" else "",
                tokens=prompt_toks + comp_toks,
                cost_usd=cost_usd,
            )
            return out

        effective_router = _watched_route
    else:
        effective_router = delivery_router

    service = FrontDoorService(
        config=cfg,
        store=store,
        order_runner=effective_runner,
        delivery_router=effective_router,
    )
    unauth_allowed = (
        allow_unauth_local
        if allow_unauth_local is not None
        else os.environ.get("HARNESS_ALLOW_UNAUTH_LOCAL", "").strip().lower()
        in {"1", "true", "yes"}
    )
    max_age_seconds = int(os.environ.get("HARNESS_SIGNATURE_MAX_AGE_SECONDS", "300"))

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        import asyncio
        from harness.front_door.relay import DEFAULT_RELAY_URL, SimHoursRelayWorker

        relay_worker: SimHoursRelayWorker | None = None
        relay_task: asyncio.Task[None] | None = None
        if delivery_router is None:
            await deployer.recover_live_slots(store)
        resume_path = cfg.workdir / "resume_run_id.txt"
        if resume_path.is_file():
            resume_run_id = resume_path.read_text(encoding="utf-8").strip()
            resume_path.unlink(missing_ok=True)
            rec = store.get_order_for_run(resume_run_id) if resume_run_id else None
            if rec and rec.get("state") in {"failed", "queued"}:
                world = WorldTarget.model_validate(json.loads(rec["world_json"]))
                gateway = (
                    json.loads(rec["model_gateway_json"])
                    if rec.get("model_gateway_json")
                    else None
                )
                order = SubmitOrderInput(
                    order_id=str(rec["order_id"]),
                    run_id=str(rec["run_id"]),
                    kind=rec["kind"],
                    product_id=str(rec["product_id"]),
                    client_name=str(rec.get("client_name") or ""),
                    request_text=str(rec["request_text"]),
                    world=world,
                    virtual_now=str(rec["virtual_now"]),
                    model_gateway=gateway,
                )
                store.update_order_status(
                    order.order_id,
                    state="queued",
                    stage="queued",
                    note="Resuming factory order after transient startup failure",
                    run_id=order.run_id,
                )
                task = asyncio.create_task(
                    service._run_order_safe(order, str(rec["product_id"]))
                )
                service._background_tasks.add(task)
                task.add_done_callback(service._background_tasks.discard)
                print(
                    f"[FRONT_DOOR] Resumed order {order.order_id} for run {order.run_id}",
                    flush=True,
                )
        if cfg.relay_key:
            relay_worker = SimHoursRelayWorker(
                service=service,
                relay_key=cfg.relay_key,
                relay_url=cfg.relay_url or DEFAULT_RELAY_URL,
            )
            relay_task = asyncio.create_task(relay_worker.run_forever())
        try:
            yield
        finally:
            if relay_worker is not None:
                relay_worker.stop()
            if relay_task is not None:
                relay_task.cancel()
                await asyncio.gather(relay_task, return_exceptions=True)
            await service.wait_background_tasks()
            await deployer.shutdown_all()

    app = FastAPI(title=cfg.name, version=cfg.version, lifespan=lifespan)
    app.state.config = cfg
    app.state.store = store
    app.state.deployer = deployer
    app.state.watcher = watcher
    app.state.service = service

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "contract_version": "1", "harness": cfg.name}

    @app.post("/webhook/{product_id}")
    async def world_webhook(product_id: str, request: Request) -> Response:
        raw_body = await request.body()
        secret = store.get_webhook_secret_for_product(product_id) or cfg.registration_secret
        if not unauth_allowed:
            try:
                wh_id = verify_standard_webhook(
                    request.headers,
                    raw_body,
                    secret,
                    max_age_seconds=max_age_seconds,
                )
            except AuthError as exc:
                return JSONResponse(
                    {"error": "unauthorized", "detail": str(exc)},
                    status_code=401,
                )
        else:
            wh_id = request.headers.get("webhook-id", "local-wh")

        try:
            event_body = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return JSONResponse({"error": "invalid json"}, status_code=400)

        result = await service.handle_webhook_event(
            product_id=product_id,
            webhook_id=wh_id,
            event_body=event_body,
        )
        return JSONResponse(result.model_dump(), status_code=200)

    async def _handle_mcp(request: Request) -> Response:
        raw_body = await request.body()
        if not unauth_allowed:
            try:
                verify_simhours_request(
                    request.headers,
                    raw_body,
                    cfg.registration_secret,
                    max_age_seconds=max_age_seconds,
                )
            except AuthError as exc:
                return JSONResponse(
                    {"error": "unauthorized", "detail": str(exc)},
                    status_code=401,
                )

        try:
            payload = json.loads(raw_body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return _jsonrpc_error(None, -32700, "Parse error", status_code=400)

        if not isinstance(payload, dict) or payload.get("jsonrpc") != "2.0":
            return _jsonrpc_error(None, -32600, "Invalid JSON-RPC 2.0 request", status_code=400)

        req_id = payload.get("id")
        method = payload.get("method", "")
        params = payload.get("params") or {}

        # Notifications have no id (or start with notifications/)
        if method.startswith("notifications/") or req_id is None:
            return Response(status_code=202)

        if method == "initialize":
            return _jsonrpc_result(
                req_id,
                {
                    "protocolVersion": MCP_PROTOCOL_VERSION,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": cfg.name, "version": cfg.version},
                },
            )

        if method == "ping":
            return _jsonrpc_result(req_id, {})

        if method == "tools/list":
            return _jsonrpc_result(req_id, {"tools": TOOL_DEFINITIONS})

        if method == "tools/call":
            tool_name = params.get("name")
            args = params.get("arguments") or {}
            try:
                result_dict = await _dispatch_tool(service, tool_name, args)
            except KeyError:
                return _jsonrpc_error(req_id, -32601, f"Unknown tool: {tool_name}")
            except Exception as exc:  # noqa: BLE001
                err_payload = {"error": str(exc)}
                return _jsonrpc_result(
                    req_id,
                    {
                        "content": [{"type": "text", "text": json.dumps(err_payload)}],
                        "isError": True,
                    },
                )

            return _jsonrpc_result(
                req_id,
                {
                    "content": [{"type": "text", "text": json.dumps(result_dict)}],
                    "structuredContent": result_dict,
                    "isError": False,
                },
            )

        return _jsonrpc_error(req_id, -32601, f"Method not found: {method}")

    app.add_api_route("/", _handle_mcp, methods=["POST"])
    app.add_api_route("/mcp", _handle_mcp, methods=["POST"])
    return app


async def _dispatch_tool(
    service: FrontDoorService, tool_name: str | None, args: dict[str, Any]
) -> dict[str, Any]:
    if tool_name == "describe":
        return service.describe().model_dump()
    if tool_name == "submit_order":
        inp = SubmitOrderInput.model_validate(args)
        return (await service.submit_order(inp)).model_dump()
    if tool_name == "order_status":
        inp = OrderStatusInput.model_validate(args)
        return service.order_status(inp).model_dump()
    if tool_name == "deliver":
        inp = DeliverInput.model_validate(args)
        return (await service.deliver(inp)).model_dump()
    raise KeyError(tool_name)


app = create_app()
