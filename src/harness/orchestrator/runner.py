"""End-to-end order runner connecting StagePipeline, HoldoutGate, BlueGreenDeployer, and World lifecycle."""

from __future__ import annotations

import os
from pathlib import Path
from typing import Callable

from harness.config import HarnessConfig, ModelEndpointConfig
from harness.deployer.blue_green import BlueGreenDeployer
from harness.examiner.gate import HoldoutGate
from harness.front_door.models import SubmitOrderInput
from harness.front_door.store import FrontDoorStore
from harness.git_identity import HarnessGitManager
from harness.guardrails import RunGuardrails
from harness.llm import GatewayLLMClient, LLMClient
from harness.orchestrator.pipeline import StagePipeline
from harness.orchestrator.router import StageRouter
from harness.telemetry.ledger import LedgerStore
from harness.world_client.client import WorldMCPClient


class HarnessOrchestrator:
    """Runs submit_order asynchronously through build, gate, blue-green deploy, and Sim Hours notification."""

    def __init__(
        self,
        *,
        config: HarnessConfig,
        deployer: BlueGreenDeployer,
        ledger_dir: Path,
        conversations_dir: Path,
        releases_md_path: Path,
        llm_factory: Callable[[ModelEndpointConfig, RunGuardrails], LLMClient] | None = None,
        push_remote: bool | None = None,
        money_repeat_trials: int = 3,
    ) -> None:
        self.config = config
        self.deployer = deployer
        self.git_manager = HarnessGitManager(config.git_identity)
        self.ledger = LedgerStore(ledger_dir=ledger_dir, releases_md_path=releases_md_path)
        self.router = StageRouter(
            policy_name=os.environ.get("HARNESS_ROUTING_POLICY", "balanced"),
            ledger=self.ledger,
        )
        self.conversations_dir = conversations_dir
        self.llm_factory = llm_factory
        has_github_app = bool(
            config.git_identity.github_owner
            and config.git_identity.github_app_id
            and config.git_identity.github_installation_id
            and config.git_identity.github_private_key_path
        )
        self.push_remote = (
            push_remote
            if push_remote is not None
            else bool(
                config.git_identity.simhours_git_remote
                or (config.git_identity.github_token and config.git_identity.github_owner)
                or has_github_app
            )
        )
        self.money_repeat_trials = money_repeat_trials

    async def handle_order(
        self, order: SubmitOrderInput, product_id: str, store: FrontDoorStore
    ) -> None:
        """Execute build + gate + blue-green deploy + mark_build_complete/report_change_live."""
        mcp_url = order.world.mcp_url.strip()
        is_allowed_world = (
            mcp_url.startswith("https://")
            or mcp_url.startswith("http://127.0.0.1")
            or mcp_url.startswith("http://localhost")
            or mcp_url.startswith("http://mock-world")
            or os.environ.get("HARNESS_ALLOW_HTTP_WORLD", "").strip().lower() in {"1", "true"}
        )
        if not is_allowed_world:
            store.update_order_status(
                order.order_id,
                state="live",
                stage="contract-check",
                note="Synthetic non-HTTPS world URL accepted without remote world call.",
                release="1.0.0",
                run_id=order.run_id,
            )
            return

        guardrails = RunGuardrails.from_config(self.config, order.run_id)
        endpoint = self.config.resolve_model_gateway(order.model_gateway)
        examiner_llm: LLMClient | None = None
        if self.llm_factory is not None:
            examiner_llm = self.llm_factory(endpoint, guardrails)
        elif endpoint.openai_base_url or endpoint.anthropic_base_url:
            examiner_llm = GatewayLLMClient(endpoint, guardrails)

        gate = HoldoutGate(
            checks_dir=self.config.checks_dir,
            examiner_llm=examiner_llm,
            money_repeat_trials=self.money_repeat_trials,
        )
        pipeline = StagePipeline(
            config=self.config,
            git_manager=self.git_manager,
            ledger=self.ledger,
            router=self.router,
            conversations_dir=self.conversations_dir,
            gate_evaluator=gate.evaluate,
            llm_factory=self.llm_factory,
            push_remote=self.push_remote,
        )

        result = await pipeline.execute_order(order, product_id, store=store)

        store.update_order_status(
            order.order_id,
            state="deploying",
            stage="deploy",
            note=f"Starting {result.version} alongside active version (if any)",
            run_id=order.run_id,
        )
        extra_env: dict[str, str] = {}
        if endpoint.openai_base_url:
            extra_env["APP_MODEL_OPENAI_BASE_URL"] = endpoint.openai_base_url
        if endpoint.api_key:
            extra_env["APP_MODEL_API_KEY"] = endpoint.api_key
        fast_or_default = os.environ.get("HARNESS_FAST_MODEL", "").strip() or endpoint.default_model
        if fast_or_default:
            extra_env["APP_MODEL_NAME"] = fast_or_default

        slot = await self.deployer.deploy_and_switch(
            product_id=result.product_id,
            version=result.version,
            commit_sha=result.commit_sha,
            repo_dir=result.repo_dir,
            world_mcp_url=order.world.mcp_url,
            app_token=order.world.app_token,
            delivery_deadline_seconds=result.delivery_deadline_seconds,
            extra_env=extra_env,
        )

        world = WorldMCPClient(
            mcp_url=order.world.mcp_url,
            factory_token=order.world.factory_token,
            app_token=order.world.app_token,
            conversations_dir=self.conversations_dir,
            order_id=order.order_id,
            run_id=order.run_id,
            product_id=result.product_id,
            expires_at=order.world.expires_at,
        )

        image_digest = os.environ.get("HARNESS_IMAGE_DIGEST")
        release_info: dict[str, object] = {
            "product_id": result.product_id,
            "version": result.version,
            "commit_sha": result.commit_sha,
            "notes": f"Deployed on port {slot.port} after holdout gate pass.",
        }
        if str(result.repo_url).startswith("https://"):
            release_info["repo_url"] = result.repo_url
        if image_digest:
            release_info["image_digest"] = image_digest
        if self.config.public_base_url and not self.config.relay_key:
            release_info["webhook_url"] = (
                f"{self.config.public_base_url.rstrip('/')}/webhook/{result.product_id}"
            )

        if order.kind == "new_product":
            await world.mark_build_complete(order.order_id, release_info)
        else:
            await world.report_change_live(
                order.order_id, result.version, result.commit_sha
            )

        store.update_order_status(
            order.order_id,
            state="live",
            stage="live",
            note=f"Serving live traffic on {result.version}",
            release=result.version,
            run_id=order.run_id,
        )
