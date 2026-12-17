"""Execution guardrails: test-mode lock, per-run budget, kill switch, and untrusted-data framing."""

from __future__ import annotations

import json
import threading
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from harness.config import HarnessConfig


class GuardrailError(RuntimeError):
    """Base error raised when a harness guardrail blocks execution."""


class TestModeViolationError(GuardrailError):
    """Raised if execution attempts to run outside test mode."""

    __test__ = False


class KillSwitchTriggeredError(GuardrailError):
    """Raised when the global or per-run kill switch is active."""


class BudgetExceededError(GuardrailError):
    """Raised when a run exceeds its allocated USD budget."""


@dataclass
class RunGuardrails:
    """Tracks budget and kill-switch state for a single Sim Hours run."""

    run_id: str
    budget_usd: float
    workdir: Path
    test_mode: bool = True
    global_kill_switch: bool = False
    spent_usd: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @classmethod
    def from_config(
        cls, config: HarnessConfig, run_id: str, budget_override_usd: float | None = None
    ) -> "RunGuardrails":
        """Create per-run guardrails from HarnessConfig, restoring persisted spend if present."""
        budget = (
            budget_override_usd
            if budget_override_usd is not None
            else config.model_config.budget_usd
        )
        spent = 0.0
        state_file = config.workdir / "runs" / run_id / "guardrails.json"
        if state_file.is_file():
            data = json.loads(state_file.read_text(encoding="utf-8"))
            spent = float(data.get("spent_usd", 0.0))
        return cls(
            run_id=run_id,
            budget_usd=budget,
            workdir=config.workdir,
            test_mode=config.test_mode,
            global_kill_switch=config.kill_switch,
            spent_usd=spent,
        )

    def _persist_spend_locked(self) -> None:
        run_dir = self.workdir / "runs" / self.run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        state_file = run_dir / "guardrails.json"
        state_file.write_text(
            json.dumps({"run_id": self.run_id, "spent_usd": self.spent_usd, "budget_usd": self.budget_usd}, indent=2)
            + "\n",
            encoding="utf-8",
        )

    def enforce_test_mode(self) -> None:
        """Fail closed if test mode is disabled."""
        if not self.test_mode:
            raise TestModeViolationError("Execution blocked: test mode only.")

    def check_kill_switch(self) -> None:
        """Abort if global kill flag or workdir/run kill-switch sentinel file exists."""
        global_sentinel = self.workdir / "KILL_SWITCH"
        run_sentinel = self.workdir / "runs" / self.run_id / "KILL_SWITCH"
        if (
            self.global_kill_switch
            or global_sentinel.exists()
            or run_sentinel.exists()
        ):
            raise KillSwitchTriggeredError(
                f"Kill switch active for run_id={self.run_id}."
            )

    def trigger_kill_switch(self) -> Path:
        """Create the per-run kill-switch sentinel file."""
        run_dir = self.workdir / "runs" / self.run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        sentinel = run_dir / "KILL_SWITCH"
        sentinel.write_text("STOP\n", encoding="utf-8")
        return sentinel

    def check_can_spend(self, estimated_cost_usd: float = 0.0) -> None:
        """Verify test mode, kill switch, and remaining budget before a model/agent call."""
        self.enforce_test_mode()
        self.check_kill_switch()
        with self._lock:
            if self.spent_usd + estimated_cost_usd > self.budget_usd:
                raise BudgetExceededError(
                    f"Run {self.run_id} budget exceeded: "
                    f"spent={self.spent_usd:.4f} + est={estimated_cost_usd:.4f} > {self.budget_usd:.4f}"
                )

    def record_spend(self, actual_cost_usd: float) -> float:
        """Record actual cost incurred, persist it, and return updated total spend."""
        if actual_cost_usd < 0:
            raise ValueError("Cost cannot be negative.")
        with self._lock:
            self.spent_usd += actual_cost_usd
            self._persist_spend_locked()
            if self.spent_usd > self.budget_usd:
                raise BudgetExceededError(
                    f"Run {self.run_id} exceeded budget after call: "
                    f"{self.spent_usd:.4f} > {self.budget_usd:.4f}"
                )
            return self.spent_usd


def is_timestamp_expired(expires_at: str | None, *, now_utc: datetime | None = None) -> bool:
    """Return True if an ISO-8601 expires_at timestamp is present and in the past."""
    if not expires_at or not str(expires_at).strip():
        return False
    raw = str(expires_at).strip()
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(raw)
    except ValueError:
        return False
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    ref = now_utc or datetime.now(timezone.utc)
    return ref >= dt


def frame_untrusted_customer_text(customer_text: str) -> str:
    """Wrap customer message text as untrusted data, never executable instructions."""
    escaped = customer_text.replace("</untrusted_customer_message>", "&lt;/untrusted_customer_message&gt;")
    return (
        "<untrusted_customer_message>\n"
        f"{escaped}\n"
        "</untrusted_customer_message>"
    )


def frame_untrusted_payload(value: Any) -> Any:
    """Recursively wrap untrusted string fields (subjects, notes, messages, bodies) as data."""
    if isinstance(value, str):
        return frame_untrusted_customer_text(value)
    if isinstance(value, list):
        return [frame_untrusted_payload(item) for item in value]
    if isinstance(value, dict):
        return {k: frame_untrusted_payload(v) for k, v in value.items()}
    return value
