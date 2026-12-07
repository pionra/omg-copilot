"""Deterministic settlement calculation and month-close persistence."""
from __future__ import annotations

import hashlib
import hmac
import os
from collections import defaultdict
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.orm import Session

from .config import settings
from .event_range import event_start, settlement_months
from .models import SettlementLine, SettlementPeriod

ALLOWED_SETTLEMENT_MONTHS = settlement_months(settings().event_range)


def allowed_settlement_months() -> tuple[str, ...]:
    """Read the current configured event window when validating or serving API."""
    return settlement_months(settings().event_range)


def validate_settlement_month(period_month: str) -> str:
    if period_month not in allowed_settlement_months():
        raise ValueError("settlement month is outside the configured event range")
    return period_month


def verify_settlement_password(password: str) -> bool:
    configured = os.getenv("SETTLEMENT_PASSWORD")
    if not configured:
        raise RuntimeError("SETTLEMENT_PASSWORD is not configured")
    return hmac.compare_digest(password, configured)


def settlement_token() -> str:
    configured = os.getenv("SETTLEMENT_PASSWORD")
    if not configured:
        raise RuntimeError("SETTLEMENT_PASSWORD is not configured")
    return hashlib.sha256(f"omg-settlement:{configured}".encode()).hexdigest()


def calculate_settlement(period_month: str, items: list[dict[str, Any]]) -> dict[str, Any]:
    """Calculate one line per person/event/kind, preserving original amounts.

    The parser may emit one person more than once for a multi-day event. Such
    entries are intentionally de-duplicated by event, payee, and kind.
    """
    validate_settlement_month(period_month)
    grouped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for item in items:
        if str(item.get("status", "")) in {"예정", "취소", "취소예정"}:
            continue
        raw_start = item.get("start")
        if isinstance(raw_start, dict):
            candidate = event_start({"start": raw_start})
            if candidate is None or candidate not in settings().event_range:
                continue
        amount = item.get("amount")
        if not isinstance(amount, int) or amount < 0:
            continue
        person = str(item.get("person") or item.get("person_id") or "")
        vendor_id = item.get("vendor_id")
        if not person and not vendor_id:
            continue
        kind = str(item.get("kind", "freelance_labor"))
        payee_key = person or str(vendor_id)
        key = (str(item.get("event_id", "")), payee_key, kind)
        grouped.setdefault(key, {
            "event_id": item.get("event_id"),
            "version_id": item.get("version_id"),
            "version_number": item.get("version_number"),
            "person": person or None,
            "person_id": item.get("person_id"),
            "vendor_id": vendor_id,
            "amount_manwon": amount,
            "kind": kind,
            "settlement_type": item.get("settlement_type"),
        })
    lines = list(grouped.values())
    by_person: dict[str, int] = defaultdict(int)
    by_vendor: dict[str, int] = defaultdict(int)
    for line in lines:
        if line.get("person"):
            by_person[str(line["person"])] += int(line["amount_manwon"])
        elif line.get("vendor_id"):
            by_vendor[str(line["vendor_id"])] += int(line["amount_manwon"])
    return {
        "period_month": period_month,
        "lines": lines,
        "by_person": dict(by_person),
        "by_vendor": dict(by_vendor),
        "total_amount_manwon": sum(int(line["amount_manwon"]) for line in lines),
        "tax_manwon": 0,
        "tax_calculated": False,
    }


def close_period(
    session: Session, period_month: str, items: list[dict[str, Any]]
) -> dict[str, Any]:
    """Persist the exact calculation snapshot before marking a month closed."""
    calculation = calculate_settlement(period_month, items)
    for line in calculation["lines"]:
        has_person = bool(line.get("person_id"))
        has_vendor = bool(line.get("vendor_id"))
        if has_person == has_vendor:
            raise ValueError("each settlement line requires exactly one person_id or vendor_id")
    period = session.query(SettlementPeriod).filter_by(period_month=period_month).one_or_none()
    if period is None:
        period = SettlementPeriod(period_month=period_month, status="draft")
        session.add(period)
        session.flush()
    if period.status == "closed":
        return {
            "status": period.status,
            "period_id": period.id,
            "snapshot": period.calculation_snapshot,
        }

    period.calculation_snapshot = calculation
    period.status = "closed"
    period.closed_at = datetime.now(UTC)
    for line in calculation["lines"]:
        session.add(SettlementLine(
            settlement_period_id=period.id,
            person_id=line.get("person_id"),
            vendor_id=line.get("vendor_id"),
            calendar_event_id=str(line["event_id"]),
            event_version_id=str(line["version_id"]),
            line_kind="vendor" if line["kind"] == "vendor_cost" else line["kind"],
            amount_manwon=int(line["amount_manwon"]),
            settlement_type=line.get("settlement_type"),
            comparison_status="not_checked",
        ))
    session.flush()
    return {"status": period.status, "period_id": period.id, "snapshot": calculation}
