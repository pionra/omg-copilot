from __future__ import annotations

import base64
import os
from dataclasses import dataclass

from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session

from app.mail import (
    DeliveryOutcome,
    RecipientCandidate,
    SupplementMailService,
    allowlist_from_environment,
    supplement_body,
)
from app.models import Base, NotificationDelivery
from app.oauth import TokenRefreshError


@dataclass
class FakeAdapter:
    message_id: str = "fake-message-1"
    calls: list[tuple[str, str, str]] | None = None

    def __post_init__(self) -> None:
        self.calls = []

    def send(self, recipient: str, subject: str, body: str) -> str:
        assert self.calls is not None
        self.calls.append((recipient, subject, body))
        return self.message_id


class FailingAdapter:
    def send(self, recipient: str, subject: str, body: str) -> str:
        raise RuntimeError("provider unavailable")


def make_session() -> Session:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    return Session(engine)


def candidates() -> list[RecipientCandidate]:
    return [
        RecipientCandidate("stage_owner", "owner@example.test"),
        RecipientCandidate("creator", "creator@example.test"),
        RecipientCandidate("administrator", "admin@example.test"),
    ]


def test_allowlist_is_read_from_environment_without_logging_values(monkeypatch) -> None:
    monkeypatch.setenv("TEST_EMAIL_ALLOWLIST", " pionra@gmail.com, OWNER@example.test ")

    assert allowlist_from_environment() == {"pionra@gmail.com", "owner@example.test"}


def test_recipient_priority_chooses_stage_owner_then_creator_then_admin() -> None:
    service = SupplementMailService(FakeAdapter(), {"owner@example.test"})

    assert service.choose_recipient(candidates()).email == "owner@example.test"
    assert service.choose_recipient(candidates()[1:]).email == "creator@example.test"
    assert service.choose_recipient(candidates()[2:]).email == "admin@example.test"


def test_non_allowlisted_recipient_is_blocked_without_provider_call() -> None:
    adapter = FakeAdapter()
    with make_session() as session:
        result = SupplementMailService(adapter, {"different@example.test"}).send(
            session=session,
            subject="보완 요청",
            body="누락 항목",
            candidates=candidates(),
            calendar_event_id="event-1",
        )

        assert result.outcome is DeliveryOutcome.BLOCKED
        assert adapter.calls == []
        delivery = session.scalar(select(NotificationDelivery))
        assert delivery is not None
        assert delivery.delivery_status == "blocked"
        assert delivery.recipient_email == "o***r@example.test"
        assert delivery.error_message == "recipient_not_allowlisted"


def test_allowlisted_delivery_is_sent_and_recorded_with_masked_target() -> None:
    adapter = FakeAdapter()
    with make_session() as session:
        result = SupplementMailService(adapter, {"owner@example.test"}).send(
            session=session,
            subject="보완 요청",
            body="누락 항목",
            candidates=candidates(),
            calendar_event_id="event-1",
        )

        assert result.outcome is DeliveryOutcome.SENT
        assert adapter.calls == [("owner@example.test", "보완 요청", "누락 항목")]
        delivery = session.scalar(select(NotificationDelivery))
        assert delivery is not None
        assert delivery.delivery_status == "sent"
        assert delivery.recipient_email == "o***r@example.test"
        assert delivery.provider_message_id == "fake-message-1"
        assert delivery.error_message is None


def test_gmail_api_adapter_sends_encoded_message_with_injected_service() -> None:
    class Messages:
        def __init__(self) -> None:
            self.payload = None

        def send(self, *, userId: str, body: dict[str, str]):
            self.payload = (userId, body)
            return self

        def execute(self) -> dict[str, str]:
            return {"id": "gmail-message-1"}

    class Users:
        def __init__(self, messages: Messages) -> None:
            self.messages_api = messages

        def messages(self) -> Messages:
            return self.messages_api

    from app.mail import GmailApiMailAdapter

    class Service:
        def __init__(self, users: Users) -> None:
            self.users_api = users

        def users(self) -> Users:
            return self.users_api

    messages = Messages()
    adapter = GmailApiMailAdapter(Service(Users(messages)))
    assert adapter.send("owner@example.test", "제목", "본문") == "gmail-message-1"
    assert messages.payload is not None
    assert messages.payload[0] == "me"
    raw = messages.payload[1]["raw"]
    assert "owner@example.test" in base64.urlsafe_b64decode(raw).decode()


def test_provider_failure_is_recorded_without_exposing_provider_details() -> None:
    with make_session() as session:
        result = SupplementMailService(FailingAdapter(), {"owner@example.test"}).send(
            session=session,
            subject="보완 요청",
            body="누락 항목",
            candidates=candidates(),
            calendar_event_id="event-1",
        )

        assert result.outcome is DeliveryOutcome.FAILED
        delivery = session.scalar(select(NotificationDelivery))
        assert delivery is not None
        assert delivery.delivery_status == "failed"
        assert delivery.recipient_email == "o***r@example.test"
        assert delivery.error_message == "provider_error"


def test_supplement_mail_readback_uses_td_stage_label_and_safe_link() -> None:
    os.environ["MAIL_LINK_BASE_URL"] = "https://example.test"
    body = supplement_body(
        event_title="크리스마스콘서트",
        start_date="2026-12-25",
        missing=[{"stage": "technical", "item": "카메라"}],
        token="token-value",
    )
    assert "3단계(TD)" in body
    assert "입력 예시" in body
    assert "즉시 반영" in body and "관리자 확인 필요" in body
    assert "http" in body
    assert "['" not in body and "../" not in body


def test_fake_adapter_readback_keeps_supplement_body_structure() -> None:
    os.environ["MAIL_LINK_BASE_URL"] = "https://example.test"
    adapter = FakeAdapter()
    body = supplement_body(
        event_title="공연",
        start_date="2026-12-25",
        missing=[{"stage": "technical", "item": "카메라"}],
        token="token-value",
    )
    with make_session() as session:
        result = SupplementMailService(adapter, {"owner@example.test"}).send(
            session=session,
            subject="보완 요청",
            body=body,
            candidates=candidates(),
            calendar_event_id="event-1",
        )
    assert result.outcome is DeliveryOutcome.SENT
    assert adapter.calls and adapter.calls[0][2] == body
    assert "3단계(TD)" in adapter.calls[0][2]
def test_lazy_adapter_refreshes_only_when_a_message_is_sent() -> None:
    created = []

    def factory():
        created.append(True)
        return FakeAdapter()

    service = SupplementMailService(
        None, {"owner@example.test"}, adapter_factory=factory  # type: ignore[arg-type]
    )
    assert created == []
    with make_session() as session:
        result = service.send(
            session=session,
            subject="보완 요청",
            body="누락 항목",
            candidates=candidates(),
            calendar_event_id="event-1",
        )
    assert result.outcome is DeliveryOutcome.SENT
    assert created == [True]


def test_token_refresh_failure_is_recorded_with_safe_reason_code() -> None:
    def factory():
        raise TokenRefreshError("token_refresh_failed")

    with make_session() as session:
        result = SupplementMailService(
            None, {"owner@example.test"}, adapter_factory=factory  # type: ignore[arg-type]
        ).send(
            session=session,
            subject="보완 요청",
            body="누락 항목",
            candidates=candidates(),
            calendar_event_id="event-1",
        )
        delivery = session.scalar(select(NotificationDelivery))

    assert result.outcome is DeliveryOutcome.FAILED
    assert delivery is not None
    assert delivery.delivery_status == "failed"
    assert delivery.error_message == "token_refresh_failed"


def test_gmail_adapter_is_not_created_during_application_import(monkeypatch) -> None:
    monkeypatch.setenv("MAIL_ADAPTER", "gmail")
    import app.main as main_module

    calls = []

    def factory():
        calls.append(True)
        raise AssertionError("Gmail must connect only at send time")

    monkeypatch.setattr(main_module, "gmail_adapter_from_environment", factory)
    service = main_module._mail_service()
    assert calls == []
    assert service._adapter is None  # type: ignore[attr-defined]
