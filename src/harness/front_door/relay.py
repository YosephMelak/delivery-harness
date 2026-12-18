"""Outbound Sim Hours Relay client (alternative to public HTTPS Front Door).

Connects out to https://simhours.10academy.org/api/mcp/relay with Bearer <relay_key>,
loops endpoint_inbox_next(wait_s=5) -> endpoint_inbox_ack -> handle(call|health|webhook|probe)
-> endpoint_reply(message_id, output <= 64 KiB).
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from typing import Any

import httpx

from harness.front_door.app import TOOL_DEFINITIONS, _dispatch_tool
from harness.front_door.handler import FrontDoorService

logger = logging.getLogger("harness.relay")

DEFAULT_RELAY_URL = "https://simhours.10academy.org/api/mcp/relay"
MAX_RELAY_OUTPUT_BYTES = 65536


class SimHoursRelayWorker:
    """Polls Sim Hours relay inbox and dispatches MCP/webhook/health messages to FrontDoorService."""

    def __init__(
        self,
        *,
        service: FrontDoorService,
        relay_key: str,
        relay_url: str = DEFAULT_RELAY_URL,
        wait_s: int = 5,
        concurrency: int = 2,
    ) -> None:
        self.service = service
        self.relay_key = relay_key
        self.relay_url = relay_url
        self.wait_s = min(25, max(0, wait_s))
        self.concurrency = max(1, min(4, concurrency))
        self._stop_event = asyncio.Event()
        self._session_id: str | None = None
        self._init_lock = asyncio.Lock()
        self._initialized = False
        self._clients: dict[str, httpx.AsyncClient] = {}

    def stop(self) -> None:
        self._stop_event.set()

    def _get_client(self, client_key: str = "default") -> httpx.AsyncClient:
        client = self._clients.get(client_key)
        if client is None or client.is_closed:
            transport = (
                httpx.AsyncHTTPTransport(local_address="0.0.0.0", retries=2)
                if self.relay_url.startswith("https://")
                else None
            )
            client = httpx.AsyncClient(
                timeout=httpx.Timeout(
                    connect=4.0,
                    read=float(self.wait_s + 20),
                    write=8.0,
                    pool=8.0,
                ),
                limits=httpx.Limits(
                    max_connections=8,
                    max_keepalive_connections=4,
                    keepalive_expiry=300.0,
                ),
                transport=transport,
            )
            self._clients[client_key] = client
        return client

    @staticmethod
    def _parse_mcp_body(resp: httpx.Response) -> dict[str, Any]:
        ctype = resp.headers.get("content-type", "").lower()
        if "text/event-stream" in ctype:
            last_obj: dict[str, Any] | None = None
            for line in resp.text.splitlines():
                if line.startswith("data:"):
                    raw = line[len("data:") :].strip()
                    if not raw or raw == "[DONE]":
                        continue
                    try:
                        parsed = json.loads(raw)
                        if isinstance(parsed, dict):
                            last_obj = parsed
                    except json.JSONDecodeError:
                        continue
            if last_obj is not None:
                return last_obj
            raise RuntimeError(f"Empty SSE response from relay: {resp.text}")
        return resp.json()

    async def _ensure_initialized(self) -> None:
        if self._initialized:
            return
        async with self._init_lock:
            if self._initialized:
                return
            self._initialized = True
            try:
                await self._raw_rpc(
                    "initialize",
                    {
                        "protocolVersion": "2025-03-26",
                        "capabilities": {},
                        "clientInfo": {
                            "name": self.service.config.name,
                            "version": self.service.config.version,
                        },
                    },
                    wall_timeout=12.0,
                    client_key="control",
                )
                await self._raw_rpc(
                    "notifications/initialized",
                    {},
                    is_notification=True,
                    wall_timeout=8.0,
                    client_key="control",
                )
            except Exception as exc:  # noqa: BLE001
                self._initialized = False
                print(f"[RELAY] initialize failed: {exc!r}", flush=True)

    async def _raw_rpc(
        self,
        method: str,
        params: dict[str, Any],
        *,
        is_notification: bool = False,
        wall_timeout: float | None = None,
        client_key: str = "default",
    ) -> dict[str, Any]:
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {self.relay_key}",
        }
        if self._session_id:
            headers["Mcp-Session-Id"] = self._session_id
        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
        }
        if not is_notification:
            payload["id"] = str(uuid.uuid4())

        timeout_val = wall_timeout if wall_timeout is not None else float(self.wait_s + 12)
        max_connect_tries = 3 if not is_notification else 1
        resp: httpx.Response | None = None
        for attempt in range(max_connect_tries):
            client = self._get_client(client_key)
            try:
                resp = await asyncio.wait_for(
                    client.post(self.relay_url, headers=headers, json=payload),
                    timeout=timeout_val,
                )
                break
            except httpx.ConnectTimeout:
                stale = self._clients.pop(client_key, None)
                if stale is not None and not stale.is_closed:
                    try:
                        await stale.aclose()
                    except Exception:  # noqa: BLE001
                        pass
                if attempt + 1 >= max_connect_tries:
                    raise
                await asyncio.sleep(0.15 * (attempt + 1))
            except httpx.TransportError:
                stale = self._clients.pop(client_key, None)
                if stale is not None and not stale.is_closed:
                    try:
                        await stale.aclose()
                    except Exception:  # noqa: BLE001
                        pass
                raise
        assert resp is not None
        if resp.status_code >= 400:
            raise RuntimeError(f"Relay HTTP {resp.status_code} on {method}: {resp.text}")
        sid = resp.headers.get("mcp-session-id")
        if sid:
            self._session_id = sid
        if is_notification or resp.status_code in (202, 204) or not resp.text.strip():
            return {}
        data = self._parse_mcp_body(resp)
        if "error" in data and data["error"] is not None:
            raise RuntimeError(f"Relay RPC error on {method}: {data['error']}")
        return data.get("result") or {}

    async def _relay_call(
        self,
        tool_name: str,
        arguments: dict[str, Any],
        *,
        wall_timeout: float | None = None,
        client_key: str = "default",
    ) -> Any:
        await self._ensure_initialized()
        result = await self._raw_rpc(
            "tools/call",
            {"name": tool_name, "arguments": arguments},
            wall_timeout=wall_timeout,
            client_key=client_key,
        )
        if result.get("isError"):
            content = result.get("content") or []
            raise RuntimeError(f"Relay tool {tool_name} error: {content}")
        if "structuredContent" in result and result["structuredContent"] is not None:
            return result["structuredContent"]
        content = result.get("content") or []
        if content and isinstance(content[0], dict) and "text" in content[0]:
            try:
                return json.loads(content[0]["text"])
            except json.JSONDecodeError:
                return {"text": content[0]["text"]}
        return result

    async def process_one_message(self, msg: dict[str, Any]) -> dict[str, Any]:
        """Handle a single relay inbox message and return the reply payload."""
        kind = str(msg.get("kind") or "")
        if kind in {"health", "probe"}:
            return {"ok": True, **self.service.describe().model_dump()}

        if kind == "call":
            raw_call = msg.get("payload") or msg.get("body") or msg.get("request")
            if raw_call is None and ("tool" in msg or "name" in msg or "method" in msg):
                raw_call = msg
            if isinstance(raw_call, str):
                raw_call = json.loads(raw_call)
            if not isinstance(raw_call, dict):
                raise ValueError(f"Unsupported relay call payload: {raw_call}")

            method = raw_call.get("method")
            if method == "initialize":
                return {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {
                        "name": self.service.config.name,
                        "version": self.service.config.version,
                    },
                }
            if method == "ping":
                return {}
            if method == "tools/list":
                return {"tools": TOOL_DEFINITIONS}
            if method == "tools/call":
                params = raw_call.get("params") or {}
                tname = params.get("name")
                targs = params.get("arguments") or {}
                return await _dispatch_tool(self.service, tname, targs)
            if "name" in raw_call or "tool" in raw_call:
                tname = raw_call.get("name") or raw_call.get("tool")
                targs = (
                    raw_call.get("args")
                    if raw_call.get("args") is not None
                    else raw_call.get("arguments")
                    if raw_call.get("arguments") is not None
                    else msg.get("args")
                    if msg.get("args") is not None
                    else msg.get("arguments")
                    or {}
                )
                return await _dispatch_tool(self.service, tname, targs)
            raise ValueError(f"Unsupported relay call payload: {raw_call}")

        if kind == "webhook":
            body = msg.get("payload") or msg.get("body") or msg.get("args") or {}
            if isinstance(body, str):
                body = json.loads(body)
            if not body and ("type" in msg or "data" in msg):
                body = msg
            data_obj = body.get("data") if isinstance(body.get("data"), dict) else {}
            wh_id = str(msg.get("webhook_id") or msg.get("message_id") or uuid.uuid4())
            product_id = str(
                msg.get("product_id")
                or body.get("product_id")
                or data_obj.get("product_id")
                or ""
            )
            if not product_id:
                run_id = str(
                    msg.get("run_id")
                    or body.get("run_id")
                    or data_obj.get("run_id")
                    or ""
                )
                if run_id:
                    product_id = self.service.store.get_product_id_for_run(run_id)
                if not product_id:
                    product_id = self.service.store.get_latest_product_id()
            out = await self.service.handle_webhook_event(
                product_id=product_id,
                webhook_id=wh_id,
                event_body=body,
            )
            return out.model_dump()

        raise ValueError(f"Unsupported relay message kind: {kind}")

    async def _poll_loop(self, worker_id: int) -> None:
        last_heartbeat = 0.0
        while not self._stop_event.is_set():
            try:
                inbox = await self._relay_call(
                    "endpoint_inbox_next",
                    {"wait_s": self.wait_s},
                    wall_timeout=float(self.wait_s + 20),
                    client_key=f"poll-{worker_id}",
                )
                now = time.monotonic()
                if worker_id == 0 and now - last_heartbeat >= 30.0:
                    last_heartbeat = now
                    print("[RELAY] heartbeat: polling active", flush=True)

                item = inbox.get("item")
                messages = (
                    [item]
                    if isinstance(item, dict)
                    else inbox.get("messages")
                    or ([inbox["message"]] if inbox.get("message") else [])
                )
                for msg in messages:
                    message_id = msg.get("message_id") or msg.get("id")
                    if not message_id:
                        continue
                    t0 = time.monotonic()
                    print(
                        f"[RELAY w{worker_id}] received id={message_id} kind={msg.get('kind')} tool={msg.get('tool')}",
                        flush=True,
                    )
                    ack_task = asyncio.create_task(self._ack_message(str(message_id)))
                    asyncio.create_task(
                        self._handle_and_reply(str(message_id), msg, ack_task=ack_task, started_at=t0)
                    )
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001
                print(f"[RELAY w{worker_id}] poll error: {exc!r}", flush=True)
                await asyncio.sleep(0.5)

    async def run_forever(self) -> None:
        """Run concurrent relay pollers until stop() is called."""
        print(
            f"[RELAY] starting {self.concurrency} pollers (wait_s={self.wait_s}) -> {self.relay_url}",
            flush=True,
        )
        tasks = [
            asyncio.create_task(self._poll_loop(i)) for i in range(self.concurrency)
        ]
        try:
            await asyncio.gather(*tasks)
        finally:
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            for cli in list(self._clients.values()):
                if not cli.is_closed:
                    await cli.aclose()
            self._clients.clear()

    async def _ack_message(self, message_id: str) -> None:
        for attempt in range(2):
            try:
                await self._relay_call(
                    "endpoint_inbox_ack",
                    {"message_id": message_id},
                    wall_timeout=10.0,
                    client_key="control",
                )
                return
            except Exception as exc:  # noqa: BLE001
                if attempt == 0:
                    await asyncio.sleep(0.1)
                    continue
                print(f"[RELAY] ack failed id={message_id}: {exc!r}", flush=True)

    async def _handle_and_reply(
        self,
        message_id: str,
        msg: dict[str, Any],
        *,
        ack_task: asyncio.Task[None] | None = None,
        started_at: float | None = None,
    ) -> None:
        t0 = started_at if started_at is not None else time.monotonic()
        try:
            output = await self.process_one_message(msg)
            encoded = json.dumps(output).encode("utf-8")
            if len(encoded) > MAX_RELAY_OUTPUT_BYTES:
                if isinstance(output, dict) and isinstance(output.get("summary"), str):
                    output["summary"] = output["summary"][:500]
            if ack_task is not None and str(msg.get("kind") or "") not in {"health", "probe"}:
                await ack_task
            reply_res: dict[str, Any] = {}
            for attempt in range(3):
                try:
                    reply_res = await self._relay_call(
                        "endpoint_reply",
                        {"message_id": message_id, "output": output},
                        wall_timeout=15.0,
                        client_key="control",
                    )
                    break
                except Exception:
                    if ack_task is not None and not ack_task.done():
                        await ack_task
                    if attempt == 2:
                        raise
                    await asyncio.sleep(0.1 * (attempt + 1))
            dt_ms = int((time.monotonic() - t0) * 1000)
            print(
                f"[RELAY] replied id={message_id} status={reply_res.get('status')} dt_ms={dt_ms}",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[RELAY] handler failed id={message_id}: {exc!r}", flush=True)
            try:
                await self._relay_call(
                    "endpoint_reply",
                    {
                        "message_id": message_id,
                        "error": {"code": "tool_error", "message": str(exc)[:1000]},
                    },
                    wall_timeout=15.0,
                    client_key="control",
                )
            except Exception as reply_exc:  # noqa: BLE001
                print(
                    f"[RELAY] failed to send error reply for id={message_id}: {reply_exc!r}",
                    flush=True,
                )
