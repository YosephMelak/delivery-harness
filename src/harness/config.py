"""Runtime configuration for the Verified Delivery Harness.

Loads settings exclusively from environment variables so no personal
credentials are stored in the repository or container image.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any


class ConfigurationError(RuntimeError):
    """Raised when required configuration or safety invariants are violated."""


@dataclass(frozen=True)
class ModelEndpointConfig:
    """Resolved model gateway endpoint and budget configuration."""

    openai_base_url: str | None
    anthropic_base_url: str | None
    api_key: str | None
    budget_usd: float
    default_model: str


@dataclass(frozen=True)
class GitIdentityConfig:
    """Dedicated harness identity used when creating product repos and commits."""

    author_name: str
    author_email: str
    simhours_git_remote: str | None = None
    github_token: str | None = None
    github_owner: str | None = None
    github_is_org: bool = True
    github_app_id: str | None = None
    github_installation_id: str | None = None
    github_private_key_path: str | None = None


@dataclass(frozen=True)
class HarnessConfig:
    """Top-level immutable configuration for the delivery harness."""

    name: str
    version: str
    repo_url: str
    host: str
    port: int
    test_mode: bool
    kill_switch: bool
    registration_secret: str
    workdir: Path
    checks_dir: Path
    relay_url: str | None = None
    relay_key: str | None = None
    public_base_url: str | None = None
    registered_harnesses: list[str] = field(default_factory=list)
    registered_models: list[str] = field(default_factory=list)
    git_identity: GitIdentityConfig = field(
        default_factory=lambda: GitIdentityConfig(
            author_name="verified-delivery-harness[bot]",
            author_email="harness-bot@users.noreply.github.com",
            simhours_git_remote=None,
            github_token=None,
            github_owner=None,
        )
    )
    model_config: ModelEndpointConfig = field(
        default_factory=lambda: ModelEndpointConfig(
            openai_base_url=None,
            anthropic_base_url=None,
            api_key=None,
            budget_usd=5.0,
            default_model="gpt-4o-mini",
        )
    )

    def resolve_model_gateway(
        self, order_gateway: dict[str, Any] | None = None
    ) -> ModelEndpointConfig:
        """Resolve model endpoints with priority: order.model_gateway > SIMHOURS_* > local defaults."""
        if order_gateway:
            openai_url = (
                order_gateway.get("openai_base_url")
                or order_gateway.get("base_url")
                or self.model_config.openai_base_url
            )
            anthropic_url = (
                order_gateway.get("anthropic_base_url")
                or self.model_config.anthropic_base_url
            )
            api_key = order_gateway.get("api_key") or self.model_config.api_key
            raw_budget = order_gateway.get("budget_usd")
            budget_usd = (
                float(raw_budget)
                if raw_budget is not None
                else self.model_config.budget_usd
            )
            raw_models = order_gateway.get("models")
            gateway_default = (
                order_gateway.get("default_model")
                or order_gateway.get("model")
                or (raw_models[0] if isinstance(raw_models, list) and raw_models else None)
            )
            return ModelEndpointConfig(
                openai_base_url=openai_url,
                anthropic_base_url=anthropic_url,
                api_key=api_key,
                budget_usd=budget_usd,
                default_model=str(gateway_default or self.model_config.default_model),
            )
        return self.model_config


def _parse_bool(raw: str | None, default: bool) -> bool:
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _parse_csv(raw: str | None, default: list[str]) -> list[str]:
    if not raw or not raw.strip():
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


def _load_dotenv_into(target: dict[str, str], dotenv_path: Path) -> None:
    """Populate missing env keys from a local .env file without overriding os.environ."""
    if not dotenv_path.is_file():
        return
    for raw_line in dotenv_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in target:
            target[key] = value


def load_config(env: dict[str, str] | None = None) -> HarnessConfig:
    """Build and validate HarnessConfig from environment variables."""
    repo_root = Path(__file__).resolve().parents[2]
    if env is not None:
        source = dict(env)
    else:
        _load_dotenv_into(os.environ, repo_root / ".env")
        source = dict(os.environ)

    test_mode = _parse_bool(source.get("HARNESS_TEST_MODE"), default=True)
    if not test_mode:
        raise ConfigurationError(
            "HARNESS_TEST_MODE must be true. This harness operates in test mode only."
        )

    workdir_raw = source.get("SIMHOURS_WORKDIR") or source.get("HARNESS_WORKDIR")
    workdir = Path(workdir_raw) if workdir_raw else (repo_root / "workdir")
    workdir.mkdir(parents=True, exist_ok=True)

    checks_raw = source.get("HARNESS_CHECKS_DIR")
    if checks_raw:
        checks_dir = Path(checks_raw)
    elif repo_root.parent == Path("/"):
        checks_dir = workdir / "_checks_vault"
    else:
        checks_dir = repo_root.parent / "checks-repo"

    raw_budget = source.get("SIMHOURS_BUDGET_USD") or source.get("HARNESS_BUDGET_USD")
    budget_usd = float(raw_budget) if raw_budget is not None else 5.0
    if budget_usd <= 0:
        raise ConfigurationError("Budget must be strictly positive.")

    openai_url = (
        source.get("SIMHOURS_MODEL_OPENAI_BASE_URL")
        or source.get("HARNESS_MODEL_OPENAI_BASE_URL")
    )
    anthropic_url = (
        source.get("SIMHOURS_MODEL_ANTHROPIC_BASE_URL")
        or source.get("HARNESS_MODEL_ANTHROPIC_BASE_URL")
    )
    api_key = (
        source.get("SIMHOURS_MODEL_API_KEY")
        or source.get("HARNESS_MODEL_API_KEY")
    )

    raw_pem = source.get("HARNESS_GITHUB_PRIVATE_KEY_PATH")
    resolved_pem = (
        str((repo_root / raw_pem).resolve())
        if raw_pem and not Path(raw_pem).is_absolute()
        else raw_pem
    )

    git_identity = GitIdentityConfig(
        author_name=source.get(
            "HARNESS_GIT_AUTHOR_NAME", "verified-delivery-harness[bot]"
        ),
        author_email=source.get(
            "HARNESS_GIT_AUTHOR_EMAIL", "harness-bot@users.noreply.github.com"
        ),
        simhours_git_remote=source.get("SIMHOURS_GIT_REMOTE"),
        github_token=source.get("HARNESS_GITHUB_TOKEN"),
        github_owner=source.get("HARNESS_GITHUB_OWNER"),
        github_is_org=_parse_bool(source.get("HARNESS_GITHUB_IS_ORG"), default=True),
        github_app_id=source.get("HARNESS_GITHUB_APP_ID"),
        github_installation_id=source.get("HARNESS_GITHUB_INSTALLATION_ID"),
        github_private_key_path=resolved_pem,
    )

    return HarnessConfig(
        name=source.get("HARNESS_NAME", "verified-delivery-harness"),
        version=source.get("HARNESS_VERSION", "0.1.0"),
        repo_url=source.get(
            "HARNESS_REPO_URL", "https://github.com/trp2-harness-factory/delivery-harness"
        ),
        host=source.get("HOST", "0.0.0.0"),
        port=int(source.get("PORT", "8080")),
        test_mode=test_mode,
        kill_switch=_parse_bool(source.get("HARNESS_KILL_SWITCH"), default=False),
        registration_secret=(
            source.get("SIMHOURS_SIGNING_SECRET")
            or source.get("SIMHOURS_REGISTRATION_SECRET", "")
        ),
        workdir=workdir,
        checks_dir=checks_dir,
        relay_url=source.get("SIMHOURS_RELAY_URL"),
        relay_key=source.get("SIMHOURS_RELAY_KEY"),
        public_base_url=source.get("HARNESS_PUBLIC_BASE_URL"),
        registered_harnesses=_parse_csv(
            source.get("HARNESS_REGISTERED_HARNESSES"),
            ["verified-delivery-harness-loop"],
        ),
        registered_models=_parse_csv(
            source.get("HARNESS_REGISTERED_MODELS"),
            ["default-reasoning", "default-fast"],
        ),
        git_identity=git_identity,
        model_config=ModelEndpointConfig(
            openai_base_url=openai_url,
            anthropic_base_url=anthropic_url,
            api_key=api_key,
            budget_usd=budget_usd,
            default_model=(
                source.get("SIMHOURS_MODEL_DEFAULT")
                or source.get("HARNESS_DEFAULT_MODEL")
                or "gpt-4o-mini"
            ),
        ),
    )
