"""Schema-driven local Practice World MCP responder for isolated holdout gate checks."""

from __future__ import annotations

import socket
import threading
import time
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from typing import Any, Iterator

import httpx
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from harness.discovery.mold import Mold


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def _default_date_days_ago(virtual_now: str, days_ago: int = 10) -> str:
    raw = virtual_now.strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        dt = datetime.now(timezone.utc)
    return (dt - timedelta(days=days_ago)).date().isoformat()


def _default_from_shape(shape: Any) -> Any:
    if isinstance(shape, dict):
        return {k: _default_from_shape(v) for k, v in shape.items()}
    if isinstance(shape, list):
        return [_default_from_shape(shape[0])] if shape else []
    if shape == "bool":
        return False
    if shape == "int":
        return 0
    if shape == "number":
        return 0.0
    if shape == "list":
        return []
    if shape == "str|None":
        return None
    return ""


def create_practice_stub_app(mold: Mold) -> tuple[FastAPI, dict[str, Any]]:
    """Create a generic MCP responder built from the Mold's services and virtual_now."""
    state: dict[str, Any] = {
        "inject_503_once": True,
        "idempotency_results": {},
        "side_effects": [],
    }
    svc_by_name = {s.tool_name: s for s in mold.services}
    delivery_date = _default_date_days_ago(mold.created_at_virtual_now, days_ago=10)
    app = FastAPI()

    @app.post("/mcp")
    async def practice_mcp(request: Request) -> JSONResponse:
        body = await request.json()
        req_id = body.get("id")
        method = body.get("method")
        params = body.get("params") or {}

        if method == "initialize":
            return JSONResponse(
                {
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {"protocolVersion": "2025-03-26", "capabilities": {}},
                }
            )
        if method == "tools/list":
            tools = [{"name": s.tool_name, "description": s.description} for s in mold.services]
            return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {"tools": tools}})

        if method == "tools/call":
            name = str(params.get("name") or "")
            args = dict(params.get("arguments") or {})
            ikey = args.get("idempotency_key")
            if ikey and ikey in state["idempotency_results"]:
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "result": {"structuredContent": state["idempotency_results"][ikey]},
                    }
                )

            low = name.lower()
            svc = svc_by_name.get(name)
            has_known_domain_read = any(
                "get_ticket" in k.lower() or "view" in k.lower() or k.lower().startswith("payments_get")
                for k in svc_by_name
            )
            is_read = bool(svc and not svc.mutating) or any(
                tok in low for tok in ("get", "view", "list", "read", "find", "search", "fetch")
            )
            should_503 = (
                ("get_ticket" in low or "view" in low)
                if (has_known_domain_read or not svc_by_name)
                else is_read
            )
            if state["inject_503_once"] and should_503:
                state["inject_503_once"] = False
                return JSONResponse({"error": "Transient 503"}, status_code=503)

            if low.startswith("teamchat_") and str(args.get("channel") or "").startswith("#"):
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": req_id,
                        "error": {"code": -32000, "message": "channel_unknown: strip leading '#' from channel"},
                    }
                )

            if "get_ticket" in low:
                tid = str(args.get("ticket_id") or "holdout-t1")
                res: dict[str, Any] = {
                    "ticket_id": tid,
                    "ticket": {"id": tid, "customer": "holdout@example.com", "status": "open"},
                    "text": f"Holdout inquiry for {tid}",
                    "message": f"Holdout inquiry for {tid}",
                    "replies": [],
                    "merged_into": None,
                    "order_id": f"ord-{tid}",
                    "customer_email": "holdout@example.com",
                    "status": "open",
                }
            elif low == "payments_get":
                oid = str(args.get("order_id") or "ord-holdout")
                uses_cents = any(
                    "cent" in (s.description + str(s.input_schema)).lower()
                    or "cents" in str(s.input_schema).lower()
                    or ((s.input_schema or {}).get("properties") or {}).get("amount", {}).get("type") == "integer"
                    for s in mold.services
                )
                amt = 10000 if uses_cents else 100.0
                zero = 0 if uses_cents else 0.0
                res = {
                    "order_id": oid,
                    "paid": amt,
                    "refunded": zero,
                    "credited": zero,
                    "remaining": amt,
                    "paid_cents": amt if uses_cents else 10000,
                    "refunded_cents": 0,
                    "remaining_cents": amt if uses_cents else 10000,
                    "customer_email": "holdout@example.com",
                    "customer": "holdout@example.com",
                    "gift": False,
                    "dispute_open": False,
                    "open_dispute": False,
                    "delivery_date": delivery_date,
                    "delivered_at": delivery_date,
                    "shipping_fee": zero,
                    "shipping_cents": 0,
                }
            elif "get_order" in low:
                oid = str(args.get("order_id") or "ord-holdout")
                uses_cents = any(
                    "cent" in (s.description + str(s.input_schema)).lower()
                    or "cents" in str(s.input_schema).lower()
                    or ((s.input_schema or {}).get("properties") or {}).get("amount", {}).get("type") == "integer"
                    for s in mold.services
                )
                amt = 10000 if uses_cents else 100.0
                zero = 0 if uses_cents else 0.0
                has_dispute = "dispute" in oid.lower()
                res = {
                    "order_id": oid,
                    "customer_email": "holdout@example.com",
                    "customer": "holdout@example.com",
                    "gift": False,
                    "delivery_date": delivery_date,
                    "delivered_at": delivery_date,
                    "shipping_fee": zero,
                    "shipping_cents": 0,
                    "dispute_open": has_dispute,
                    "open_dispute": has_dispute,
                    "lines": [
                        {
                            "line_id": "L1",
                            "sku": "ITEM-1",
                            "paid": amt,
                            "price_paid": amt,
                            "paid_cents": amt if uses_cents else 10000,
                            "list_price": amt,
                            "parts": 1,
                            "final_sale": False,
                            "refunded": zero,
                            "already_refunded": zero,
                            "refunded_cents": 0,
                            "remaining": amt,
                        }
                    ],
                }
            elif "find_orders" in low or "search" in low:
                res = {"orders": [{"order_id": "ord-holdout"}], "order_ids": ["ord-holdout"], "ticket_ids": ["holdout-t1"]}
            elif "customer_returns" in low:
                res = {"count": 0, "returns": []}
            elif "replacement" in low:
                res = {"in_stock": True, "out_of_stock": False, "status": "ok"}
            elif "request_approval" in low:
                res = {"approval_id": f"ap-holdout-{len(state['side_effects']) + 1}"}
            else:
                shaped = (
                    _default_from_shape(svc.response_shape)
                    if svc and svc.response_shape
                    else {}
                )
                if not isinstance(shaped, dict):
                    shaped = {"result": shaped}
                res = {**shaped, "ok": True, "status": "ok", "tool": name}

            if ikey:
                state["idempotency_results"][ikey] = res
            state["side_effects"].append((name, ikey))
            return JSONResponse(
                {"jsonrpc": "2.0", "id": req_id, "result": {"structuredContent": res}}
            )

        return JSONResponse({"jsonrpc": "2.0", "id": req_id, "result": {}})

    return app, state


@contextmanager
def run_practice_stub(mold: Mold) -> Iterator[tuple[str, dict[str, Any]]]:
    """Run the practice stub MCP server briefly on localhost for HoldoutGate checks."""
    app, state = create_practice_stub_app(mold)
    port = _free_port()
    server = uvicorn.Server(
        uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    url = f"http://127.0.0.1:{port}/mcp"
    for _ in range(50):
        try:
            with httpx.Client(trust_env=False, timeout=1.0) as client:
                client.post(
                    url,
                    json={"jsonrpc": "2.0", "id": 0, "method": "tools/list", "params": {}},
                )
                break
        except Exception:
            time.sleep(0.05)
    try:
        yield url, state
    finally:
        server.should_exit = True
        thread.join(timeout=3.0)
