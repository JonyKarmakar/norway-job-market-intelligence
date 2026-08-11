from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest

from norway_job_market_intelligence.database.connection import (
    open_database_connection,
)
from norway_job_market_intelligence.database.exceptions import (
    FeedProgressPersistenceError,
)
from norway_job_market_intelligence.database.repositories.current_advertisements import (
    CurrentAdvertisementInput,
    CurrentAdvertisementOperation,
    maintain_current_advertisement,
)
from norway_job_market_intelligence.database.repositories.nav_feed_progress import (
    FeedProgressInput,
    FeedProgressOperation,
    FeedProgressRecord,
    get_feed_progress,
    save_feed_progress,
)
from norway_job_market_intelligence.database.repositories.nav_source_events import (
    NavSourceEventInput,
    insert_source_event,
)
from norway_job_market_intelligence.ingestion.privacy import prepare_payload

pytestmark = pytest.mark.postgres


@pytest.fixture
def connection() -> Iterator[psycopg.Connection[tuple[Any, ...]]]:
    """Provide a clean caller-owned connection to the isolated test database."""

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


def make_progress(
    *,
    feed_name: str = "synthetic-nav-feed",
    next_url: str | None = "https://example.invalid/feed/page-002",
    etag: str | None = '"synthetic-etag-002"',
    last_modified: str | None = "Fri, 02 Jan 2026 08:55:00 GMT",
    last_successful_poll_at: datetime | None = datetime(
        2026,
        1,
        2,
        9,
        0,
        tzinfo=UTC,
    ),
    last_event_source_time: datetime | None = datetime(
        2026,
        1,
        2,
        8,
        55,
        tzinfo=UTC,
    ),
) -> FeedProgressInput:
    """Build one fictional feed-progress checkpoint."""

    return FeedProgressInput(
        feed_name=feed_name,
        next_url=next_url,
        etag=etag,
        last_modified=last_modified,
        last_successful_poll_at=last_successful_poll_at,
        last_event_source_time=last_event_source_time,
    )


def make_source_event() -> NavSourceEventInput:
    """Build one fictional privacy-minimised source event."""

    prepared_payload = prepare_payload(
        {
            "uuid": "synthetic-job-progress-001",
            "title": "Synthetic Data Platform Engineer",
            "status": "ACTIVE",
            "contactList": [
                {
                    "name": "Fictional Contact",
                }
            ],
        }
    )

    return NavSourceEventInput(
        source_event_id="synthetic-progress-event-001",
        source_job_id="synthetic-job-progress-001",
        feed_page_id="synthetic-progress-page-001",
        source_status="ACTIVE",
        source_updated_at=datetime(
            2026,
            1,
            2,
            8,
            55,
            tzinfo=UTC,
        ),
        payload_hash=prepared_payload.payload_hash,
        payload=prepared_payload.payload,
    )


def table_counts(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> tuple[int, int, int]:
    """Return source-event, current-state and feed-progress row counts."""

    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM nav_feed_events),
                (SELECT COUNT(*) FROM job_advertisements_current),
                (SELECT COUNT(*) FROM nav_feed_progress)
            """
        )
        row = cursor.fetchone()

    assert row is not None

    return int(row[0]), int(row[1]), int(row[2])


def source_current_snapshot(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> tuple[object, ...]:
    """Return stable source-event and current-state values for isolation checks."""

    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT
                event.event_id,
                event.source_event_id,
                event.source_job_id,
                event.source_status,
                event.payload_hash,
                current_ad.latest_event_id,
                current_ad.source_status
            FROM nav_feed_events AS event
            JOIN job_advertisements_current AS current_ad
              ON current_ad.latest_event_id = event.event_id
             AND current_ad.source_job_id = event.source_job_id
            """
        )
        row = cursor.fetchone()

    assert row is not None
    return row


def test_missing_feed_progress_returns_none_without_creating_row(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    with connection.transaction():
        result = get_feed_progress(
            connection,
            "missing-synthetic-feed",
        )

    assert result is None
    assert table_counts(connection) == (0, 0, 0)


def test_first_checkpoint_persists_every_progress_field(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    progress = make_progress()

    with connection.transaction():
        result = save_feed_progress(connection, progress)

    assert result.operation is FeedProgressOperation.CREATED
    assert result.changed is True

    with connection.transaction():
        stored = get_feed_progress(connection, progress.feed_name)

    assert stored is not None
    assert stored.feed_name == progress.feed_name
    assert stored.next_url == progress.next_url
    assert stored.etag == progress.etag
    assert stored.last_modified == progress.last_modified
    assert stored.last_successful_poll_at == progress.last_successful_poll_at
    assert stored.last_event_source_time == progress.last_event_source_time
    assert isinstance(stored.updated_at, datetime)
    assert table_counts(connection) == (0, 0, 1)


def test_read_progress_returns_typed_record_from_existing_database_row(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    expected_updated_at = datetime(
        2026,
        1,
        3,
        9,
        1,
        tzinfo=UTC,
    )

    with connection.transaction():
        connection.execute(
            """
            INSERT INTO nav_feed_progress (
                feed_name,
                next_url,
                etag,
                last_modified,
                last_successful_poll_at,
                last_event_source_time,
                updated_at
            )
            VALUES (
                %s,
                %s,
                %s,
                %s,
                %s,
                %s,
                %s
            )
            """,
            (
                "synthetic-direct-feed",
                None,
                None,
                None,
                datetime(2026, 1, 3, 9, 0, tzinfo=UTC),
                None,
                expected_updated_at,
            ),
        )

    with connection.transaction():
        result = get_feed_progress(
            connection,
            "synthetic-direct-feed",
        )

    assert isinstance(result, FeedProgressRecord)
    assert result.feed_name == "synthetic-direct-feed"
    assert result.next_url is None
    assert result.etag is None
    assert result.last_modified is None
    assert result.last_successful_poll_at == datetime(
        2026,
        1,
        3,
        9,
        0,
        tzinfo=UTC,
    )
    assert result.last_event_source_time is None
    assert result.updated_at == expected_updated_at


def test_existing_checkpoint_is_updated_without_creating_second_row(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    initial = make_progress(
        next_url="https://example.invalid/feed/page-001",
        etag='"synthetic-etag-001"',
        last_modified="Thu, 01 Jan 2026 08:55:00 GMT",
        last_successful_poll_at=datetime(
            2026,
            1,
            1,
            9,
            0,
            tzinfo=UTC,
        ),
        last_event_source_time=datetime(
            2026,
            1,
            1,
            8,
            55,
            tzinfo=UTC,
        ),
    )
    later = make_progress()

    with connection.transaction():
        created = save_feed_progress(connection, initial)

    first_updated_at = created.progress.updated_at

    with connection.transaction():
        updated = save_feed_progress(connection, later)

    assert created.operation is FeedProgressOperation.CREATED
    assert updated.operation is FeedProgressOperation.UPDATED
    assert updated.changed is True
    assert updated.progress.feed_name == initial.feed_name
    assert updated.progress.next_url == later.next_url
    assert updated.progress.etag == later.etag
    assert updated.progress.last_modified == later.last_modified
    assert updated.progress.last_successful_poll_at == later.last_successful_poll_at
    assert updated.progress.last_event_source_time == later.last_event_source_time
    assert updated.progress.updated_at >= first_updated_at
    assert table_counts(connection) == (0, 0, 1)


def test_identical_checkpoint_is_unchanged_and_preserves_updated_at(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    progress = make_progress()

    with connection.transaction():
        created = save_feed_progress(connection, progress)

    original_updated_at = created.progress.updated_at

    with connection.transaction():
        unchanged = save_feed_progress(connection, progress)

    assert unchanged.operation is FeedProgressOperation.UNCHANGED
    assert unchanged.changed is False
    assert unchanged.progress.updated_at == original_updated_at
    assert table_counts(connection) == (0, 0, 1)


def test_two_feed_checkpoints_remain_independent(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    feed_a_initial = make_progress(
        feed_name="synthetic-feed-a",
        next_url="https://example.invalid/a/page-001",
        etag='"etag-a-001"',
    )
    feed_b = make_progress(
        feed_name="synthetic-feed-b",
        next_url=None,
        etag=None,
        last_modified=None,
        last_successful_poll_at=None,
        last_event_source_time=None,
    )

    with connection.transaction():
        save_feed_progress(connection, feed_a_initial)
        feed_b_created = save_feed_progress(connection, feed_b)

    feed_b_updated_at = feed_b_created.progress.updated_at

    feed_a_later = make_progress(
        feed_name="synthetic-feed-a",
        next_url="https://example.invalid/a/page-002",
        etag='"etag-a-002"',
    )

    with connection.transaction():
        result = save_feed_progress(connection, feed_a_later)

    assert result.operation is FeedProgressOperation.UPDATED

    with connection.transaction():
        stored_a = get_feed_progress(connection, "synthetic-feed-a")
        stored_b = get_feed_progress(connection, "synthetic-feed-b")

    assert stored_a is not None
    assert stored_b is not None
    assert stored_a.next_url == "https://example.invalid/a/page-002"
    assert stored_a.etag == '"etag-a-002"'
    assert stored_b.next_url is None
    assert stored_b.etag is None
    assert stored_b.updated_at == feed_b_updated_at
    assert table_counts(connection) == (0, 0, 2)


def test_blank_feed_name_constraint_remains_visible_to_repository(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    with (
        pytest.raises(
            FeedProgressPersistenceError,
            match="Unable to persist NAV feed progress",
        ) as captured_error,
        connection.transaction(),
    ):
        save_feed_progress(
            connection,
            make_progress(feed_name="   "),
        )

    assert isinstance(
        captured_error.value.__cause__,
        psycopg.errors.CheckViolation,
    )
    assert table_counts(connection) == (0, 0, 0)


def test_caller_can_roll_back_progress_checkpoint(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    progress = make_progress()

    with (
        pytest.raises(RuntimeError, match="synthetic transaction failure"),
        connection.transaction(),
    ):
        result = save_feed_progress(connection, progress)

        assert result.operation is FeedProgressOperation.CREATED
        raise RuntimeError("synthetic transaction failure")

    with connection.transaction():
        stored = get_feed_progress(connection, progress.feed_name)

    assert stored is None
    assert table_counts(connection) == (0, 0, 0)

    with connection.transaction():
        row = connection.execute("SELECT 1").fetchone()

    assert row == (1,)


def test_caller_can_roll_back_event_current_state_and_progress_together(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    source_event = make_source_event()
    progress = make_progress(
        feed_name="synthetic-composed-feed",
    )

    with (
        pytest.raises(RuntimeError, match="synthetic composed failure"),
        connection.transaction(),
    ):
        event_result = insert_source_event(
            connection,
            source_event,
        )
        current_result = maintain_current_advertisement(
            connection,
            CurrentAdvertisementInput(
                source_job_id=source_event.source_job_id,
                candidate_event_id=event_result.event_id,
            ),
        )
        progress_result = save_feed_progress(
            connection,
            progress,
        )

        assert event_result.inserted is True
        assert current_result.operation is CurrentAdvertisementOperation.CREATED
        assert progress_result.operation is FeedProgressOperation.CREATED

        raise RuntimeError("synthetic composed failure")

    assert table_counts(connection) == (0, 0, 0)

    with connection.transaction():
        row = connection.execute("SELECT 1").fetchone()

    assert row == (1,)


def test_progress_only_operation_does_not_modify_event_or_current_state(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    source_event = make_source_event()

    with connection.transaction():
        event_result = insert_source_event(
            connection,
            source_event,
        )
        maintain_current_advertisement(
            connection,
            CurrentAdvertisementInput(
                source_job_id=source_event.source_job_id,
                candidate_event_id=event_result.event_id,
            ),
        )

    before = source_current_snapshot(connection)

    with connection.transaction():
        save_feed_progress(
            connection,
            make_progress(),
        )

    after = source_current_snapshot(connection)

    assert before == after
    assert table_counts(connection) == (1, 1, 1)


def test_database_failure_does_not_expose_sensitive_checkpoint_values(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    sensitive_token = "fictional-secret-nav-token"
    sensitive_etag = '"fictional-secret-etag"'

    progress = make_progress(
        feed_name="   ",
        next_url=(f"https://example.invalid/feed?access_token={sensitive_token}"),
        etag=sensitive_etag,
        last_modified="fictional-private-http-value",
    )

    with (
        pytest.raises(
            FeedProgressPersistenceError,
            match="Unable to persist NAV feed progress",
        ) as captured_error,
        connection.transaction(),
    ):
        save_feed_progress(
            connection,
            progress,
        )

    public_error = str(captured_error.value)

    assert sensitive_token not in public_error
    assert sensitive_etag not in public_error
    assert progress.next_url is not None
    assert progress.last_modified is not None
    assert progress.next_url not in public_error
    assert progress.last_modified not in public_error
    assert isinstance(
        captured_error.value.__cause__,
        psycopg.errors.CheckViolation,
    )
    assert table_counts(connection) == (0, 0, 0)
