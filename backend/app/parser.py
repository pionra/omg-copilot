"""Rule-based extraction of the first calendar normalization fields."""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path
from typing import Any

from .contracts import ParseInput, ParseOutput
from .review import review_event

_STATUS_SUFFIXES = ("취소예정", "예정", "취소")
_NON_WORK_KEYWORDS = ("오프", "off", "휴가", "휴무", "학교", "종업식", "결혼식", "회의")
_OVERSEAS_KEYWORDS_PATH = Path(__file__).with_name("overseas_keywords.json")


def load_overseas_keywords(path: Path | None = None) -> frozenset[str]:
    """Load overseas matching terms and fail explicitly when config is unusable."""
    config_path = path or _OVERSEAS_KEYWORDS_PATH
    try:
        payload = json.loads(config_path.read_text(encoding="utf-8"))
    except FileNotFoundError as exc:
        raise FileNotFoundError(
            f"Overseas keyword configuration is missing: {config_path}"
        ) from exc
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(
            f"Overseas keyword configuration could not be loaded: {config_path}"
        ) from exc
    keywords = payload.get("keywords") if isinstance(payload, dict) else None
    if (
        not isinstance(keywords, list)
        or not keywords
        or any(not isinstance(keyword, str) or not keyword.strip() for keyword in keywords)
    ):
        raise ValueError(f"Overseas keyword configuration has invalid keywords: {config_path}")
    return frozenset(keywords)


_OVERSEAS_KEYWORDS = load_overseas_keywords()


def _title(raw: dict[str, Any]) -> str:
    value = raw.get("summary", raw.get("title", ""))
    return value if isinstance(value, str) else ""


def _quote(raw: dict[str, Any]) -> int | None:
    """Extract the supply-price quote; a trailing ``+VAT`` is separate."""
    description = raw.get("description", "")
    if not isinstance(description, str) or description.strip() == "This is an event reminder":
        return None
    lines = [line.strip() for line in description.replace("\u00a0", " ").splitlines()]
    for line in reversed(lines):
        # The final line is conventionally ``supply price+VAT``.  The first
        # number is the quote used for margin calculations (SPEC 5.7).
        match = re.search(r"(\d+)\s*(?:\+|$)", line)
        if match:
            return int(match.group(1))
    return None


def _start_date(raw: dict[str, Any]) -> str | None:
    start = raw.get("start")
    if isinstance(start, dict):
        value = start.get("date", start.get("dateTime"))
        return value[:10] if isinstance(value, str) and len(value) >= 10 else None
    return start[:10] if isinstance(start, str) and len(start) >= 10 else None


def _status_and_title(title: str) -> tuple[str, str]:
    """Return status and title with one terminal status marker removed."""
    candidate = title.rstrip()
    for status in _STATUS_SUFFIXES:
        if re.search(rf"-\s*{re.escape(status)}\s*$", candidate):
            return status, re.sub(rf"\s*-\s*{re.escape(status)}\s*$", "", candidate).rstrip()
    return "확정", candidate


def _category(title: str) -> tuple[str, list[str]]:
    normalized = title.strip()
    if re.search(r"-\s*(문|진성)\s*$", normalized):
        return "음향", ["음향 제외"]
    if "위버스" in normalized:
        return "송출", ["송출 제외"]
    lowered = normalized.casefold()
    if any(keyword.casefold() in lowered for keyword in _NON_WORK_KEYWORDS):
        return "비업무", ["비업무 제외"]
    return "중계", []


def _split_hyphens(value: str) -> list[str]:
    parts: list[str] = []
    start = 0
    depth = 0
    for index, char in enumerate(value):
        if char == "(":
            depth += 1
        elif char == ")":
            depth = max(0, depth - 1)
        elif char == "-" and depth == 0:
            parts.append(value[start:index])
            start = index + 1
    parts.append(value[start:])
    return [part.strip() for part in parts if part.strip()]


def _items(group: str) -> list[tuple[str, str | None]]:
    """Extract dot/comma/space-separated name and parenthesized detail pairs."""
    cleaned = re.sub(r"[.,]", "\n", group)
    cleaned = re.sub(r"\s+(?=[^\s()]+\([^)]*\))", "\n", cleaned)
    result: list[tuple[str, str | None]] = []
    for line in cleaned.splitlines():
        token = line.strip()
        if not token:
            continue
        match = re.fullmatch(r"([^()\s]+)(?:\(([^()]*)\))?", token)
        if match:
            name = match.group(1)
            # A bare number in the location field is a day/address/other
            # notation, never a person. Amounts remain valid in parentheses.
            if name.isdigit():
                continue
            result.append((name, match.group(2)))
    return result


def _amount(detail: str | None) -> tuple[int | None, str | None]:
    if detail is None:
        return None, None
    role_match = re.fullmatch(r"(짐벌|장비)\s*(\d+)?", detail)
    if role_match:
        return (int(role_match.group(2)) if role_match.group(2) else None), role_match.group(1)
    if re.fullmatch(r"\d+", detail):
        return int(detail), None
    dolly_match = re.fullmatch(r"(?:달리|dolly)\s*(\d+)", detail, re.IGNORECASE)
    if dolly_match:
        return int(dolly_match.group(1)), "달리"
    return None, None


def _location_fields(location: str, title: str) -> tuple[dict[str, Any], list[str]]:
    td: list[dict[str, Any]] = []
    pay: list[dict[str, Any]] = []
    internal: list[str] = []
    vendor: list[str] = []
    flags: list[str] = []
    groups = _split_hyphens(location)
    first_items = _items(groups[0]) if groups else []
    td_items = [
        (name, detail) for name, detail in first_items if detail and detail.startswith("TD")
    ]
    for td_name, td_detail in td_items:
        fee_match = re.fullmatch(r"TD\s*-\s*(\d+)", td_detail)
        td.append({"name": td_name, "fee": int(fee_match.group(1)) if fee_match else None})
    data_groups = groups[1:] if td_items else groups
    pay_group_seen = False
    for group in data_groups:
        entries = _items(group)
        has_pay_entry = any(
            _amount(detail)[0] is not None or _amount(detail)[1] for _, detail in entries
        )
        for name, detail in entries:
            if name == "규" and detail is None:
                flags.append("미지급 감독: 규")
                continue
            amount, role = _amount(detail)
            if name == "형달팀" or name == "형달":
                if name not in vendor:
                    vendor.append(name)
                continue
            if name.startswith("TK") or name.startswith("드론"):
                if amount is not None:
                    pay.append({"name": name, "amount": amount, "kind": "장비비"})
                continue
            if has_pay_entry and not pay_group_seen:
                item: dict[str, Any] = {"name": name, "amount": amount, "kind": "인건비"}
                if role:
                    item["role"] = role
                pay.append(item)
                if amount is None:
                    flags.append("금액 없음")
                elif amount == 0:
                    flags.append("금액 0")
            elif pay_group_seen and (amount is not None or role):
                item = {"name": name, "amount": amount, "kind": "인건비"}
                if role:
                    item["role"] = role
                pay.append(item)
                flags.append("내부직원 자리에 금액")
            elif not pay_group_seen and amount is not None:
                pay.append({"name": name, "amount": amount, "kind": "인건비"})
            elif name:
                internal.append(name)
        if has_pay_entry:
            pay_group_seen = True
    if not td_items and first_items and not groups[0].strip().startswith("형달"):
        # A standalone 감독 표기 is a placement-only director, not internal staff.
        for first_name, detail in first_items:
            if first_name == "규" and detail is None and first_name in internal:
                internal.remove(first_name)
                flags.append("미지급 감독: 규")
    if any("-" in group for group in groups):
        for group in groups:
            for extra_name, detail in _items(group):
                if (
                    detail
                    and _amount(detail)[0] is not None
                    and group != groups[0]
                    and extra_name not in [p["name"] for p in pay]
                ):
                    flags.append("내부직원 자리에 금액")
    if "형달팀" in location or ("형달" in title and "형달" not in vendor):
        vendor = ["형달팀"]
    return {
        "td": td,
        "pay": pay,
        "internal": internal,
        "vendor": vendor,
        "overseas": any(word in title for word in _OVERSEAS_KEYWORDS),
    }, flags


def _pm(title: str, category: str) -> str | None:
    if category != "중계":
        return None
    match = re.search(r"-\s*([^\s().,-]+)", title)
    return match.group(1) if match else None


class CalendarParser:
    """Parse raw Calendar API-like events without mutating the input."""

    def parse(self, event: ParseInput) -> ParseOutput:
        raw = event["raw"]
        title = _title(raw)
        status, title_without_status = _status_and_title(title)
        category, flags = _category(title_without_status)
        if status != "확정":
            flags = [*flags, status]
        location_fields, location_flags = _location_fields(
            raw.get("location", "") if isinstance(raw.get("location", ""), str) else "",
            title_without_status,
        )
        normalized = {
            "category": category,
            "pm": _pm(title_without_status, category),
            "status": status,
            **location_fields,
            "quote": _quote(raw),
            "flags": [*flags, *location_flags],
        }
        if (
            normalized["category"] == "중계"
            and not normalized["td"]
            and normalized["pm"] in {"추", "쩐", "종경"}
        ):
            normalized["td"] = [
                {
                    "name": normalized["pm"],
                    "fee": None,
                    "inferred": True,
                }
            ]
        normalized["unpaid_directors"] = [
            value.removeprefix("미지급 감독: ")
            for value in normalized["flags"]
            if value.startswith("미지급 감독: ")
        ]
        start_date = _start_date(raw)
        normalized["settlement_month"] = start_date[:7] if start_date else None
        normalized["in_settlement"] = (
            normalized["category"] == "중계" and normalized["status"] == "확정"
        )
        review = review_event({"raw": raw, "normalized": normalized})
        normalized["review"] = review
        normalized["missing"] = copy.deepcopy(review["missing"])
        return {"raw": copy.deepcopy(raw), "normalized": normalized}


def normalized_to_expect(normalized: dict[str, Any]) -> dict[str, Any]:
    """Project output to the stable golden-case schema.

    Keep the projection explicit so parser-internal fields cannot leak into the
    golden comparison contract.
    """
    return {
        "category": normalized.get("category"),
        "pm": normalized.get("pm"),
        "status": normalized.get("status"),
        "td": normalized.get("td", []),
        "pay": normalized.get("pay", []),
        "internal": normalized.get("internal", []),
        "vendor": normalized.get("vendor", []),
        "overseas": normalized.get("overseas", False),
        "quote": normalized.get("quote"),
        "flags": list(normalized.get("flags", [])),
        "unpaid_directors": list(normalized.get("unpaid_directors", [])),
        "settlement_month": normalized.get("settlement_month"),
        "in_settlement": normalized.get("in_settlement", False),
        "missing": list(normalized.get("missing", [])),
    }
