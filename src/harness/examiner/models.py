"""Data models for holdout checks, rule coverage, mutation testing, and gate records."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field


class HoldoutCheck(BaseModel):
    """Single black-box test case authored by the Examiner from Mold rules."""

    check_id: str
    rule_ids: list[str]
    title: str
    kind: str = "ticket.created"
    virtual_now: str
    payload: dict[str, Any] = Field(default_factory=dict)
    expected_statuses: list[str] = Field(default_factory=lambda: ["handled"])
    forbidden_statuses: list[str] = Field(default_factory=list)
    summary_must_not_contain: list[str] = Field(default_factory=list)
    is_money_moving: bool = False
    repeat_trials: int = 1
    test_duplicate_event_id: bool = False
    human_review_recommended: bool = False
    rationale: str = ""


class CheckExecutionResult(BaseModel):
    check_id: str
    rule_ids: list[str]
    passed: bool
    trials_run: int
    trials_passed: int
    symptom: str = ""


class MutationTestCaseResult(BaseModel):
    mutant_id: str
    description: str
    planted_bug: str
    killed: bool
    caught_by_checks: list[str] = Field(default_factory=list)


class GateRecord(BaseModel):
    product_id: str
    version: str
    examiner_model: str
    checks_count: int
    rules_covered: list[str]
    missing_rules: list[str]
    z3_invariants_passed: bool
    mutation_killed_count: int
    mutation_total_count: int
    passed: bool
    timestamp_utc: str
    results: list[CheckExecutionResult] = Field(default_factory=list)
    mutations: list[MutationTestCaseResult] = Field(default_factory=list)
