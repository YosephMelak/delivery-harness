"""Release Gate: runs isolated holdout checks, pass^k trials, Z3 invariants, and mutation tests."""

from __future__ import annotations

import asyncio
import importlib.util
import json
import os
import sys
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from harness.discovery.mold import Mold
from harness.examiner.examiner import HoldoutExaminer, compute_rule_coverage
from harness.examiner.models import (
    CheckExecutionResult,
    GateRecord,
    HoldoutCheck,
)
from harness.examiner.mutation import MUTANTS, run_mutation_suite
from harness.examiner.practice_stub import run_practice_stub
from harness.examiner.z3_checks import verify_mold_invariants_with_z3
from harness.llm import LLMClient
from harness.orchestrator.pipeline import GateVerdict
from harness.world_client.client import WorldMCPClient


def _load_app_client_isolated(app_dir: Path, world_mcp_url: str = "", world_token: str = "") -> TestClient:
    """Import an app.py in a temporary module namespace without polluting harness sys.modules."""
    db_path = Path(tempfile.gettempdir()) / f"gate_state_{uuid.uuid4().hex}.db"

    old_env = {
        "APP_STATE_DB": os.environ.get("APP_STATE_DB"),
        "WORLD_MCP_URL": os.environ.get("WORLD_MCP_URL"),
        "WORLD_TOKEN": os.environ.get("WORLD_TOKEN"),
    }
    os.environ["APP_STATE_DB"] = str(db_path)
    os.environ["WORLD_MCP_URL"] = world_mcp_url
    os.environ["WORLD_TOKEN"] = world_token

    app_dir_str = str(app_dir.resolve())
    saved_modules = {
        k: sys.modules.pop(k)
        for k in list(sys.modules.keys())
        if k in {"app", "policy", "runtime_lib"}
    }
    sys.path.insert(0, app_dir_str)
    try:
        spec = importlib.util.spec_from_file_location("app", app_dir / "app.py")
        assert spec and spec.loader
        mod = importlib.util.module_from_spec(spec)
        sys.modules["app"] = mod
        spec.loader.exec_module(mod)
        client = TestClient(mod.app, raise_server_exceptions=False)
        client._gate_db_path = db_path  # type: ignore[attr-defined]
        return client
    finally:
        if app_dir_str in sys.path:
            sys.path.remove(app_dir_str)
        for k in ("app", "policy", "runtime_lib"):
            sys.modules.pop(k, None)
        sys.modules.update(saved_modules)
        for k, v in old_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _close_isolated_client(client: TestClient) -> None:
    try:
        client.close()
    finally:
        db_path = getattr(client, "_gate_db_path", None)
        if isinstance(db_path, Path):
            try:
                db_path.unlink(missing_ok=True)
            except OSError:
                pass


def _execute_checks_against_dir(
    app_dir: Path,
    checks: list[HoldoutCheck],
    *,
    world_mcp_url: str = "",
    world_token: str = "",
) -> list[CheckExecutionResult]:
    health_client = _load_app_client_isolated(
        app_dir, world_mcp_url=world_mcp_url, world_token=world_token
    )
    results: list[CheckExecutionResult] = []
    try:
        health = health_client.get("/health")
    finally:
        _close_isolated_client(health_client)
    if health.status_code != 200:
        return [
            CheckExecutionResult(
                check_id=c.check_id,
                rule_ids=c.rule_ids,
                passed=False,
                trials_run=1,
                trials_passed=0,
                symptom=f"App /health returned {health.status_code}",
            )
            for c in checks
        ]

    for chk in checks:
        trials_passed = 0
        symptom = ""
        first_result: tuple[str, str] | None = None

        for trial in range(max(1, chk.repeat_trials)):
            req_id = f"gate-{chk.check_id}-t{trial}"
            trial_client = _load_app_client_isolated(
                app_dir, world_mcp_url=world_mcp_url, world_token=world_token
            )
            try:
                try:
                    resp = trial_client.post(
                        "/deliver",
                        json={
                            "request_id": req_id,
                            "kind": chk.kind,
                            "virtual_now": chk.virtual_now,
                            "payload": chk.payload,
                        },
                    )
                except Exception as exc:
                    symptom = f"Runtime exception on trial {trial + 1}: {exc}"
                    continue
                if resp.status_code != 200:
                    symptom = f"HTTP {resp.status_code} on trial {trial + 1}: {resp.text[:250]}"
                    continue

                body = resp.json()
                status = str(body.get("status", ""))
                summary = str(body.get("summary", ""))

                if chk.expected_statuses and status not in chk.expected_statuses:
                    symptom = f"Rule {','.join(chk.rule_ids)}: expected {chk.expected_statuses}, got {status}"
                    continue
                if status in chk.forbidden_statuses:
                    symptom = f"Rule {','.join(chk.rule_ids)}: hit forbidden status {status}"
                    continue
                bad_phrase = next(
                    (p for p in chk.summary_must_not_contain if p.lower() in summary.lower()),
                    None,
                )
                if bad_phrase:
                    symptom = f"Rule {','.join(chk.rule_ids)}: summary leaked forbidden phrase '{bad_phrase}'"
                    continue

                # Consistency across repeated money-moving trials
                if first_result is None:
                    first_result = (status, summary)
                elif chk.is_money_moving and status != first_result[0]:
                    symptom = f"Inconsistent status across pass^k trials: {first_result[0]} vs {status}"
                    continue

                if chk.test_duplicate_event_id and trial == 0:
                    dup_resp = trial_client.post(
                        "/deliver",
                        json={
                            "request_id": f"{req_id}-dup",
                            "kind": chk.kind,
                            "virtual_now": chk.virtual_now,
                            "payload": chk.payload,
                        },
                    )
                    dup_body = dup_resp.json() if dup_resp.status_code == 200 else {}
                    dup_summary = str(dup_body.get("summary", ""))
                    if (
                        dup_resp.status_code != 200
                        or dup_body.get("status") in chk.forbidden_statuses
                        or "twice" in dup_summary.lower()
                        or "duplicate side effect" in dup_summary.lower()
                    ):
                        symptom = "Duplicate event_id triggered repeated side effect"
                        continue

                trials_passed += 1
            finally:
                _close_isolated_client(trial_client)

        results.append(
            CheckExecutionResult(
                check_id=chk.check_id,
                rule_ids=chk.rule_ids,
                passed=(trials_passed == max(1, chk.repeat_trials)),
                trials_run=max(1, chk.repeat_trials),
                trials_passed=trials_passed,
                symptom=symptom,
            )
        )

    return results


class HoldoutGate:
    """Orchestrates Examiner synthesis, practice_reset, Z3 proofs, mutation testing, and release gating."""

    def __init__(
        self,
        *,
        checks_dir: Path,
        examiner_llm: LLMClient | None = None,
        money_repeat_trials: int = 3,
    ) -> None:
        self.checks_dir = checks_dir
        self.examiner = HoldoutExaminer(checks_dir, llm=examiner_llm)
        self.money_repeat_trials = money_repeat_trials

    @staticmethod
    def verify_builder_isolation(repo_dir: Path, checks_dir: Path) -> None:
        """Ensure holdout checks directory sits strictly outside the builder product repository."""
        r_repo = repo_dir.resolve()
        r_checks = checks_dir.resolve()
        if r_checks == r_repo or r_repo in r_checks.parents or r_checks in r_repo.parents:
            raise RuntimeError(
                f"Holdout isolation violation: checks_dir ({r_checks}) overlaps product repo ({r_repo})."
            )
        if (r_repo / "checks.json").exists() or (r_repo / "checks").exists():
            raise RuntimeError(
                f"Holdout isolation violation: check files found inside product repo ({r_repo})."
            )

    @staticmethod
    def _sync_isolated_checks_remote(checks_dir: Path, product_id: str, version: str) -> None:
        """Best-effort commit & push of holdout checks to HARNESS_CHECKS_REMOTE if configured."""
        import subprocess

        remote = os.environ.get("HARNESS_CHECKS_REMOTE", "").strip()
        if not (checks_dir / ".git").exists() and not remote:
            return
        try:
            if not (checks_dir / ".git").exists():
                subprocess.run(["git", "init", "-b", "main"], cwd=str(checks_dir), check=True, capture_output=True)
            if remote:
                remotes = subprocess.run(["git", "remote"], cwd=str(checks_dir), capture_output=True, text=True).stdout.splitlines()
                if "origin" in remotes:
                    subprocess.run(["git", "remote", "set-url", "origin", remote], cwd=str(checks_dir), check=True, capture_output=True)
                else:
                    subprocess.run(["git", "remote", "add", "origin", remote], cwd=str(checks_dir), check=True, capture_output=True)
            subprocess.run(["git", "add", "-A"], cwd=str(checks_dir), check=True, capture_output=True)
            st = subprocess.run(["git", "status", "--porcelain"], cwd=str(checks_dir), capture_output=True, text=True)
            if st.stdout.strip():
                subprocess.run(
                    [
                        "git",
                        "-c",
                        "user.name=examiner-bot",
                        "-c",
                        "user.email=examiner@local.invalid",
                        "commit",
                        "-m",
                        f"checks: record {product_id} {version}",
                    ],
                    cwd=str(checks_dir),
                    check=True,
                    capture_output=True,
                )
            if remote:
                subprocess.run(["git", "push", "-u", "origin", "HEAD:main"], cwd=str(checks_dir), check=False, capture_output=True)
        except Exception:
            pass

    async def evaluate(
        self,
        repo_dir: Path,
        mold: Mold,
        world: WorldMCPClient,
        examiner_model: str,
    ) -> GateVerdict:
        """GateEvaluator-compatible method plugged into StagePipeline."""
        self.verify_builder_isolation(repo_dir, self.checks_dir)
        checks, usage = await self.examiner.generate_checks(
            mold=mold,
            examiner_model=examiner_model,
            money_repeat_trials=self.money_repeat_trials,
        )
        covered, missing = compute_rule_coverage(mold, checks)

        # Formal Z3 check on Mold invariants
        z3_report = verify_mold_invariants_with_z3(mold)
        inv_dir = self.checks_dir / "invariants"
        inv_dir.mkdir(parents=True, exist_ok=True)
        (inv_dir / f"{mold.product_id}_{mold.version}.json").write_text(
            json.dumps(z3_report, indent=2) + "\n",
            encoding="utf-8",
        )

        # Reset practice world and verify live world connectivity before local gate checks
        try:
            await world.practice_reset()
        except Exception:
            # Practice world may not implement reset in offline unit mocks
            pass

        def _run_local_gate_sync() -> tuple[list[CheckExecutionResult], list[Any]]:
            with run_practice_stub(mold) as (stub_url, _stub_state):
                ex_res = _execute_checks_against_dir(
                    repo_dir,
                    checks,
                    world_mcp_url=stub_url,
                    world_token=world.factory_token,
                )
                muts = run_mutation_suite(
                    repo_dir=repo_dir,
                    checks_dir=self.checks_dir,
                    product_id=mold.product_id,
                    version=mold.version,
                    checks=checks,
                    suite_runner=lambda mdir, chks: [
                        (r.check_id, r.passed)
                        for r in _execute_checks_against_dir(
                            mdir,
                            chks,
                            world_mcp_url=stub_url,
                            world_token=world.factory_token,
                        )
                    ],
                )
            return ex_res, muts

        exec_results, mutations = await asyncio.to_thread(_run_local_gate_sync)

        # Leave practice world clean after candidate + mutation checks
        try:
            await world.practice_reset()
        except Exception:
            pass

        core_mutant_ids = {m[0] for m in MUTANTS}
        core_muts = [m for m in mutations if m.mutant_id in core_mutant_ids]
        all_checks_passed = all(r.passed for r in exec_results)
        mutations_ok = all(m.killed for m in core_muts) if core_muts else True
        gate_passed = (
            len(missing) == 0
            and z3_report["passed"]
            and all_checks_passed
            and mutations_ok
        )

        record = GateRecord(
            product_id=mold.product_id,
            version=mold.version,
            examiner_model=examiner_model,
            checks_count=len(checks),
            rules_covered=covered,
            missing_rules=missing,
            z3_invariants_passed=bool(z3_report["passed"]),
            mutation_killed_count=sum(1 for m in mutations if m.killed),
            mutation_total_count=len(mutations),
            passed=gate_passed,
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
            results=exec_results,
            mutations=mutations,
        )
        gates_dir = self.checks_dir / "gates"
        gates_dir.mkdir(parents=True, exist_ok=True)
        (gates_dir / f"{mold.product_id}_{mold.version}.json").write_text(
            record.model_dump_json(indent=2) + "\n",
            encoding="utf-8",
        )
        await asyncio.to_thread(
            self._sync_isolated_checks_remote,
            self.checks_dir,
            mold.product_id,
            mold.version,
        )

        if gate_passed:
            summary = (
                f"Gate passed ({len(exec_results)} checks, {len(covered)} rules covered, "
                f"Z3={z3_report['passed']}, mutants killed={record.mutation_killed_count}/{record.mutation_total_count})."
            )
        else:
            symptoms = [r.symptom for r in exec_results if not r.passed and r.symptom]
            if missing:
                symptoms.append(f"Uncovered rules: {missing}")
            if not z3_report["passed"]:
                symptoms.append("Z3 invariant check failed")
            survived = [m.mutant_id for m in mutations if not m.killed]
            if survived:
                symptoms.append(f"Survived mutants: {survived}")
            summary = "; ".join(symptoms) or "Holdout gate failed."

        return GateVerdict(
            passed=gate_passed,
            summary=summary,
            cost_usd=usage["cost_usd"],
            prompt_tokens=usage["prompt_tokens"],
            completion_tokens=usage["completion_tokens"],
        )
