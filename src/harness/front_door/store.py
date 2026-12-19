"""SQLite-backed state store and JSONL delivery log writer for the Front Door."""

from __future__ import annotations

import json
import sqlite3
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from harness.front_door.models import (
    DeliverInput,
    DeliverOutput,
    OrderState,
    OrderStatusOutput,
    SubmitOrderInput,
    SubmitOrderOutput,
)


class FrontDoorStore:
    """Persistent, thread-safe storage for orders and idempotent deliveries."""

    def __init__(self, db_path: Path, deliveries_dir: Path) -> None:
        self.db_path = db_path
        self.deliveries_dir = deliveries_dir
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.deliveries_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_schema(self) -> None:
        with self._lock, self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS orders (
                    order_id TEXT NOT NULL,
                    run_id TEXT NOT NULL,
                    kind TEXT NOT NULL,
                    product_id TEXT NOT NULL,
                    client_name TEXT NOT NULL,
                    request_text TEXT NOT NULL,
                    world_json TEXT NOT NULL,
                    virtual_now TEXT NOT NULL,
                    model_gateway_json TEXT,
                    state TEXT NOT NULL,
                    stage TEXT NOT NULL,
                    note TEXT NOT NULL,
                    release_json TEXT,
                    response_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    updated_at_utc TEXT NOT NULL,
                    PRIMARY KEY (run_id, order_id)
                );

                CREATE TABLE IF NOT EXISTS deliveries (
                    product_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    run_id TEXT,
                    kind TEXT NOT NULL,
                    virtual_now TEXT NOT NULL,
                    status TEXT NOT NULL,
                    served_by_version TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    response_json TEXT NOT NULL,
                    created_at_utc TEXT NOT NULL,
                    PRIMARY KEY (product_id, request_id)
                );

                CREATE TABLE IF NOT EXISTS product_runs (
                    product_id TEXT PRIMARY KEY,
                    run_id TEXT NOT NULL,
                    webhook_secret TEXT,
                    updated_at_utc TEXT NOT NULL
                );
                """
            )
            cols = {
                r["name"]
                for r in conn.execute("PRAGMA table_info(product_runs)").fetchall()
            }
            if "webhook_secret" not in cols:
                conn.execute("ALTER TABLE product_runs ADD COLUMN webhook_secret TEXT")
            order_info = conn.execute("PRAGMA table_info(orders)").fetchall()
            pk_cols = [r["name"] for r in order_info if r["pk"] > 0]
            if pk_cols == ["order_id"]:
                conn.executescript(
                    """
                    CREATE TABLE orders_v2 (
                        order_id TEXT NOT NULL,
                        run_id TEXT NOT NULL,
                        kind TEXT NOT NULL,
                        product_id TEXT NOT NULL,
                        client_name TEXT NOT NULL,
                        request_text TEXT NOT NULL,
                        world_json TEXT NOT NULL,
                        virtual_now TEXT NOT NULL,
                        model_gateway_json TEXT,
                        state TEXT NOT NULL,
                        stage TEXT NOT NULL,
                        note TEXT NOT NULL,
                        release_json TEXT,
                        response_json TEXT NOT NULL,
                        created_at_utc TEXT NOT NULL,
                        updated_at_utc TEXT NOT NULL,
                        PRIMARY KEY (run_id, order_id)
                    );
                    INSERT OR IGNORE INTO orders_v2
                    SELECT order_id, run_id, kind, product_id, client_name, request_text,
                           world_json, virtual_now, model_gateway_json,
                           state, stage, note, release_json, response_json,
                           created_at_utc, updated_at_utc
                    FROM orders;
                    DROP TABLE orders;
                    ALTER TABLE orders_v2 RENAME TO orders;
                    """
                )

    def create_or_get_order(
        self, order: SubmitOrderInput, product_id: str
    ) -> tuple[SubmitOrderOutput, bool]:
        """Insert order if new; otherwise return the existing SubmitOrderOutput.

        Returns (output, is_new).
        """
        now = datetime.now(timezone.utc).isoformat()
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT response_json FROM orders WHERE run_id = ? AND order_id = ?",
                (order.run_id, order.order_id),
            ).fetchone()
            if row is not None:
                return SubmitOrderOutput.model_validate_json(row["response_json"]), False

            output = SubmitOrderOutput(
                accepted=True,
                product_id=product_id,
                message=f"Order {order.order_id} queued for {order.kind}.",
            )
            conn.execute(
                """
                INSERT INTO orders (
                    order_id, run_id, kind, product_id, client_name, request_text,
                    world_json, virtual_now, model_gateway_json,
                    state, stage, note, release_json, response_json,
                    created_at_utc, updated_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    order.order_id,
                    order.run_id,
                    order.kind,
                    product_id,
                    order.client_name,
                    order.request_text,
                    order.world.model_dump_json(),
                    order.virtual_now,
                    json.dumps(order.model_gateway) if order.model_gateway else None,
                    "queued",
                    "queued",
                    f"Accepted {order.kind} order",
                    None,
                    output.model_dump_json(),
                    now,
                    now,
                ),
            )
            conn.execute(
                """
                INSERT INTO product_runs (product_id, run_id, webhook_secret, updated_at_utc)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(product_id) DO UPDATE SET
                    run_id = excluded.run_id,
                    webhook_secret = COALESCE(excluded.webhook_secret, product_runs.webhook_secret),
                    updated_at_utc = excluded.updated_at_utc
                """,
                (product_id, order.run_id, order.world.webhook_secret, now),
            )
            return output, True

    def get_webhook_secret_for_product(self, product_id: str) -> str | None:
        """Fetch stored world.webhook_secret for product_id."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT webhook_secret FROM product_runs WHERE product_id = ?",
                (product_id,),
            ).fetchone()
            return str(row["webhook_secret"]) if row and row["webhook_secret"] else None

    def update_order_status(
        self,
        order_id: str,
        state: OrderState,
        stage: str = "",
        note: str = "",
        release: str | dict[str, Any] | None = None,
        *,
        run_id: str | None = None,
    ) -> None:
        """Update persisted lifecycle status for an order."""
        now = datetime.now(timezone.utc).isoformat()
        release_str: str | None = None
        if isinstance(release, dict):
            release_str = str(release.get("version") or release.get("release") or "")
        elif release is not None:
            release_str = str(release)
        with self._lock, self._connect() as conn:
            if run_id is not None:
                conn.execute(
                    """
                    UPDATE orders
                    SET state = ?, stage = ?, note = ?,
                        release_json = COALESCE(?, release_json),
                        updated_at_utc = ?
                    WHERE run_id = ? AND order_id = ?
                    """,
                    (
                        state,
                        stage or state,
                        note,
                        release_str,
                        now,
                        run_id,
                        order_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    UPDATE orders
                    SET state = ?, stage = ?, note = ?,
                        release_json = COALESCE(?, release_json),
                        updated_at_utc = ?
                    WHERE rowid = (
                        SELECT rowid FROM orders
                        WHERE order_id = ?
                        ORDER BY updated_at_utc DESC
                        LIMIT 1
                    )
                    """,
                    (
                        state,
                        stage or state,
                        note,
                        release_str,
                        now,
                        order_id,
                    ),
                )

    def get_order_status(self, order_id: str) -> OrderStatusOutput | None:
        """Fetch persisted status for order_id."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT state, stage, note, release_json FROM orders WHERE order_id = ? ORDER BY updated_at_utc DESC LIMIT 1",
                (order_id,),
            ).fetchone()
            if row is None:
                return None
            raw_rel = row["release_json"]
            release: str | None = None
            if raw_rel:
                try:
                    parsed = json.loads(raw_rel)
                    release = (
                        str(parsed.get("version"))
                        if isinstance(parsed, dict) and parsed.get("version")
                        else str(parsed)
                    )
                except json.JSONDecodeError:
                    release = str(raw_rel)
            return OrderStatusOutput(
                state=row["state"],
                stage=row["stage"],
                note=row["note"],
                release=release,
            )

    def get_order_record(self, order_id: str) -> dict[str, Any] | None:
        """Return full stored order record."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM orders WHERE order_id = ? ORDER BY updated_at_utc DESC LIMIT 1",
                (order_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def get_order_for_run(self, run_id: str) -> dict[str, Any] | None:
        """Return the latest stored order for a run."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM orders WHERE run_id = ? ORDER BY updated_at_utc DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            return dict(row) if row is not None else None

    def get_run_id_for_product(self, product_id: str) -> str:
        """Resolve latest run_id associated with product_id."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT run_id FROM product_runs WHERE product_id = ?",
                (product_id,),
            ).fetchone()
            return str(row["run_id"]) if row is not None else "unknown-run"

    def get_world_for_product(self, product_id: str) -> dict[str, Any] | None:
        """Return latest stored world dict (including expires_at) for product_id."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT world_json FROM orders WHERE product_id = ? ORDER BY updated_at_utc DESC LIMIT 1",
                (product_id,),
            ).fetchone()
            if row is None or not row["world_json"]:
                return None
            try:
                parsed = json.loads(row["world_json"])
                return parsed if isinstance(parsed, dict) else None
            except json.JSONDecodeError:
                return None

    def get_budget_for_product(self, product_id: str) -> float | None:
        """Return model_gateway budget_usd for product_id if configured."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT model_gateway_json FROM orders WHERE product_id = ? AND model_gateway_json IS NOT NULL ORDER BY updated_at_utc DESC LIMIT 1",
                (product_id,),
            ).fetchone()
            if row is None or not row["model_gateway_json"]:
                return None
            try:
                gw = json.loads(row["model_gateway_json"])
                raw = gw.get("budget_usd") if isinstance(gw, dict) else None
                return float(raw) if raw is not None else None
            except (json.JSONDecodeError, TypeError, ValueError):
                return None

    def list_live_deployments(self) -> list[dict[str, Any]]:
        """Return latest live order metadata per product_id for restart recovery."""
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                """
                SELECT o.product_id, o.run_id, o.order_id, o.world_json,
                       o.model_gateway_json, o.release_json, o.updated_at_utc
                FROM orders o
                WHERE o.state = 'live'
                  AND o.updated_at_utc = (
                      SELECT MAX(o2.updated_at_utc)
                      FROM orders o2
                      WHERE o2.product_id = o.product_id
                        AND o2.state = 'live'
                  )
                ORDER BY o.updated_at_utc ASC
                """
            ).fetchall()
            out: list[dict[str, Any]] = []
            for r in rows:
                out.append(
                    {
                        "product_id": str(r["product_id"]),
                        "run_id": str(r["run_id"]),
                        "order_id": str(r["order_id"]),
                        "world": json.loads(r["world_json"]) if r["world_json"] else {},
                        "model_gateway": json.loads(r["model_gateway_json"]) if r["model_gateway_json"] else None,
                        "release": str(r["release_json"]) if r["release_json"] else "v1",
                    }
                )
            return out

    def get_product_id_for_run(self, run_id: str) -> str:
        """Resolve product_id associated with run_id."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT product_id FROM product_runs WHERE run_id = ? ORDER BY updated_at_utc DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            if row is not None:
                return str(row["product_id"])
            row2 = conn.execute(
                "SELECT product_id FROM orders WHERE run_id = ? ORDER BY updated_at_utc DESC LIMIT 1",
                (run_id,),
            ).fetchone()
            return str(row2["product_id"]) if row2 is not None else ""

    def get_latest_product_id(self) -> str:
        """Return the most recently registered product_id (fallback for single-run relay webhooks)."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT product_id FROM product_runs ORDER BY updated_at_utc DESC LIMIT 1"
            ).fetchone()
            if row is not None:
                return str(row["product_id"])
            row2 = conn.execute(
                "SELECT product_id FROM orders ORDER BY updated_at_utc DESC LIMIT 1"
            ).fetchone()
            return str(row2["product_id"]) if row2 is not None else ""

    def get_cached_delivery(
        self, product_id: str, request_id: str
    ) -> DeliverOutput | None:
        """Return prior response for (product_id, request_id) if already processed."""
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT response_json FROM deliveries WHERE product_id = ? AND request_id = ?",
                (product_id, request_id),
            ).fetchone()
            if row is None:
                return None
            return DeliverOutput.model_validate_json(row["response_json"])

    def save_delivery(
        self,
        delivery_in: DeliverInput,
        delivery_out: DeliverOutput,
        latency_ms: float | None = None,
    ) -> None:
        """Persist delivery response and append an entry to deliveries/<run_id>.jsonl."""
        now = datetime.now(timezone.utc).isoformat()
        run_id = self.get_run_id_for_product(delivery_in.product_id)
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT OR IGNORE INTO deliveries (
                    product_id, request_id, run_id, kind, virtual_now,
                    status, served_by_version, summary, response_json, created_at_utc
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    delivery_in.product_id,
                    delivery_in.request_id,
                    run_id,
                    delivery_in.kind,
                    delivery_in.virtual_now,
                    delivery_out.status,
                    delivery_out.served_by_version,
                    delivery_out.summary,
                    delivery_out.model_dump_json(),
                    now,
                ),
            )

        log_file = self.deliveries_dir / f"{run_id}.jsonl"
        log_entry = {
            "run_id": run_id,
            "product_id": delivery_in.product_id,
            "request_id": delivery_out.request_id,
            "kind": delivery_in.kind,
            "virtual_now": delivery_in.virtual_now,
            "served_by_version": delivery_out.served_by_version,
            "status": delivery_out.status,
            "summary": delivery_out.summary,
            "timestamp_utc": now,
        }
        if latency_ms is not None:
            log_entry["latency_ms"] = round(latency_ms, 2)
        with self._lock:
            with log_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(log_entry) + "\n")
