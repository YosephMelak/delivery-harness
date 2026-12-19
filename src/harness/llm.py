"""Budget-guarded LLM client supporting OpenAI-compatible and Anthropic-compatible gateways."""

from __future__ import annotations

import asyncio
import json
import os
import re
import time
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from harness.config import ModelEndpointConfig
from harness.guardrails import RunGuardrails


@dataclass(frozen=True)
class LLMResponse:
    """Normalized LLM completion result with token & cost telemetry."""

    text: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    cost_usd: float
    duration_ms: float


class LLMClient(Protocol):
    """Protocol for model calls used by discovery, orchestrator, and examiner."""

    async def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
        json_mode: bool = False,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> LLMResponse: ...


class GatewayLLMClient:
    """Calls OpenAI-compatible or Anthropic-compatible endpoints with RunGuardrails checks."""

    def __init__(
        self,
        endpoint: ModelEndpointConfig,
        guardrails: RunGuardrails,
        *,
        timeout_seconds: float = 45.0,
    ) -> None:
        self.endpoint = endpoint
        self.guardrails = guardrails
        self.timeout_seconds = timeout_seconds

    async def complete(
        self,
        *,
        system_prompt: str,
        user_prompt: str,
        model: str | None = None,
        json_mode: bool = False,
        temperature: float = 0.0,
        max_tokens: int | None = None,
    ) -> LLMResponse:
        chosen_model = model or self.endpoint.default_model
        self.guardrails.check_can_spend(0.0)
        started = time.perf_counter()

        if self.endpoint.openai_base_url:
            resp = await self._call_openai(
                base_url=self.endpoint.openai_base_url,
                api_key=self.endpoint.api_key or "",
                model=chosen_model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                json_mode=json_mode,
                temperature=temperature,
                started=started,
                max_tokens=max_tokens,
            )
        elif self.endpoint.anthropic_base_url:
            resp = await self._call_anthropic(
                base_url=self.endpoint.anthropic_base_url,
                api_key=self.endpoint.api_key or "",
                model=chosen_model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=temperature,
                started=started,
            )
        else:
            raise RuntimeError(
                "No model endpoint configured (openai_base_url or anthropic_base_url)."
            )

        self.guardrails.record_spend(resp.cost_usd)
        return resp

    @staticmethod
    def _next_openai_fallback(
        current_base_url: str, fallback_tier: int
    ) -> tuple[str, str, str, int] | None:
        """Return (base_url, api_key, model, next_tier) for the next configured OpenAI fallback."""
        cur = current_base_url.rstrip("/")
        candidates: list[tuple[int, str, str, str]] = [
            (
                1,
                os.environ.get("HARNESS_FALLBACK_OPENAI_BASE_URL", "").strip(),
                os.environ.get("HARNESS_FALLBACK_API_KEY", "").strip(),
                os.environ.get("HARNESS_FALLBACK_MODEL", "").strip(),
            ),
            (
                2,
                os.environ.get("HARNESS_OPENROUTER_BASE_URL", "").strip(),
                (
                    os.environ.get("HARNESS_OPENROUTER_API_KEY", "").strip()
                    or os.environ.get("OPENROUTER_API_KEY", "").strip()
                ),
                os.environ.get("HARNESS_OPENROUTER_MODEL", "").strip(),
            ),
        ]
        for tier, url, key, model in candidates:
            if tier <= fallback_tier:
                continue
            if url and key and model and url.rstrip("/") != cur:
                return url, key, model, tier
        return None

    async def _call_openai(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        json_mode: bool,
        temperature: float,
        started: float,
        max_tokens: int | None = None,
        _fallback_tier: int = 0,
    ) -> LLMResponse:
        url = base_url.rstrip("/") + "/chat/completions"
        headers: dict[str, str] = {"Content-Type": "application/json"}
        if api_key:
            headers["Authorization"] = f"Bearer {api_key}"
        body: dict[str, Any] = {
            "model": model,
            "temperature": temperature,
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
        }
        if "groq.com" in base_url and "gpt-oss" in model.lower():
            body["reasoning_effort"] = "low"
            body["max_tokens"] = max_tokens or 3600
        elif "generativelanguage.googleapis.com" in base_url and "gemini" in model.lower():
            body["reasoning_effort"] = "low"
            if max_tokens is not None:
                body["max_tokens"] = max_tokens
        elif max_tokens is not None:
            body["max_tokens"] = max_tokens
        if json_mode:
            body["response_format"] = {"type": "json_object"}

        client_kwargs: dict[str, Any] = {"timeout": self.timeout_seconds}
        if url.startswith("https://"):
            client_kwargs["transport"] = httpx.AsyncHTTPTransport(local_address="0.0.0.0")
        async with httpx.AsyncClient(**client_kwargs) as client:
            for attempt in range(4):
                try:
                    res = await client.post(url, headers=headers, json=body)
                except (httpx.TimeoutException, httpx.TransportError) as exc:
                    nxt = self._next_openai_fallback(base_url, _fallback_tier)
                    if isinstance(exc, httpx.TimeoutException) and nxt is not None:
                        fb_url, fb_key, fb_model, next_tier = nxt
                        print(f"[LLM] Switching from {model} ({type(exc).__name__}) to fallback {fb_model}", flush=True)
                        return await self._call_openai(
                            base_url=fb_url,
                            api_key=fb_key,
                            model=fb_model,
                            system_prompt=system_prompt,
                            user_prompt=user_prompt,
                            json_mode=json_mode,
                            temperature=temperature,
                            started=started,
                            max_tokens=max_tokens,
                            _fallback_tier=next_tier,
                        )
                    if attempt < 1:
                        print(f"[LLM] {type(exc).__name__} on {model}; retrying (attempt {attempt + 1})", flush=True)
                        await asyncio.sleep(2.0 * (attempt + 1))
                        continue
                    if nxt is not None:
                        fb_url, fb_key, fb_model, next_tier = nxt
                        print(f"[LLM] Switching from {model} ({type(exc).__name__}) to fallback {fb_model}", flush=True)
                        return await self._call_openai(
                            base_url=fb_url,
                            api_key=fb_key,
                            model=fb_model,
                            system_prompt=system_prompt,
                            user_prompt=user_prompt,
                            json_mode=json_mode,
                            temperature=temperature,
                            started=started,
                            max_tokens=max_tokens,
                            _fallback_tier=next_tier,
                        )
                    raise
                if res.status_code in (404, 413, 429, 502, 503, 504):
                    nxt = self._next_openai_fallback(base_url, _fallback_tier)
                    has_fallback = nxt is not None
                    if res.status_code not in (404, 413):
                        wait_s = 2.0 * (2**attempt)
                        raw_retry = res.headers.get("retry-after")
                        if raw_retry:
                            try:
                                wait_s = float(raw_retry)
                            except ValueError:
                                pass
                        else:
                            m = re.search(r"try again in\s+([0-9.]+)s", res.text, re.IGNORECASE)
                            if m:
                                wait_s = float(m.group(1)) + 1.0
                        # Switch immediately to fallback if wait > 8s (or >1 retry) so build/change deadlines stay fast
                        max_sleep = 8.0 if has_fallback else 15.0
                        if wait_s <= max_sleep and attempt < (1 if has_fallback else 2):
                            clamped = min(max(wait_s, 1.0), max_sleep)
                            print(f"[LLM] HTTP {res.status_code} on {model}; sleeping {clamped:.1f}s (attempt {attempt + 1})", flush=True)
                            await asyncio.sleep(clamped)
                            continue
                    if nxt is not None:
                        fb_url, fb_key, fb_model, next_tier = nxt
                        print(f"[LLM] Switching from {model} (HTTP {res.status_code}) to fallback {fb_model}", flush=True)
                        return await self._call_openai(
                            base_url=fb_url,
                            api_key=fb_key,
                            model=fb_model,
                            system_prompt=system_prompt,
                            user_prompt=user_prompt,
                            json_mode=json_mode,
                            temperature=temperature,
                            started=started,
                            max_tokens=max_tokens,
                            _fallback_tier=next_tier,
                        )
                res.raise_for_status()
                data = res.json()
                break

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("prompt_tokens", 0))
        completion_tokens = int(usage.get("completion_tokens", 0))
        cost_usd = float(usage.get("cost_usd", usage.get("cost", 0.0)) or 0.0)
        text = data["choices"][0]["message"]["content"]
        return LLMResponse(
            text=text,
            model=data.get("model", model),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            duration_ms=elapsed_ms,
        )

    async def _call_anthropic(
        self,
        *,
        base_url: str,
        api_key: str,
        model: str,
        system_prompt: str,
        user_prompt: str,
        temperature: float,
        started: float,
    ) -> LLMResponse:
        url = base_url.rstrip("/") + "/v1/messages"
        headers: dict[str, str] = {
            "Content-Type": "application/json",
            "anthropic-version": "2023-06-01",
        }
        if api_key:
            headers["x-api-key"] = api_key
        body: dict[str, Any] = {
            "model": model,
            "max_tokens": 4096,
            "temperature": temperature,
            "system": system_prompt,
            "messages": [{"role": "user", "content": user_prompt}],
        }

        async with httpx.AsyncClient(timeout=self.timeout_seconds) as client:
            for attempt in range(6):
                res = await client.post(url, headers=headers, json=body)
                if res.status_code in (429, 502, 503, 504) and attempt < 5:
                    wait_s = 2.0 * (2**attempt)
                    raw_retry = res.headers.get("retry-after")
                    if raw_retry:
                        try:
                            wait_s = float(raw_retry)
                        except ValueError:
                            pass
                    else:
                        m = re.search(r"try again in\s+([0-9.]+)s", res.text, re.IGNORECASE)
                        if m:
                            wait_s = float(m.group(1)) + 1.0
                    await asyncio.sleep(min(max(wait_s, 1.0), 15.0))
                    continue
                res.raise_for_status()
                data = res.json()
                break

        elapsed_ms = (time.perf_counter() - started) * 1000.0
        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("input_tokens", 0))
        completion_tokens = int(usage.get("output_tokens", 0))
        cost_usd = float(usage.get("cost_usd", 0.0))
        blocks = data.get("content") or []
        text = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")
        return LLMResponse(
            text=text,
            model=data.get("model", model),
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            cost_usd=cost_usd,
            duration_ms=elapsed_ms,
        )


def parse_json_response(text: str) -> dict[str, Any]:
    """Extract JSON object from raw model output (handling optional markdown code fences)."""
    cleaned = text.strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip().startswith("```"):
            lines = lines[:-1]
        cleaned = "\n".join(lines).strip()
    parsed = json.loads(cleaned)
    if isinstance(parsed, list) and parsed and isinstance(parsed[0], dict):
        return parsed[0]
    return parsed
