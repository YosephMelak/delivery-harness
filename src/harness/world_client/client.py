"""Resilient MCP JSON-RPC client for Sim Hours World tools (world.mcp_url)."""

from __future__ import annotations

import asyncio
import json
import time
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Literal

import httpx

from harness.guardrails import is_timestamp_expired

MAX_QUESTION_CHARS = 500
MAX_QUESTIONS_PER_ORDER = 60


_PERMANENT_TOOL_ERROR_CODES = frozenset(
    {
        "channel_unknown",
        "run_ended",
        "validation_error",
        "invalid_argument",
        "invalid_arguments",
        "invalid_params",
        "not_found",
        "unknown_tool",
        "forbidden",
        "unauthorized",
        "permission_denied",
        "exceeds_remaining",
        "out_of_stock",
    }
)

_TRANSIENT_TOOL_ERROR_CODES = frozenset(
    {
        "internal",
        "internal_error",
        "unavailable",
        "service_unavailable",
        "temporarily_unavailable",
        "timeout",
        "timed_out",
        "rate_limited",
        "rate_limit",
        "overloaded",
        "try_again",
        "busy",
        "gateway_timeout",
        "bad_gateway",
    }
)

_TRANSIENT_ERROR_SUBSTRINGS = (
    "try again",
    "try_again",
    "temporarily",
    "unavailable",
    "overloaded",
    "timed out",
    "timed_out",
    "timeout",
    "rate limit",
    "rate_limit",
    "rate_limited",
    "internal error",
    "service unavailable",
)


class WorldClientError(RuntimeError):
    """Raised when a World MCP call fails."""


class WorldToolError(WorldClientError):
    """Typed World tool / RPC error carrying error code, message, and transience."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "",
        transient: bool = False,
        raw: Any = None,
    ) -> None:
        self.code = code
        self.message = message
        self.transient = transient
        self.raw = raw
        prefix = f"World tool returned error ({code}): " if code else "World tool returned error: "
        super().__init__(f"{prefix}{message}")


class QuestionLimitError(WorldClientError):
    """Raised when ask_person violates the 500-char or 60-question contract limits."""


@dataclass(frozen=True)
class ConversationTurn:
    """One logged question-and-answer turn with a client persona."""

    order_id: str
    run_id: str
    product_id: str
    question_index: int
    persona_id: str
    question: str
    answer: str
    timestamp_utc: str


class WorldMCPClient:
    """Communicates with world.mcp_url using factory_token or app_token."""

    def __init__(
        self,
        mcp_url: str,
        factory_token: str,
        app_token: str,
        *,
        conversations_dir: Path | None = None,
        order_id: str = "",
        run_id: str = "",
        product_id: str = "",
        max_retries: int = 16,
        retry_base_delay: float = 0.5,
        max_backoff_seconds: float = 8.0,
        retry_budget_seconds: float = 180.0,
        timeout_seconds: float = 45.0,
        expires_at: str | None = None,
    ) -> None:
        self.mcp_url = mcp_url
        self.factory_token = factory_token
        self.app_token = app_token
        self.conversations_dir = conversations_dir
        self.order_id = order_id
        self.run_id = run_id
        self.product_id = product_id
        self.max_retries = max_retries
        self.retry_base_delay = retry_base_delay
        self.max_backoff_seconds = max_backoff_seconds
        self.retry_budget_seconds = retry_budget_seconds
        self.timeout_seconds = timeout_seconds
        self.expires_at = expires_at
        self.questions_asked = 0
        self.turns: list[ConversationTurn] = []
        self._session_ids: dict[str, str] = {}
        self._initialized_modes: set[str] = set()
        self._clients_by_loop: dict[tuple[int, bool], httpx.AsyncClient] = {}

    def _get_client(self, trust_env: bool) -> httpx.AsyncClient:
        loop = asyncio.get_running_loop()
        key = (id(loop), trust_env)
        client = self._clients_by_loop.get(key)
        if client is None or client.is_closed:
            kwargs: dict[str, Any] = {
                "timeout": httpx.Timeout(
                    connect=12.0,
                    read=self.timeout_seconds,
                    write=10.0,
                    pool=10.0,
                ),
                "trust_env": trust_env,
            }
            if self.mcp_url.startswith("https://"):
                kwargs["transport"] = httpx.AsyncHTTPTransport(local_address="0.0.0.0", retries=2)
            client = httpx.AsyncClient(**kwargs)
            self._clients_by_loop[key] = client
        return client

    def _token_for(self, mode: Literal["factory", "app"]) -> str:
        if mode == "factory":
            return self.factory_token
        return self.app_token

    @staticmethod
    def _parse_mcp_http_body(resp: httpx.Response) -> dict[str, Any]:
        content_type = resp.headers.get("content-type", "").lower()
        if "text/event-stream" in content_type:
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
            raise WorldClientError(f"Empty SSE response from World MCP: {resp.text}")
        return resp.json()

    async def ensure_initialized(
        self, token_mode: Literal["factory", "app"] = "factory"
    ) -> None:
        """Perform MCP initialize handshake once per token mode if supported."""
        if token_mode in self._initialized_modes:
            return
        self._initialized_modes.add(token_mode)
        try:
            await self._raw_rpc(
                "initialize",
                {
                    "protocolVersion": "2025-03-26",
                    "capabilities": {},
                    "clientInfo": {"name": "verified-delivery-harness", "version": "0.1.0"},
                },
                token_mode=token_mode,
                retryable=True,
            )
            # Send notifications/initialized best-effort
            await self._raw_rpc(
                "notifications/initialized",
                {},
                token_mode=token_mode,
                retryable=False,
                is_notification=True,
            )
        except WorldClientError:
            # Lightweight mock servers without initialize remain supported
            pass

    async def _rpc(
        self,
        method: str,
        params: dict[str, Any],
        *,
        token_mode: Literal["factory", "app"] = "factory",
        retryable: bool = True,
        validator: Callable[[dict[str, Any]], Any] | None = None,
    ) -> Any:
        if is_timestamp_expired(self.expires_at):
            raise WorldClientError(f"World credentials expired at {self.expires_at}.")
        if method != "initialize":
            await self.ensure_initialized(token_mode)
        return await self._raw_rpc(
            method,
            params,
            token_mode=token_mode,
            retryable=retryable,
            validator=validator,
        )

    @classmethod
    def _parse_and_classify_error(cls, raw: Any) -> tuple[str, str, bool]:
        """Extract (code, message, transient) from an MCP or Sim Hours error payload."""
        parsed: Any = raw
        if isinstance(raw, str):
            stripped = raw.strip()
            if stripped.startswith("{"):
                try:
                    parsed = json.loads(stripped)
                except json.JSONDecodeError:
                    parsed = raw

        code = ""
        message = ""
        if isinstance(parsed, dict):
            err_field = parsed.get("error")
            if isinstance(err_field, dict):
                code = str(err_field.get("code") or err_field.get("error") or "").strip().lower()
                message = str(
                    err_field.get("message")
                    or err_field.get("detail")
                    or (raw if isinstance(raw, str) else json.dumps(parsed))
                )
            elif isinstance(err_field, str):
                cand = err_field.strip().lower()
                if " " not in cand and (cand in _PERMANENT_TOOL_ERROR_CODES or cand in _TRANSIENT_TOOL_ERROR_CODES):
                    code = cand
                message = str(parsed.get("message") or parsed.get("detail") or raw)
            else:
                if parsed.get("code") is not None:
                    code = str(parsed.get("code") or "").strip().lower()
                message = str(
                    parsed.get("message")
                    or parsed.get("detail")
                    or (raw if isinstance(raw, str) else json.dumps(parsed))
                )
        else:
            message = str(raw)

        low_msg = message.lower()
        if code in _PERMANENT_TOOL_ERROR_CODES:
            return code, message, False
        if any(perm in low_msg for perm in _PERMANENT_TOOL_ERROR_CODES):
            matched = next(perm for perm in _PERMANENT_TOOL_ERROR_CODES if perm in low_msg)
            return code or matched, message, False
        if code in _TRANSIENT_TOOL_ERROR_CODES:
            return code, message, True
        if any(sub in low_msg for sub in _TRANSIENT_ERROR_SUBSTRINGS):
            return code, message, True
        return code, message, False

    async def _raw_rpc(
        self,
        method: str,
        params: dict[str, Any],
        *,
        token_mode: Literal["factory", "app"] = "factory",
        retryable: bool = True,
        is_notification: bool = False,
        validator: Callable[[dict[str, Any]], Any] | None = None,
    ) -> Any:
        token = self._token_for(token_mode)
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
            "Authorization": f"Bearer {token}",
        }
        session_id = self._session_ids.get(token_mode)
        if session_id:
            headers["Mcp-Session-Id"] = session_id

        payload: dict[str, Any] = {
            "jsonrpc": "2.0",
            "method": method,
            "params": params,
        }
        if not is_notification:
            payload["id"] = str(uuid.uuid4())

        trust_env = not (
            self.mcp_url.startswith("http://127.0.0.1")
            or self.mcp_url.startswith("http://localhost")
        )
        max_attempts = 1 if is_notification else (self.max_retries + 1)
        deadline = time.monotonic() + self.retry_budget_seconds
        last_exc: Exception | None = None

        async def _sleep_if_budget(attempt: int) -> bool:
            if attempt >= max_attempts - 1:
                return False
            if is_timestamp_expired(self.expires_at):
                return False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return False
            delay = min(self.max_backoff_seconds, self.retry_base_delay * (2**attempt), remaining)
            if delay > 0:
                await asyncio.sleep(delay)
            return True

        for attempt in range(max_attempts):
            if session_id := self._session_ids.get(token_mode):
                headers["Mcp-Session-Id"] = session_id
            try:
                client = self._get_client(trust_env)
                resp = await client.post(self.mcp_url, headers=headers, json=payload)
                if resp.status_code == 429 or 500 <= resp.status_code < 600:
                    last_exc = WorldToolError(
                        resp.text,
                        code=f"http_{resp.status_code}",
                        transient=True,
                        raw=resp.text,
                    )
                    if await _sleep_if_budget(attempt):
                        continue
                    raise WorldClientError(
                        f"World MCP HTTP {resp.status_code} on {method}: {resp.text}"
                    )
                if resp.status_code >= 400:
                    raise WorldClientError(
                        f"World MCP HTTP {resp.status_code} on {method}: {resp.text}"
                    )
                returned_sid = resp.headers.get("mcp-session-id")
                if returned_sid:
                    self._session_ids[token_mode] = returned_sid
                if is_notification or resp.status_code in (202, 204) or not resp.text.strip():
                    return {}
                data = self._parse_mcp_http_body(resp)
                if "error" in data and data["error"] is not None:
                    err = data["error"]
                    code, msg, transient = self._parse_and_classify_error(err)
                    tool_exc = WorldToolError(msg, code=code, transient=transient, raw=err)
                    last_exc = tool_exc
                    if transient and await _sleep_if_budget(attempt):
                        continue
                    raise tool_exc
                result = data.get("result") or {}
                if validator is not None:
                    return validator(result)
                return result
            except WorldToolError as exc:
                last_exc = exc
                if exc.transient and await _sleep_if_budget(attempt):
                    continue
                raise
            except (httpx.TransportError, httpx.TimeoutException) as exc:
                last_exc = exc
                loop_key = (id(asyncio.get_running_loop()), trust_env)
                stale = self._clients_by_loop.pop(loop_key, None)
                if stale is not None:
                    try:
                        await stale.aclose()
                    except Exception:
                        pass
                if retryable and await _sleep_if_budget(attempt):
                    continue
                raise WorldClientError(
                    f"World MCP transport failure on {method}: {exc}"
                ) from exc

        if isinstance(last_exc, WorldClientError):
            raise last_exc
        raise WorldClientError(f"World MCP call failed on {method}: {last_exc}")

    @classmethod
    def _unwrap_tool_result(cls, result: dict[str, Any]) -> Any:
        if result.get("isError"):
            content = result.get("content") or []
            raw_err: Any = None
            if content and isinstance(content[0], dict) and "text" in content[0]:
                raw_err = content[0]["text"]
            elif result.get("structuredContent") is not None:
                raw_err = result["structuredContent"]
            else:
                raw_err = result
            code, msg, transient = cls._parse_and_classify_error(raw_err)
            raise WorldToolError(msg, code=code, transient=transient, raw=raw_err)
        if "structuredContent" in result and result["structuredContent"] is not None:
            parsed: Any = result["structuredContent"]
        else:
            content = result.get("content") or []
            if content and isinstance(content[0], dict) and "text" in content[0]:
                text = content[0]["text"]
                try:
                    parsed = json.loads(text)
                except json.JSONDecodeError:
                    return {"text": text}
            else:
                parsed = result

        # Unwrap Sim Hours outer envelope {"ok": true, "data": {...}} or {"ok": false, "error": ...}
        if isinstance(parsed, dict) and "ok" in parsed and ("data" in parsed or parsed.get("ok") is False):
            if not parsed.get("ok"):
                raw_err = parsed.get("error") or parsed
                code, msg, transient = cls._parse_and_classify_error(raw_err)
                raise WorldToolError(msg, code=code, transient=transient, raw=raw_err)
            inner = parsed.get("data")
            if isinstance(inner, dict):
                parsed = inner
                if (
                    parsed.get("status") == "ok"
                    and "tool" in parsed
                    and isinstance(parsed.get("response"), dict)
                ):
                    parsed = parsed["response"]
        return parsed

    async def list_tools(
        self, token_mode: Literal["factory", "app"] = "factory"
    ) -> list[dict[str, Any]]:
        """Discover all exposed World & scenario service tool schemas."""
        res = await self._rpc("tools/list", {}, token_mode=token_mode)
        return list(res.get("tools") or [])

    async def call_tool(
        self,
        name: str,
        arguments: dict[str, Any] | None = None,
        *,
        token_mode: Literal["factory", "app"] = "factory",
        retryable: bool = True,
    ) -> Any:
        """Invoke any World or scenario service tool."""
        return await self._rpc(
            "tools/call",
            {"name": name, "arguments": arguments or {}},
            token_mode=token_mode,
            retryable=retryable,
            validator=self._unwrap_tool_result,
        )

    async def view(self, token_mode: Literal["factory", "app"] = "factory") -> dict[str, Any]:
        """Inspect virtual time, personas, and available actions."""
        out = await self.call_tool("view", {}, token_mode=token_mode)
        return out if isinstance(out, dict) else {"raw": out}

    async def ask_person(self, persona_id: str, question: str) -> str:
        """Ask a persona a question (<= 500 chars, <= 60 per order) and log to conversations/."""
        cleaned = question.strip()
        if not cleaned:
            raise QuestionLimitError("Question cannot be empty.")
        if len(cleaned) > MAX_QUESTION_CHARS:
            raise QuestionLimitError(
                f"Question length {len(cleaned)} exceeds {MAX_QUESTION_CHARS} characters."
            )
        if self.questions_asked >= MAX_QUESTIONS_PER_ORDER:
            raise QuestionLimitError(
                f"Question limit ({MAX_QUESTIONS_PER_ORDER} per order) reached."
            )

        out = await self.call_tool(
            "ask_person",
            {"persona_id": persona_id, "question": cleaned},
            token_mode="factory",
            retryable=False,  # avoid double-counting question budget on uncertain timeouts
        )
        self.questions_asked += 1
        if isinstance(out, dict):
            answer = str(
                out.get("reply") or out.get("answer") or out.get("text") or out
            )
        else:
            answer = str(out)

        turn = ConversationTurn(
            order_id=self.order_id,
            run_id=self.run_id,
            product_id=self.product_id,
            question_index=self.questions_asked,
            persona_id=persona_id,
            question=cleaned,
            answer=answer,
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
        )
        self.turns.append(turn)
        self._append_conversation_log(turn)
        return answer

    def _append_conversation_log(self, turn: ConversationTurn) -> None:
        if self.conversations_dir is None:
            return
        self.conversations_dir.mkdir(parents=True, exist_ok=True)
        fname = f"{turn.run_id or 'run'}_{turn.order_id or 'order'}.jsonl"
        log_path = self.conversations_dir / fname
        record = {
            "order_id": turn.order_id,
            "run_id": turn.run_id,
            "product_id": turn.product_id,
            "question_index": turn.question_index,
            "persona_id": turn.persona_id,
            "question": turn.question,
            "answer": turn.answer,
            "timestamp_utc": turn.timestamp_utc,
        }
        with log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(record) + "\n")

    async def practice_reset(self) -> Any:
        """Restore the practice copy of scenario services."""
        return await self.call_tool("practice_reset", {}, token_mode="factory")

    async def mark_build_complete(
        self, order_id: str, release: dict[str, Any]
    ) -> Any:
        """Signal Sim Hours that v1 is ready and start the shift."""
        return await self.call_tool(
            "mark_build_complete",
            {"order_id": order_id, "release": release},
            token_mode="factory",
        )

    async def report_change_live(
        self, order_id: str, version: str, commit_sha: str
    ) -> Any:
        """Signal Sim Hours that a change-order version is now serving live traffic."""
        return await self.call_tool(
            "report_change_live",
            {"order_id": order_id, "version": version, "commit_sha": commit_sha},
            token_mode="factory",
        )
