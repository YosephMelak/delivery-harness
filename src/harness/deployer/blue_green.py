"""Zero-downtime Blue-Green deployer and live Traffic Channel forwarder."""

from __future__ import annotations

import asyncio
import os
import re
import socket
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import httpx

from harness.front_door.models import DeliverInput, DeliverOutput
from harness.guardrails import is_timestamp_expired


class DeploymentError(RuntimeError):
    """Raised when starting, health-checking, or routing to a product version fails."""


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


@dataclass
class DeploymentSlot:
    """Represents one running version of a deployed product."""

    product_id: str
    version: str
    commit_sha: str
    port: int
    base_url: str
    process: subprocess.Popen[bytes]
    in_flight: int = 0
    log_path: Path | None = None


class BlueGreenDeployer:
    """Manages product app subprocesses, health checks, atomic switching, and traffic forwarding."""

    def __init__(
        self,
        *,
        workdir: Path,
        health_timeout_seconds: float | None = None,
        drain_timeout_seconds: float | None = None,
        delivery_timeout_seconds: float | None = None,
    ) -> None:
        self.workdir = workdir
        self.health_timeout_seconds = (
            health_timeout_seconds
            if health_timeout_seconds is not None
            else float(os.environ.get("HARNESS_HEALTH_TIMEOUT_SECONDS", "20.0"))
        )
        self.drain_timeout_seconds = (
            drain_timeout_seconds
            if drain_timeout_seconds is not None
            else float(os.environ.get("HARNESS_DRAIN_TIMEOUT_SECONDS", "15.0"))
        )
        self._explicit_delivery_timeout = delivery_timeout_seconds is not None
        self.delivery_timeout_seconds = (
            delivery_timeout_seconds
            if delivery_timeout_seconds is not None
            else float(os.environ.get("HARNESS_DELIVERY_TIMEOUT_SECONDS", "55.0"))
        )
        self._product_delivery_timeouts: dict[str, float] = {}
        self._delivery_metrics: dict[tuple[str, str], dict[str, Any]] = {}
        self._active_slots: dict[str, DeploymentSlot] = {}
        self._draining_slots: list[DeploymentSlot] = []
        self._lock = asyncio.Lock()

    def pop_delivery_metrics(self, product_id: str, request_id: str) -> dict[str, Any]:
        """Return and clear token/cost telemetry captured on a product delivery call."""
        return self._delivery_metrics.pop((product_id, request_id), {})

    def get_active_slot(self, product_id: str) -> DeploymentSlot | None:
        return self._active_slots.get(product_id)

    async def deploy_and_switch(
        self,
        *,
        product_id: str,
        version: str,
        commit_sha: str,
        repo_dir: Path,
        world_mcp_url: str,
        app_token: str,
        delivery_deadline_seconds: float | None = None,
        extra_env: dict[str, str] | None = None,
    ) -> DeploymentSlot:
        """Start the new version beside the old one, verify health, swap atomically, and drain old."""
        if delivery_deadline_seconds is not None and delivery_deadline_seconds > 0:
            bounded = max(5.0, min(delivery_deadline_seconds - 5.0, delivery_deadline_seconds * 0.9))
            if self._explicit_delivery_timeout or os.environ.get("HARNESS_DELIVERY_TIMEOUT_SECONDS"):
                effective_delivery_timeout = min(self.delivery_timeout_seconds, max(5.0, delivery_deadline_seconds - 4.0))
            else:
                effective_delivery_timeout = bounded
        else:
            effective_delivery_timeout = self.delivery_timeout_seconds
        self._product_delivery_timeouts[product_id] = effective_delivery_timeout

        port = _find_free_port()
        base_url = f"http://127.0.0.1:{port}"
        state_db = self.workdir / "state" / f"{product_id}_app.db"
        state_db.parent.mkdir(parents=True, exist_ok=True)

        env = os.environ.copy()
        env["APP_VERSION"] = version
        env["APP_STATE_DB"] = str(state_db.resolve())
        env["WORLD_MCP_URL"] = world_mcp_url
        env["WORLD_TOKEN"] = app_token
        env["PYTHONPATH"] = str(repo_dir.resolve())
        env.setdefault("APP_DELIVERY_TIMEOUT_SECONDS", f"{effective_delivery_timeout:.2f}")
        env.setdefault(
            "APP_WORLD_RETRY_BUDGET_SECONDS",
            f"{max(12.0, min(28.0, effective_delivery_timeout * 0.5)):.2f}",
        )
        env.setdefault(
            "APP_WORLD_TIMEOUT_SECONDS",
            f"{min(15.0, max(8.0, effective_delivery_timeout * 0.22)):.2f}",
        )
        env.setdefault("APP_WORLD_MAX_RETRIES", "4")
        if os.environ.get("SIMHOURS_MODEL_OPENAI_BASE_URL") or os.environ.get("HARNESS_MODEL_OPENAI_BASE_URL"):
            env.setdefault(
                "APP_MODEL_OPENAI_BASE_URL",
                os.environ.get("SIMHOURS_MODEL_OPENAI_BASE_URL")
                or os.environ.get("HARNESS_MODEL_OPENAI_BASE_URL", ""),
            )
        if os.environ.get("SIMHOURS_MODEL_API_KEY") or os.environ.get("HARNESS_MODEL_API_KEY"):
            env.setdefault(
                "APP_MODEL_API_KEY",
                os.environ.get("SIMHOURS_MODEL_API_KEY")
                or os.environ.get("HARNESS_MODEL_API_KEY", ""),
            )
        if os.environ.get("HARNESS_FAST_MODEL") or os.environ.get("HARNESS_DEFAULT_MODEL"):
            env.setdefault(
                "APP_MODEL_NAME",
                os.environ.get("HARNESS_FAST_MODEL")
                or os.environ.get("HARNESS_DEFAULT_MODEL", ""),
            )
        if extra_env:
            env.update(extra_env)

        log_dir = self.workdir / "logs"
        log_dir.mkdir(parents=True, exist_ok=True)
        safe_pid = re.sub(r"[^A-Za-z0-9_.-]+", "_", product_id)
        safe_ver = re.sub(r"[^A-Za-z0-9_.-]+", "_", version)
        log_path = log_dir / f"{safe_pid}_{safe_ver}_{port}.log"
        log_fh = log_path.open("ab")
        try:
            proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "uvicorn",
                    "app:app",
                    "--host",
                    "127.0.0.1",
                    "--port",
                    str(port),
                    "--log-level",
                    "warning",
                ],
                cwd=str(repo_dir),
                env=env,
                stdout=log_fh,
                stderr=subprocess.STDOUT,
            )
        finally:
            log_fh.close()

        new_slot = DeploymentSlot(
            product_id=product_id,
            version=version,
            commit_sha=commit_sha,
            port=port,
            base_url=base_url,
            process=proc,
            log_path=log_path,
        )

        try:
            await self._wait_for_healthy(new_slot)
        except Exception:
            self._terminate_slot(new_slot)
            raise

        old_slot: DeploymentSlot | None = None
        async with self._lock:
            old_slot = self._active_slots.get(product_id)
            self._active_slots[product_id] = new_slot
            if old_slot is not None:
                self._draining_slots.append(old_slot)

        if old_slot is not None:
            drain_task = asyncio.create_task(self._drain_and_stop(old_slot))
            # Don't block caller if in-flight requests are finishing; clean up smoothly
            drain_task.add_done_callback(lambda _: None)

        return new_slot

    async def _wait_for_healthy(self, slot: DeploymentSlot) -> None:
        deadline = time.monotonic() + self.health_timeout_seconds
        last_err = ""
        while time.monotonic() < deadline:
            if slot.process.poll() is not None:
                stderr = ""
                if slot.log_path and slot.log_path.is_file():
                    raw = slot.log_path.read_bytes()
                    stderr = raw[-4096:].decode("utf-8", errors="replace")
                elif slot.process.stderr:
                    stderr = slot.process.stderr.read().decode("utf-8", errors="replace")
                raise DeploymentError(
                    f"Product {slot.product_id} {slot.version} exited during startup: {stderr}"
                )
            try:
                async with httpx.AsyncClient(timeout=2.0, trust_env=False) as client:
                    resp = await client.get(f"{slot.base_url}/health")
                if resp.status_code == 200:
                    data = resp.json()
                    if data.get("status") == "ok" and data.get("version") == slot.version:
                        return
                last_err = f"HTTP {resp.status_code}: {resp.text}"
            except Exception as exc:  # noqa: BLE001
                last_err = str(exc)
            await asyncio.sleep(0.1)

        raise DeploymentError(
            f"Health check timed out for {slot.product_id} {slot.version}: {last_err}"
        )

    async def _drain_and_stop(self, old_slot: DeploymentSlot) -> None:
        deadline = time.monotonic() + self.drain_timeout_seconds
        while old_slot.in_flight > 0 and time.monotonic() < deadline:
            await asyncio.sleep(0.05)
        self._terminate_slot(old_slot)
        async with self._lock:
            if old_slot in self._draining_slots:
                self._draining_slots.remove(old_slot)

    @staticmethod
    def _terminate_slot(slot: DeploymentSlot) -> None:
        if slot.process.poll() is None:
            slot.process.terminate()
            try:
                slot.process.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                slot.process.kill()
                slot.process.wait(timeout=2.0)

    async def route_delivery(self, delivery: DeliverInput) -> DeliverOutput:
        """Forward a deliver call to the active live version, preserving in-flight slots."""
        async with self._lock:
            slot = self._active_slots.get(delivery.product_id)
            if slot is None:
                return DeliverOutput(
                    request_id=delivery.request_id,
                    status="rejected",
                    served_by_version="unassigned",
                    summary=f"No live deployment active for product_id={delivery.product_id}.",
                )
            slot.in_flight += 1

        timeout = self._product_delivery_timeouts.get(
            delivery.product_id, self.delivery_timeout_seconds
        )
        try:
            async with httpx.AsyncClient(
                timeout=timeout, trust_env=False
            ) as client:
                resp = await client.post(
                    f"{slot.base_url}/deliver",
                    json={
                        "request_id": delivery.request_id,
                        "kind": delivery.kind,
                        "virtual_now": delivery.virtual_now,
                        "payload": delivery.payload,
                    },
                )
            resp.raise_for_status()
            data: dict[str, Any] = resp.json()
            usage = data.get("usage")
            if isinstance(usage, dict):
                self._delivery_metrics[(delivery.product_id, delivery.request_id)] = usage
            return DeliverOutput(
                request_id=delivery.request_id,
                status=data.get("status", "handled"),
                served_by_version=str(data.get("served_by_version") or slot.version),
                summary=str(data.get("summary") or ""),
            )
        except Exception as exc:  # noqa: BLE001
            return DeliverOutput(
                request_id=delivery.request_id,
                status="rejected",
                served_by_version=slot.version,
                summary=f"Delivery error on {slot.version}: {type(exc).__name__}: {exc}",
            )
        finally:
            async with self._lock:
                slot.in_flight = max(0, slot.in_flight - 1)

    async def recover_live_slots(self, store: Any) -> int:
        """Re-spawn active live product subprocesses persisted in FrontDoorStore on restart."""
        if not hasattr(store, "list_live_deployments"):
            return 0
        recovered = 0
        for rec in store.list_live_deployments():
            pid = str(rec.get("product_id") or "")
            if not pid or pid in self._active_slots:
                continue
            world = rec.get("world") or {}
            if is_timestamp_expired(world.get("expires_at")):
                continue
            mcp_url = str(world.get("mcp_url") or "")
            app_token = str(world.get("app_token") or "")
            repo_dir = self.workdir / "products" / pid
            if not mcp_url or not app_token or not (repo_dir / "app.py").is_file():
                continue
            version = str(rec.get("release") or "v1")
            if version.startswith("{"):
                try:
                    import json as _json
                    parsed = _json.loads(version)
                    version = str(parsed.get("version") or "v1")
                except Exception:
                    version = "v1"
            try:
                await self.deploy_and_switch(
                    product_id=pid,
                    version=version,
                    commit_sha="recovered",
                    repo_dir=repo_dir,
                    world_mcp_url=mcp_url,
                    app_token=app_token,
                )
                recovered += 1
            except Exception as exc:  # noqa: BLE001
                print(f"[DEPLOY] Failed to recover live slot for {pid}: {exc!r}", flush=True)
        return recovered

    async def shutdown_all(self) -> None:
        """Stop all active and draining product subprocesses cleanly."""
        async with self._lock:
            slots = list(self._active_slots.values()) + list(self._draining_slots)
            self._active_slots.clear()
            self._draining_slots.clear()
        for slot in slots:
            self._terminate_slot(slot)
