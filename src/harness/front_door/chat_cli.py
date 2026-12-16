"""Optional interactive CLI / chat-surface driver for the Front Door MCP server."""

from __future__ import annotations

import argparse
import json
import time
import uuid

import httpx

from harness.front_door.auth import compute_simhours_signature


def call_front_door(
    url: str,
    secret: str,
    tool_name: str,
    arguments: dict,
    req_id: str | None = None,
) -> dict:
    """Send a signed Factory contract v1 tools/call request to the Front Door."""
    payload = {
        "jsonrpc": "2.0",
        "id": req_id or str(uuid.uuid4()),
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments},
    }
    raw_body = json.dumps(payload).encode("utf-8")
    ts = int(time.time())
    sig = compute_simhours_signature(secret, ts, raw_body)
    headers = {
        "Content-Type": "application/json",
        "Authorization": f"Bearer {secret}",
        "X-SimHours-Signature": f"t={ts},v1={sig}",
    }
    with httpx.Client(timeout=30.0) as client:
        resp = client.post(url, content=raw_body, headers=headers)
        resp.raise_for_status()
        return resp.json()


def main() -> None:
    parser = argparse.ArgumentParser(description="Drive the Front Door MCP server.")
    parser.add_argument("--url", default="http://127.0.0.1:8080/mcp")
    parser.add_argument("--secret", required=True)
    parser.add_argument(
        "tool",
        choices=["describe", "submit_order", "order_status", "deliver"],
    )
    parser.add_argument("--args", default="{}", help="JSON arguments object")
    parsed = parser.parse_args()
    result = call_front_door(
        parsed.url, parsed.secret, parsed.tool, json.loads(parsed.args)
    )
    print(json.dumps(result, indent=2))


if __name__ == "__main__":
    main()
