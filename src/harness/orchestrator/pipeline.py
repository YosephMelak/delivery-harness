"""End-to-end staged build pipeline: analyse -> plan -> implement -> evaluate."""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Awaitable, Callable

from harness.config import HarnessConfig, ModelEndpointConfig
from harness.discovery.engine import DiscoveryEngine
from harness.discovery.mold import Mold, load_mold, write_mold_files
from harness.front_door.models import SubmitOrderInput
from harness.front_door.store import FrontDoorStore
from harness.git_identity import HarnessGitManager
from harness.guardrails import RunGuardrails
from harness.llm import GatewayLLMClient, LLMClient
from harness.orchestrator.app_generator import ProductAppGenerator
from harness.orchestrator.router import StageRouter
from harness.telemetry.ledger import LedgerStore, StageLedgerEntry
from harness.world_client.client import WorldMCPClient


@dataclass(frozen=True)
class GateVerdict:
    """Result returned by the Phase 5 release gate evaluator."""

    passed: bool
    summary: str
    cost_usd: float = 0.0
    prompt_tokens: int = 0
    completion_tokens: int = 0


GateEvaluator = Callable[[Path, Mold, WorldMCPClient, str], Awaitable[GateVerdict]]


async def _default_gate_evaluator(
    repo_dir: Path, mold: Mold, world: WorldMCPClient, model: str
) -> GateVerdict:
    """Fallback evaluator running product-local tests until Phase 5 Examiner attaches."""
    gen = ProductAppGenerator()
    ok, output = gen.run_local_unit_tests(repo_dir)
    return GateVerdict(
        passed=ok,
        summary="Local tests passed." if ok else f"Local tests failed: {output}",
    )


@dataclass(frozen=True)
class PipelineResult:
    product_id: str
    version: str
    repo_dir: Path
    repo_url: str
    commit_sha: str
    issue_number: int
    delivery_deadline_seconds: float | None = None


class StagePipeline:
    """Orchestrates discovery, planning, implementation, gate evaluation, and git/ledger logging."""

    def __init__(
        self,
        *,
        config: HarnessConfig,
        git_manager: HarnessGitManager,
        ledger: LedgerStore,
        router: StageRouter,
        conversations_dir: Path,
        gate_evaluator: GateEvaluator | None = None,
        llm_factory: Callable[[ModelEndpointConfig, RunGuardrails], LLMClient] | None = None,
        max_repair_attempts: int = 2,
        push_remote: bool = False,
    ) -> None:
        self.config = config
        self.git_manager = git_manager
        self.ledger = ledger
        self.router = router
        self.conversations_dir = conversations_dir
        self.gate_evaluator = gate_evaluator or _default_gate_evaluator
        self.llm_factory = llm_factory
        self.max_repair_attempts = max_repair_attempts
        self.push_remote = push_remote

    def _build_llm(
        self, order: SubmitOrderInput, guardrails: RunGuardrails
    ) -> LLMClient | None:
        endpoint = self.config.resolve_model_gateway(order.model_gateway)
        if self.llm_factory is not None:
            return self.llm_factory(endpoint, guardrails)
        if endpoint.openai_base_url or endpoint.anthropic_base_url:
            return GatewayLLMClient(endpoint, guardrails)
        return None

    def _resolve_next_version(self, repo_dir: Path, kind: str) -> tuple[str, Mold | None]:
        mold_file = repo_dir / "MOLD.yaml"
        if kind == "change" and mold_file.is_file():
            prev = load_mold(repo_dir)
            if prev.version.startswith("v") and prev.version[1:].isdigit():
                return f"v{int(prev.version[1:]) + 1}", prev
            return "v2", prev
        return "v1", None

    async def execute_order(
        self,
        order: SubmitOrderInput,
        product_id: str,
        store: FrontDoorStore | None = None,
    ) -> PipelineResult:
        """Execute analyse -> plan -> implement -> evaluate for an order."""
        guardrails = RunGuardrails.from_config(self.config, order.run_id)
        guardrails.enforce_test_mode()
        guardrails.check_kill_switch()

        llm = self._build_llm(order, guardrails)
        endpoint = self.config.resolve_model_gateway(order.model_gateway)

        def _concrete_model(route_model: str) -> str:
            if route_model in {"default-reasoning", "default-fast"}:
                return endpoint.default_model
            return route_model
        world = WorldMCPClient(
            mcp_url=order.world.mcp_url,
            factory_token=order.world.factory_token,
            app_token=order.world.app_token,
            conversations_dir=self.conversations_dir,
            order_id=order.order_id,
            run_id=order.run_id,
            product_id=product_id,
            expires_at=order.world.expires_at,
        )
        # Verify world.view() responds before creating external GitHub repos/issues
        await world.view(token_mode="factory")

        repo_dir = self.config.workdir / "products" / product_id
        repo_url = await asyncio.to_thread(self.git_manager.init_product_repo, repo_dir, product_id)
        version, previous_mold = self._resolve_next_version(repo_dir, order.kind)

        issue = await asyncio.to_thread(
            self.git_manager.create_issue,
            repo_dir=repo_dir,
            product_id=product_id,
            title=f"{order.kind}: {product_id} {version}",
            body=order.request_text,
            run_id=order.run_id,
            order_id=order.order_id,
        )
        issue_ref = f"#{issue.number}"

        # Stage 1: analyse (Discovery + Mold)
        if store:
            store.update_order_status(
                order.order_id,
                "discovering",
                "analyse",
                "Interviewing client personas",
                run_id=order.run_id,
            )
        t0 = time.perf_counter()
        print(f"[PIPELINE] analyse start order={order.order_id} product={product_id}", flush=True)
        analyse_route = self.router.route_for("analyse")
        analyse_model = _concrete_model(analyse_route.model)
        discovery = DiscoveryEngine(llm=llm)
        mold = await discovery.discover_and_build_mold(
            world=world,
            product_id=product_id,
            version=version,
            order_id=order.order_id,
            run_id=order.run_id,
            client_name=order.client_name or product_id,
            request_text=order.request_text,
            virtual_now=order.virtual_now,
            previous_mold=previous_mold,
            model=analyse_model,
        )
        print(f"[PIPELINE] analyse done ({time.perf_counter() - t0:.1f}s) rules={len(mold.rules)}", flush=True)
        write_mold_files(mold, repo_dir)
        harness_molds = self.conversations_dir.parent / "molds" / product_id
        write_mold_files(mold, harness_molds)
        write_mold_files(mold, harness_molds / "versions" / version)
        analyse_commit = await asyncio.to_thread(
            self.git_manager.commit_changes,
            repo_dir,
            f"feat(mold): synthesize {version} mold",
            issue.number,
            order.run_id,
            order.order_id,
            push=False,
        )
        self.ledger.append_stage(
            StageLedgerEntry.create(
                run_id=order.run_id,
                order_id=order.order_id,
                product=product_id,
                version=version,
                stage="analyse",
                harness=analyse_route.harness,
                model=analyse_model,
                prompt_tokens=discovery.last_usage["prompt_tokens"],
                completion_tokens=discovery.last_usage["completion_tokens"],
                cost=discovery.last_usage["cost_usd"],
                time_seconds=time.perf_counter() - t0,
                outcome="passed",
                commit=analyse_commit.commit_sha,
                issue=issue_ref,
                routing_policy=self.router.policy_name,
            )
        )

        # Stage 2: plan
        if store:
            store.update_order_status(
                order.order_id,
                "building",
                "plan",
                "Designing deterministic core",
                run_id=order.run_id,
            )
        t1 = time.perf_counter()
        plan_route = self.router.route_for("plan")
        plan_model = _concrete_model(plan_route.model)
        generator = ProductAppGenerator(llm=llm)
        plan_path, plan_usage = await generator.generate_plan(
            mold=mold, repo_dir=repo_dir, model=plan_model
        )
        plan_text = plan_path.read_text(encoding="utf-8")
        plan_commit = await asyncio.to_thread(
            self.git_manager.commit_changes,
            repo_dir,
            f"docs(plan): design {version} deterministic core",
            issue.number,
            order.run_id,
            order.order_id,
            push=False,
        )
        self.ledger.append_stage(
            StageLedgerEntry.create(
                run_id=order.run_id,
                order_id=order.order_id,
                product=product_id,
                version=version,
                stage="plan",
                harness=plan_route.harness,
                model=plan_model,
                prompt_tokens=plan_usage["prompt_tokens"],
                completion_tokens=plan_usage["completion_tokens"],
                cost=plan_usage["cost_usd"],
                time_seconds=time.perf_counter() - t1,
                outcome="passed",
                commit=plan_commit.commit_sha,
                issue=issue_ref,
                routing_policy=self.router.policy_name,
            )
        )

        # Stage 3 & 4: implement <-> evaluate loop
        repair_feedback = ""
        final_commit = plan_commit
        for attempt in range(self.max_repair_attempts + 1):
            guardrails.check_kill_switch()
            if store:
                store.update_order_status(
                    order.order_id,
                    "building",
                    "implement",
                    f"Implementing {version} (attempt {attempt + 1})",
                    run_id=order.run_id,
                )
            t2 = time.perf_counter()
            impl_route = self.router.route_for("implement")
            impl_model = _concrete_model(impl_route.model)
            print(f"[PIPELINE] implement start attempt={attempt + 1} model={impl_model}", flush=True)
            try:
                impl_usage = await generator.generate_implementation(
                    mold=mold,
                    plan_text=plan_text,
                    repo_dir=repo_dir,
                    model=impl_model,
                    repair_feedback=repair_feedback,
                )
            except Exception:
                self.ledger.append_stage(
                    StageLedgerEntry.create(
                        run_id=order.run_id,
                        order_id=order.order_id,
                        product=product_id,
                        version=version,
                        stage="implement",
                        harness=impl_route.harness,
                        model=impl_model,
                        prompt_tokens=0,
                        completion_tokens=0,
                        cost=0.0,
                        time_seconds=time.perf_counter() - t2,
                        outcome="failed",
                        commit=final_commit.commit_sha,
                        issue=issue_ref,
                        routing_policy=self.router.policy_name,
                    )
                )
                raise
            print(f"[PIPELINE] implement done ({time.perf_counter() - t2:.1f}s)", flush=True)
            final_commit = await asyncio.to_thread(
                self.git_manager.commit_changes,
                repo_dir,
                f"feat(app): implement {version} (attempt {attempt + 1})",
                issue.number,
                order.run_id,
                order.order_id,
                push=False,
            )
            self.ledger.append_stage(
                StageLedgerEntry.create(
                    run_id=order.run_id,
                    order_id=order.order_id,
                    product=product_id,
                    version=version,
                    stage="implement",
                    harness=impl_route.harness,
                    model=impl_model,
                    prompt_tokens=impl_usage["prompt_tokens"],
                    completion_tokens=impl_usage["completion_tokens"],
                    cost=impl_usage["cost_usd"],
                    time_seconds=time.perf_counter() - t2,
                    outcome="passed",
                    commit=final_commit.commit_sha,
                    issue=issue_ref,
                    routing_policy=self.router.policy_name,
                )
            )

            if store:
                store.update_order_status(
                    order.order_id,
                    "testing",
                    "evaluate",
                    f"Running release gate for {version}",
                    run_id=order.run_id,
                )
            t3 = time.perf_counter()
            eval_route = self.router.route_for("evaluate")
            eval_model = _concrete_model(eval_route.model)
            print(f"[PIPELINE] gate start model={eval_model}", flush=True)
            verdict = await self.gate_evaluator(repo_dir, mold, world, eval_model)
            print(f"[PIPELINE] gate done passed={verdict.passed} ({time.perf_counter() - t3:.1f}s): {verdict.summary}", flush=True)
            self.ledger.append_stage(
                StageLedgerEntry.create(
                    run_id=order.run_id,
                    order_id=order.order_id,
                    product=product_id,
                    version=version,
                    stage="evaluate",
                    harness=eval_route.harness,
                    model=eval_model,
                    prompt_tokens=verdict.prompt_tokens,
                    completion_tokens=verdict.completion_tokens,
                    cost=verdict.cost_usd,
                    time_seconds=time.perf_counter() - t3,
                    outcome="passed" if verdict.passed else "failed",
                    commit=final_commit.commit_sha,
                    issue=issue_ref,
                    routing_policy=self.router.policy_name,
                )
            )
            if verdict.passed:
                break
            repair_feedback = verdict.summary
        else:
            raise RuntimeError(
                f"Release gate failed after {self.max_repair_attempts + 1} attempts: {repair_feedback}"
            )

        if self.push_remote:
            try:
                await asyncio.to_thread(self.git_manager.push_branch, repo_dir)
            except Exception as push_exc:  # noqa: BLE001
                if repo_url.startswith(("http://", "https://")):
                    print(
                        f"[PIPELINE] WARN remote push failed (continuing deploy/release): {type(push_exc).__name__}",
                        flush=True,
                    )
                else:
                    raise

        self.ledger.record_release(
            product=product_id,
            version=version,
            commit=final_commit.commit_sha,
            timestamp_utc=final_commit.timestamp_utc,
            run_id=order.run_id,
        )

        return PipelineResult(
            product_id=product_id,
            version=version,
            repo_dir=repo_dir,
            repo_url=repo_url,
            commit_sha=final_commit.commit_sha,
            issue_number=issue.number,
            delivery_deadline_seconds=mold.delivery_deadline_seconds,
        )
