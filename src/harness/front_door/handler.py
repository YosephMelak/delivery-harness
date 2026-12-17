"""Front Door business logic implementing Factory contract v1 tools."""

from __future__ import annotations

import asyncio
import re
import time
from typing import Any, Awaitable, Callable

from harness.config import HarnessConfig
from harness.front_door.models import (
    DeliverInput,
    DeliverOutput,
    DescribeOutput,
    OrderStatusInput,
    OrderStatusOutput,
    SubmitOrderInput,
    SubmitOrderOutput,
)
from harness.front_door.store import FrontDoorStore
from harness.guardrails import GuardrailError, RunGuardrails, is_timestamp_expired

OrderRunner = Callable[[SubmitOrderInput, str, FrontDoorStore], Awaitable[None]]
DeliveryRouter = Callable[[DeliverInput], Awaitable[DeliverOutput]]


def _slugify(text: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return slug or "product"


async def _default_order_runner(
    order: SubmitOrderInput, product_id: str, store: FrontDoorStore
) -> None:
    """Placeholder background runner when no pipeline orchestrator is attached."""
    store.update_order_status(
        order.order_id,
        state="live",
        stage="standby",
        note="No build orchestrator attached yet; product registered.",
        release="0.1.0",
    )


async def _default_delivery_router(delivery: DeliverInput) -> DeliverOutput:
    """Fallback router when no live product deployment is registered yet."""
    return DeliverOutput(
        request_id=delivery.request_id,
        status="rejected",
        served_by_version="unassigned",
        summary=f"No live deployment registered for product_id={delivery.product_id}.",
    )


class FrontDoorService:
    """Coordinates describe, submit_order, order_status, and deliver calls."""

    def __init__(
        self,
        config: HarnessConfig,
        store: FrontDoorStore,
        order_runner: OrderRunner | None = None,
        delivery_router: DeliveryRouter | None = None,
    ) -> None:
        self.config = config
        self.store = store
        self.order_runner = order_runner or _default_order_runner
        self.delivery_router = delivery_router or _default_delivery_router
        self._background_tasks: set[asyncio.Task[None]] = set()
        self._delivery_locks: dict[tuple[str, str], asyncio.Lock] = {}
        self._locks_guard = asyncio.Lock()

    async def _get_delivery_lock(self, product_id: str, request_id: str) -> asyncio.Lock:
        key = (product_id, request_id)
        async with self._locks_guard:
            lock = self._delivery_locks.get(key)
            if lock is None:
                lock = asyncio.Lock()
                self._delivery_locks[key] = lock
            return lock

    def describe(self) -> DescribeOutput:
        """Return Factory contract v1 metadata."""
        return DescribeOutput(
            contract_version="1",
            name=self.config.name,
            version=self.config.version,
            repo_url=self.config.repo_url,
            harnesses=self.config.registered_harnesses,
            models=self.config.registered_models,
        )

    async def submit_order(self, order: SubmitOrderInput) -> SubmitOrderOutput:
        """Accept order idempotently and launch background processing (< 10 s)."""
        if order.kind == "change":
            resolved_pid = order.product_id or self.store.get_product_id_for_run(order.run_id)
            if not resolved_pid:
                return SubmitOrderOutput(
                    accepted=False,
                    product_id="",
                    message="product_id is required when kind is 'change'.",
                )
            product_id = resolved_pid
        else:
            client_slug = _slugify(order.client_name or order.run_id)
            product_id = order.product_id or f"{client_slug}-{_slugify(order.run_id)}"

        output, is_new = self.store.create_or_get_order(order, product_id)
        if is_new:
            task = asyncio.create_task(self._run_order_safe(order, product_id))
            self._background_tasks.add(task)
            task.add_done_callback(self._background_tasks.discard)
        return output

    async def _run_order_safe(self, order: SubmitOrderInput, product_id: str) -> None:
        try:
            await self.order_runner(order, product_id, self.store)
        except Exception as exc:  # noqa: BLE001
            import traceback

            traceback.print_exc()
            self.store.update_order_status(
                order.order_id,
                state="failed",
                stage="failed",
                note=f"Order execution failed: {exc}",
                run_id=order.run_id,
            )

    def order_status(self, inp: OrderStatusInput) -> OrderStatusOutput:
        """Return current order state (< 5 s)."""
        status = self.store.get_order_status(inp.order_id)
        if status is None:
            return OrderStatusOutput(
                state="failed",
                stage="lookup",
                note=f"Unknown order_id: {inp.order_id}",
                release=None,
            )
        return status

    async def deliver(self, inp: DeliverInput) -> DeliverOutput:
        """Route a live delivery idempotently on (product_id, request_id)."""
        cached = self.store.get_cached_delivery(inp.product_id, inp.request_id)
        if cached is not None:
            return cached

        lock = await self._get_delivery_lock(inp.product_id, inp.request_id)
        async with lock:
            cached = self.store.get_cached_delivery(inp.product_id, inp.request_id)
            if cached is not None:
                return cached

            started = time.perf_counter()
            world_cfg = self.store.get_world_for_product(inp.product_id)
            if world_cfg and is_timestamp_expired(world_cfg.get("expires_at")):
                result = DeliverOutput(
                    request_id=inp.request_id,
                    status="rejected",
                    served_by_version="unassigned",
                    summary=f"World credentials expired at {world_cfg.get('expires_at')}.",
                )
            else:
                run_id = self.store.get_run_id_for_product(inp.product_id)
                blocked_msg: str | None = None
                if run_id and run_id != "unknown-run":
                    try:
                        guard = RunGuardrails.from_config(
                            self.config,
                            run_id,
                            budget_override_usd=self.store.get_budget_for_product(inp.product_id),
                        )
                        guard.check_can_spend(0.0)
                    except GuardrailError as exc:
                        blocked_msg = str(exc)
                if blocked_msg is not None:
                    result = DeliverOutput(
                        request_id=inp.request_id,
                        status="rejected",
                        served_by_version="unassigned",
                        summary=f"Delivery blocked by guardrail: {blocked_msg}",
                    )
                else:
                    result = await self.delivery_router(inp)
            if len(result.summary) > 2000:
                result = result.model_copy(update={"summary": result.summary[:1997] + "..."})
            elapsed_ms = (time.perf_counter() - started) * 1000.0
            self.store.save_delivery(inp, result, latency_ms=elapsed_ms)
            return result

    async def handle_webhook_event(
        self,
        *,
        product_id: str,
        webhook_id: str,
        event_body: dict[str, Any],
    ) -> DeliverOutput:
        """Translate a world webhook (e.g. approval.decided, refund.settled) into an idempotent delivery."""
        event_type = str(
            event_body.get("type")
            or event_body.get("event")
            or event_body.get("kind")
            or "webhook.event"
        )
        timestamp = str(event_body.get("timestamp") or event_body.get("virtual_now") or "")
        raw_data = event_body.get("data")
        data = dict(raw_data) if isinstance(raw_data, dict) else dict(event_body)

        # Normalize approval.decided webhook payload (`decision|status: approved|rejected` -> `approved: bool`)
        if event_type == "approval.decided" and "approved" not in data:
            raw_dec = data.get("decision") if "decision" in data else data.get("status")
            if raw_dec is not None:
                data["approved"] = str(raw_dec).strip().lower() in {"approved", "approve", "true", "yes"}
        dedup_id = str(event_body.get("id") or data.get("event_id") or webhook_id)
        data.setdefault("event_id", dedup_id)

        return await self.deliver(
            DeliverInput(
                product_id=product_id,
                request_id=f"wh:{dedup_id}",
                kind=event_type,
                virtual_now=timestamp,
                payload=data,
            )
        )

    async def wait_background_tasks(self) -> None:
        """Await any currently running background order tasks (useful in tests/shutdown)."""
        if self._background_tasks:
            await asyncio.gather(*list(self._background_tasks), return_exceptions=True)
