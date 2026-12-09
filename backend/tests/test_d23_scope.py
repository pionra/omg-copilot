from datetime import UTC, datetime

import pytest

from app.config import classify_since, settings
from app.scope import event_is_auto_classifiable, raw_event_projection


def test_classify_since_requires_timezone_aware_iso_datetime(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OMG_CLASSIFY_SINCE", "2026-12-09T00:00+09:00")
    assert classify_since() == datetime(2026, 12, 8, 15, tzinfo=UTC)

    monkeypatch.setenv("OMG_CLASSIFY_SINCE", "2026-12-09T00:00")
    with pytest.raises(ValueError, match="OMG_CLASSIFY_SINCE must be timezone-aware"):
        settings()


def test_only_created_or_updated_after_cutoff_is_automatically_classified(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("OMG_CLASSIFY_SINCE", "2026-12-09T00:00+09:00")
    before = {
        "id": "before",
        "created": "2026-12-08T23:59:00+09:00",
        "updated": "2026-12-08T23:59:00+09:00",
    }
    after = {
        "id": "after",
        "created": "2026-12-08T23:59:00+09:00",
        "updated": "2026-12-09T00:01:00+09:00",
    }
    assert not event_is_auto_classifiable(before)
    assert event_is_auto_classifiable(after)
    assert raw_event_projection(before)["status"] == "정형화 전(원본)"
    assert raw_event_projection(before)["missing"] == []


def test_invalid_cutoff_has_explicit_configuration_error(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("OMG_CLASSIFY_SINCE", "not-a-date")
    with pytest.raises(
        ValueError, match="OMG_CLASSIFY_SINCE must be a timezone-aware ISO datetime"
    ):
        classify_since()


def test_missing_cutoff_fails_closed_and_keeps_events_out_of_automatic_scope(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("OMG_CLASSIFY_SINCE", raising=False)
    assert classify_since() is None
    assert not event_is_auto_classifiable(
        {"id": "unscoped", "created": "2099-01-01T00:00:00+00:00"}
    )
