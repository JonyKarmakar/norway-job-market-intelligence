from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest

from norway_job_market_intelligence.database.connection import (
    open_database_connection,
)
from norway_job_market_intelligence.database.repositories.current_advertisements import (
    CurrentAdvertisementOperation,
)
from norway_job_market_intelligence.database.repositories.nav_feed_progress import (
    FeedProgressInput,
    FeedProgressOperation,
)
from norway_job_market_intelligence.database.repositories.nav_source_events import (
    NavSourceEventInput,
)
from norway_job_market_intelligence.ingestion.nav_event_preparation import (
    prepare_nav_source_event,
)
from norway_job_market_intelligence.orchestration import nav_page_processing
from norway_job_market_intelligence.orchestration.nav_page_processing import (
    persist_prepared_nav_page,
)

pytestmark = pytest.mark.postgres


@pytest.fixture
def connection() -> Iterator[psycopg.Connection[tuple[Any, ...]]]:
    """Provide a clean connection to the isolated repository test database."""

    database_connection = open_database_connection()

    with database_connection.transaction():
        database_connection.execute(
            """
            TRUNCATE TABLE
                nav_feed_progress,
                job_advertisements_current,
                nav_feed_events
            RESTART IDENTITY CASCADE
            """
        )

    try:
        yield database_connection
    finally:
        database_connection.close()


def test_one_synthetic_page_flows_through_all_persistence_boundaries(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    source_updated_at = datetime(
        2026,
        8,
        12,
        12,
        0,
        tzinfo=UTC,
    )

    prepared_event = prepare_nav_source_event(
        {
            "id": "slice-event-001",
            "_feed_entry": {
                "uuid": "slice-job-001",
                "status": "ACTIVE",
            },
        },
        {
            "uuid": "slice-job-001",
            "title": "Synthetic Data Engineer",
            "municipal": "Oslo",
            "contactList": [
                {
                    "name": "Must Not Persist",
                }
            ],
        },
        feed_page_id="slice-page-001",
        source_updated_at=source_updated_at,
    )

    result = persist_prepared_nav_page(
        connection,
        [prepared_event],
        FeedProgressInput(
            feed_name="synthetic-slice-feed",
            next_url="https://example.invalid/feed/page-002",
            etag='"slice-etag-002"',
            last_modified="Wed, 12 Aug 2026 12:00:00 GMT",
            last_successful_poll_at=datetime(
                2026,
                8,
                12,
                12,
                5,
                tzinfo=UTC,
            ),
            last_event_source_time=source_updated_at,
        ),
    )

    assert result.events_received == 1
    assert result.events_inserted == 1
    assert result.duplicates == 0
    assert result.current_created == 1
    assert result.current_updated == 0
    assert result.current_unchanged == 0
    assert result.stale_events == 0
    assert result.ordering_unresolved == 0
    assert result.events[0].current_operation is CurrentAdvertisementOperation.CREATED
    assert result.progress.operation is FeedProgressOperation.CREATED

    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                event_id,
                source_event_id,
                source_job_id,
                source_status,
                payload,
                contact_data_removed
            FROM nav_feed_events
            """
        )
        event_row = cursor.fetchone()

        cursor.execute(
            """
            SELECT
                source_job_id,
                latest_event_id,
                source_status,
                current_payload
            FROM job_advertisements_current
            """
        )
        current_row = cursor.fetchone()

        cursor.execute(
            """
            SELECT
                feed_name,
                next_url,
                etag,
                last_event_source_time
            FROM nav_feed_progress
            """
        )
        progress_row = cursor.fetchone()

    assert event_row is not None
    assert event_row[1] == "slice-event-001"
    assert event_row[2] == "slice-job-001"
    assert event_row[3] == "ACTIVE"
    assert event_row[4] == {
        "uuid": "slice-job-001",
        "title": "Synthetic Data Engineer",
        "municipal": "Oslo",
    }
    assert event_row[5] is True
    assert "contactList" not in event_row[4]

    assert current_row is not None
    assert current_row[0] == "slice-job-001"
    assert current_row[1] == event_row[0]
    assert current_row[2] == "ACTIVE"
    assert current_row[3] == event_row[4]

    assert progress_row is not None
    assert progress_row[0] == "synthetic-slice-feed"
    assert progress_row[1] == "https://example.invalid/feed/page-002"
    assert progress_row[2] == '"slice-etag-002"'
    assert progress_row[3] == source_updated_at


def make_slice_event(
    *,
    event_id: str,
    job_id: str,
    status: str,
    title: str,
    source_updated_at: datetime,
) -> NavSourceEventInput:
    """Build one synthetic prepared event for slice behavior tests."""

    return prepare_nav_source_event(
        {
            "id": event_id,
            "_feed_entry": {
                "uuid": job_id,
                "status": status,
            },
        },
        {
            "uuid": job_id,
            "title": title,
            "municipal": "Oslo",
            "contactList": [{"name": "Must Not Persist"}],
        },
        feed_page_id="slice-behavior-page",
        source_updated_at=source_updated_at,
    )


def make_slice_progress(
    *,
    poll_time: datetime,
    last_event_source_time: datetime,
) -> FeedProgressInput:
    """Build one synthetic page checkpoint."""

    return FeedProgressInput(
        feed_name="synthetic-slice-behavior-feed",
        next_url="https://example.invalid/feed/page-next",
        etag='"slice-behavior-etag"',
        last_modified="Wed, 12 Aug 2026 12:00:00 GMT",
        last_successful_poll_at=poll_time,
        last_event_source_time=last_event_source_time,
    )


def read_slice_counts(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> tuple[int, int, int]:
    """Read history, current-state, and progress row counts."""

    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) FROM nav_feed_events")
        history_row = cursor.fetchone()

        cursor.execute("SELECT COUNT(*) FROM job_advertisements_current")
        current_row = cursor.fetchone()

        cursor.execute("SELECT COUNT(*) FROM nav_feed_progress")
        progress_row = cursor.fetchone()

    assert history_row is not None
    assert current_row is not None
    assert progress_row is not None

    return (
        int(history_row[0]),
        int(current_row[0]),
        int(progress_row[0]),
    )


def test_duplicate_event_is_not_inserted_twice(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    source_time = datetime(
        2026,
        8,
        12,
        10,
        0,
        tzinfo=UTC,
    )

    event = make_slice_event(
        event_id="duplicate-event-001",
        job_id="duplicate-job-001",
        status="ACTIVE",
        title="Data Engineer",
        source_updated_at=source_time,
    )

    persist_prepared_nav_page(
        connection,
        [event],
        make_slice_progress(
            poll_time=datetime(
                2026,
                8,
                12,
                10,
                5,
                tzinfo=UTC,
            ),
            last_event_source_time=source_time,
        ),
    )

    duplicate_result = persist_prepared_nav_page(
        connection,
        [event],
        make_slice_progress(
            poll_time=datetime(
                2026,
                8,
                12,
                10,
                10,
                tzinfo=UTC,
            ),
            last_event_source_time=source_time,
        ),
    )

    assert duplicate_result.events_received == 1
    assert duplicate_result.events_inserted == 0
    assert duplicate_result.duplicates == 1
    assert duplicate_result.current_unchanged == 1

    assert read_slice_counts(connection) == (1, 1, 1)


def test_newer_inactive_event_updates_current_state(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    active_time = datetime(
        2026,
        8,
        12,
        10,
        0,
        tzinfo=UTC,
    )
    inactive_time = datetime(
        2026,
        8,
        12,
        11,
        0,
        tzinfo=UTC,
    )

    active_event = make_slice_event(
        event_id="inactive-event-001",
        job_id="inactive-job-001",
        status="ACTIVE",
        title="Data Engineer",
        source_updated_at=active_time,
    )
    inactive_event = make_slice_event(
        event_id="inactive-event-002",
        job_id="inactive-job-001",
        status="INACTIVE",
        title="Data Engineer",
        source_updated_at=inactive_time,
    )

    persist_prepared_nav_page(
        connection,
        [active_event],
        make_slice_progress(
            poll_time=datetime(
                2026,
                8,
                12,
                10,
                5,
                tzinfo=UTC,
            ),
            last_event_source_time=active_time,
        ),
    )

    result = persist_prepared_nav_page(
        connection,
        [inactive_event],
        make_slice_progress(
            poll_time=datetime(
                2026,
                8,
                12,
                11,
                5,
                tzinfo=UTC,
            ),
            last_event_source_time=inactive_time,
        ),
    )

    assert result.current_updated == 1

    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT source_status
            FROM job_advertisements_current
            WHERE source_job_id = %s
            """,
            ("inactive-job-001",),
        )
        row = cursor.fetchone()

    assert row is not None
    assert row[0] == "INACTIVE"
    assert read_slice_counts(connection) == (2, 1, 1)


def test_stale_event_remains_history_without_replacing_current_state(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    newer_time = datetime(
        2026,
        8,
        12,
        12,
        0,
        tzinfo=UTC,
    )
    older_time = datetime(
        2026,
        8,
        12,
        11,
        0,
        tzinfo=UTC,
    )

    newer_event = make_slice_event(
        event_id="stale-event-newer",
        job_id="stale-job-001",
        status="ACTIVE",
        title="Newer Data Engineer",
        source_updated_at=newer_time,
    )
    older_event = make_slice_event(
        event_id="stale-event-older",
        job_id="stale-job-001",
        status="ACTIVE",
        title="Older Data Engineer",
        source_updated_at=older_time,
    )

    persist_prepared_nav_page(
        connection,
        [newer_event],
        make_slice_progress(
            poll_time=datetime(
                2026,
                8,
                12,
                12,
                5,
                tzinfo=UTC,
            ),
            last_event_source_time=newer_time,
        ),
    )

    stale_result = persist_prepared_nav_page(
        connection,
        [older_event],
        make_slice_progress(
            poll_time=datetime(
                2026,
                8,
                12,
                12,
                10,
                tzinfo=UTC,
            ),
            last_event_source_time=newer_time,
        ),
    )

    assert stale_result.stale_events == 1

    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT current_payload ->> 'title'
            FROM job_advertisements_current
            WHERE source_job_id = %s
            """,
            ("stale-job-001",),
        )
        row = cursor.fetchone()

    assert row is not None
    assert row[0] == "Newer Data Engineer"
    assert read_slice_counts(connection) == (2, 1, 1)


def test_equal_source_timestamps_leave_ordering_unresolved(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    source_time = datetime(
        2026,
        8,
        12,
        12,
        0,
        tzinfo=UTC,
    )

    first_event = make_slice_event(
        event_id="ordering-event-001",
        job_id="ordering-job-001",
        status="ACTIVE",
        title="First Data Engineer",
        source_updated_at=source_time,
    )
    second_event = make_slice_event(
        event_id="ordering-event-002",
        job_id="ordering-job-001",
        status="ACTIVE",
        title="Second Data Engineer",
        source_updated_at=source_time,
    )

    persist_prepared_nav_page(
        connection,
        [first_event],
        make_slice_progress(
            poll_time=datetime(
                2026,
                8,
                12,
                12,
                5,
                tzinfo=UTC,
            ),
            last_event_source_time=source_time,
        ),
    )

    result = persist_prepared_nav_page(
        connection,
        [second_event],
        make_slice_progress(
            poll_time=datetime(
                2026,
                8,
                12,
                12,
                10,
                tzinfo=UTC,
            ),
            last_event_source_time=source_time,
        ),
    )

    assert result.ordering_unresolved == 1

    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT current_payload ->> 'title'
            FROM job_advertisements_current
            WHERE source_job_id = %s
            """,
            ("ordering-job-001",),
        )
        row = cursor.fetchone()

    assert row is not None
    assert row[0] == "First Data Engineer"
    assert read_slice_counts(connection) == (2, 1, 1)


def test_progress_failure_rolls_back_entire_page(
    connection: psycopg.Connection[tuple[Any, ...]],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source_time = datetime(
        2026,
        8,
        12,
        12,
        0,
        tzinfo=UTC,
    )

    event = make_slice_event(
        event_id="rollback-event-001",
        job_id="rollback-job-001",
        status="ACTIVE",
        title="Rollback Data Engineer",
        source_updated_at=source_time,
    )

    def fail_progress(
        connection_value: object,
        progress_value: FeedProgressInput,
    ) -> None:
        del connection_value, progress_value
        raise RuntimeError("synthetic progress failure")

    monkeypatch.setattr(
        nav_page_processing,
        "save_feed_progress",
        fail_progress,
    )

    with pytest.raises(
        RuntimeError,
        match="synthetic progress failure",
    ):
        nav_page_processing.persist_prepared_nav_page(
            connection,
            [event],
            make_slice_progress(
                poll_time=datetime(
                    2026,
                    8,
                    12,
                    12,
                    5,
                    tzinfo=UTC,
                ),
                last_event_source_time=source_time,
            ),
        )

    assert read_slice_counts(connection) == (0, 0, 0)
