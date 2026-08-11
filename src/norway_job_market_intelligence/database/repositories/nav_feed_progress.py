"""Persistence boundary for resumable NAV feed progress."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any, Final, cast

import psycopg

from norway_job_market_intelligence.database.exceptions import (
    FeedProgressPersistenceError,
)

_SELECT_FEED_PROGRESS_SQL: Final = """
    SELECT
        feed_name,
        next_url,
        etag,
        last_modified,
        last_successful_poll_at,
        last_event_source_time,
        updated_at
    FROM nav_feed_progress
    WHERE feed_name = %(feed_name)s
"""

_INSERT_FEED_PROGRESS_SQL: Final = """
    INSERT INTO nav_feed_progress (
        feed_name,
        next_url,
        etag,
        last_modified,
        last_successful_poll_at,
        last_event_source_time
    )
    VALUES (
        %(feed_name)s,
        %(next_url)s,
        %(etag)s,
        %(last_modified)s,
        %(last_successful_poll_at)s,
        %(last_event_source_time)s
    )
    ON CONFLICT (feed_name) DO NOTHING
    RETURNING
        feed_name,
        next_url,
        etag,
        last_modified,
        last_successful_poll_at,
        last_event_source_time,
        updated_at
"""

_SELECT_FEED_PROGRESS_FOR_UPDATE_SQL: Final = """
    SELECT
        feed_name,
        next_url,
        etag,
        last_modified,
        last_successful_poll_at,
        last_event_source_time,
        updated_at
    FROM nav_feed_progress
    WHERE feed_name = %(feed_name)s
    FOR UPDATE
"""

_UPDATE_FEED_PROGRESS_SQL: Final = """
    UPDATE nav_feed_progress
    SET
        next_url = %(next_url)s,
        etag = %(etag)s,
        last_modified = %(last_modified)s,
        last_successful_poll_at = %(last_successful_poll_at)s,
        last_event_source_time = %(last_event_source_time)s,
        updated_at = NOW()
    WHERE feed_name = %(feed_name)s
    RETURNING
        feed_name,
        next_url,
        etag,
        last_modified,
        last_successful_poll_at,
        last_event_source_time,
        updated_at
"""


class FeedProgressOperation(StrEnum):
    """Meaningful outcomes from saving feed progress."""

    CREATED = "created"
    UPDATED = "updated"
    UNCHANGED = "unchanged"


@dataclass(frozen=True, slots=True)
class FeedProgressInput:
    """Checkpoint values supplied by the future ingestion caller."""

    feed_name: str
    next_url: str | None = None
    etag: str | None = None
    last_modified: str | None = None
    last_successful_poll_at: datetime | None = None
    last_event_source_time: datetime | None = None


@dataclass(frozen=True, slots=True)
class FeedProgressRecord:
    """Stored progress state for one configured NAV feed."""

    feed_name: str
    next_url: str | None
    etag: str | None
    last_modified: str | None
    last_successful_poll_at: datetime | None
    last_event_source_time: datetime | None
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class FeedProgressResult:
    """Outcome of creating, updating or rediscovering one checkpoint."""

    progress: FeedProgressRecord
    operation: FeedProgressOperation

    @property
    def changed(self) -> bool:
        """Report whether the progress row was inserted or updated."""

        return self.operation in {
            FeedProgressOperation.CREATED,
            FeedProgressOperation.UPDATED,
        }


def _feed_progress_record_from_row(
    row: tuple[Any, ...],
) -> FeedProgressRecord:
    """Map one database row to the typed feed-progress record."""

    return FeedProgressRecord(
        feed_name=str(row[0]),
        next_url=cast(str | None, row[1]),
        etag=cast(str | None, row[2]),
        last_modified=cast(str | None, row[3]),
        last_successful_poll_at=cast(datetime | None, row[4]),
        last_event_source_time=cast(datetime | None, row[5]),
        updated_at=cast(datetime, row[6]),
    )


def get_feed_progress(
    connection: psycopg.Connection[tuple[Any, ...]],
    feed_name: str,
) -> FeedProgressRecord | None:
    """Read feed progress without modifying the caller-owned transaction."""

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                _SELECT_FEED_PROGRESS_SQL,
                {"feed_name": feed_name},
            )
            row = cursor.fetchone()
    except psycopg.Error as error:
        raise FeedProgressPersistenceError("Unable to read NAV feed progress.") from error

    if row is None:
        return None

    return _feed_progress_record_from_row(row)


def _progress_values_match(
    record: FeedProgressRecord,
    progress: FeedProgressInput,
) -> bool:
    """Compare persisted checkpoint values without comparing updated_at."""

    return (
        record.feed_name == progress.feed_name
        and record.next_url == progress.next_url
        and record.etag == progress.etag
        and record.last_modified == progress.last_modified
        and record.last_successful_poll_at == progress.last_successful_poll_at
        and record.last_event_source_time == progress.last_event_source_time
    )


def save_feed_progress(
    connection: psycopg.Connection[tuple[Any, ...]],
    progress: FeedProgressInput,
) -> FeedProgressResult:
    """Save one checkpoint without committing the caller-owned transaction."""

    parameters: dict[str, object] = {
        "feed_name": progress.feed_name,
        "next_url": progress.next_url,
        "etag": progress.etag,
        "last_modified": progress.last_modified,
        "last_successful_poll_at": progress.last_successful_poll_at,
        "last_event_source_time": progress.last_event_source_time,
    }

    try:
        with connection.cursor() as cursor:
            cursor.execute(
                _INSERT_FEED_PROGRESS_SQL,
                parameters,
            )
            created_row = cursor.fetchone()

            if created_row is not None:
                return FeedProgressResult(
                    progress=_feed_progress_record_from_row(created_row),
                    operation=FeedProgressOperation.CREATED,
                )

            cursor.execute(
                _SELECT_FEED_PROGRESS_FOR_UPDATE_SQL,
                {"feed_name": progress.feed_name},
            )
            existing_row = cursor.fetchone()

            if existing_row is None:
                raise FeedProgressPersistenceError(
                    "Feed-progress checkpoint produced no database result."
                )

            existing_progress = _feed_progress_record_from_row(existing_row)

            if _progress_values_match(existing_progress, progress):
                return FeedProgressResult(
                    progress=existing_progress,
                    operation=FeedProgressOperation.UNCHANGED,
                )

            cursor.execute(
                _UPDATE_FEED_PROGRESS_SQL,
                parameters,
            )
            updated_row = cursor.fetchone()

            if updated_row is None:
                raise FeedProgressPersistenceError(
                    "Feed-progress update produced no database result."
                )

            return FeedProgressResult(
                progress=_feed_progress_record_from_row(updated_row),
                operation=FeedProgressOperation.UPDATED,
            )

    except psycopg.Error as error:
        raise FeedProgressPersistenceError("Unable to persist NAV feed progress.") from error
