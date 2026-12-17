"""Optional Watching telemetry: logs errors/retries/latencies and turns issues into work items."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from harness.git_identity import HarnessGitManager


class DeliveryWatcher:
    """Observes delivery errors, retries, latency, and opens follow-up issues if needed."""

    def __init__(self, watch_log_path: Path) -> None:
        self.watch_log_path = watch_log_path
        self.watch_log_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def record_event(
        self,
        *,
        product_id: str,
        request_id: str,
        version: str,
        status: str,
        latency_ms: float,
        error: str = "",
        retries: int = 0,
        tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> None:
        entry = {
            "product_id": product_id,
            "request_id": request_id,
            "version": version,
            "status": status,
            "latency_ms": round(latency_ms, 2),
            "retries": retries,
            "tokens": int(tokens),
            "cost_usd": round(float(cost_usd), 6),
            "error": error,
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        }
        with self._lock, self.watch_log_path.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")

    def escalate_failures_to_issues(
        self,
        *,
        git_manager: HarnessGitManager,
        repo_dir: Path,
        product_id: str,
        run_id: str,
        order_id: str,
    ) -> list[int]:
        """Turn logged rejected/error events into harness issues for the next build."""
        if not self.watch_log_path.is_file():
            return []
        created_issues: list[int] = []
        seen_signatures: set[str] = set()
        for line in self.watch_log_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            item: dict[str, Any] = json.loads(line)
            if item.get("product_id") != product_id:
                continue
            if item.get("status") != "rejected" and not item.get("error"):
                continue
            sig = f"{item.get('version')}:{item.get('error') or item.get('status')}"
            if sig in seen_signatures:
                continue
            seen_signatures.add(sig)
            issue = git_manager.create_issue(
                repo_dir=repo_dir,
                product_id=product_id,
                title=f"watch: investigate {item.get('status')} on {item.get('version')}",
                body=f"Observed on request `{item.get('request_id')}`: {item.get('error')}",
                run_id=run_id,
                order_id=order_id,
            )
            created_issues.append(issue.number)
        return created_issues
