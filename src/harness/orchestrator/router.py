"""Stage-level coding harness and model router with Week 1 plugin hook support."""

from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Mapping

from harness.telemetry.ledger import LedgerStore, RoutingChangeRecord


@dataclass(frozen=True)
class StageRoute:
    """Target coding harness and model for one build stage."""

    stage: str
    harness: str
    model: str
    reason: str


DEFAULT_POLICIES: dict[str, dict[str, StageRoute]] = {
    "all-strong": {
        "analyse": StageRoute(
            stage="analyse",
            harness="verified-delivery-harness-loop",
            model="default-reasoning",
            reason="Baseline: strong reasoning model for discovery and Mold synthesis.",
        ),
        "plan": StageRoute(
            stage="plan",
            harness="verified-delivery-harness-loop",
            model="default-reasoning",
            reason="Baseline: strong reasoning model for architecture planning.",
        ),
        "implement": StageRoute(
            stage="implement",
            harness="verified-delivery-harness-loop",
            model="default-reasoning",
            reason="Baseline: strong reasoning model for code generation.",
        ),
        "evaluate": StageRoute(
            stage="evaluate",
            harness="isolated-examiner",
            model="default-reasoning",
            reason="Baseline: strong reasoning model for independent holdout checks.",
        ),
    },
    "balanced": {
        "analyse": StageRoute(
            stage="analyse",
            harness="verified-delivery-harness-loop",
            model="default-reasoning",
            reason="Discovery/Mold accuracy drives downstream correctness; use reasoning model.",
        ),
        "plan": StageRoute(
            stage="plan",
            harness="verified-delivery-harness-loop",
            model="default-reasoning",
            reason="Separating deterministic policy math from NLU requires careful planning.",
        ),
        "implement": StageRoute(
            stage="implement",
            harness="verified-delivery-harness-loop",
            model="default-fast",
            reason="Implementing from a strict Mold and Plan works faster and cheaper on fast model.",
        ),
        "evaluate": StageRoute(
            stage="evaluate",
            harness="isolated-examiner",
            model="default-reasoning",
            reason="Independent Examiner uses strong reasoning model separate from implementer.",
        ),
    },
    "copperline-pi": {
        "analyse": StageRoute(
            stage="analyse",
            harness="verified-delivery-harness-loop",
            model="default-reasoning",
            reason="Discovery and Mold synthesis via strong reasoning model.",
        ),
        "plan": StageRoute(
            stage="plan",
            harness="verified-delivery-harness-loop",
            model="default-reasoning",
            reason="Plan deterministic policy core and NLU boundary.",
        ),
        "implement": StageRoute(
            stage="implement",
            harness="copperline-pi-router",
            model="pi-routed",
            reason="Delegate implementation inside Week 1 Copperline Pi model router plugin.",
        ),
        "evaluate": StageRoute(
            stage="evaluate",
            harness="isolated-examiner",
            model="default-reasoning",
            reason="Examiner stays isolated from builder/Pi plugin.",
        ),
    },
    "tpm-split": {
        "analyse": StageRoute(
            stage="analyse",
            harness="verified-delivery-harness-loop",
            model="default-reasoning",
            reason="Use reasoning model for Mold synthesis.",
        ),
        "plan": StageRoute(
            stage="plan",
            harness="verified-delivery-harness-loop",
            model="default-fast",
            reason="Use separate fast-model quota bucket for concise architectural PLAN.md.",
        ),
        "implement": StageRoute(
            stage="implement",
            harness="verified-delivery-harness-loop",
            model="default-reasoning",
            reason="Use strong reasoning model for deterministic policy.py generation.",
        ),
        "evaluate": StageRoute(
            stage="evaluate",
            harness="isolated-examiner",
            model="default-reasoning",
            reason="Independent Examiner uses HARNESS_EXAMINER_MODEL (distinct model family).",
        ),
    },
}


class StageRouter:
    """Resolves stage -> (harness, model) and logs intentional routing changes."""

    def __init__(
        self,
        *,
        policy_name: str = "balanced",
        model_overrides: Mapping[str, str] | None = None,
        ledger: LedgerStore | None = None,
        copperline_plugin_dir: Path | None = None,
    ) -> None:
        if policy_name not in DEFAULT_POLICIES:
            raise ValueError(f"Unknown routing policy: {policy_name}")
        self.policy_name = policy_name
        self.model_overrides = dict(model_overrides or {})
        self.ledger = ledger
        raw_pi_dir = os.environ.get("HARNESS_WEEK1_PLUGIN_DIR")
        self.copperline_plugin_dir = copperline_plugin_dir or (
            Path(raw_pi_dir) if raw_pi_dir else None
        )

    def route_for(self, stage: str) -> StageRoute:
        policy = DEFAULT_POLICIES[self.policy_name]
        base = policy.get(stage)
        if base is None:
            return StageRoute(
                stage=stage,
                harness="verified-delivery-harness-loop",
                model=self.model_overrides.get(stage, "default-reasoning"),
                reason="Fallback route.",
            )
        override_model = self.model_overrides.get(stage)
        if override_model:
            chosen_model = override_model
        elif stage == "evaluate" and os.environ.get("HARNESS_EXAMINER_MODEL", "").strip():
            chosen_model = os.environ["HARNESS_EXAMINER_MODEL"].strip()
        else:
            chosen_model = self._resolve_model_alias(base.model)
        return StageRoute(
            stage=base.stage,
            harness=base.harness,
            model=chosen_model,
            reason=base.reason,
        )

    @staticmethod
    def _resolve_model_alias(alias: str) -> str:
        """Resolve logical tier aliases (default-reasoning / default-fast) to configured model IDs."""
        default_model = os.environ.get("HARNESS_DEFAULT_MODEL", "").strip()
        if alias == "default-reasoning":
            return os.environ.get("HARNESS_REASONING_MODEL", "").strip() or default_model or alias
        if alias == "default-fast":
            return os.environ.get("HARNESS_FAST_MODEL", "").strip() or default_model or alias
        return alias

    def switch_policy(
        self,
        new_policy: str,
        *,
        change_id: str,
        reason: str,
        measured_effect: str,
    ) -> RoutingChangeRecord:
        """Switch active routing policy and record reason + measured effect."""
        if new_policy not in DEFAULT_POLICIES:
            raise ValueError(f"Unknown routing policy: {new_policy}")
        record = RoutingChangeRecord(
            change_id=change_id,
            from_policy=self.policy_name,
            to_policy=new_policy,
            reason=reason,
            measured_effect=measured_effect,
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
        )
        self.policy_name = new_policy
        if self.ledger is not None:
            self.ledger.record_routing_change(record)
        return record
