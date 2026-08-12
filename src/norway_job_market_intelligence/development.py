"""Safe development demonstrations for NJMI."""

from datetime import UTC, datetime
from typing import Any

import psycopg

from norway_job_market_intelligence.database.connection import (
    open_database_connection,
)
from norway_job_market_intelligence.database.repositories.nav_feed_progress import (
    FeedProgressInput,
)
from norway_job_market_intelligence.ingestion.nav_event_preparation import (
    prepare_nav_source_event,
)
from norway_job_market_intelligence.orchestration.nav_page_processing import (
    NavPageProcessingResult,
    persist_prepared_nav_page,
)


def run_synthetic_ingestion_slice() -> None:
    """Run one controlled synthetic NAV page through real PostgreSQL."""

    prepared_events = [
        prepare_nav_source_event(
            {
                "id": "demo-event-001",
                "_feed_entry": {
                    "uuid": "demo-job-001",
                    "status": "ACTIVE",
                },
            },
            {
                "uuid": "demo-job-001",
                "title": "Junior Data Engineer",
                "municipal": "Oslo",
                "contactList": [{"name": "Must Not Persist"}],
            },
            feed_page_id="demo-page-001",
            source_updated_at=datetime(
                2026,
                8,
                12,
                10,
                0,
                tzinfo=UTC,
            ),
        ),
        prepare_nav_source_event(
            {
                "id": "demo-event-002",
                "_feed_entry": {
                    "uuid": "demo-job-002",
                    "status": "ACTIVE",
                },
            },
            {
                "uuid": "demo-job-002",
                "title": "Analytics Engineer",
                "municipal": "Bergen",
                "contactList": [{"name": "Must Not Persist"}],
            },
            feed_page_id="demo-page-001",
            source_updated_at=datetime(
                2026,
                8,
                12,
                11,
                0,
                tzinfo=UTC,
            ),
        ),
        prepare_nav_source_event(
            {
                "id": "demo-event-003",
                "_feed_entry": {
                    "uuid": "demo-job-001",
                    "status": "ACTIVE",
                },
            },
            {
                "uuid": "demo-job-001",
                "title": "Junior Data Platform Engineer",
                "municipal": "Oslo",
                "contactList": [{"name": "Must Not Persist"}],
            },
            feed_page_id="demo-page-001",
            source_updated_at=datetime(
                2026,
                8,
                12,
                12,
                0,
                tzinfo=UTC,
            ),
        ),
    ]

    progress = FeedProgressInput(
        feed_name="synthetic-demo-feed",
        next_url="https://example.invalid/feed/page-002",
        etag='"demo-etag-002"',
        last_modified="Wed, 12 Aug 2026 12:00:00 GMT",
        last_successful_poll_at=datetime(
            2026,
            8,
            12,
            12,
            5,
            tzinfo=UTC,
        ),
        last_event_source_time=datetime(
            2026,
            8,
            12,
            12,
            0,
            tzinfo=UTC,
        ),
    )

    connection = open_database_connection()

    try:
        result = persist_prepared_nav_page(
            connection,
            prepared_events,
            progress,
        )

        _print_processing_result(result)
        _print_database_state(connection)
    finally:
        connection.close()


def _print_processing_result(
    result: NavPageProcessingResult,
) -> None:
    print()
    print("NJMI synthetic ingestion slice")
    print("=" * 31)
    print()
    print(f"Events received:       {result.events_received}")
    print(f"Events inserted:       {result.events_inserted}")
    print(f"Duplicates:            {result.duplicates}")
    print()
    print(f"Current created:       {result.current_created}")
    print(f"Current updated:       {result.current_updated}")
    print(f"Current unchanged:     {result.current_unchanged}")
    print(f"Stale events:          {result.stale_events}")
    print(f"Ordering unresolved:   {result.ordering_unresolved}")
    print()
    print(f"Progress operation:    {result.progress.operation.value}")
    print("Transaction:           COMMITTED")


def _print_database_state(
    connection: psycopg.Connection[tuple[Any, ...]],
) -> None:
    with connection.transaction(), connection.cursor() as cursor:
        cursor.execute("SELECT COUNT(*) FROM nav_feed_events")
        history_row = cursor.fetchone()
        if history_row is None:
            raise RuntimeError("Unable to read historical event count.")
        history_count = int(history_row[0])

        cursor.execute("SELECT COUNT(*) FROM job_advertisements_current")
        current_row_count = cursor.fetchone()
        if current_row_count is None:
            raise RuntimeError("Unable to read current advertisement count.")
        current_count = int(current_row_count[0])

        cursor.execute("SELECT COUNT(*) FROM nav_feed_progress")
        progress_row_count = cursor.fetchone()
        if progress_row_count is None:
            raise RuntimeError("Unable to read feed-progress count.")
        progress_count = int(progress_row_count[0])

        cursor.execute(
            """
            SELECT
                source_job_id,
                source_status,
                current_payload ->> 'title',
                current_payload ->> 'municipal'
            FROM job_advertisements_current
            ORDER BY source_job_id
            """
        )
        current_rows = cursor.fetchall()

        cursor.execute(
            """
            SELECT COUNT(*)
            FROM nav_feed_events
            WHERE payload ? 'contactList'
            """
        )
        contact_list_count = cursor.fetchone()
        if contact_list_count is None:
            raise RuntimeError("Unable to read stored contactList count.")
        contact_list_rows = int(contact_list_count[0])

    print()
    print("Database state")
    print("=" * 14)
    print()
    print(f"Historical events:     {history_count}")
    print(f"Current jobs:          {current_count}")
    print(f"Feed checkpoints:      {progress_count}")
    print(f"Stored contactList:    {contact_list_rows}")
    print()
    print("Current advertisements:")

    for source_job_id, status, title, municipal in current_rows:
        print(f"- {source_job_id}: {title} | {municipal} | {status}")


def main() -> None:
    """Run the safe synthetic development demonstration."""

    run_synthetic_ingestion_slice()


if __name__ == "__main__":
    main()
