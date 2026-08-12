"""Prepare one NAV feed event for source-event persistence."""

from datetime import datetime
from typing import cast

from norway_job_market_intelligence.database.repositories.nav_source_events import (
    NavSourceEventInput,
)
from norway_job_market_intelligence.ingestion.exceptions import (
    NavFeedStructureError,
)
from norway_job_market_intelligence.ingestion.privacy import prepare_payload


def prepare_nav_source_event(
    feed_item: object,
    detailed_payload: object,
    *,
    feed_page_id: str | None = None,
    source_updated_at: datetime | None = None,
) -> NavSourceEventInput:
    """Convert one NAV feed event and detailed payload into persistence input."""

    item = _require_json_object(
        feed_item,
        "NAV feed item",
    )

    source_event_id = _require_nonblank_string(
        item.get("id"),
        "NAV feed item id",
    )

    feed_entry = _require_json_object(
        item.get("_feed_entry"),
        "NAV feed item _feed_entry",
    )

    source_job_id = _require_nonblank_string(
        feed_entry.get("uuid"),
        "NAV advertisement uuid",
    )

    source_status = _require_nonblank_string(
        feed_entry.get("status"),
        "NAV advertisement status",
    )

    _validate_optional_feed_page_id(feed_page_id)
    _validate_optional_source_timestamp(source_updated_at)

    prepared_payload = prepare_payload(detailed_payload)

    return NavSourceEventInput(
        source_event_id=source_event_id,
        source_job_id=source_job_id,
        feed_page_id=feed_page_id,
        source_status=source_status,
        source_updated_at=source_updated_at,
        payload_hash=prepared_payload.payload_hash,
        payload=prepared_payload.payload,
    )


def _require_json_object(
    value: object,
    field_name: str,
) -> dict[str, object]:
    if not isinstance(value, dict):
        raise NavFeedStructureError(f"{field_name} must be a JSON object.")

    if not all(isinstance(key, str) for key in value):
        raise NavFeedStructureError(f"{field_name} object keys must be strings.")

    return cast(dict[str, object], value)


def _require_nonblank_string(
    value: object,
    field_name: str,
) -> str:
    if not isinstance(value, str) or not value.strip():
        raise NavFeedStructureError(f"{field_name} must be a non-empty string.")

    return value


def _validate_optional_feed_page_id(
    feed_page_id: str | None,
) -> None:
    if feed_page_id is not None and not feed_page_id.strip():
        raise NavFeedStructureError("NAV feed page id must be a non-empty string when provided.")


def _validate_optional_source_timestamp(
    source_updated_at: datetime | None,
) -> None:
    if source_updated_at is None:
        return

    if source_updated_at.tzinfo is None or source_updated_at.utcoffset() is None:
        raise NavFeedStructureError(
            "NAV source update timestamp must be timezone-aware when provided."
        )
