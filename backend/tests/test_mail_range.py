import pytest

from app.mail import (
    RecipientCandidate,
    SupplementMailService,
    group_missing_by_recipient,
    people_email_map,
    supplement_body,
    supplement_link,
)


def test_mail_routes_owner_then_creator_then_admin_and_groups_duplicates() -> None:
    missing = [
        {"stage": 1, "item": "장소", "owner": "PM"},
        {"stage": 2, "item": "TD", "owner": "TD"},
        {"stage": 3, "item": "견적", "owner": "PM"},
    ]
    grouped = group_missing_by_recipient(
        missing,
        owner_emails={"PM": "pm@example.test", "TD": "td@example.test"},
        creator_email="creator@example.test",
        admin_email="admin@example.test",
    )
    assert list(grouped) == ["pm@example.test", "td@example.test"]
    assert len(grouped["pm@example.test"]) == 2
    assert SupplementMailService.group_recipients(
        [RecipientCandidate("PM", "pm@example.test"), RecipientCandidate("PM", "pm@example.test")]
    ) == {"pm@example.test": ["PM"]}


def test_mail_body_contains_korean_date_stages_and_encoded_token_link(monkeypatch) -> None:
    monkeypatch.setenv("MAIL_LINK_BASE_URL", "https://example.test/보완")
    body = supplement_body(
        event_title="공연-추",
        start_date="2026-10-01",
        missing=[{"stage": 1, "item": "장소"}],
        token="token/id",
    )
    assert "공연-추" in body
    assert "2026-10-01" in body
    assert "장소" in body
    assert "token%2Fid" in body
    assert "1단계(작성자·PM)" in body
    assert "입력 예시" in body
    assert "즉시 반영" in body
    assert "관리자 확인 필요" in body
    assert supplement_link("token/id").startswith("https://example.test/")


def test_missing_mail_link_base_url_cannot_create_a_public_or_relative_link(monkeypatch) -> None:
    monkeypatch.delenv("MAIL_LINK_BASE_URL", raising=False)
    with pytest.raises(ValueError, match="MAIL_LINK_BASE_URL"):
        supplement_link("token-demo")

    monkeypatch.setenv("MAIL_LINK_BASE_URL", "   ")
    with pytest.raises(ValueError, match="MAIL_LINK_BASE_URL"):
        supplement_link("token-demo")


def test_people_override_replaces_fixture_mailbox(monkeypatch) -> None:
    monkeypatch.setenv("PEOPLE_EMAIL_OVERRIDES", '{"추":"safe@example.test"}')
    assert people_email_map()["추"] == "safe@example.test"
