"""LangGraph runtime for calendar-change processing."""

from __future__ import annotations

import os
from datetime import UTC, datetime
from typing import Any, TypedDict, cast

from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from .contracts import ParseOutput
from .m6 import NotificationRouter
from .mail import (
    RecipientCandidate,
    group_missing_by_recipient,
    people_email_map,
    supplement_body,
)
from .models import AgentRun, CalendarEvent
from .parser import CalendarParser
from .review import review_event
from .settlement import calculate_settlement
from .supplements import create_link


class GraphState(TypedDict, total=False):
    event: dict[str, Any]
    session: Session
    parser: CalendarParser
    parsed: ParseOutput
    review: dict[str, Any]
    mail_service: Any
    mail_candidates: list[RecipientCandidate]
    trigger_type: str
    nodes: list[str]
    skipped: bool
    mail_outcome: str
    settlement_request: bool
    settlement_month: str
    settlement_items: list[dict[str, Any]]
    settlement_result: dict[str, Any]
    confirmation_request: bool
    confirmation_outcome: str
    change_notification: dict[str, Any]
    notification_everyone: list[str]
    notification_director_email: str
    notification_result: Any
    reinspect_marked: bool
    suppress_supplement_mail: bool
    input_assistant_request: bool
    input_length: int


def _event_id(state: GraphState) -> str:
    return str(state.get("event", {}).get("id", "unknown"))


def _log(
    state: GraphState,
    name: str,
    input_summary: dict[str, Any],
    output: dict[str, Any],
    event_version_id: str | None = None,
) -> None:
    session = state.get("session")
    if session is None:
        return
    now = datetime.now(UTC)
    calendar_event = session.scalar(
        select(CalendarEvent).where(CalendarEvent.google_event_id == _event_id(state))
    )
    session.add(
        AgentRun(
            agent_name=name,
            trigger_type=state.get("trigger_type", "calendar_sync"),
            calendar_event_id=(
                _event_id(state)
                if name == "supplement_request"
                else calendar_event.id if calendar_event is not None else _event_id(state)
            ),
            event_version_id=event_version_id,
            status="caught_error" if output.get("caught_error") else "success",
            started_at=now,
            finished_at=now,
            input_summary=input_summary,
            output_summary=output,
        )
    )
    session.flush()


def _orchestrator(state: GraphState) -> GraphState:
    event = state["event"]
    private = event.get("extendedProperties", {}).get("private", {})
    marked = isinstance(private, dict) and bool(private.get("omg_app_version"))
    if marked and state.get("reinspect_marked"):
        _log(
            state,
            "orchestrator",
            {"event_id": _event_id(state)},
            {"decision": "reinspect_app_change", "app_version": private.get("omg_app_version")},
        )
        return {**state, "nodes": ["orchestrator"], "suppress_supplement_mail": True}
    if marked:
        _log(
            state,
            "orchestrator",
            {"event_id": _event_id(state)},
            {
                "decision": "version_only",
                "app_version": private.get("omg_app_version"),
            },
        )
        return {**state, "skipped": True, "nodes": ["orchestrator"]}
    _log(state, "orchestrator", {"event_id": _event_id(state)}, {"decision": "process"})
    return {**state, "nodes": ["orchestrator"]}


def _parse(state: GraphState) -> GraphState:
    event = state.get("event", {})
    parsed: Any
    if "parser" in state:
        parsed = state["parser"].parse({"raw": event})
    else:
        from .agents.analysis import analyze_event

        parsed = analyze_event(cast(dict[str, Any], event))
    normalized = parsed["normalized"]
    output: dict[str, Any] = {"decision": "parsed", "category": normalized.get("category")}
    if normalized.get("review_status") is not None:
        caught = [
            check.get("detail") or check.get("reason")
            for check in normalized.get("checks", [])
            if isinstance(check, dict) and check.get("kind") == "caught_error"
        ]
        output.update(
            {
                "agent": "classify",
                "source": normalized.get("source"),
                "missing_count": len(normalized.get("missing", [])),
                "checks": len(normalized.get("checks", [])),
            }
        )
        if caught:
            output["caught_error"] = "; ".join(str(item) for item in caught)[:500]
    _log(
        state,
        "collector_parser",
        {"event_id": _event_id(state), "fields": list(event)},
        output,
    )
    return {**state, "parsed": parsed, "nodes": [*state.get("nodes", []), "collector_parser"]}


def _review(state: GraphState) -> GraphState:
    parsed = state["parsed"]
    precomputed = parsed["normalized"].get("review")
    result = (
        cast(dict[str, Any], precomputed)
        if isinstance(precomputed, dict) and "checks" in precomputed
        else review_event(cast(dict[str, Any], parsed))
    )
    _log(
        state,
        "review_supplement",
        {
            "event_id": _event_id(state),
            "normalized_fields": list(parsed["normalized"]),
        },
        {"decision": result["status"], "missing_count": len(result["missing"])},
    )
    return {**state, "review": result, "nodes": [*state.get("nodes", []), "review_supplement"]}


def _send_supplement(state: GraphState) -> GraphState:
    review = state["review"]
    service = state.get("mail_service")
    outcome = "not_configured"
    if state.get("suppress_supplement_mail"):
        _log(
            state,
            "supplement_request",
            {"event_id": _event_id(state), "missing": review["missing"]},
            {"decision": "suppressed_app_marked_change"},
        )
        return {
            **state,
            "nodes": [*state.get("nodes", []), "supplement_request"],
            "mail_outcome": "suppressed",
        }
    title = str(state["event"].get("summary", "(제목 없음)"))
    if title.rstrip().endswith(("-예정", "- 취소예정", "-취소예정")):
        outcome = "excluded"
    elif service is not None:
        start = state["event"].get("start", {})
        start_value = (
            start.get("dateTime", start.get("date", "")) if isinstance(start, dict) else start
        )
        normalized = state.get("parsed", {}).get("normalized", {})
        owner_emails: dict[str, str] = {}
        people = people_email_map()
        pm = normalized.get("pm") if isinstance(normalized, dict) else None
        if isinstance(pm, str) and people.get(pm):
            owner_emails.update({"작성자(PM)": people[pm], "PM": people[pm]})
        td = normalized.get("td", []) if isinstance(normalized, dict) else []
        if isinstance(td, list) and td and isinstance(td[0], dict):
            td_name = td[0].get("name")
            if isinstance(td_name, str) and people.get(td_name):
                owner_emails["TD"] = people[td_name]
        creator = state["event"].get("creator", {})
        creator_email = creator.get("email") if isinstance(creator, dict) else None
        grouped = group_missing_by_recipient(
            review["missing"],
            owner_emails=owner_emails,
            creator_email=creator_email if isinstance(creator_email, str) else None,
            admin_email=os.getenv("ADMIN_EMAIL"),
        )
        if not grouped:
            grouped = {"": review["missing"]}
        outcomes: list[str] = []
        sent_recipients: set[str] = set()
        for recipient, missing in grouped.items():
            recipient_key = recipient.strip().lower()
            if recipient_key and recipient_key in sent_recipients:
                continue
            if recipient_key:
                sent_recipients.add(recipient_key)
            candidates = (
                [RecipientCandidate("stage_owner", recipient)]
                if recipient
                else state.get("mail_candidates", [])
            )
            if not os.getenv("MAIL_LINK_BASE_URL", "").strip():
                _log(
                    state,
                    "supplement_request",
                    {"event_id": _event_id(state)},
                    {"caught_error": "mail_link_base_url_missing", "admin_alert": True},
                )
                outcomes.append("caught_error")
                continue
            raw_stage = str(missing[0].get("stage", "intake")) if missing else "intake"
            stage = raw_stage if raw_stage in {
                "intake", "td_assignment", "operations", "technical", "change_management"
            } else "intake"
            link = create_link(state["event"], stage, db_session=state.get("session"))
            result = service.send(
                session=state.get("session"),
                subject=f"보완 요청: {title}",
                body=supplement_body(
                    event_title=title,
                    start_date=str(start_value)[:10],
                    missing=missing,
                    token=str(link["token"]),
                ),
                candidates=candidates,
                calendar_event_id=_event_id(state),
            )
            outcomes.append(str(result.outcome))
        outcome = "sent" if "sent" in outcomes else outcomes[-1]
    _log(
        state,
        "supplement_request",
        {"event_id": _event_id(state), "missing": review["missing"]},
        {"decision": "sent" if outcome == "sent" else outcome},
    )
    return {
        **state,
        "nodes": [*state.get("nodes", []), "supplement_request"],
        "mail_outcome": outcome,
    }


def _route(state: GraphState) -> str:
    if state.get("input_assistant_request"):
        return "input_assistant"
    if state.get("change_notification"):
        return "change_notification"
    if state.get("confirmation_request"):
        return "confirmation_writeback"
    if state.get("settlement_request"):
        return "settlement"
    if state.get("skipped"):
        return "done"
    return "parse"


def _input_assistant(state: GraphState) -> GraphState:
    """Record the explicit input-assistant processing step before approval."""
    _log(
        state,
        "input_assistant",
        {"event_id": _event_id(state), "input_length": state.get("input_length", 0)},
        {"decision": "preview_only", "calendar_writeback": False},
    )
    return {**state, "nodes": [*state.get("nodes", []), "input_assistant"]}


def _change_notification(state: GraphState) -> GraphState:
    """Route a calendar change and persist each notification target."""
    change = state.get("change_notification", {})
    router = NotificationRouter(
        cast(Session, state.get("session")),
        director_email=state.get("notification_director_email", ""),
    )
    notification = router.notify(change, state.get("notification_everyone", []))
    _log(
        state,
        "change_notification",
        {"event_id": notification.event_id, "change_type": notification.change_type},
        {"decision": "queued", "recipient_count": len(notification.recipients)},
    )
    return {
        **state,
        "nodes": [*state.get("nodes", []), "change_notification"],
        "notification_result": notification,
    }


def _settlement(state: GraphState) -> GraphState:
    items = state.get("settlement_items", [])
    result = calculate_settlement(state.get("settlement_month", ""), items)
    _log(
        state,
        "settlement",
        {"event_id": _event_id(state), "item_count": len(items)},
        {
            "decision": "calculated",
            "total_amount_manwon": result["total_amount_manwon"],
            "tax_calculated": result["tax_calculated"],
        },
        str(items[0].get("version_id")) if items and items[0].get("version_id") else None,
    )
    return {**state, "settlement_result": result, "nodes": [*state.get("nodes", []), "settlement"]}


def _confirmation_writeback(state: GraphState) -> GraphState:
    """Record the M4 processing step; the service performs the guarded write."""
    _log(
        state,
        "confirmation_writeback",
        {"event_id": _event_id(state), "queue_id": state.get("queue_id", "")},
        {"decision": state.get("confirmation_outcome", "processed")},
        cast(str | None, state.get("event_version_id")),
    )
    return {**state, "nodes": [*state.get("nodes", []), "confirmation_writeback"]}


def _after_review(state: GraphState) -> str:
    return "send" if state.get("review", {}).get("missing") else "done"


class RuntimeGraph:
    def __init__(self) -> None:
        graph = StateGraph(GraphState)
        graph.add_node("orchestrator", _orchestrator)
        graph.add_node("parse", _parse)
        graph.add_node("review", _review)
        graph.add_node("send", _send_supplement)
        graph.add_node("settlement", _settlement)
        graph.add_node("confirmation_writeback", _confirmation_writeback)
        graph.add_node("change_notification", _change_notification)
        graph.add_node("input_assistant", _input_assistant)
        graph.add_edge(START, "orchestrator")
        graph.add_conditional_edges(
            "orchestrator",
            _route,
            {
                "parse": "parse",
                "settlement": "settlement",
                "confirmation_writeback": "confirmation_writeback",
                "change_notification": "change_notification",
                "input_assistant": "input_assistant",
                "done": END,
            },
        )
        graph.add_edge("settlement", END)
        graph.add_edge("confirmation_writeback", END)
        graph.add_edge("change_notification", END)
        graph.add_edge("input_assistant", END)
        graph.add_edge("parse", "review")
        graph.add_conditional_edges("review", _after_review, {"send": "send", "done": END})
        graph.add_edge("send", END)
        self._compiled = graph.compile()

    def invoke(self, state: dict[str, Any]) -> dict[str, Any]:
        if "event" not in state:
            return state
        return cast(dict[str, Any], self._compiled.invoke(cast(GraphState, state)))


def build_graph() -> RuntimeGraph:
    return RuntimeGraph()
