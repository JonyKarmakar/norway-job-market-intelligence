from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, Self, cast

import psycopg
import pytest

from norway_job_market_intelligence.database.exceptions import (
    FeedProgressPersistenceError,
)
from norway_job_market_intelligence.database.repositories.nav_feed_progress import (
    FeedProgressInput,
    FeedProgressOperation,
    FeedProgressRecord,
    FeedProgressResult,
    get_feed_progress,
    save_feed_progress,
)


class FakeCursor:
    def __init__(
        self,
        responses: list[tuple[object, ...] | None],
        error: psycopg.Error | None = None,
    ) -> None:
        self.responses = responses
        self.error = error
        self.executions: list[tuple[str, Mapping[str, object]]] = []

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: object,
    ) -> None:
        return None

    def execute(
        self,
        query: str,
        parameters: Mapping[str, object],
    ) -> None:
        self.executions.append((query, parameters))

        if self.error is not None:
            raise self.error

    def fetchone(self) -> tuple[object, ...] | None:
        return self.responses.pop(0)


class FakeConnection:
    def __init__(self, cursor: FakeCursor) -> None:
        self.fake_cursor = cursor

    def cursor(self) -> FakeCursor:
        return self.fake_cursor


def repository_connection(
    cursor: FakeCursor,
) -> psycopg.Connection[tuple[Any, ...]]:
    return cast(
        psycopg.Connection[tuple[Any, ...]],
        FakeConnection(cursor),
    )


def progress_input(
    *,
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
    return FeedProgressInput(
        feed_name="synthetic-nav-feed",
        next_url=next_url,
        etag=etag,
        last_modified=last_modified,
        last_successful_poll_at=last_successful_poll_at,
        last_event_source_time=last_event_source_time,
    )


def progress_row(
    *,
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
    updated_at: datetime = datetime(
        2026,
        1,
        2,
        9,
        1,
        tzinfo=UTC,
    ),
) -> tuple[object, ...]:
    return (
        "synthetic-nav-feed",
        next_url,
        etag,
        last_modified,
        last_successful_poll_at,
        last_event_source_time,
        updated_at,
    )


@pytest.mark.parametrize(
    ("operation", "expected_changed"),
    [
        (FeedProgressOperation.CREATED, True),
        (FeedProgressOperation.UPDATED, True),
        (FeedProgressOperation.UNCHANGED, False),
    ],
)
def test_result_reports_whether_feed_progress_changed(
    operation: FeedProgressOperation,
    expected_changed: bool,
) -> None:
    record = FeedProgressRecord(
        feed_name="synthetic-nav-feed",
        next_url=None,
        etag=None,
        last_modified=None,
        last_successful_poll_at=None,
        last_event_source_time=None,
        updated_at=datetime(2026, 1, 2, 9, 1, tzinfo=UTC),
    )
    result = FeedProgressResult(
        progress=record,
        operation=operation,
    )

    assert result.changed is expected_changed


def test_get_feed_progress_returns_none_when_feed_is_missing() -> None:
    cursor = FakeCursor(responses=[None])

    result = get_feed_progress(
        repository_connection(cursor),
        "synthetic-nav-feed",
    )

    assert result is None
    assert len(cursor.executions) == 1
    assert "SELECT" in cursor.executions[0][0]
    assert "nav_feed_progress" in cursor.executions[0][0]
    assert cursor.executions[0][1]["feed_name"] == "synthetic-nav-feed"


def test_get_feed_progress_returns_typed_record() -> None:
    expected_updated_at = datetime(2026, 1, 2, 9, 1, tzinfo=UTC)
    cursor = FakeCursor(
        responses=[
            progress_row(updated_at=expected_updated_at),
        ]
    )

    result = get_feed_progress(
        repository_connection(cursor),
        "synthetic-nav-feed",
    )

    assert result is not None
    assert result.feed_name == "synthetic-nav-feed"
    assert result.next_url == "https://example.invalid/feed/page-002"
    assert result.etag == '"synthetic-etag-002"'
    assert result.last_modified == "Fri, 02 Jan 2026 08:55:00 GMT"
    assert result.last_successful_poll_at == datetime(
        2026,
        1,
        2,
        9,
        0,
        tzinfo=UTC,
    )
    assert result.last_event_source_time == datetime(
        2026,
        1,
        2,
        8,
        55,
        tzinfo=UTC,
    )
    assert result.updated_at == expected_updated_at


def test_save_feed_progress_creates_first_checkpoint() -> None:
    cursor = FakeCursor(responses=[progress_row()])

    result = save_feed_progress(
        repository_connection(cursor),
        progress_input(),
    )

    assert result.operation is FeedProgressOperation.CREATED
    assert result.changed is True
    assert len(cursor.executions) == 1

    query, parameters = cursor.executions[0]

    assert "INSERT INTO nav_feed_progress" in query
    assert "ON CONFLICT (feed_name) DO NOTHING" in query
    assert parameters["feed_name"] == "synthetic-nav-feed"
    assert parameters["next_url"] == "https://example.invalid/feed/page-002"
    assert parameters["etag"] == '"synthetic-etag-002"'


def test_save_identical_progress_returns_unchanged_without_update() -> None:
    existing_updated_at = datetime(2026, 1, 2, 9, 1, tzinfo=UTC)
    cursor = FakeCursor(
        responses=[
            None,
            progress_row(updated_at=existing_updated_at),
        ]
    )

    result = save_feed_progress(
        repository_connection(cursor),
        progress_input(),
    )

    assert result.operation is FeedProgressOperation.UNCHANGED
    assert result.changed is False
    assert result.progress.updated_at == existing_updated_at
    assert len(cursor.executions) == 2
    assert "INSERT INTO nav_feed_progress" in cursor.executions[0][0]
    assert "FOR UPDATE" in cursor.executions[1][0]
    assert not any("UPDATE nav_feed_progress" in query for query, _ in cursor.executions)


def test_save_changed_progress_updates_checkpoint() -> None:
    earlier_updated_at = datetime(2026, 1, 1, 9, 1, tzinfo=UTC)
    later_updated_at = datetime(2026, 1, 2, 9, 1, tzinfo=UTC)

    cursor = FakeCursor(
        responses=[
            None,
            progress_row(
                next_url="https://example.invalid/feed/page-001",
                etag='"synthetic-etag-001"',
                updated_at=earlier_updated_at,
            ),
            progress_row(updated_at=later_updated_at),
        ]
    )

    result = save_feed_progress(
        repository_connection(cursor),
        progress_input(),
    )

    assert result.operation is FeedProgressOperation.UPDATED
    assert result.changed is True
    assert result.progress.updated_at == later_updated_at
    assert len(cursor.executions) == 3
    assert "FOR UPDATE" in cursor.executions[1][0]
    assert "UPDATE nav_feed_progress" in cursor.executions[2][0]
    assert "updated_at = NOW()" in cursor.executions[2][0]


def test_missing_progress_after_conflict_raises_safe_error() -> None:
    cursor = FakeCursor(responses=[None, None])

    with pytest.raises(
        FeedProgressPersistenceError,
        match="Feed-progress checkpoint produced no database result",
    ):
        save_feed_progress(
            repository_connection(cursor),
            progress_input(),
        )


def test_missing_update_result_raises_safe_error() -> None:
    cursor = FakeCursor(
        responses=[
            None,
            progress_row(
                next_url="https://example.invalid/feed/page-001",
            ),
            None,
        ]
    )

    with pytest.raises(
        FeedProgressPersistenceError,
        match="Feed-progress update produced no database result",
    ):
        save_feed_progress(
            repository_connection(cursor),
            progress_input(),
        )


def test_read_database_error_is_translated_without_exposing_details() -> None:
    sensitive_value = "fictional-database-password"
    database_error = psycopg.errors.DatabaseError(f"Connection failed with {sensitive_value}")
    cursor = FakeCursor(
        responses=[],
        error=database_error,
    )

    with pytest.raises(
        FeedProgressPersistenceError,
        match="Unable to read NAV feed progress",
    ) as captured_error:
        get_feed_progress(
            repository_connection(cursor),
            "synthetic-nav-feed",
        )

    assert sensitive_value not in str(captured_error.value)
    assert captured_error.value.__cause__ is database_error


def test_write_database_error_is_translated_without_exposing_details() -> None:
    sensitive_value = "fictional-nav-token"
    database_error = psycopg.errors.CheckViolation(f"Failure contained {sensitive_value}")
    cursor = FakeCursor(
        responses=[],
        error=database_error,
    )

    with pytest.raises(
        FeedProgressPersistenceError,
        match="Unable to persist NAV feed progress",
    ) as captured_error:
        save_feed_progress(
            repository_connection(cursor),
            progress_input(),
        )

    assert sensitive_value not in str(captured_error.value)
    assert captured_error.value.__cause__ is database_error


def test_repository_targets_only_feed_progress_table() -> None:
    cursor = FakeCursor(responses=[progress_row()])

    save_feed_progress(
        repository_connection(cursor),
        progress_input(),
    )

    executed_sql = "\n".join(query for query, _ in cursor.executions)

    assert "nav_feed_progress" in executed_sql
    assert "nav_feed_events" not in executed_sql
    assert "job_advertisements_current" not in executed_sql
