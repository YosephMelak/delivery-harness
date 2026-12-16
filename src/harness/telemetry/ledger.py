"""Append-only stage ledger, RELEASES.md updater, and arithmetic reconciliation."""

from __future__ import annotations

import json
import subprocess
import threading
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class StageLedgerEntry:
    """One executed stage run for a product."""

    run_id: str
    order_id: str
    product: str
    version: str
    stage: str
    harness: str
    model: str
    prompt_tokens: int
    completion_tokens: int
    tokens: int
    cost: float
    time: float  # seconds
    outcome: str  # passed | failed | repaired
    commit: str
    issue: str = ""
    routing_policy: str = ""
    timestamp_utc: str = ""

    @classmethod
    def create(
        cls,
        *,
        run_id: str,
        order_id: str,
        product: str,
        version: str,
        stage: str,
        harness: str,
        model: str,
        prompt_tokens: int,
        completion_tokens: int,
        cost: float,
        time_seconds: float,
        outcome: str,
        commit: str,
        issue: str = "",
        routing_policy: str = "",
    ) -> "StageLedgerEntry":
        return cls(
            run_id=run_id,
            order_id=order_id,
            product=product,
            version=version,
            stage=stage,
            harness=harness,
            model=model,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            tokens=prompt_tokens + completion_tokens,
            cost=round(cost, 6),
            time=round(time_seconds, 4),
            outcome=outcome,
            commit=commit,
            issue=issue,
            routing_policy=routing_policy,
            timestamp_utc=datetime.now(timezone.utc).isoformat(),
        )


@dataclass(frozen=True)
class RoutingChangeRecord:
    """Documents a routing change with its reason and measured effect."""

    change_id: str
    from_policy: str
    to_policy: str
    reason: str
    measured_effect: str
    timestamp_utc: str


class LedgerStore:
    """Manages ledger/<product>.jsonl, RELEASES.md, and routing changes."""

    def __init__(self, ledger_dir: Path, releases_md_path: Path) -> None:
        self.ledger_dir = ledger_dir
        self.releases_md_path = releases_md_path
        self.ledger_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def _product_ledger_path(self, product_id: str) -> Path:
        return self.ledger_dir / f"{product_id}.jsonl"

    def append_stage(self, entry: StageLedgerEntry) -> Path:
        """Append one stage execution entry to ledger/<product>.jsonl."""
        path = self._product_ledger_path(entry.product)
        with self._lock, path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(entry)) + "\n")
        return path

    def read_product_entries(self, product_id: str) -> list[StageLedgerEntry]:
        path = self._product_ledger_path(product_id)
        if not path.is_file():
            return []
        entries: list[StageLedgerEntry] = []
        for line in path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            entries.append(StageLedgerEntry(**json.loads(line)))
        return entries

    def read_all_entries(self) -> list[StageLedgerEntry]:
        entries: list[StageLedgerEntry] = []
        for path in sorted(self.ledger_dir.glob("*.jsonl")):
            if path.name == "routing_changes.jsonl":
                continue
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                entries.append(StageLedgerEntry(**json.loads(line)))
        return entries

    def record_routing_change(self, change: RoutingChangeRecord) -> Path:
        """Log a routing change with reason and measured effect."""
        path = self.ledger_dir / "routing_changes.jsonl"
        with self._lock, path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(asdict(change)) + "\n")
        return path

    def read_routing_changes(self) -> list[RoutingChangeRecord]:
        path = self.ledger_dir / "routing_changes.jsonl"
        if not path.is_file():
            return []
        return [
            RoutingChangeRecord(**json.loads(line))
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]

    def record_release(
        self,
        *,
        product: str,
        version: str,
        commit: str,
        timestamp_utc: str,
        run_id: str,
    ) -> None:
        """Append a release row to RELEASES.md (initializing table header if needed)."""
        header = (
            "# Releases\n\n"
            "| Product | Version | Commit SHA | Timestamp (UTC) | Sim Hours Run |\n"
            "| :--- | :--- | :--- | :--- | :--- |\n"
        )
        row = f"| {product} | {version} | `{commit}` | {timestamp_utc} | `{run_id}` |\n"
        with self._lock:
            if not self.releases_md_path.is_file():
                self.releases_md_path.write_text(header + row, encoding="utf-8")
                return
            existing = self.releases_md_path.read_text(encoding="utf-8")
            if "*(populated as releases are produced)*" in existing:
                self.releases_md_path.write_text(header + row, encoding="utf-8")
            else:
                if not existing.endswith("\n"):
                    existing += "\n"
                self.releases_md_path.write_text(existing + row, encoding="utf-8")

    def summarize(self) -> dict[str, Any]:
        """Compute exact totals per stage, per product, and per order/change from ledger."""
        entries = self.read_all_entries()
        by_stage: dict[str, dict[str, Any]] = {}
        by_order: dict[str, dict[str, Any]] = {}
        total_cost = 0.0
        total_time = 0.0
        total_tokens = 0
        commits_seen: set[str] = set()

        for e in entries:
            total_cost += e.cost
            total_time += e.time
            total_tokens += e.tokens
            if e.commit:
                commits_seen.add(e.commit)

            st = by_stage.setdefault(
                e.stage, {"runs": 0, "tokens": 0, "cost": 0.0, "time": 0.0}
            )
            st["runs"] += 1
            st["tokens"] += e.tokens
            st["cost"] = round(st["cost"] + e.cost, 6)
            st["time"] = round(st["time"] + e.time, 4)

            ord_key = f"{e.product}:{e.version}:{e.order_id}"
            od = by_order.setdefault(
                ord_key,
                {
                    "product": e.product,
                    "version": e.version,
                    "order_id": e.order_id,
                    "run_id": e.run_id,
                    "tokens": 0,
                    "cost": 0.0,
                    "time": 0.0,
                },
            )
            od["tokens"] += e.tokens
            od["cost"] = round(od["cost"] + e.cost, 6)
            od["time"] = round(od["time"] + e.time, 4)

        return {
            "entry_count": len(entries),
            "total_tokens": total_tokens,
            "total_cost": round(total_cost, 6),
            "total_time": round(total_time, 4),
            "commits": sorted(commits_seen),
            "by_stage": by_stage,
            "by_order": by_order,
        }

    def verify_product_traceability(self, product_id: str, repo_dir: Path) -> dict[str, Any]:
        """Verify every ledger commit and RELEASES.md commit exists in product repo with issue+run tags."""
        entries = self.read_product_entries(product_id)
        ledger_commits = {e.commit for e in entries if e.commit}

        git_log = subprocess.run(
            ["git", "log", "--format=%H|%s|%cI"],
            cwd=str(repo_dir),
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()

        repo_commits: dict[str, tuple[str, str]] = {}
        missing_tags: list[str] = []
        for row in git_log:
            sha, msg, ts = row.split("|", 2)
            repo_commits[sha] = (msg, ts)
            if "[issue #" not in msg or "[run " not in msg:
                missing_tags.append(sha)

        missing_from_repo = sorted(c for c in ledger_commits if c not in repo_commits)
        releases_missing_ledger: list[str] = []
        if self.releases_md_path.is_file():
            for line in self.releases_md_path.read_text(encoding="utf-8").splitlines():
                if line.startswith(f"| {product_id} |"):
                    parts = [p.strip() for p in line.strip("|").split("|")]
                    if len(parts) >= 3:
                        rel_sha = parts[2].strip("`")
                        if rel_sha not in ledger_commits or rel_sha not in repo_commits:
                            releases_missing_ledger.append(rel_sha)

        return {
            "ok": not missing_from_repo and not releases_missing_ledger and not missing_tags,
            "missing_from_repo": missing_from_repo,
            "releases_missing_ledger": releases_missing_ledger,
            "commits_missing_issue_or_run_tag": missing_tags,
            "repo_commit_count": len(repo_commits),
        }
