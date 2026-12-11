"""Tokenized, app-DB-only supplement input workflow."""
# ruff: noqa: E501

from __future__ import annotations

import hashlib
import os
import re
import secrets
from contextlib import nullcontext
from copy import deepcopy
from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from .config import settings
from .contact_mask import mask_text, mask_value
from .db import SessionLocal
from .event_range import event_start
from .models import CalendarEvent, CalendarSource, EventVersion, SupplementLink, SupplementRequest

LINK_TTL = timedelta(days=7)


def _now() -> datetime:
    return datetime.now(UTC)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def parse_supplement_text(raw_text: str) -> dict[str, Any]:
    """Parse predictable ``label: value`` lines while retaining unstructured notes."""
    parsed: dict[str, Any] = {"fields": {}, "notes": []}
    labels = {
        "pm/거래처": "pm",
        "장소": "location",
        "세팅일": "setup_date",
        "세팅": "setup_date",
        "공연일": "performance_date",
        "공연": "performance_date",
        "td": "td",
        "감독": "director",
        "외주 감독": "director",
        "카메라": "camera",
        "견적": "quote",
    }
    for line in raw_text.splitlines():
        line = line.strip()
        if not line:
            continue
        match = re.match(r"^([^:=]+?)\s*(?::|=|는)\s*(.+)$", line)
        if match:
            label, value = match.group(1).strip(), match.group(2).strip()
            if label.casefold() == "기타 메모":
                if value:
                    parsed["notes"].append(value)
                continue
            key = labels.get(label.casefold(), labels.get(label, label))
            parsed["fields"][key] = value
            parsed[key] = value
        else:
            parsed["notes"].append(line)
    parsed["raw_length"] = len(raw_text)
    return parsed


def build_change_proposal(
    raw_event: dict[str, Any], raw_text: str, *, inputter: str = "보완 입력자"
) -> dict[str, Any]:
    """Convert submitted prose into an approval-only SPEC 5 change plan.

    Amounts are parsed here with deterministic regular expressions.  The
    resulting calendar payload is deliberately separate from the audit plan so
    metadata can never be written into Google Calendar by the M4 writer.
    """
    parsed = parse_supplement_text(raw_text)
    before = {
        "summary": str(raw_event.get("summary", "")),
        "location": str(raw_event.get("location", "")),
        "description": str(raw_event.get("description", "")),
    }
    after = dict(before)
    evidence: list[str] = []
    uncertain = False

    title = parsed["fields"].get("제목") or parsed["fields"].get("title")
    if isinstance(title, str) and title.strip():
        after["summary"] = title.strip()
        evidence.append("제목 라벨을 SPEC 5 제목 필드로 변환")

    location = parsed["fields"].get("location")
    money_people = re.findall(
        r"([가-힣A-Za-z][가-힣A-Za-z0-9]*)\s*(?:(장비)\s*포함\s*)?(\d+)\s*만(?:원)?",
        raw_text,
    )
    if money_people:
        parts = [
            f"{name}({('장비' if equipment else '')}{int(amount)})"
            for name, equipment, amount in money_people
        ]
        after["location"] = ".".join(parts)
        evidence.append("인원·만원 금액을 위치 표준 표기로 변환")
    if isinstance(location, str) and location.strip():
        # SPEC v1.9: the venue is the first description line; the location
        # column holds people and pay, so a venue never goes there.
        venue = location.strip()
        lines = after["description"].splitlines()
        if not lines or lines[0].strip() != venue:
            after["description"] = "\n".join([venue, *lines]).strip()
            evidence.append("장소 라벨을 설명 첫 줄(장소)로 추가")

    description_lines: list[str] = []
    labels = (("세팅일|세팅", "세팅일"), ("공연일|공연", "공연일"), ("카메라", "카메라"), ("견적", "견적"))
    for source, target in labels:
        match = re.search(rf"(?:{source})\s*(?::|=|는)?\s*([0-9]+(?:/[0-9]+)?(?:대|만원)?)", raw_text)
        if match:
            value = match.group(1)
            description_lines.append(f"{target}: {value}")
            evidence.append(f"{source} 값을 설명 표준 줄로 추가")
        elif re.search(rf"(?:{source})", raw_text):
            uncertain = True
            description_lines.append(f"{target}: 확인 필요")
    if "확인 필요" in raw_text:
        uncertain = True
    if description_lines:
        existing = after["description"].strip()
        suffix = "\n".join(description_lines)
        after["description"] = f"{existing}\n{suffix}".strip() if existing else suffix

    def description_label(description: str, label: str) -> str:
        for line in description.splitlines():
            match = re.match(rf"^\s*{re.escape(label)}\s*:\s*(.+?)\s*$", line)
            if match:
                return match.group(1)
        return ""

    # Build a human-readable, item-level policy projection.  Venue and dates
    # are safe after the submitter confirms; equipment and amounts stay queued.
    items: list[dict[str, Any]] = []
    parsed_fields = parsed.get("fields", {})
    field_values = {
        "location": location,
        "setup_date": parsed_fields.get("setup_date"),
        "performance_date": parsed_fields.get("performance_date"),
        "camera": parsed_fields.get("camera"),
        "quote": parsed_fields.get("quote"),
    }
    labels_for_items = {
        "location": "장소", "setup_date": "세팅일", "performance_date": "공연일",
        "camera": "카메라", "quote": "견적",
    }
    for key, value in field_values.items():
        if not isinstance(value, str) or not value.strip():
            continue
        confirmation = key in {"camera", "quote"}
        if key == "location":
            before_value = next(
                (line.strip() for line in before["description"].splitlines() if line.strip()),
                "",
            )
            after_value = value.strip()
        elif key in {"setup_date", "performance_date"}:
            label = labels_for_items[key]
            before_value = description_label(before["description"], label)
            after_value = value.strip()
        elif confirmation:
            before_value = description_label(before["description"], labels_for_items[key])
            after_value = f"미반영 후보: {value.strip()}"
        else:
            before_value = before["description"]
            after_value = after["description"]
        items.append({
            "field": key,
            "item": labels_for_items[key],
            "value": value.strip(),
            "before": before_value,
            "after": after_value,
            "policy": "confirmation" if confirmation else "immediate",
            "immediate": not confirmation,
            "requires_confirmation": confirmation,
            "reason": "금액·장비 정보는 관리자 확인 필요" if confirmation else "장소·날짜는 담당자 확인 후 즉시 반영",
        })
    if money_people and not any(item["field"] == "quote" for item in items):
        items.append({
            "field": "quote",
            "item": "견적",
            "value": ", ".join(f"{name} {amount}만원" for name, _, amount in money_people),
            "before": before["location"],
            "after": f"미반영 후보: {', '.join(f'{name} {amount}만원' for name, _, amount in money_people)}",
            "policy": "confirmation",
            "immediate": False,
            "requires_confirmation": True,
            "reason": "금액·장비 정보는 관리자 확인 필요",
        })
    field_status = "needs_confirmation" if uncertain else "pending"
    route, route_reasons = approval_route(before, after, raw_text, uncertain=uncertain)
    plan = {
        field: {
            "before": before[field],
            "after": after[field],
            "input_original": raw_text,
            "evidence": evidence,
            "inputter": inputter,
            "status": field_status,
        }
        for field in ("summary", "location", "description")
        if before[field] != after[field] or raw_text.strip()
    }
    return {
        "summary": after["summary"],
        "location": after["location"],
        "description": after["description"],
        "change_plan": plan,
        "input_original": raw_text,
        "inputter": inputter,
        "status": field_status,
        "approval_route": route,
        "approval_reasons": route_reasons,
        "items": items,
        "approval_allowed": bool(items),
        "notes": parsed.get("notes", []),
    }


_MONEY = re.compile(r"\d+\s*(?:만|원)|견적|부가세|금액|인건비")
_PEOPLE = re.compile(r"카메라|cam\s*\d|감독|TD|td|PM|pm|보조|달리|인원|명")


def approval_route(
    before: dict[str, str], after: dict[str, str], raw_text: str, *, uncertain: bool
) -> tuple[str, list[str]]:
    """Policy (가): money or people changes wait for an administrator.

    Everything else (venue, dates, notes) is written right after the person in
    charge confirms the preview.  When in doubt the item goes to the queue.
    """
    reasons: list[str] = []
    if uncertain:
        reasons.append("'확인 필요'가 남아 있음")
    if before.get("location", "") != after.get("location", ""):
        reasons.append("위치 칸(인원·금액) 변경")
    if _MONEY.search(raw_text):
        reasons.append("금액 관련 내용 포함")
    if _PEOPLE.search(raw_text):
        reasons.append("인원 관련 내용 포함")
    if before.get("summary", "") != after.get("summary", ""):
        reasons.append("제목(PM·TD 표기) 변경")
    old_lines = before.get("description", "").splitlines()
    new_lines = after.get("description", "").splitlines()
    if [line for line in old_lines if line not in new_lines]:
        reasons.append("기존 줄 수정·삭제")
    return ("manual" if reasons else "auto"), reasons


def _event_from_store(session: Session, raw: dict[str, Any]) -> CalendarEvent:
    event_id = str(raw.get("id", ""))
    event = session.scalar(select(CalendarEvent).where(CalendarEvent.google_event_id == event_id))
    if event:
        if session.scalar(
            select(EventVersion).where(EventVersion.calendar_event_id == event.id).limit(1)
        ) is None:
            from .parser import CalendarParser

            session.add(
                EventVersion(
                    calendar_event_id=event.id,
                    version_number=1,
                    raw_snapshot={
                        "summary": event.raw_title or "",
                        "location": event.raw_location or "",
                        "description": event.raw_description or "",
                    },
                    normalized_snapshot=CalendarParser().parse({"raw": raw})["normalized"],
                    change_source="calendar_sync",
                    changed_at=_now(),
                    google_etag=event.google_etag,
                    is_current=True,
                )
            )
            session.flush()
        return event
    source = session.scalar(
        select(CalendarSource).where(CalendarSource.google_calendar_id == os.getenv("GOOGLE_CALENDAR_ID", "4f7fb7c60946f1f3e75cb38550cc43aa6faf84b5ae65da4ab730ce81284fc9ff@group.calendar.google.com"))
    )
    if source is None:
        source = CalendarSource(
            google_calendar_id=os.getenv("GOOGLE_CALENDAR_ID", "4f7fb7c60946f1f3e75cb38550cc43aa6faf84b5ae65da4ab730ce81284fc9ff@group.calendar.google.com"),
            display_name="중계 일정 MVP 테스트",
            source_kind="fixture",
            is_write_allowed=False,
        )
        session.add(source)
        session.flush()
    start_value = raw.get("start", {})
    end_value = raw.get("end", {})
    start_text = (
        start_value.get("dateTime", start_value.get("date"))
        if isinstance(start_value, dict)
        else start_value
    )
    end_text = (
        end_value.get("dateTime", end_value.get("date"))
        if isinstance(end_value, dict)
        else end_value
    )
    start = datetime.fromisoformat(str(start_text).replace("Z", "+00:00")) if start_text else _now()
    end = (
        datetime.fromisoformat(str(end_text).replace("Z", "+00:00"))
        if end_text
        else start + timedelta(hours=1)
    )
    event = CalendarEvent(
        calendar_source_id=source.id,
        google_event_id=event_id,
        ical_uid=raw.get("iCalUID"),
        creator_email=(raw.get("creator") or {}).get("email")
        if isinstance(raw.get("creator"), dict)
        else None,
        google_etag=str(raw.get("etag", "fixture")),
        google_html_link=raw.get("htmlLink"),
        google_created_at=(
            datetime.fromisoformat(str(raw["created"]).replace("Z", "+00:00"))
            if raw.get("created") else None
        ),
        raw_title=raw.get("summary"),
        raw_location=raw.get("location"),
        raw_description=raw.get("description"),
        raw_start=start,
        raw_end=end,
        raw_timezone=None,
        raw_extended_properties=raw.get("extendedProperties"),
        is_deleted=False,
        last_seen_at=_now(),
    )
    session.add(event)
    session.flush()
    from .parser import CalendarParser

    normalized = CalendarParser().parse({"raw": raw})["normalized"]
    session.add(
        EventVersion(
            calendar_event_id=event.id,
            version_number=1,
            raw_snapshot={
                "summary": event.raw_title or "",
                "location": event.raw_location or "",
                "description": event.raw_description or "",
            },
            normalized_snapshot=normalized,
            change_source="calendar_sync",
            changed_at=_now(),
            google_etag=event.google_etag,
            is_current=True,
        )
    )
    session.flush()
    return event


def create_link(
    raw_event: dict[str, Any], stage: str = "intake", *, db_session: Session | None = None
) -> dict[str, Any]:
    if not raw_event.get("id"):
        raise HTTPException(status_code=404, detail="event not found")
    if stage not in {"intake", "td_assignment", "operations", "technical", "change_management"}:
        raise HTTPException(status_code=422, detail="invalid supplement stage")
    title = str(raw_event.get("summary", ""))
    if title.rstrip().endswith(("-예정", "-취소예정", "-취소")):
        raise HTTPException(status_code=409, detail="event is excluded from supplement requests")
    if event_start(raw_event) not in settings().event_range:
        raise HTTPException(status_code=404, detail="event outside configured range")
    token = secrets.token_urlsafe(32)
    owns_session = db_session is None
    with (SessionLocal() if owns_session else nullcontext(db_session)) as session:
        assert session is not None
        event = _event_from_store(session, raw_event)
        current_request = session.scalar(
            select(SupplementRequest)
            .join(SupplementLink, SupplementLink.supplement_request_id == SupplementRequest.id)
            .where(
                SupplementRequest.calendar_event_id == event.id,
                SupplementRequest.stage == stage,
            )
            .order_by(SupplementLink.created_at.desc())
        )
        reusable_statuses = {"open", "sent", "responded", "pending_approval", "needs_confirmation"}
        if current_request is not None and current_request.status in reusable_statuses:
            current_link = session.scalar(
                select(SupplementLink)
                .where(SupplementLink.supplement_request_id == current_request.id)
                .order_by(SupplementLink.created_at.desc())
            )
            if (
                current_link is not None
                and current_link.token_value
                and not _is_expired(current_link.expires_at)
            ):
                return {
                    "token": current_link.token_value,
                    "token_hash": current_link.token_hash,
                    "expires_at": current_link.expires_at.isoformat(),
                    "request_id": current_request.id,
                }
        request = SupplementRequest(
            calendar_event_id=event.id,
            stage=stage,
            missing_items=_missing_items(raw_event),
            status="sent",
            assignee_email=event.creator_email,
        )
        session.add(request)
        session.flush()
        link = SupplementLink(
            supplement_request_id=request.id,
            token_hash=_hash(token),
            token_value=token,
            expires_at=_now() + LINK_TTL,
        )
        session.add(link)
        if owns_session:
            session.commit()
        return {
            "token": token,
            "token_hash": link.token_hash,
            "expires_at": link.expires_at.isoformat(),
            "request_id": request.id,
        }


def _is_expired(value: datetime) -> bool:
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value <= _now()


def _missing_items(raw_event: dict[str, Any]) -> list[dict[str, Any]]:
    """Return the review's stage-owned omissions for a supplement link."""
    from .parser import CalendarParser

    normalized = CalendarParser().parse({"raw": raw_event})["normalized"]
    return deepcopy(normalized.get("missing", []))


def _load(token: str, session: Session) -> tuple[SupplementLink, SupplementRequest]:
    link = session.scalar(select(SupplementLink).where(SupplementLink.token_hash == _hash(token)))
    if link is None:
        raise HTTPException(status_code=404, detail="supplement link not found")
    request = session.get(SupplementRequest, link.supplement_request_id)
    if request is None:
        raise HTTPException(status_code=404, detail="supplement request not found")
    if _is_expired(link.expires_at):
        raise HTTPException(status_code=410, detail="supplement link expired")
    return link, request


def _persist_immediate_fields(
    session: Session, event: CalendarEvent, source: EventVersion, proposal: dict[str, Any]
) -> EventVersion:
    """Persist only venue/date fields before confirmation-only items are queued."""
    immediate = [item for item in proposal.get("items", []) if item.get("immediate")]
    if not immediate:
        return source
    description = str(source.raw_snapshot.get("description", ""))
    lines = [line for line in description.splitlines() if line.strip()]
    venue = next((item["value"] for item in immediate if item.get("field") == "location"), None)
    if venue and venue not in lines:
        lines.insert(0, str(venue))
    for item in immediate:
        if item.get("field") in {"setup_date", "performance_date"}:
            line = f"{item['item']}: {item['value']}"
            if line not in lines:
                lines.append(line)
    new_description = "\n".join(lines).strip()
    before = deepcopy(source.raw_snapshot)
    after = deepcopy(before)
    after["description"] = new_description
    event.raw_description = new_description
    source.is_current = False
    version = EventVersion(
        calendar_event_id=event.id,
        version_number=source.version_number + 1,
        raw_snapshot=after,
        normalized_snapshot=source.normalized_snapshot,
        diff={"description": {"from": before.get("description", ""), "to": new_description}},
        change_source="supplement_input",
        changed_at=_now(),
        approved_at=_now(),
        reason="보완 입력의 장소·날짜 즉시 반영",
        google_etag=event.google_etag,
        is_current=True,
    )
    session.add(version)
    session.flush()
    return version


def _payload(request: SupplementRequest, raw_event: dict[str, Any]) -> dict[str, Any]:
    input_payload = request.input_payload or {}
    return {
        "status": "pending" if request.status == "sent" else request.status,
        "event": mask_value({
            "event_id": raw_event.get("id"),
            "title": raw_event.get("summary", ""),
            "date": raw_event.get("start", {}),
        }),
        "stage": request.stage,
        "missing_items": request.missing_items or _missing_items(raw_event),
        "raw_text": mask_text(input_payload["raw_text"]) if input_payload.get("raw_text") else None,
        "parsed": mask_value(input_payload.get("parsed")),
        "approval": {
            "approved": request.status == "approved",
            "approved_at": request.approved_at.isoformat(),
        }
        if request.approved_at else None,
        "change_proposal": input_payload.get("change_proposal"),
        "items": (input_payload.get("change_proposal") or {}).get("items", []),
        "approval_allowed": bool((input_payload.get("change_proposal") or {}).get("approval_allowed")),
        "queue_id": input_payload.get("queue_id"),
        "expires_at": None,
    }


def read_link(token: str, raw_event: dict[str, Any]) -> dict[str, Any]:
    with SessionLocal() as session:
        link, request = _load(token, session)
        result = _payload(request, raw_event)
        result["expires_at"] = link.expires_at.isoformat()
        return result


def preview(token: str, raw_event: dict[str, Any], raw_text: str) -> dict[str, Any]:
    if not raw_text.strip():
        raise HTTPException(status_code=422, detail="raw_text must not be empty")
    with SessionLocal() as session:
        _, request = _load(token, session)
        if request.status == "approved":
            raise HTTPException(status_code=409, detail="supplement already approved")
        masked_text = mask_text(raw_text)
        parsed = parse_supplement_text(masked_text)
        proposal = build_change_proposal(raw_event, masked_text)
        request.input_payload = {
            "raw_text": raw_text,
            "masked_raw_text": masked_text,
            "parsed": parsed,
            "change_proposal": proposal,
        }
        request.response_at = _now()
        request.status = "responded"
        session.commit()
        return {
            "status": "preview",
            "raw_text": masked_text,
            "parsed": parsed,
            "change_proposal": proposal,
            "items": proposal.get("items", []),
            "approval_allowed": proposal.get("approval_allowed", False),
            "calendar_writeback": False,
        }


def approve(
    token: str, raw_event: dict[str, Any], raw_text: str, *, inputter: str = "보완 입력자"
) -> dict[str, Any]:
    if not raw_text.strip():
        raise HTTPException(status_code=422, detail="raw_text must not be empty")
    with SessionLocal() as session:
        link, request = _load(token, session)
        if request.status == "approved":
            raise HTTPException(status_code=409, detail="supplement already approved")
        existing = request.input_payload or {}
        if existing.get("queue_id") and request.status in {
            "pending_approval", "needs_confirmation"
        }:
            raise HTTPException(status_code=409, detail="supplement already submitted for approval")
        if existing.get("raw_text") != raw_text:
            raise HTTPException(status_code=409, detail="preview required before approval")
        from .writeback import ConfirmationQueue

        proposal = build_change_proposal(raw_event, raw_text, inputter=inputter)
        if not proposal.get("approval_allowed"):
            raise HTTPException(status_code=422, detail="인식된 보완 항목이 없어 승인할 수 없습니다")
        source = session.scalar(
            select(EventVersion)
            .where(
                EventVersion.calendar_event_id == request.calendar_event_id,
                EventVersion.is_current.is_(True),
            )
            .order_by(EventVersion.version_number.desc())
        )
        if source is None:
            raise HTTPException(status_code=409, detail="event version not found")
        immediate_items = [item for item in proposal.get("items", []) if item.get("immediate")]
        confirmation_items = [item for item in proposal.get("items", []) if item.get("requires_confirmation")]
        mixed = bool(immediate_items and confirmation_items)
        if mixed:
            event = session.get(CalendarEvent, request.calendar_event_id)
            if event is None:
                raise HTTPException(status_code=409, detail="calendar event not found")
            source = _persist_immediate_fields(session, event, source, proposal)
            confirmation = deepcopy(proposal)
            confirmation["items"] = confirmation_items
            confirmation["approval_route"] = "manual"
            confirmation["status"] = "pending"
            confirmation["description"] = str(source.raw_snapshot.get("description", ""))
            if any(item.get("field") == "camera" for item in confirmation_items):
                confirmation["description"] += "\n카메라: " + next(
                    item["value"] for item in confirmation_items if item.get("field") == "camera"
                )
            confirmation["location"] = (
                proposal["location"] if any(item.get("field") == "quote" for item in confirmation_items)
                else source.raw_snapshot.get("location", "")
            )
            proposal = confirmation
        auto = proposal.get("approval_route") == "auto"
        queue = ConfirmationQueue(session).enqueue(
            request.calendar_event_id,
            source.id,
            proposal,
            reason="보완 입력 자동 반영" if auto else "보완 입력 승인 대기",
        )
        request.status = (
            "needs_confirmation"
            if proposal["status"] == "needs_confirmation"
            else "pending_approval"
        )
        request.input_payload = {
            **existing,
            "raw_text": raw_text,
            "masked_raw_text": mask_text(raw_text),
            "change_proposal": proposal,
            "queue_id": queue.id,
        }
        session.commit()
        result = _payload(request, raw_event)
        result["calendar_writeback"] = mixed
        result["approval_route"] = proposal.get("approval_route")
        result["approval_reasons"] = proposal.get("approval_reasons", [])
        result["message"] = (
            "캘린더에 바로 반영합니다"
            if proposal.get("approval_route") == "auto"
            else "관리자 확인 후 캘린더에 반영됩니다"
        )
        return result


def expire_link_for_test(token: str) -> None:
    with SessionLocal() as session:
        link = session.scalar(
            select(SupplementLink).where(SupplementLink.token_hash == _hash(token))
        )
        if link:
            link.expires_at = _now() - timedelta(seconds=1)
            session.commit()
