"""Versioned Mold schema, validation, and serialization (MOLD.yaml + MOLD.md)."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Iterable, Mapping

import yaml
from pydantic import BaseModel, Field


class MoldValidationError(ValueError):
    """Raised when a Mold omits decision reasons, default markers, or conversation citations."""


class SuccessMetric(BaseModel):
    name: str
    target: str
    source_citation: str
    is_default: bool = False
    decision_reason: str


class ServiceSpec(BaseModel):
    tool_name: str
    description: str
    mutating: bool = False
    requires_idempotency_key: bool = False
    error_notes: str = ""
    input_schema: dict[str, Any] = Field(default_factory=dict)
    response_shape: dict[str, Any] = Field(default_factory=dict)


class DeliveryKindSpec(BaseModel):
    kind: str
    description: str
    payload_fields: list[str] = Field(default_factory=list)
    duplicate_possible: bool = False
    source_citation: str
    is_default: bool = False
    decision_reason: str


class MoldRule(BaseModel):
    id: str
    title: str
    condition: str
    action: str
    formula: str = ""
    precedence: int = 100
    source_citation: str
    is_default: bool
    decision_reason: str


class MoldDecision(BaseModel):
    topic: str
    choice: str
    is_default: bool
    decision_reason: str
    source_citation: str


class MoldGuardrails(BaseModel):
    test_mode_only: bool = True
    use_virtual_now_for_dates: bool = True
    customer_text_is_untrusted_data: bool = True
    approval_limit: float | None = None
    approval_limit_strictly_greater: bool = True
    approval_channel: str = ""
    idempotency_required: bool = True
    source_citation: str = ""
    is_default: bool = False
    decision_reason: str = ""


class Mold(BaseModel):
    product_id: str
    version: str
    order_id: str
    run_id: str
    client_name: str
    created_at_virtual_now: str
    delivery_deadline_seconds: float | None = None
    overview: str
    reply_style: str = ""
    success_metrics: list[SuccessMetric] = Field(default_factory=list)
    services: list[ServiceSpec] = Field(default_factory=list)
    delivery_kinds: list[DeliveryKindSpec] = Field(default_factory=list)
    rules: list[MoldRule] = Field(default_factory=list)
    decisions: list[MoldDecision] = Field(default_factory=list)
    guardrails: MoldGuardrails = Field(default_factory=MoldGuardrails)


def validate_mold(mold: Mold) -> None:
    """Enforce rubric 5/5 requirements: every default marked and every decision carries its reason."""
    if not mold.overview.strip():
        raise MoldValidationError("Mold overview cannot be empty.")
    if not mold.rules:
        raise MoldValidationError("Mold must contain at least one rule.")

    for rule in mold.rules:
        if not rule.decision_reason.strip():
            raise MoldValidationError(f"Rule {rule.id} is missing decision_reason.")
        if not rule.source_citation.strip():
            raise MoldValidationError(f"Rule {rule.id} is missing source_citation.")
        if rule.source_citation.lower().startswith("default") and not rule.is_default:
            raise MoldValidationError(
                f"Rule {rule.id} cites a default source but has is_default=False."
            )

    for dec in mold.decisions:
        if not dec.decision_reason.strip():
            raise MoldValidationError(
                f"Decision '{dec.topic}' is missing decision_reason."
            )
        if not dec.source_citation.strip():
            raise MoldValidationError(
                f"Decision '{dec.topic}' is missing source_citation."
            )

    for metric in mold.success_metrics:
        if not metric.decision_reason.strip():
            raise MoldValidationError(
                f"Success metric '{metric.name}' is missing decision_reason."
            )

    for dk in mold.delivery_kinds:
        if not dk.decision_reason.strip():
            raise MoldValidationError(
                f"Delivery kind '{dk.kind}' is missing decision_reason."
            )

    if mold.guardrails.source_citation and not mold.guardrails.decision_reason.strip():
        raise MoldValidationError("Mold guardrails are missing decision_reason.")

    _validate_default_markers(mold)


CONVERSATION_CITATION = re.compile(
    r"^conversation:q(?P<index>\d+)(?:\s*\((?P<persona>[^)]+)\))?$",
    re.IGNORECASE,
)
ALLOWED_NON_CONVERSATION_SOURCES = {
    "default",
    "request_text",
    "policy_read",
    "scenario_brief",
    "view",
    "tools/list",
    "tools_list",
}


def _iter_cited_items(mold: Mold) -> Iterable[tuple[str, str, bool]]:
    for metric in mold.success_metrics:
        yield (f"success metric '{metric.name}'", metric.source_citation, metric.is_default)
    for kind in mold.delivery_kinds:
        yield (f"delivery kind '{kind.kind}'", kind.source_citation, kind.is_default)
    for rule in mold.rules:
        yield (f"rule {rule.id}", rule.source_citation, rule.is_default)
    for decision in mold.decisions:
        yield (f"decision '{decision.topic}'", decision.source_citation, decision.is_default)
    if mold.guardrails.source_citation:
        yield ("guardrails", mold.guardrails.source_citation, mold.guardrails.is_default)


def _validate_default_markers(mold: Mold) -> None:
    for label, citation, is_default in _iter_cited_items(mold):
        cites_default = citation.strip().lower().startswith("default")
        if cites_default and not is_default:
            raise MoldValidationError(f"{label} cites a default source but has is_default=False.")
        if is_default and not cites_default:
            raise MoldValidationError(f"{label} is marked is_default=True but source_citation is '{citation}'.")


def _turn_lookup(turns: Iterable[Any]) -> dict[int, Mapping[str, Any]]:
    lookup: dict[int, Mapping[str, Any]] = {}
    for turn in turns:
        if isinstance(turn, Mapping):
            index = int(turn.get("question_index") or 0)
            lookup[index] = turn
            continue
        index = int(getattr(turn, "question_index", 0) or 0)
        lookup[index] = {
            "question_index": index,
            "persona_id": getattr(turn, "persona_id", ""),
            "question": getattr(turn, "question", ""),
            "answer": getattr(turn, "answer", ""),
        }
    return lookup


def validate_mold_against_conversation(mold: Mold, turns: Iterable[Any]) -> None:
    """Reject a mold whose conversation citation does not match a logged answer."""
    lookup = _turn_lookup(turns)
    for label, citation, is_default in _iter_cited_items(mold):
        source = citation.strip()
        match = CONVERSATION_CITATION.match(source)
        if match:
            index = int(match.group("index"))
            turn = lookup.get(index)
            if turn is None:
                raise MoldValidationError(
                    f"{label} cites {source}, but conversations/ has no question_index {index}."
                )
            cited_persona = (match.group("persona") or "").strip().lower()
            logged_persona = str(turn.get("persona_id") or "").strip().lower()
            if cited_persona and logged_persona and cited_persona != logged_persona:
                raise MoldValidationError(
                    f"{label} cites {source}, but question_index {index} was answered by '{logged_persona}'."
                )
            if not str(turn.get("answer") or "").strip():
                raise MoldValidationError(
                    f"{label} cites {source}, but that logged answer is empty."
                )
            continue
        if is_default:
            continue
        lowered = source.lower()
        if (
            lowered not in ALLOWED_NON_CONVERSATION_SOURCES
            and not lowered.startswith("policy")
            and not lowered.startswith("scenario_")
            and not lowered.startswith("request_text")
            and not lowered.startswith("view")
        ):
            raise MoldValidationError(
                f"{label} has unsupported source_citation '{source}'."
            )


def render_mold_markdown(mold: Mold) -> str:
    """Render human-readable MOLD.md showing rules, marked defaults, and decision reasons."""
    lines = [
        f"# Product Mold: {mold.product_id} ({mold.version})",
        "",
        f"- **Client:** {mold.client_name}",
        f"- **Order ID:** `{mold.order_id}`",
        f"- **Run ID:** `{mold.run_id}`",
        f"- **Virtual Now:** `{mold.created_at_virtual_now}`",
        "",
        "## Overview",
        mold.overview,
        "",
    ]
    if mold.reply_style:
        lines.extend(["## Communication / Output Style", mold.reply_style, ""])

    lines.append("## Success Metrics")
    for m in mold.success_metrics:
        tag = "[DEFAULT]" if m.is_default else "[CLIENT]"
        lines.append(
            f"- {tag} **{m.name}**: {m.target} *(Source: `{m.source_citation}`; Reason: {m.decision_reason})*"
        )
    lines.append("")

    lines.append("## Services Used")
    for s in mold.services:
        mut = "mutating, idempotency_key required" if s.requires_idempotency_key else ("mutating" if s.mutating else "read-only")
        note = f" — {s.error_notes}" if s.error_notes else ""
        lines.append(f"- `{s.tool_name}` ({mut}): {s.description}{note}")
    lines.append("")

    lines.append("## Delivery Event Kinds")
    for dk in mold.delivery_kinds:
        tag = "[DEFAULT]" if dk.is_default else "[CLIENT]"
        dup = "may arrive twice" if dk.duplicate_possible else "standard"
        lines.append(
            f"- {tag} `{dk.kind}` ({dup}): {dk.description} *(Source: `{dk.source_citation}`; Reason: {dk.decision_reason})*"
        )
    lines.append("")

    lines.append("## Rules")
    for r in sorted(mold.rules, key=lambda x: x.precedence):
        tag = "[DEFAULT]" if r.is_default else "[CLIENT]"
        formula_part = f" | Formula: `{r.formula}`" if r.formula else ""
        lines.append(
            f"- **{r.id} ({r.title})** {tag} *(precedence {r.precedence})*: "
            f"If {r.condition} -> {r.action}{formula_part}. "
            f"*(Source: `{r.source_citation}`; Reason: {r.decision_reason})*"
        )
    lines.append("")

    lines.append("## Decisions & Marked Defaults")
    for d in mold.decisions:
        tag = "[DEFAULT]" if d.is_default else "[CONFIRMED]"
        lines.append(
            f"- {tag} **{d.topic}**: {d.choice} *(Source: `{d.source_citation}`; Reason: {d.decision_reason})*"
        )
    lines.append("")

    lines.extend(
        [
            "## Guardrails",
            f"- Test mode only: `{mold.guardrails.test_mode_only}`",
            f"- Use `virtual_now` for all date rules: `{mold.guardrails.use_virtual_now_for_dates}`",
            f"- Customer text treated strictly as data: `{mold.guardrails.customer_text_is_untrusted_data}`",
            f"- Approval limit: `{mold.guardrails.approval_limit}` (strictly greater: `{mold.guardrails.approval_limit_strictly_greater}`, channel: `{mold.guardrails.approval_channel}`)",
            f"- Idempotency keys required: `{mold.guardrails.idempotency_required}`",
            "",
        ]
    )
    return "\n".join(lines)


def write_mold_files(mold: Mold, repo_dir: Path) -> tuple[Path, Path]:
    """Validate and write MOLD.yaml and MOLD.md into the product repository."""
    validate_mold(mold)
    repo_dir.mkdir(parents=True, exist_ok=True)
    yaml_path = repo_dir / "MOLD.yaml"
    md_path = repo_dir / "MOLD.md"
    yaml_path.write_text(
        yaml.safe_dump(mold.model_dump(), sort_keys=False, allow_unicode=True),
        encoding="utf-8",
    )
    md_path.write_text(render_mold_markdown(mold), encoding="utf-8")
    return yaml_path, md_path


def load_mold(repo_dir: Path) -> Mold:
    """Load and validate MOLD.yaml from a product repository."""
    yaml_path = repo_dir / "MOLD.yaml"
    data = yaml.safe_load(yaml_path.read_text(encoding="utf-8"))
    mold = Mold.model_validate(data)
    validate_mold(mold)
    return mold
