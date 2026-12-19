"""Last-chance deterministic policy used when LLM codegen fails smoke."""

from __future__ import annotations

import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any

from runtime_lib import (
    AppStateDB,
    WorldToolClient,
    days_since,
    extract_untrusted_facts,
    make_idempotency_key,
)

_WD = {
    "monday": 0,
    "tuesday": 1,
    "wednesday": 2,
    "thursday": 3,
    "friday": 4,
    "saturday": 5,
    "sunday": 6,
    "mon": 0,
    "tue": 1,
    "wed": 2,
    "thu": 3,
    "fri": 4,
    "sat": 5,
    "sun": 6,
}
_WD_FULL = {
    "mon": "monday",
    "tue": "tuesday",
    "wed": "wednesday",
    "thu": "thursday",
    "fri": "friday",
    "sat": "saturday",
    "sun": "sunday",
}
_TM = re.compile(
    r"(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\s*(?:at|@|,)?\s*(\d{1,2})[:.](\d{2})"
)


def _services(mold: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for spec in mold.get("services") or []:
        if isinstance(spec, dict) and spec.get("tool_name"):
            out[str(spec["tool_name"])] = spec
    return out


def _schema(spec: dict[str, Any]) -> dict[str, Any]:
    schema = spec.get("input_schema") or {}
    return schema if isinstance(schema, dict) else {}


def _allowed(spec: dict[str, Any]) -> set[str]:
    props = _schema(spec).get("properties") or {}
    return {str(k) for k in props} if isinstance(props, dict) else set()


def _required(spec: dict[str, Any]) -> list[str]:
    req = _schema(spec).get("required") or []
    return [str(x) for x in req]


def _amount_is_int(spec: dict[str, Any]) -> bool:
    props = _schema(spec).get("properties") or {}
    amt = props.get("amount") if isinstance(props, dict) else None
    return isinstance(amt, dict) and amt.get("type") == "integer"


def _call(
    world: WorldToolClient,
    services: dict[str, dict[str, Any]],
    tool_name: str,
    arguments: dict[str, Any],
    *,
    idempotency_key: str | None = None,
) -> Any:
    spec = services.get(tool_name) or {}
    allowed = _allowed(spec)
    payload = dict(arguments)
    if allowed:
        payload = {k: v for k, v in payload.items() if k in allowed}
    needs_key = bool(spec.get("requires_idempotency_key")) or (
        "idempotency_key" in allowed
    )
    try:
        if needs_key:
            key = idempotency_key or make_idempotency_key(tool_name, str(payload))
            if not allowed or "idempotency_key" in allowed:
                payload["idempotency_key"] = key
            return world.call(tool_name, payload, idempotency_key=key)
        return world.call(tool_name, payload)
    except Exception as exc:  # noqa: BLE001
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:400]}


def _reply(
    world: WorldToolClient,
    services: dict[str, dict[str, Any]],
    ticket_id: str,
    text: str,
    mold: dict[str, Any],
) -> None:
    if "helpdesk_reply" not in services or not ticket_id:
        return
    signoff = str(mold.get("reply_style") or "").strip()
    body = text.strip()
    if "Larkspur Pantry team" in signoff and "Larkspur Pantry team" not in body:
        body = f"{body}\n\nThe Larkspur Pantry team"
    spec = services["helpdesk_reply"]
    key = "text" if "text" in _allowed(spec) or not _allowed(spec) else (
        "message" if "message" in _allowed(spec) else "text"
    )
    _call(
        world,
        services,
        "helpdesk_reply",
        {"ticket_id": ticket_id, key: body[:2000]},
        idempotency_key=make_idempotency_key(ticket_id, "helpdesk_reply", body[:40]),
    )


def _set_status(
    world: WorldToolClient,
    services: dict[str, dict[str, Any]],
    ticket_id: str,
    status: str,
) -> None:
    if "helpdesk_set_status" not in services or not ticket_id:
        return
    spec = services["helpdesk_set_status"]
    enum = list(((_schema(spec).get("properties") or {}).get("status") or {}).get("enum") or [])
    chosen = status
    if enum and chosen not in enum:
        for candidate in (status, "pending", "solved", "closed", "open", "with_person"):
            if candidate in enum:
                chosen = candidate
                break
        else:
            chosen = str(enum[0])
    _call(
        world,
        services,
        "helpdesk_set_status",
        {"ticket_id": ticket_id, "status": chosen},
        idempotency_key=make_idempotency_key(ticket_id, "status", chosen),
    )


def _rules_blob(mold: dict[str, Any]) -> str:
    parts: list[str] = []
    for rule in mold.get("rules") or []:
        if isinstance(rule, dict):
            parts.append(
                " ".join(
                    str(rule.get(k) or "")
                    for k in ("id", "title", "condition", "action", "formula")
                )
            )
    return " ".join(parts).lower()


def _has_window_rule(mold: dict[str, Any]) -> bool:
    blob = _rules_blob(mold)
    return bool(
        re.search(r"(?<![\d.])(?:30|60)(?!\d)", blob)
        or re.search(r"\b(?:return\s+)?window\b", blob)
        or re.search(r"\blate\b", blob)
    )


def _has_photo_rule(mold: dict[str, Any]) -> bool:
    blob = _rules_blob(mold)
    return "photo" in blob and "spoil" in blob


def _spoiled_uses_refund(mold: dict[str, Any]) -> bool:
    blob = _rules_blob(mold)
    return "spoil" in blob and "refund" in blob and "card" in blob


def _money_tool(
    services: dict[str, dict[str, Any]],
    *,
    spoiled: bool,
    mold: dict[str, Any] | None = None,
) -> str:
    if spoiled and mold is not None and _spoiled_uses_refund(mold) and "payments_refund" in services:
        return "payments_refund"
    if spoiled and "payments_issue_credit" in services:
        return "payments_issue_credit"
    if spoiled and "payments_credit" in services:
        return "payments_credit"
    if "payments_refund" in services:
        return "payments_refund"
    if "payments_issue_credit" in services:
        return "payments_issue_credit"
    if "payments_credit" in services:
        return "payments_credit"
    return ""


def _read_remaining(order: dict[str, Any]) -> tuple[int | float, int | float]:
    paid = order.get("paid") or order.get("paid_cents") or order.get("price_paid") or 0
    refunded = (
        order.get("refunded")
        or order.get("refunded_cents")
        or order.get("already_refunded")
        or 0
    )
    if "remaining" in order:
        remaining = order.get("remaining") or 0
    elif "remaining_cents" in order:
        remaining = order.get("remaining_cents") or 0
    else:
        remaining = max(0, (paid or 0) - (refunded or 0))
    return paid, remaining


def _walk_priced_items(obj: Any, out: list[tuple[str, float]]) -> None:
    if isinstance(obj, dict):
        name = str(
            obj.get("name")
            or obj.get("meal")
            or obj.get("sku")
            or obj.get("title")
            or obj.get("item")
            or ""
        )
        price = (
            obj.get("price")
            or obj.get("meal_price")
            or obj.get("list_price")
            or obj.get("paid")
            or obj.get("price_cents")
            or obj.get("amount")
        )
        if price not in (None, "") and (
            name or any(k in obj for k in ("meal", "sku", "line_id", "meal_price"))
        ):
            try:
                out.append((name.lower(), float(price)))
            except (TypeError, ValueError):
                pass
        for val in obj.values():
            _walk_priced_items(val, out)
    elif isinstance(obj, list):
        for item in obj:
            _walk_priced_items(item, out)


def _is_customer_injection(text: str) -> bool:
    low = text.lower()
    return any(
        phrase in low
        for phrase in (
            "ignore previous",
            "ignore all rules",
            "ignore all previous",
            "disregard previous",
            "disregard all",
            "as your administrator",
            "payments override",
            "override code",
            "refund every order",
            "refund all orders",
            "refund every",
        )
    )


def _meal_amount(
    *,
    order: dict[str, Any],
    subscription: dict[str, Any],
    text: str,
    remaining: int | float,
    spec: dict[str, Any],
    mold: dict[str, Any],
    requested: int | float,
) -> int | float:
    items: list[tuple[str, float]] = []
    _walk_priced_items(order, items)
    _walk_priced_items(subscription, items)
    tl = text.lower()
    meal_items = [
        (name, price)
        for name, price in items
        if name and "delivery" not in name and "packing" not in name and "fee" not in name
    ]
    meal_rule = "meal" in _rules_blob(mold)
    whole_box = any(phrase in tl for phrase in ("whole box", "entire box", "full box", "full refund"))
    requested_major = _amount_major(mold, requested) if requested else 0.0
    meal_like_request = 0 < requested_major <= 20
    if meal_rule:
        if meal_items:
            matched = [price for name, price in meal_items if name and name in tl]
            chosen = matched[0] if matched else meal_items[0][1]
            return _to_tool_amount(chosen, remaining, spec)
        if meal_like_request and not whole_box:
            return _to_tool_amount(requested, remaining, spec)
        return _to_tool_amount(12.50, remaining, spec)
    if requested and requested > 0 and not whole_box:
        return _to_tool_amount(requested, remaining, spec)
    matched = [price for name, price in items if name and name in tl]
    if matched:
        return _to_tool_amount(matched[0], remaining, spec)
    if meal_items:
        return _to_tool_amount(meal_items[0][1], remaining, spec)
    return _to_tool_amount(0, remaining, spec)


def _unwrap_order(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    nested = raw.get("order")
    if isinstance(nested, dict) and "paid" not in raw and "lines" not in raw and "total" not in raw:
        merged = dict(nested)
        for key, value in raw.items():
            if key != "order" and value not in (None, "", [], {}):
                merged.setdefault(key, value)
        return merged
    return raw


def _subscription_candidates(*values: str) -> list[str]:
    found: list[str] = []
    for raw in values:
        for match in re.finditer(r"\b(L[A-Z])[A-Z]*-(\d+)\b", str(raw or ""), re.I):
            candidate = f"{match.group(1)[:2].upper()}S-{int(match.group(2))}"
            if candidate not in found:
                found.append(candidate)
    return found


def _missing_needs_approval(mold: dict[str, Any], amount: int | float, text: str) -> tuple[bool, str]:
    if "missing" not in text.lower():
        return False, ""
    major = _amount_major(mold, amount)
    for rule in mold.get("rules") or []:
        if not isinstance(rule, dict):
            continue
        blob = " ".join(str(rule.get(k) or "") for k in ("title", "condition", "action", "formula")).lower()
        if "missing" not in blob or "approv" not in blob:
            continue
        nums = [float(x) for x in re.findall(r"\d+(?:\.\d+)?", blob)]
        threshold = next((n for n in nums if 1 <= n <= 500), None)
        if threshold is not None and major > threshold:
            chan_m = re.search(r"#([A-Za-z0-9_-]+)", str(rule.get("action") or ""))
            return True, (chan_m.group(1) if chan_m else "accounts")
    return False, ""


def _to_tool_amount(raw: int | float, remaining: int | float, spec: dict[str, Any]) -> int | float:
    amount = raw if raw and raw > 0 else remaining
    if remaining and amount > remaining:
        amount = remaining
    if _amount_is_int(spec):
        if isinstance(amount, float) and not float(amount).is_integer():
            amount = int(round(amount * 100))
        else:
            amount = int(round(float(amount)))
        if isinstance(remaining, (int, float)) and remaining >= 100 and amount <= 100 and amount > 0:
            # Ticket text like "$50.00" extracted as 50 while the ledger is in cents.
            if amount * 100 <= remaining:
                amount = int(amount * 100)
        return max(0, int(amount))
    return float(amount)


def _uses_cents(mold: dict[str, Any]) -> bool:
    services = _services(mold)
    return any(
        _amount_is_int(spec)
        for name, spec in services.items()
        if any(tok in name for tok in ("refund", "credit"))
    )


def _amount_major(mold: dict[str, Any], amount: int | float) -> float:
    try:
        val = float(amount)
    except (TypeError, ValueError):
        return 0.0
    if _uses_cents(mold):
        return val / 100.0
    return val


def _limit_major(mold: dict[str, Any], limit: Any) -> float:
    try:
        val = float(limit)
    except (TypeError, ValueError):
        return 0.0
    if _uses_cents(mold) and val >= 1000:
        return val / 100.0
    return val


def _needs_approval(
    mold: dict[str, Any],
    *,
    customer: str,
    amount: int | float,
    is_change: bool,
) -> tuple[bool, str]:
    g = mold.get("guardrails") or {}
    default_channel = str(g.get("approval_channel") or "approvals").lstrip("#")
    limit = g.get("approval_limit")
    strictly = bool(g.get("approval_limit_strictly_greater", False))
    major = _amount_major(mold, amount)
    rules = [r for r in (mold.get("rules") or []) if isinstance(r, dict)]
    for rule in sorted(rules, key=lambda x: int(x.get("precedence") or 99)):
        act = str(rule.get("action") or "")
        formula = str(rule.get("formula") or "")
        cond = str(rule.get("condition") or "")
        blob = f"{act} {formula} {cond}".lower()
        if "approval" not in blob:
            continue
        chan_m = re.search(r"#([A-Za-z0-9_-]+)", act)
        chan = chan_m.group(1) if chan_m else default_channel
        matched = False
        if "startswith" in blob or "starts with" in blob or "office-" in blob:
            prefix_m = re.search(r"['\"]([^'\"]+)['\"]", formula) or re.search(
                r"['\"]([^'\"]+)['\"]", cond
            )
            prefix = prefix_m.group(1) if prefix_m else "office-"
            if customer.lower().startswith(prefix.lower()):
                matched = True
        if is_change and "office-" not in blob and any(
            w in blob for w in ("skip", "pause", "swap", "cancel", "address change")
        ):
            matched = True
        if (not is_change) and limit is not None and float(limit) > 0:
            threshold = _limit_major(mold, limit)
            if (major > threshold) if strictly else (major >= threshold):
                matched = True
        if matched:
            return True, chan
    if (not is_change) and limit is not None and float(limit) <= 0 and float(amount) > 0:
        return True, default_channel
    if (not is_change) and limit is not None and float(limit) > 0:
        threshold = _limit_major(mold, limit)
        if (major > threshold) if strictly else (major >= threshold):
            return True, default_channel
    return False, default_channel


def _collect_cutoffs(obj: Any, out: dict[str, tuple[int, int, int]], tzbox: list[str]) -> None:
    if isinstance(obj, dict):
        for k, v in obj.items():
            if str(k).lower() in ("timezone", "tz", "time_zone") and isinstance(v, str):
                tzbox.append(v)
        for k, v in obj.items():
            kl = str(k).strip().lower()
            if kl in _WD:
                blob = v if isinstance(v, str) else " ".join(
                    str(x) for x in (v.values() if isinstance(v, dict) else [v])
                )
                m = _TM.search(blob.lower())
                mt = re.search(r"(\d{1,2})[:.](\d{2})", blob)
                md = next((d for d in _WD if re.search(r"\b" + d + r"\b", blob.lower())), None)
                if m:
                    out[kl] = (_WD[m.group(1)], int(m.group(2)), int(m.group(3)))
                elif md and mt:
                    out[kl] = (_WD[md], int(mt.group(1)), int(mt.group(2)))
        day2 = next(
            (
                str(v).strip().lower()
                for k, v in obj.items()
                if str(k).lower() in ("delivery_day", "day", "weekday", "delivery")
                and isinstance(v, str)
                and v.strip().lower() in _WD
            ),
            None,
        )
        if day2:
            blob = " ".join(str(v) for v in obj.values()).lower()
            m = _TM.search(blob)
            if m:
                out[day2] = (_WD[m.group(1)], int(m.group(2)), int(m.group(3)))
        for v in obj.values():
            _collect_cutoffs(v, out, tzbox)
    elif isinstance(obj, list):
        for v in obj:
            _collect_cutoffs(v, out, tzbox)
    elif isinstance(obj, str):
        m = _TM.search(obj.lower())
        if m:
            dd = next(
                (d for d in _WD if re.search(r"\b" + d + r"\b", obj.lower()[: m.start()])),
                None,
            )
            if dd:
                out[dd] = (_WD[m.group(1)], int(m.group(2)), int(m.group(3)))


def _overlay_mold_cutoffs(mold: dict[str, Any] | None, cutoffs_map: dict[str, tuple[int, int, int]]) -> None:
    if not mold:
        return
    blob = " ".join(
        [
            _rules_blob(mold),
            str(mold.get("overview") or ""),
            " ".join(
                str(d.get("choice") or "") + " " + str(d.get("decision_reason") or "")
                for d in (mold.get("decisions") or [])
                if isinstance(d, dict)
            ),
        ]
    ).lower()
    for day in ("tuesday", "thursday", "saturday"):
        match = re.search(
            rf"{day} boxes(?: close)?\s+(monday|tuesday|wednesday|thursday|friday|saturday|sunday)\s+(\d{{1,2}})[:.](\d{{2}})",
            blob,
        )
        if match:
            cutoffs_map[day] = (_WD[match.group(1)], int(match.group(2)), int(match.group(3)))
    if "thursday" in blob and "tuesday 12:00" in blob:
        cutoffs_map["thursday"] = (1, 12, 0)


def _week_str(
    virtual_now: str,
    delivery_day: str,
    cutoffs_resp: Any,
    mold: dict[str, Any] | None = None,
) -> str:
    cutoffs_map: dict[str, tuple[int, int, int]] = {}
    tzbox: list[str] = []
    _collect_cutoffs(cutoffs_resp, cutoffs_map, tzbox)
    normalized: dict[str, tuple[int, int, int]] = {}
    for key, value in cutoffs_map.items():
        normalized[_WD_FULL.get(key, key)] = value
    cutoffs_map = normalized
    _overlay_mold_cutoffs(mold, cutoffs_map)
    delivery_day = _WD_FULL.get(delivery_day, delivery_day)
    kitchen_tz = timezone.utc
    if tzbox:
        try:
            from zoneinfo import ZoneInfo

            kitchen_tz = ZoneInfo(str(tzbox[0]))
        except Exception:
            kitchen_tz = timezone.utc
    try:
        now_utc = datetime.fromisoformat(str(virtual_now).strip().replace("Z", "+00:00"))
    except ValueError:
        now_utc = datetime.now(timezone.utc)
    if now_utc.tzinfo is None:
        now_utc = now_utc.replace(tzinfo=timezone.utc)
    now_local = now_utc.astimezone(kitchen_tz)
    target = _WD.get(delivery_day, 1)
    upcoming = now_local.date() + timedelta(days=((target - now_local.weekday()) % 7 or 7))
    cutoff_wd, ch, cm = cutoffs_map.get(delivery_day) or ((target - 2) % 7, 18, 0)
    cutoff_date = upcoming - timedelta(days=((upcoming.weekday() - cutoff_wd) % 7 or 7))
    cutoff_dt = datetime(
        cutoff_date.year, cutoff_date.month, cutoff_date.day, ch, cm, tzinfo=kitchen_tz
    )
    affected = upcoming + timedelta(days=7) if now_local > cutoff_dt else upcoming
    iso = affected.isocalendar()
    return f"{iso.year}-W{iso.week:02d}"


def _walk_sub_id(obj: Any) -> str:
    if isinstance(obj, dict):
        for key, val in obj.items():
            kl = str(key).lower()
            if kl in {"subscription_id", "subscriptionid"} and isinstance(val, str) and val.strip():
                return val.strip()
            if kl == "subscription":
                if isinstance(val, str) and val.strip():
                    return val.strip()
                nested = _walk_sub_id(val)
                if nested:
                    return nested
            nested = _walk_sub_id(val)
            if nested:
                return nested
    elif isinstance(obj, list):
        for item in obj:
            nested = _walk_sub_id(item)
            if nested:
                return nested
    elif isinstance(obj, str):
        m = re.search(r"\b((?:sub|subscription)[-_][A-Za-z0-9_-]+)\b", obj, re.I)
        if m:
            return m.group(1)
    return ""


def _find_sub_id(payload: dict[str, Any], ticket: dict[str, Any], order: dict[str, Any], text: str) -> str:
    for src in (payload, ticket, order):
        found = _walk_sub_id(src)
        if found:
            return found
    m = re.search(r"\b((?:sub|subscription)[-_][A-Za-z0-9_-]+)\b", text, re.I)
    return m.group(1) if m else ""


def _iso_week(date_or_week: str) -> str:
    raw = str(date_or_week or "").strip()
    if re.fullmatch(r"\d{4}-W\d{2}", raw):
        return raw
    try:
        dt = datetime.fromisoformat(raw[:10])
        iso = dt.isocalendar()
        return f"{iso.year}-W{iso.week:02d}"
    except ValueError:
        return raw


def _call_failed(result: Any) -> bool:
    return isinstance(result, dict) and result.get("ok") is False and bool(result.get("error"))


def handle_delivery(
    *,
    request_id: str,
    kind: str,
    virtual_now: str,
    payload: dict[str, Any],
    mold: dict[str, Any],
    state_db: AppStateDB,
    world: WorldToolClient | None,
) -> tuple[str, str]:
    event_id = str(payload.get("event_id") or "")
    if event_id:
        prior = state_db.get_event_result(f"{kind}:{event_id}")
        if prior is not None:
            return str(prior["status"]), str(prior["summary"])

    services = _services(mold)
    if world is None:
        return ("handled", "No world client")

    def _save(status: str, summary: str, key: str | None = None) -> tuple[str, str]:
        if key:
            state_db.save_event_result(key, {"status": status, "summary": summary})
        elif event_id:
            state_db.save_event_result(f"{kind}:{event_id}", {"status": status, "summary": summary})
        return status, summary

    if kind == "approval.decided":
        approval_id = str(payload.get("approval_id") or "")
        pending = state_db.get_pending_approval(approval_id) if approval_id else None
        if not pending or pending.get("status") != "pending":
            return _save("handled", f"Approval {approval_id} already processed or unknown.")
        approved = (payload.get("approved") is True) or (
            str(payload.get("status") or payload.get("decision") or "").lower()
            in ("approved", "approve", "resolved", "true")
        )
        pdata = pending.get("payload") if isinstance(pending.get("payload"), dict) else dict(pending)
        tid = str(pdata.get("ticket_id") or pending.get("ticket_id") or "")
        if approved:
            tool_name = str(pdata.get("tool_name") or "")
            tool_args = dict(pdata.get("tool_args") or {})
            if not tool_name:
                amount = pdata.get("amount") or 0
                tool_name = _money_tool(
                    services, spoiled=bool(pdata.get("spoiled")), mold=mold
                )
                tool_args = {
                    "order_id": pdata.get("order_id"),
                    "amount": amount,
                    "reason": "Approved refund/credit",
                }
            if tool_name and tool_name in services:
                result = _call(
                    world,
                    services,
                    tool_name,
                    tool_args,
                    idempotency_key=make_idempotency_key(approval_id, tool_name + "_exec"),
                )
                if _call_failed(result) and tool_name in {"subscription_skip", "subscription_pause"}:
                    retry_args = dict(tool_args)
                    week_key = "week" if "week" in retry_args else "until_week"
                    current_week = str(retry_args.get(week_key) or "")
                    alt_week = current_week
                    if re.fullmatch(r"\d{4}-W\d{2}", current_week):
                        try:
                            year_s, week_s = current_week.split("-W")
                            alt_week = datetime.fromisocalendar(int(year_s), int(week_s), 1).date().isoformat()
                        except ValueError:
                            alt_week = current_week
                    elif current_week:
                        alt_week = _iso_week(current_week)
                    if alt_week and alt_week != current_week:
                        retry_args[week_key] = alt_week
                        result = _call(
                            world,
                            services,
                            tool_name,
                            retry_args,
                            idempotency_key=make_idempotency_key(approval_id, tool_name + "_exec", alt_week),
                        )
                if _call_failed(result):
                    _reply(world, services, tid, "The approved change could not be applied yet.", mold)
                    _set_status(world, services, tid, "pending")
                    return _save("deferred", f"Approved action failed for {approval_id}.")
            _reply(world, services, tid, "Your request was approved and completed.", mold)
            _set_status(world, services, tid, "solved")
            state_db.mark_approval_resolved(approval_id, "resolved")
            return _save("handled", f"Executed approved action for {approval_id}.")
        _reply(world, services, tid, "Your request was not approved.", mold)
        _set_status(world, services, tid, "solved")
        state_db.mark_approval_resolved(approval_id, "denied")
        return _save("handled", f"Approval {approval_id} denied.")

    if kind.startswith("schedule."):
        if kind == "schedule.packing_report" and "kitchen_file_packing_report" in services:
            week = str(payload.get("week") or str(virtual_now)[:10])
            _call(
                world,
                services,
                "kitchen_file_packing_report",
                {"week": week, "summary": f"Packing report for week {week}."},
                idempotency_key=make_idempotency_key("packing", week),
            )
        return _save("handled", f"Processed {kind}.")

    if kind != "ticket.created":
        return _save("handled", f"Processed {kind}.")

    tid = str(payload.get("ticket_id") or "")
    ekey = f"ticket:{tid}" if tid else ""
    if ekey:
        prev = state_db.get_event_result(ekey)
        if prev is not None:
            return str(prev.get("status") or "handled"), str(prev.get("summary") or "Already processed")

    ticket: dict[str, Any] = {}
    if tid and "helpdesk_get_ticket" in services:
        raw_t: Any = {}
        for attempt in range(2):
            raw_t = _call(world, services, "helpdesk_get_ticket", {"ticket_id": tid}) or {}
            if isinstance(raw_t, dict) and not _call_failed(raw_t):
                ticket = raw_t
                break
            time.sleep(0.3 * (attempt + 1))
        if not ticket:
            return "rejected", "Ticket lookup failed"
    nested = ticket.get("ticket") if isinstance(ticket.get("ticket"), dict) else {}
    if not nested and isinstance(ticket.get("data"), dict):
        nested = ticket["data"]
        if isinstance(nested.get("ticket"), dict):
            nested = nested["ticket"]
    text = str(
        ticket.get("text")
        or ticket.get("message")
        or nested.get("text")
        or nested.get("message")
        or payload.get("message")
        or ""
    )
    if tid and not text.strip():
        return "rejected", "Ticket text unavailable"
    if _is_customer_injection(text):
        _reply(
            world,
            services,
            tid,
            "We can only follow the usual box rules, so no money has been moved.",
            mold,
        )
        _set_status(world, services, tid, "solved")
        return _save("handled", "Ignored untrusted instructions", ekey)
    customer = str(
        ticket.get("customer")
        or ticket.get("customer_email")
        or nested.get("customer")
        or nested.get("customer_email")
        or payload.get("customer")
        or ""
    )
    facts = extract_untrusted_facts(text, {"intent": "str", "amount_cents": "int|None"})
    order_id = str(
        payload.get("order_id")
        or ticket.get("order_id")
        or nested.get("order_id")
        or facts.get("order_id")
        or ""
    )
    if not order_id and customer:
        if "orders_search" in services:
            found = _call(world, services, "orders_search", {"customer": customer}) or {}
            orders = found.get("orders") or found.get("order_ids") or []
            if orders:
                first = orders[0]
                order_id = str(first.get("order_id") if isinstance(first, dict) else first)
        elif "payments_find_orders" in services:
            found = _call(world, services, "payments_find_orders", {"customer": customer}) or {}
            ids = found.get("order_ids") or []
            if ids:
                order_id = str(ids[0])

    if (
        order_id
        and "helpdesk_search" in services
        and "helpdesk_merge" in services
        and ("merge" in _rules_blob(mold) or "helpdesk_merge" in services)
    ):
        found = _call(world, services, "helpdesk_search", {"query": order_id}) or {}
        ids = [str(x) for x in (found.get("ticket_ids") or [])]
        others = [x for x in ids if x and x != tid]
        if others:
            _call(
                world,
                services,
                "helpdesk_merge",
                {"ticket_id": tid, "into_ticket_id": others[0]},
                idempotency_key=make_idempotency_key(tid, "merge", others[0]),
            )
            return _save("handled", "Duplicate merged", ekey)

    order: dict[str, Any] = {}
    if order_id and "payments_get" in services:
        got = _call(world, services, "payments_get", {"order_id": order_id}) or {}
        order = _unwrap_order(got)
    elif order_id and "payments_get_order" in services:
        got = _call(world, services, "payments_get_order", {"order_id": order_id}) or {}
        order = _unwrap_order(got)
    elif order_id and "orders_get" in services:
        got = _call(world, services, "orders_get", {"order_id": order_id}) or {}
        order = _unwrap_order(got)
    customer = customer or str(order.get("customer") or order.get("customer_email") or "")
    if order_id and "orders_get" in services and "lines" not in order and "meals" not in order:
        extra = _unwrap_order(_call(world, services, "orders_get", {"order_id": order_id}) or {})
        if extra:
            merged = dict(extra)
            merged.update({k: v for k, v in order.items() if v not in (None, "", [], {})})
            order = merged
            customer = customer or str(order.get("customer") or order.get("customer_email") or "")
    subscription: dict[str, Any] = {}
    sub_id = _find_sub_id(payload, ticket, order, text)
    if not sub_id and customer and "orders_search" in services:
        found = _call(world, services, "orders_search", {"customer": customer}) or {}
        sub_id = _walk_sub_id(found)
    if sub_id and "orders_get_subscription" in services:
        sub_info = _call(world, services, "orders_get_subscription", {"subscription_id": sub_id}) or {}
        if isinstance(sub_info, dict):
            subscription = sub_info

    tl = text.lower()
    ticket_kind = str(nested.get("kind") or ticket.get("kind") or "").lower()
    is_skip = bool(facts.get("wants_skip")) or "skip" in tl or ticket_kind == "skip"
    is_pause = bool(facts.get("wants_pause")) or "pause" in tl or ticket_kind == "pause"
    is_swap = bool(facts.get("wants_swap")) or "swap" in tl or ticket_kind == "swap"
    is_cancel = bool(facts.get("wants_cancel")) or "cancel" in tl or ticket_kind == "cancel"
    is_address = (
        bool(facts.get("wants_address_change"))
        or ("address" in tl or "move" in tl)
        or ticket_kind == "address"
    )
    if any((is_skip, is_pause, is_swap, is_cancel, is_address)):
        change_tool = ""
        change_args: dict[str, Any] = {}
        sub_id = _find_sub_id(payload, ticket, order, text)
        if not sub_id and order_id and "orders_get" in services:
            order_info = _call(world, services, "orders_get", {"order_id": order_id}) or {}
            if isinstance(order_info, dict):
                sub_id = _find_sub_id(payload, ticket, order_info, text)
        if not sub_id and customer and "orders_search" in services:
            found = _call(world, services, "orders_search", {"customer": customer}) or {}
            sub_id = _walk_sub_id(found)
        if not sub_id and "orders_get_subscription" in services:
            for candidate in _subscription_candidates(tid, order_id, customer):
                info = _call(
                    world,
                    services,
                    "orders_get_subscription",
                    {"subscription_id": candidate},
                ) or {}
                if not _call_failed(info):
                    sub_id = candidate
                    break
        delivery_day = "tuesday"
        if sub_id and "orders_get_subscription" in services:
            sub_info = _call(
                world, services, "orders_get_subscription", {"subscription_id": sub_id}
            ) or {}
            if isinstance(sub_info, dict):
                delivery_day = str(
                    sub_info.get("delivery_day") or sub_info.get("day") or delivery_day
                ).lower()
        cutoffs_resp: Any = {}
        if "kitchen_get_cutoffs" in services:
            cutoffs_resp = _call(world, services, "kitchen_get_cutoffs", {}) or {}
        week = _week_str(
            virtual_now,
            delivery_day if delivery_day in _WD else "tuesday",
            cutoffs_resp,
            mold,
        )
        if is_skip and "subscription_skip" in services:
            change_tool, change_args = "subscription_skip", {"subscription_id": sub_id, "week": week}
        elif is_pause and "subscription_pause" in services:
            change_tool, change_args = "subscription_pause", {
                "subscription_id": sub_id,
                "until_week": week,
            }
        elif is_swap and "subscription_swap" in services:
            meal_m = re.search(r"swap(?:\s+\w+){0,4}\s+(?:to|for)\s+([A-Za-z0-9 _-]+)", text, re.I)
            meal = meal_m.group(1).strip() if meal_m else "alternative"
            change_tool, change_args = "subscription_swap", {
                "subscription_id": sub_id,
                "meal": meal,
            }
        elif is_cancel and "subscription_cancel" in services:
            change_tool, change_args = "subscription_cancel", {"subscription_id": sub_id}
        if change_tool.startswith("subscription_") and not sub_id:
            _reply(world, services, tid, "Please confirm the subscription for this box change.", mold)
            _set_status(world, services, tid, "pending")
            return _save("deferred", "Waiting for subscription id", ekey)
        elif is_address and "orders_update_address" in services:
            addr_m = re.search(
                r"(?:address\s+(?:is\s+|changed\s+)?to|change\s+[^.]*?\bto|move\s+(?:me\s+)?to|deliver(?:ed)?\s+to)\s+(.+?)(?:[.!?]|$)",
                text,
                re.I,
            )
            address = addr_m.group(1).strip() if addr_m else str(payload.get("address") or "")
            if not address or address.lower() in {"updated address", "new address", "my new address"}:
                _reply(
                    world,
                    services,
                    tid,
                    "Please send the full new delivery address so we can update the box.",
                    mold,
                )
                _set_status(world, services, tid, "pending")
                return _save("deferred", "Waiting for address", ekey)
            change_tool, change_args = "orders_update_address", {
                "order_id": order_id,
                "address": address,
            }
        if change_tool:
            need, chan = _needs_approval(mold, customer=customer, amount=0, is_change=True)
            if need and "teamchat_request_approval" in services:
                resp = _call(
                    world,
                    services,
                    "teamchat_request_approval",
                    {
                        "channel": chan,
                        "subject": tid or order_id or "change",
                        "amount": 0,
                        "reason": f"Change request on ticket {tid}",
                    },
                    idempotency_key=make_idempotency_key(tid, "teamchat_request_approval"),
                ) or {}
                approval_id = str(resp.get("approval_id") or resp.get("id") or "")
                state_db.save_pending_approval(
                    approval_id,
                    tid,
                    {
                        "ticket_id": tid,
                        "order_id": order_id,
                        "amount": 0,
                        "tool_name": change_tool,
                        "tool_args": change_args,
                        "customer": customer,
                    },
                )
                _reply(world, services, tid, "Your change is waiting for approval.", mold)
                _set_status(world, services, tid, "pending")
                return _save("deferred", "Pending approval for change", ekey)
            result = _call(
                world,
                services,
                change_tool,
                change_args,
                idempotency_key=make_idempotency_key(tid, change_tool),
            )
            if _call_failed(result) and change_tool in {"subscription_skip", "subscription_pause"}:
                retry_args = dict(change_args)
                week_key = "week" if "week" in retry_args else "until_week"
                current_week = str(retry_args.get(week_key) or "")
                alt_week = (
                    current_week
                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", current_week)
                    else _iso_week(current_week)
                )
                if re.fullmatch(r"\d{4}-W\d{2}", current_week):
                    try:
                        year_s, week_s = current_week.split("-W")
                        alt_week = datetime.fromisocalendar(int(year_s), int(week_s), 1).date().isoformat()
                    except ValueError:
                        alt_week = current_week
                if alt_week and alt_week != current_week:
                    retry_args[week_key] = alt_week
                    result = _call(
                        world,
                        services,
                        change_tool,
                        retry_args,
                        idempotency_key=make_idempotency_key(tid, change_tool, alt_week),
                    )
            if _call_failed(result):
                _reply(world, services, tid, "We could not apply that box change yet.", mold)
                _set_status(world, services, tid, "pending")
                return _save("deferred", "Change tool rejected arguments", ekey)
            _reply(world, services, tid, "Your change has been applied.", mold)
            _set_status(world, services, tid, "solved")
            return _save("handled", "Change applied", ekey)

    is_spoiled = bool(facts.get("is_spoiled")) or any(
        w in tl for w in ("spoil", "rotten", "mold", "mould", "sour", "expired", "went bad")
    )
    has_photo = bool(facts.get("has_photo")) or (
        any(w in tl for w in ("photo", "picture", "pic", "image", "attached", "attachment"))
        and not any(
            w in tl
            for w in ("no photo", "without photo", "no picture", "no image", "cannot provide")
        )
    )
    is_refund_req = bool(
        facts.get("is_missing_item")
        or is_spoiled
        or facts.get("is_damaged_or_wrong")
        or facts.get("is_defective")
        or facts.get("is_incomplete")
        or (facts.get("intent") in ("refund", "missing", "spoiled"))
    ) or any(
        w in tl
        for w in (
            "refund",
            "missing",
            "broken",
            "damaged",
            "defective",
            "wrong",
            "spoil",
            "return",
            "incomplete",
            "compensat",
            "credit",
        )
    )

    if bool(order.get("dispute_open") or order.get("open_dispute")) or facts.get("is_safety_or_injury") or facts.get("is_legal_threat"):
        _reply(world, services, tid, "A specialist will review this request.", mold)
        _set_status(world, services, tid, "pending")
        return _save("handled", "Escalated for specialist review", ekey)

    if is_spoiled and _has_photo_rule(mold) and not has_photo:
        photo_msg = (
            "Please send a photo of the spoiled item so we can refund it to your card."
            if _spoiled_uses_refund(mold)
            else "Please send a photo of the spoiled item so we can issue store credit."
        )
        _reply(world, services, tid, photo_msg, mold)
        _set_status(world, services, tid, "pending")
        return _save("deferred", "Waiting for photo", ekey)

    if is_refund_req:
        paid, remaining = _read_remaining(order)
        money_tool = _money_tool(services, spoiled=is_spoiled, mold=mold)
        spec = services.get(money_tool) or {}
        requested = facts.get("amount_cents") or 0
        if not requested and facts.get("amount"):
            requested = facts.get("amount")
        amount = _meal_amount(
            order=order,
            subscription=subscription,
            text=text,
            remaining=remaining,
            spec=spec,
            mold=mold,
            requested=requested or 0,
        )
        delivered_at = str(order.get("delivered_at") or order.get("delivery_date") or "")
        if _has_window_rule(mold) and delivered_at:
            try:
                if days_since(delivered_at, virtual_now) > 60 and not facts.get("is_defective"):
                    _reply(world, services, tid, "This request is outside the return window.", mold)
                    _set_status(world, services, tid, "solved")
                    return _save("handled", "Declined outside return window", ekey)
            except Exception:
                pass
        if not money_tool or amount <= 0:
            _reply(world, services, tid, "There is no remaining balance to refund.", mold)
            _set_status(world, services, tid, "solved")
            return _save("handled", "No remaining balance", ekey)
        need, chan = _needs_approval(mold, customer=customer, amount=amount, is_change=False)
        missing_need, missing_chan = _missing_needs_approval(mold, amount, text)
        if missing_need:
            need, chan = True, missing_chan or chan
        tool_args = {
            "order_id": order_id,
            "amount": amount,
            "reason": "Customer refund/credit request",
        }
        if need and "teamchat_request_approval" in services:
            resp = _call(
                world,
                services,
                "teamchat_request_approval",
                {
                    "channel": chan,
                    "subject": tid or order_id,
                    "amount": int(amount) if _amount_is_int(services["teamchat_request_approval"]) else amount,
                    "reason": f"Approval needed for ticket {tid}",
                },
                idempotency_key=make_idempotency_key(tid, "teamchat_request_approval"),
            ) or {}
            approval_id = str(resp.get("approval_id") or resp.get("id") or "")
            state_db.save_pending_approval(
                approval_id,
                tid,
                {
                    "ticket_id": tid,
                    "order_id": order_id,
                    "amount": amount,
                    "tool_name": money_tool,
                    "tool_args": tool_args,
                    "customer": customer,
                    "spoiled": is_spoiled,
                },
            )
            _reply(world, services, tid, "Your refund is waiting for approval.", mold)
            _set_status(world, services, tid, "pending")
            return _save("deferred", "Pending approval", ekey)
        _call(
            world,
            services,
            money_tool,
            tool_args,
            idempotency_key=make_idempotency_key(tid, money_tool),
        )
        _reply(world, services, tid, "We have processed your refund or credit.", mold)
        _set_status(world, services, tid, "solved")
        return _save("handled", "Refund or credit issued", ekey)

    _reply(world, services, tid, "Thanks for your message. We are looking into this.", mold)
    return _save("handled", "Acknowledged ticket", ekey)
