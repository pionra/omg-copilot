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
from .parser import CalendarParser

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
        grouped.setdefault(
            key,
            {
                "event_id": item.get("event_id"),
                "version_id": item.get("version_id"),
                "version_number": item.get("version_number"),
                "person": person or None,
                "person_id": item.get("person_id"),
                "vendor_id": vendor_id,
                "amount_manwon": amount,
                "kind": kind,
                "settlement_type": item.get("settlement_type"),
            },
        )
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


def calculate_settlement_from_events(
    period_month: str, events: list[dict[str, Any]]
) -> dict[str, Any]:
    """Calculate a settlement server-side from the read-only calendar snapshot."""
    validate_settlement_month(period_month)
    parser = CalendarParser()
    items: list[dict[str, Any]] = []
    excluded = 0
    needs_review: list[dict[str, Any]] = []
    evidence: dict[tuple[str, str, str], dict[str, Any]] = {}
    event_evidence: list[dict[str, Any]] = []
    equipment: list[dict[str, Any]] = []
    vendors: list[dict[str, Any]] = []
    equipment_total = 0
    vendor_total = 0
    quote_total = 0
    for raw in events:
        parsed = parser.parse({"raw": raw})
        normalized = parsed["normalized"]
        if normalized.get("settlement_month") != period_month:
            continue
        if not normalized.get("in_settlement"):
            excluded += 1
            continue
        event_id = str(raw.get("id", ""))
        start = raw.get("start", {})
        end = raw.get("end", {})
        marker = (
            raw.get("version") or raw.get("eventVersion") or raw.get("etag") or raw.get("updated")
        )
        base = {
            "event_id": event_id,
            "title": raw.get("summary", ""),
            "start": start.get("dateTime", start.get("date")) if isinstance(start, dict) else start,
            "end": end.get("dateTime", end.get("date")) if isinstance(end, dict) else end,
            "link": raw.get("htmlLink"),
            "version": marker,
            "etag": raw.get("etag"),
            "updated": raw.get("updated"),
        }
        event_evidence.append(base.copy())
        quote = normalized.get("quote")
        if isinstance(quote, int) and quote > 0:
            quote_total += quote
        else:
            needs_review.append(
                {"event_id": event_id, "title": base["title"], "reason": "총 견적 없음"}
            )
        for flag in normalized.get("flags", []):
            if flag not in {"음향 제외", "송출 제외", "비업무 제외", "예정", "취소", "취소예정"}:
                needs_review.append({"event_id": event_id, "title": base["title"], "reason": flag})
        for person in normalized.get("pay", []):
            amount = person.get("amount")
            if not isinstance(amount, int) or amount <= 0:
                needs_review.append(
                    {"event_id": event_id, "title": base["title"], "reason": "금액 0/공란"}
                )
                continue
            kind = "equipment" if person.get("kind") == "장비비" else "freelance_labor"
            if kind == "equipment":
                equipment_total += amount
                equipment.append({**base, "name": person.get("name"), "amount_manwon": amount})
                continue
            items.append(
                {
                    "event_id": event_id,
                    "version_id": marker,
                    "version_number": raw.get("version"),
                    "person": person.get("name"),
                    "amount": amount,
                    "kind": kind,
                }
            )
            evidence[(event_id, str(person.get("name")), kind)] = {**base, "amount_manwon": amount}
        for director in normalized.get("td", []):
            amount = director.get("fee")
            if not isinstance(amount, int) or amount <= 0:
                needs_review.append(
                    {
                        "event_id": event_id,
                        "title": base["title"],
                        "reason": f"미지급 감독: {director.get('name')}",
                    }
                )
                continue
            items.append(
                {
                    "event_id": event_id,
                    "version_id": marker,
                    "version_number": raw.get("version"),
                    "person": director.get("name"),
                    "amount": amount,
                    "kind": "td_fee",
                }
            )
            evidence[(event_id, str(director.get("name")), "td_fee")] = {
                **base,
                "amount_manwon": amount,
            }
        for vendor in normalized.get("vendor", []):
            amount = int(normalized.get("quote") or 0)
            vendor_total += amount
            vendors.append({**base, "name": vendor, "amount_manwon": amount})
            needs_review.append(
                {
                    "event_id": event_id,
                    "title": base["title"],
                    "reason": f"업체 비용 확인: {vendor}",
                }
            )
    result = calculate_settlement(period_month, items)
    for line in result["lines"]:
        line["evidence"] = evidence.get(
            (str(line["event_id"]), str(line["person"]), str(line["kind"]))
        )
    result.update(
        {
            "equipment_total_manwon": equipment_total,
            "vendor_total_manwon": vendor_total,
            "equipment": equipment,
            "vendors": vendors,
            "event_evidence": event_evidence,
            "event_versions": event_evidence,
            "quote_total_manwon": quote_total,
            "labor_ratio_percent": (
                round(
                    sum(
                        int(line["amount_manwon"])
                        for line in result["lines"]
                        if line["kind"] in {"freelance_labor", "td_fee"}
                    )
                    / quote_total
                    * 100,
                    2,
                )
                if quote_total > 0
                else None
            ),
            "equipment_ratio_percent": (
                round(equipment_total / quote_total * 100, 2) if quote_total > 0 else None
            ),
            "needs_review": needs_review,
            "excluded_event_count": excluded,
            "calculated_at": datetime.now(UTC).isoformat(),
        }
    )
    return result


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
        session.add(
            SettlementLine(
                settlement_period_id=period.id,
                person_id=line.get("person_id"),
                vendor_id=line.get("vendor_id"),
                calendar_event_id=str(line["event_id"]),
                event_version_id=str(line["version_id"]),
                line_kind="vendor" if line["kind"] == "vendor_cost" else line["kind"],
                amount_manwon=int(line["amount_manwon"]),
                settlement_type=line.get("settlement_type"),
                comparison_status="not_checked",
            )
        )
    session.flush()
    return {"status": period.status, "period_id": period.id, "snapshot": calculation}
