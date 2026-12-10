"""SQLAlchemy models for the approved OMG application database design."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def new_id() -> str:
    return str(uuid4())


class Base(DeclarativeBase):
    pass


def enum_check(column: str, values: tuple[str, ...], name: str) -> CheckConstraint:
    quoted = ", ".join(f"'{value}'" for value in values)
    return CheckConstraint(f"{column} IN ({quoted})", name=name)


CHANGE_SOURCES = (
    "calendar_sync",
    "pm_calendar_edit",
    "app_correction",
    "input_assistant",
    "agent_proposal_approved",
    "supplement_input",
    "rollback",
)
PERSON_TYPES = ("pm", "td", "freelancer", "internal", "vendor_contact", "director")
VENDOR_KINDS = ("primary", "emergency")
REQUEST_STAGES = ("intake", "td_assignment", "operations", "technical", "change_management")
REQUEST_STATUSES = (
    "open",
    "sent",
    "responded",
    "pending_approval",
    "approved",
    "rejected",
    "deferred",
    "needs_confirmation",
    "dismissed",
)
CONFIRMATION_STATUSES = (
    "pending",
    "approved",
    "rejected",
    "deferred",
    "needs_confirmation",
    "write_failed",
    "written",
)
SETTLEMENT_STATUSES = ("draft", "review", "confirmed", "closed")
LINE_KINDS = ("freelance_labor", "td_fee", "equipment", "vendor")
AGENT_NAMES = (
    "orchestrator",
    "collector_parser",
    "review_supplement",
    "supplement_request",
    "change_notification",
    "equipment_vehicle",
    "director_assignment",
    "settlement",
    "input_assistant",
    "confirmation_writeback",
)
PARSE_STATUSES = ("pending", "success", "failed")
DELIVERY_STATUSES = ("pending", "sent", "blocked", "failed")


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UpdatedTimestampMixin:
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class CalendarSource(TimestampMixin, UpdatedTimestampMixin, Base):
    __tablename__ = "calendar_sources"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    google_calendar_id: Mapped[str] = mapped_column(String(255), unique=True)
    display_name: Mapped[str] = mapped_column(String(255))
    source_kind: Mapped[str] = mapped_column(String(50))
    is_write_allowed: Mapped[bool] = mapped_column(Boolean, default=False)


class CalendarSyncState(UpdatedTimestampMixin, Base):
    __tablename__ = "calendar_sync_states"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    calendar_source_id: Mapped[str] = mapped_column(ForeignKey("calendar_sources.id"), unique=True)
    sync_token: Mapped[str | None] = mapped_column(String(2048), nullable=True)
    last_full_sync_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    status: Mapped[str] = mapped_column(String(30))


class CalendarEvent(TimestampMixin, UpdatedTimestampMixin, Base):
    __tablename__ = "calendar_events"
    __table_args__ = (
        UniqueConstraint("calendar_source_id", "google_event_id"),
        Index("ix_calendar_events_google_updated_at", "google_updated_at"),
        Index("ix_calendar_events_creator_email", "creator_email"),
        Index("ix_calendar_events_raw_dates", "raw_start", "raw_end"),
        Index("ix_calendar_events_deleted_seen", "is_deleted", "last_seen_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    calendar_source_id: Mapped[str] = mapped_column(ForeignKey("calendar_sources.id"))
    google_event_id: Mapped[str] = mapped_column(String(255))
    ical_uid: Mapped[str | None] = mapped_column(String(255), nullable=True)
    creator_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    google_etag: Mapped[str] = mapped_column(String(255))
    google_html_link: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    google_created_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    google_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    raw_title: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    raw_location: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    raw_description: Mapped[str | None] = mapped_column(String(10000), nullable=True)
    raw_start: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_end: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    raw_timezone: Mapped[str | None] = mapped_column(String(100), nullable=True)
    raw_extended_properties: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    is_deleted: Mapped[bool] = mapped_column(Boolean, default=False)
    last_seen_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class EventVersion(TimestampMixin, Base):
    __tablename__ = "event_versions"
    __table_args__ = (
        UniqueConstraint("calendar_event_id", "version_number"),
        enum_check("change_source", CHANGE_SOURCES, "ck_event_versions_change_source"),
        Index("ix_event_versions_current", "calendar_event_id", "is_current"),
        Index("ix_event_versions_changed_at", "changed_at"),
        Index("ix_event_versions_change_source", "change_source"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    calendar_event_id: Mapped[str] = mapped_column(ForeignKey("calendar_events.id"))
    version_number: Mapped[int] = mapped_column(Integer)
    raw_snapshot: Mapped[dict[str, Any]] = mapped_column(JSON)
    normalized_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    diff: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    change_source: Mapped[str] = mapped_column(String(50))
    changed_by_person_id: Mapped[str | None] = mapped_column(ForeignKey("people.id"), nullable=True)
    approved_by_person_id: Mapped[str | None] = mapped_column(
        ForeignKey("people.id"), nullable=True
    )
    changed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    google_etag: Mapped[str | None] = mapped_column(String(255), nullable=True)
    app_edit_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_current: Mapped[bool] = mapped_column(Boolean, default=True)


class EventParse(TimestampMixin, Base):
    __tablename__ = "event_parses"
    __table_args__ = (
        enum_check("parse_status", PARSE_STATUSES, "ck_event_parses_parse_status"),
        Index("ix_event_parses_event_created", "calendar_event_id", "created_at"),
        Index("ix_event_parses_status", "parse_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    calendar_event_id: Mapped[str] = mapped_column(ForeignKey("calendar_events.id"))
    event_version_id: Mapped[str] = mapped_column(ForeignKey("event_versions.id"))
    parser_version: Mapped[str] = mapped_column(String(50))
    raw: Mapped[dict[str, Any]] = mapped_column(JSON)
    normalized: Mapped[dict[str, Any]] = mapped_column(JSON)
    confidence: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    flags: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)
    parse_status: Mapped[str] = mapped_column(String(30))
    error_message: Mapped[str | None] = mapped_column(String(2000), nullable=True)


class EventChangeLink(TimestampMixin, Base):
    __tablename__ = "event_change_links"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    calendar_event_id: Mapped[str] = mapped_column(ForeignKey("calendar_events.id"))
    from_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("event_versions.id"), nullable=True
    )
    to_version_id: Mapped[str] = mapped_column(ForeignKey("event_versions.id"))
    change_kind: Mapped[str] = mapped_column(String(50))


class Person(TimestampMixin, UpdatedTimestampMixin, Base):
    __tablename__ = "people"
    __table_args__ = (enum_check("person_type", PERSON_TYPES, "ck_people_person_type"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    display_name: Mapped[str] = mapped_column(String(255))
    email: Mapped[str | None] = mapped_column(String(320), nullable=True, index=True)
    person_type: Mapped[str] = mapped_column(String(30))
    settlement_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class PersonAlias(TimestampMixin, Base):
    __tablename__ = "person_aliases"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    person_id: Mapped[str] = mapped_column(ForeignKey("people.id"))
    alias: Mapped[str] = mapped_column(String(255), unique=True)
    source: Mapped[str] = mapped_column(String(50))


class DirectorRate(TimestampMixin, UpdatedTimestampMixin, Base):
    __tablename__ = "director_rates"
    __table_args__ = (Index("ix_director_rates_person_effective", "person_id", "effective_from"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    person_id: Mapped[str] = mapped_column(ForeignKey("people.id"))
    rate_kind: Mapped[str] = mapped_column(String(50))
    amount_manwon: Mapped[int] = mapped_column(Integer)
    effective_from: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    effective_to: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    style: Mapped[str | None] = mapped_column(String(255), nullable=True)
    genre_strength: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    good_directors: Mapped[list[Any] | None] = mapped_column(JSON, nullable=True)


class EquipmentItem(TimestampMixin, UpdatedTimestampMixin, Base):
    __tablename__ = "equipment_items"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(255))
    alias: Mapped[str | None] = mapped_column(String(255), nullable=True, index=True)
    quantity: Mapped[int] = mapped_column(Integer)
    unit: Mapped[str] = mapped_column(String(50))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class EquipmentAlias(TimestampMixin, Base):
    __tablename__ = "equipment_aliases"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    equipment_item_id: Mapped[str] = mapped_column(ForeignKey("equipment_items.id"))
    alias: Mapped[str] = mapped_column(String(255), index=True)


class EquipmentVendor(TimestampMixin, UpdatedTimestampMixin, Base):
    __tablename__ = "equipment_vendors"
    __table_args__ = (
        enum_check("vendor_kind", VENDOR_KINDS, "ck_equipment_vendors_vendor_kind"),
        Index("ix_equipment_vendors_kind_priority", "vendor_kind", "priority"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(255))
    vendor_kind: Mapped[str] = mapped_column(String(30))
    contact_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    priority: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class Vehicle(TimestampMixin, UpdatedTimestampMixin, Base):
    __tablename__ = "vehicles"
    __table_args__ = (Index("ix_vehicles_type", "vehicle_type"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    name: Mapped[str] = mapped_column(String(255))
    vehicle_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    quantity: Mapped[int] = mapped_column(Integer)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class SupplementRequest(TimestampMixin, UpdatedTimestampMixin, Base):
    __tablename__ = "supplement_requests"
    __table_args__ = (
        enum_check("stage", REQUEST_STAGES, "ck_supplement_requests_stage"),
        enum_check("status", REQUEST_STATUSES, "ck_supplement_requests_status"),
        Index("ix_supplement_requests_event_stage_status", "calendar_event_id", "stage", "status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    calendar_event_id: Mapped[str] = mapped_column(ForeignKey("calendar_events.id"))
    event_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("event_versions.id"), nullable=True
    )
    stage: Mapped[str] = mapped_column(String(40))
    missing_items: Mapped[list[Any]] = mapped_column(JSON)
    assignee_person_id: Mapped[str | None] = mapped_column(ForeignKey("people.id"), nullable=True)
    assignee_email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    status: Mapped[str] = mapped_column(String(30))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    response_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    input_payload: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class SupplementLink(TimestampMixin, Base):
    __tablename__ = "supplement_links"
    __table_args__ = (
        UniqueConstraint("token_hash"),
        Index("ix_supplement_links_expires_at", "expires_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    supplement_request_id: Mapped[str] = mapped_column(ForeignKey("supplement_requests.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    token_value: Mapped[str | None] = mapped_column(String(255), nullable=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class NotificationDelivery(TimestampMixin, Base):
    __tablename__ = "notification_deliveries"
    __table_args__ = (
        enum_check("channel", ("email",), "ck_notification_deliveries_channel"),
        enum_check(
            "delivery_status", DELIVERY_STATUSES, "ck_notification_deliveries_delivery_status"
        ),
        Index("ix_notification_deliveries_recipient_sent", "recipient_email", "sent_at"),
        Index("ix_notification_deliveries_status", "delivery_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    supplement_request_id: Mapped[str | None] = mapped_column(
        ForeignKey("supplement_requests.id"), nullable=True
    )
    calendar_event_id: Mapped[str | None] = mapped_column(
        ForeignKey("calendar_events.id"), nullable=True
    )
    recipient_email: Mapped[str] = mapped_column(String(320))
    channel: Mapped[str] = mapped_column(String(30))
    subject: Mapped[str | None] = mapped_column(String(1000), nullable=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    delivery_status: Mapped[str] = mapped_column(String(30))
    responded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    provider_message_id: Mapped[str | None] = mapped_column(String(255), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2000), nullable=True)


class ConfirmationQueueItem(TimestampMixin, UpdatedTimestampMixin, Base):
    """Human approval gate for proposed calendar changes."""

    __tablename__ = "confirmation_queue_items"
    __table_args__ = (
        enum_check("status", CONFIRMATION_STATUSES, "ck_confirmation_queue_status"),
        UniqueConstraint("calendar_event_id", "proposal_key"),
        Index("ix_confirmation_queue_status_created", "status", "created_at"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    calendar_event_id: Mapped[str] = mapped_column(ForeignKey("calendar_events.id"))
    source_version_id: Mapped[str] = mapped_column(ForeignKey("event_versions.id"))
    proposal_key: Mapped[str] = mapped_column(String(64))
    proposed_changes: Mapped[dict[str, Any]] = mapped_column(JSON)
    reason: Mapped[str] = mapped_column(String(2000))
    status: Mapped[str] = mapped_column(String(30), default="pending")
    approved_by: Mapped[str | None] = mapped_column(String(320), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    edit_id: Mapped[str | None] = mapped_column(String(255), nullable=True, unique=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    error_message: Mapped[str | None] = mapped_column(String(2000), nullable=True)


class SettlementPeriod(TimestampMixin, UpdatedTimestampMixin, Base):
    __tablename__ = "settlement_periods"
    __table_args__ = (enum_check("status", SETTLEMENT_STATUSES, "ck_settlement_periods_status"),)
    period_month: Mapped[str] = mapped_column(String(7), unique=True)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    status: Mapped[str] = mapped_column(String(30))
    confirmed_by_person_id: Mapped[str | None] = mapped_column(
        ForeignKey("people.id"), nullable=True
    )
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    closed_by_person_id: Mapped[str | None] = mapped_column(ForeignKey("people.id"), nullable=True)
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    calculation_snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)


class SettlementLine(TimestampMixin, Base):
    __tablename__ = "settlement_lines"
    __table_args__ = (
        enum_check("line_kind", LINE_KINDS, "ck_settlement_lines_line_kind"),
        CheckConstraint(
            "(person_id IS NOT NULL AND vendor_id IS NULL) "
            "OR (person_id IS NULL AND vendor_id IS NOT NULL)",
            name="ck_settlement_line_one_payee",
        ),
        Index("ix_settlement_lines_period_person", "settlement_period_id", "person_id"),
        Index("ix_settlement_lines_event_version", "event_version_id"),
        Index("ix_settlement_lines_comparison_status", "comparison_status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    settlement_period_id: Mapped[str] = mapped_column(ForeignKey("settlement_periods.id"))
    person_id: Mapped[str | None] = mapped_column(ForeignKey("people.id"), nullable=True)
    vendor_id: Mapped[str | None] = mapped_column(ForeignKey("equipment_vendors.id"), nullable=True)
    calendar_event_id: Mapped[str] = mapped_column(ForeignKey("calendar_events.id"))
    event_version_id: Mapped[str] = mapped_column(ForeignKey("event_versions.id"))
    line_kind: Mapped[str] = mapped_column(String(30))
    amount_manwon: Mapped[int] = mapped_column(Integer)
    settlement_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    comparison_status: Mapped[str] = mapped_column(String(30))
    notes: Mapped[str | None] = mapped_column(String(2000), nullable=True)


class SettlementAdjustment(TimestampMixin, Base):
    __tablename__ = "settlement_adjustments"
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    settlement_line_id: Mapped[str] = mapped_column(ForeignKey("settlement_lines.id"))
    from_amount_manwon: Mapped[int] = mapped_column(Integer)
    to_amount_manwon: Mapped[int] = mapped_column(Integer)
    reason: Mapped[str] = mapped_column(String(2000))
    source_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("event_versions.id"), nullable=True
    )
    approved_by_person_id: Mapped[str | None] = mapped_column(
        ForeignKey("people.id"), nullable=True
    )


class AgentRun(TimestampMixin, Base):
    __tablename__ = "agent_runs"
    __table_args__ = (
        enum_check("agent_name", AGENT_NAMES, "ck_agent_runs_agent_name"),
        Index("ix_agent_runs_correlation", "correlation_id"),
        Index("ix_agent_runs_event_created", "calendar_event_id", "created_at"),
        Index("ix_agent_runs_name_status", "agent_name", "status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    agent_name: Mapped[str] = mapped_column(String(50))
    trigger_type: Mapped[str] = mapped_column(String(50))
    calendar_event_id: Mapped[str | None] = mapped_column(
        ForeignKey("calendar_events.id"), nullable=True
    )
    event_version_id: Mapped[str | None] = mapped_column(
        ForeignKey("event_versions.id"), nullable=True
    )
    status: Mapped[str] = mapped_column(String(30))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    input_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    output_summary: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    error_code: Mapped[str | None] = mapped_column(String(100), nullable=True)
    error_message: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    correlation_id: Mapped[str | None] = mapped_column(String(255), nullable=True)


class OpsRun(TimestampMixin, Base):
    """Durable record for scheduled and manual operations checks."""

    __tablename__ = "ops_runs"
    __table_args__ = (
        Index("ix_ops_runs_started", "started_at"),
        Index("ix_ops_runs_status", "status"),
    )
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    run_type: Mapped[str] = mapped_column(String(50), default="ops_briefing")
    trigger_type: Mapped[str] = mapped_column(String(30))
    status: Mapped[str] = mapped_column(String(30))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    failure_reason: Mapped[str | None] = mapped_column(String(2000), nullable=True)
    briefing: Mapped[str | None] = mapped_column(String(10000), nullable=True)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
    alert: Mapped[bool] = mapped_column(Boolean, default=False)


class AgentRunStep(TimestampMixin, Base):
    __tablename__ = "agent_run_steps"
    __table_args__ = (Index("ix_agent_run_steps_run_started", "agent_run_id", "started_at"),)
    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=new_id)
    agent_run_id: Mapped[str] = mapped_column(ForeignKey("agent_runs.id"))
    step_name: Mapped[str] = mapped_column(String(100))
    status: Mapped[str] = mapped_column(String(30))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    detail: Mapped[dict[str, Any] | None] = mapped_column(JSON, nullable=True)
