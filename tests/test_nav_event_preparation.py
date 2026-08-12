from datetime import UTC, datetime

import pytest

from norway_job_market_intelligence.ingestion.exceptions import (
    NavFeedStructureError,
    PrivacyValidationError,
)
from norway_job_market_intelligence.ingestion.nav_event_preparation import (
    prepare_nav_source_event,
)
from norway_job_market_intelligence.ingestion.privacy import (
    calculate_payload_hash,
)


def test_prepare_nav_source_event_maps_and_minimises_payload() -> None:
    feed_item: dict[str, object] = {
        "id": "event-001",
        "_feed_entry": {
            "uuid": "job-001",
            "status": "ACTIVE",
        },
    }
    detailed_payload: dict[str, object] = {
        "uuid": "job-001",
        "title": "Synthetic Data Engineer",
        "contactList": [{"name": "Private Contact"}],
        "metadata": {"source": "synthetic"},
    }
    source_updated_at = datetime(
        2026,
        8,
        12,
        10,
        30,
        tzinfo=UTC,
    )

    result = prepare_nav_source_event(
        feed_item,
        detailed_payload,
        feed_page_id="page-001",
        source_updated_at=source_updated_at,
    )

    expected_payload: dict[str, object] = {
        "uuid": "job-001",
        "title": "Synthetic Data Engineer",
        "metadata": {"source": "synthetic"},
    }

    assert result.source_event_id == "event-001"
    assert result.source_job_id == "job-001"
    assert result.feed_page_id == "page-001"
    assert result.source_status == "ACTIVE"
    assert result.source_updated_at == source_updated_at
    assert result.payload == expected_payload
    assert result.payload_hash == calculate_payload_hash(expected_payload)
    assert result.contact_data_removed is True
    assert "contactList" not in result.payload


@pytest.mark.parametrize(
    ("feed_item", "expected_message"),
    [
        (
            {
                "_feed_entry": {
                    "uuid": "job-001",
                    "status": "ACTIVE",
                }
            },
            "NAV feed item id",
        ),
        (
            {
                "id": "event-001",
                "_feed_entry": {
                    "status": "ACTIVE",
                },
            },
            "NAV advertisement uuid",
        ),
        (
            {
                "id": "event-001",
                "_feed_entry": {
                    "uuid": "job-001",
                },
            },
            "NAV advertisement status",
        ),
    ],
)
def test_prepare_nav_source_event_rejects_missing_required_identity(
    feed_item: dict[str, object],
    expected_message: str,
) -> None:
    with pytest.raises(
        NavFeedStructureError,
        match=expected_message,
    ):
        prepare_nav_source_event(
            feed_item,
            {"uuid": "job-001"},
        )


def test_prepare_nav_source_event_rejects_missing_feed_entry() -> None:
    with pytest.raises(
        NavFeedStructureError,
        match="NAV feed item _feed_entry",
    ):
        prepare_nav_source_event(
            {"id": "event-001"},
            {"uuid": "job-001"},
        )


def test_prepare_nav_source_event_rejects_naive_source_timestamp() -> None:
    feed_item: dict[str, object] = {
        "id": "event-001",
        "_feed_entry": {
            "uuid": "job-001",
            "status": "ACTIVE",
        },
    }

    with pytest.raises(
        NavFeedStructureError,
        match="timezone-aware",
    ):
        prepare_nav_source_event(
            feed_item,
            {"uuid": "job-001"},
            source_updated_at=datetime(2026, 8, 12, 10, 30),
        )


def test_prepare_nav_source_event_rejects_blank_feed_page_id() -> None:
    feed_item: dict[str, object] = {
        "id": "event-001",
        "_feed_entry": {
            "uuid": "job-001",
            "status": "ACTIVE",
        },
    }

    with pytest.raises(
        NavFeedStructureError,
        match="NAV feed page id",
    ):
        prepare_nav_source_event(
            feed_item,
            {"uuid": "job-001"},
            feed_page_id="   ",
        )


def test_prepare_nav_source_event_preserves_privacy_validation_failure() -> None:
    feed_item: dict[str, object] = {
        "id": "event-001",
        "_feed_entry": {
            "uuid": "job-001",
            "status": "ACTIVE",
        },
    }

    with pytest.raises(
        PrivacyValidationError,
        match="NAV payload must be a JSON object",
    ):
        prepare_nav_source_event(
            feed_item,
            ["not", "an", "object"],
        )
