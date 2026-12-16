"""Authentication for Sim Hours Front Door & World Webhooks.

Supports:
1. Standard Webhooks (`webhook-id`, `webhook-timestamp`, `webhook-signature: v1,<base64>`)
   using `whsec_...` signing secrets (live Module 7318 / Sim Hours Endpoints spec).
2. Legacy RFC 2104 `Authorization: Bearer` + `X-SimHours-Signature: t=...,v1=<hex>`.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import threading
import time
from typing import Mapping


class AuthError(Exception):
    """Raised when signature, timestamp freshness, or replay check fails."""


class DuplicateWebhookError(AuthError):
    """Raised when a webhook-id has already been processed."""


class WebhookDeduplicator:
    """Thread-safe bounded cache of seen webhook-id values."""

    def __init__(self, max_entries: int = 10000) -> None:
        self._seen: dict[str, float] = {}
        self._max_entries = max_entries
        self._lock = threading.Lock()

    def check_and_mark(self, webhook_id: str, now_seconds: float | None = None) -> bool:
        """Return True if webhook_id is fresh (newly recorded); False if duplicate."""
        now = time.time() if now_seconds is None else now_seconds
        with self._lock:
            if webhook_id in self._seen:
                return False
            if len(self._seen) >= self._max_entries:
                oldest = min(self._seen, key=lambda k: self._seen[k])
                self._seen.pop(oldest, None)
            self._seen[webhook_id] = now
            return True


def _decode_signing_key(secret: str) -> bytes:
    if secret.startswith("whsec_"):
        raw_b64 = secret[len("whsec_") :]
        # Pad base64 if needed
        padded = raw_b64 + "=" * (-len(raw_b64) % 4)
        return base64.b64decode(padded)
    return secret.encode("utf-8")


def compute_standard_webhook_signature(
    secret: str, webhook_id: str, timestamp: int | str, raw_body: bytes
) -> str:
    """Compute 'v1,<base64 HMAC-SHA256 of "<id>.<ts>.<raw_body>">' per Standard Webhooks."""
    key = _decode_signing_key(secret)
    signed_content = f"{webhook_id}.{timestamp}.".encode("utf-8") + raw_body
    digest = hmac.new(key, signed_content, hashlib.sha256).digest()
    return "v1," + base64.b64encode(digest).decode("ascii")


def verify_standard_webhook(
    headers: Mapping[str, str],
    raw_body: bytes,
    secret: str,
    *,
    max_age_seconds: int = 300,
    now_seconds: float | None = None,
    deduplicator: WebhookDeduplicator | None = None,
    enforce_dedup: bool = False,
) -> str:
    """Verify Standard Webhooks headers (`webhook-id`, `webhook-timestamp`, `webhook-signature`).

    Returns the verified `webhook-id`.
    """
    if not secret:
        raise AuthError("Signing secret is not configured.")

    lowered = {k.lower(): v for k, v in headers.items()}
    wh_id = lowered.get("webhook-id", "").strip()
    wh_ts_raw = lowered.get("webhook-timestamp", "").strip()
    wh_sig = lowered.get("webhook-signature", "").strip()

    if not wh_id or not wh_ts_raw or not wh_sig:
        raise AuthError("Missing Standard Webhooks headers (webhook-id/timestamp/signature).")

    try:
        ts = int(wh_ts_raw)
    except ValueError as exc:
        raise AuthError("Invalid webhook-timestamp.") from exc

    current_ts = time.time() if now_seconds is None else now_seconds
    if abs(current_ts - ts) > max_age_seconds:
        raise AuthError("Stale webhook-timestamp (> 5 minutes).")

    expected_b64 = compute_standard_webhook_signature(secret, wh_id, wh_ts_raw, raw_body).split(",", 1)[1]
    matched = False
    for entry in wh_sig.split(" "):
        entry = entry.strip()
        if not entry.startswith("v1,"):
            continue
        candidate_b64 = entry[len("v1,") :]
        if hmac.compare_digest(candidate_b64, expected_b64):
            matched = True
            break

    if not matched:
        raise AuthError("Invalid webhook-signature HMAC digest.")

    if deduplicator is not None and not deduplicator.check_and_mark(wh_id, current_ts):
        if enforce_dedup:
            raise DuplicateWebhookError(f"Duplicate webhook-id: {wh_id}")

    return wh_id


def compute_simhours_signature(secret: str, timestamp: int, raw_body: bytes) -> str:
    """Compute legacy hex HMAC-SHA256 of '<t>.<raw_body>'."""
    message = f"{timestamp}.".encode("utf-8") + raw_body
    return hmac.new(secret.encode("utf-8"), message, hashlib.sha256).hexdigest()


def _parse_signature_header(header_value: str) -> tuple[int, str]:
    """Parse 't=<unix seconds>,v1=<hex>' header."""
    parts: dict[str, str] = {}
    for segment in header_value.split(","):
        segment = segment.strip()
        if "=" not in segment:
            continue
        k, v = segment.split("=", 1)
        parts[k.strip()] = v.strip()

    if "t" not in parts or "v1" not in parts:
        raise AuthError("Malformed X-SimHours-Signature header: expected t= and v1=.")
    try:
        ts = int(parts["t"])
    except ValueError as exc:
        raise AuthError("Invalid timestamp in X-SimHours-Signature header.") from exc
    return ts, parts["v1"].lower()


def verify_simhours_request(
    headers: Mapping[str, str],
    raw_body: bytes,
    registration_secret: str,
    *,
    max_age_seconds: int = 300,
    now_seconds: float | None = None,
    deduplicator: WebhookDeduplicator | None = None,
) -> None:
    """Verify incoming Sim Hours request via Standard Webhooks OR legacy Bearer + X-SimHours-Signature."""
    if not registration_secret:
        raise AuthError("Server registration secret is not configured.")

    lowered = {k.lower(): v for k, v in headers.items()}

    # 1. Standard Webhooks (Module 7318 live Endpoints spec)
    if "webhook-signature" in lowered or "webhook-id" in lowered:
        verify_standard_webhook(
            lowered,
            raw_body,
            registration_secret,
            max_age_seconds=max_age_seconds,
            now_seconds=now_seconds,
            deduplicator=deduplicator,
            enforce_dedup=False,  # submit_order/deliver handle idempotency & retries with same webhook-id
        )
        return

    # 2. Legacy Bearer + X-SimHours-Signature
    auth_header = lowered.get("authorization", "")
    if not auth_header.startswith("Bearer "):
        raise AuthError("Missing Standard Webhooks or Authorization Bearer header.")
    token = auth_header[len("Bearer ") :].strip()
    if not hmac.compare_digest(token, registration_secret):
        raise AuthError("Invalid Bearer registration secret.")

    sig_header = lowered.get("x-simhours-signature", "")
    if not sig_header:
        raise AuthError("Missing X-SimHours-Signature header.")

    ts, sig_hex = _parse_signature_header(sig_header)
    current_ts = time.time() if now_seconds is None else now_seconds
    if abs(current_ts - ts) > max_age_seconds:
        raise AuthError("Stale X-SimHours-Signature timestamp.")

    expected_hex = compute_simhours_signature(registration_secret, ts, raw_body)
    if not hmac.compare_digest(sig_hex, expected_hex):
        raise AuthError("Invalid X-SimHours-Signature HMAC digest.")
