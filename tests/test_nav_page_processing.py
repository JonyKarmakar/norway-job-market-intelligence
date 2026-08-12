from contextlib import AbstractContextManager
from datetime import UTC, datetime
from types import TracebackType
from typing import Literal

import pytest

from norway_job_market_intelligence.database.repositories.current_advertisements import (
    CurrentAdvertisementInput,
    CurrentAdvertisementOperation,
    CurrentAdvertisementResult,
)
from norway_job_market_intelligence.database.repositories.nav_feed_progress import (
    FeedProgressInput,
    FeedProgressOperation,
    FeedProgressRecord,
    FeedProgressResult,
)
from norway_job_market_intelligence.database.repositories.nav_source_events import (
    NavSourceEventInput,
    SourceEventInsertResult,
)
from norway_job_market_intelligence.orchestration import nav_page_processing


class FakeTransaction(AbstractContextManager[None]):
    def __init__(self) -> None:
        self.entered = False
        self.exited = False
        self.exception_type: type[BaseException] | None = None

    def __enter__(self) -> None:
        self.entered = True
        return None

    def __exit__(
        self,
        exception_type: type[BaseException] | None,
        exception: BaseException | None,
        traceback: TracebackType | None,
    ) -> Literal[False]:
        self.exited = True
        self.exception_type = exception_type
        return False


class FakeConnection:
    def __init__(self) -> None:
        self.transaction_context = FakeTransaction()

    def transaction(self) -> FakeTransaction:
        return self.transaction_context


def source_event(
    *,
    source_event_id: str,
    source_job_id: str,
) -> NavSourceEventInput:
    return NavSourceEventInput(
        source_event_id=source_event_id,
        source_job_id=source_job_id,
        feed_page_id="page-001",
        source_status="ACTIVE",
        source_updated_at=datetime(2026, 8, 12, 10, 0, tzinfo=UTC),
        payload_hash=f"hash-{source_event_id}",
        payload={
            "uuid": source_job_id,
            "title": "Synthetic Data Engineer",
        },
    )


def progress_result() -> FeedProgressResult:
    return FeedProgressResult(
        progress=FeedProgressRecord(
            feed_name="synthetic-feed",
            next_url="https://example.invalid/feed?page=2",
            etag='"etag-2"',
            last_modified="Wed, 12 Aug 2026 10:00:00 GMT",
            last_successful_poll_at=datetime(
                2026,
                8,
                12,
                10,
                0,
                tzinfo=UTC,
            ),
            last_event_source_time=datetime(
                2026,
                8,
                12,
                10,
                0,
                tzinfo=UTC,
            ),
            updated_at=datetime(
                2026,
                8,
                12,
                10,
                1,
                tzinfo=UTC,
            ),
        ),
        operation=FeedProgressOperation.CREATED,
    )


def test_persist_prepared_nav_page_processes_events_before_progress(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = FakeConnection()
    calls: list[str] = []

    events = [
        source_event(
            source_event_id="event-001",
            source_job_id="job-001",
        ),
        source_event(
            source_event_id="event-002",
            source_job_id="job-002",
        ),
    ]

    insert_results = iter(
        [
            SourceEventInsertResult(event_id=101, inserted=True),
            SourceEventInsertResult(event_id=102, inserted=False),
        ]
    )

    current_results = iter(
        [
            CurrentAdvertisementResult(
                source_job_id="job-001",
                candidate_event_id=101,
                current_event_id=101,
                operation=CurrentAdvertisementOperation.CREATED,
                current_source_updated_at=events[0].source_updated_at,
            ),
            CurrentAdvertisementResult(
                source_job_id="job-002",
                candidate_event_id=102,
                current_event_id=102,
                operation=CurrentAdvertisementOperation.UNCHANGED,
                current_source_updated_at=events[1].source_updated_at,
            ),
        ]
    )

    def fake_insert(
        connection_value: object,
        event: NavSourceEventInput,
    ) -> SourceEventInsertResult:
        assert connection_value is connection
        calls.append(f"insert:{event.source_event_id}")
        return next(insert_results)

    def fake_current(
        connection_value: object,
        advertisement: CurrentAdvertisementInput,
    ) -> CurrentAdvertisementResult:
        assert connection_value is connection
        source_job_id = advertisement.source_job_id
        calls.append(f"current:{source_job_id}")
        return next(current_results)

    def fake_progress(
        connection_value: object,
        progress: FeedProgressInput,
    ) -> FeedProgressResult:
        assert connection_value is connection
        assert progress.feed_name == "synthetic-feed"
        calls.append("progress")
        return progress_result()

    monkeypatch.setattr(
        nav_page_processing,
        "insert_source_event",
        fake_insert,
    )
    monkeypatch.setattr(
        nav_page_processing,
        "maintain_current_advertisement",
        fake_current,
    )
    monkeypatch.setattr(
        nav_page_processing,
        "save_feed_progress",
        fake_progress,
    )

    result = nav_page_processing.persist_prepared_nav_page(
        connection=connection,  # type: ignore[arg-type]
        source_events=events,
        progress=FeedProgressInput(
            feed_name="synthetic-feed",
            next_url="https://example.invalid/feed?page=2",
        ),
    )

    assert calls == [
        "insert:event-001",
        "current:job-001",
        "insert:event-002",
        "current:job-002",
        "progress",
    ]

    assert connection.transaction_context.entered is True
    assert connection.transaction_context.exited is True
    assert connection.transaction_context.exception_type is None

    assert result.events_received == 2
    assert result.events_inserted == 1
    assert result.duplicates == 1
    assert result.current_created == 1
    assert result.current_updated == 0
    assert result.current_unchanged == 1
    assert result.stale_events == 0
    assert result.ordering_unresolved == 0
    assert result.progress.operation is FeedProgressOperation.CREATED


def test_persist_prepared_nav_page_preserves_current_state_outcomes() -> None:
    events = (
        nav_page_processing.PageEventPersistenceResult(
            source_event_id="event-1",
            source_job_id="job-1",
            event_id=1,
            inserted=True,
            current_operation=CurrentAdvertisementOperation.CREATED,
        ),
        nav_page_processing.PageEventPersistenceResult(
            source_event_id="event-2",
            source_job_id="job-2",
            event_id=2,
            inserted=True,
            current_operation=CurrentAdvertisementOperation.UPDATED,
        ),
        nav_page_processing.PageEventPersistenceResult(
            source_event_id="event-3",
            source_job_id="job-3",
            event_id=3,
            inserted=True,
            current_operation=CurrentAdvertisementOperation.UNCHANGED,
        ),
        nav_page_processing.PageEventPersistenceResult(
            source_event_id="event-4",
            source_job_id="job-4",
            event_id=4,
            inserted=True,
            current_operation=CurrentAdvertisementOperation.STALE_EVENT_IGNORED,
        ),
        nav_page_processing.PageEventPersistenceResult(
            source_event_id="event-5",
            source_job_id="job-5",
            event_id=5,
            inserted=True,
            current_operation=CurrentAdvertisementOperation.ORDERING_UNRESOLVED,
        ),
    )

    result = nav_page_processing.NavPageProcessingResult(
        events=events,
        progress=progress_result(),
    )

    assert result.current_created == 1
    assert result.current_updated == 1
    assert result.current_unchanged == 1
    assert result.stale_events == 1
    assert result.ordering_unresolved == 1


def test_persist_prepared_nav_page_does_not_save_progress_after_event_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    connection = FakeConnection()
    progress_called = False

    event = source_event(
        source_event_id="event-failure",
        source_job_id="job-failure",
    )

    def fake_insert(
        connection_value: object,
        source_event_value: NavSourceEventInput,
    ) -> SourceEventInsertResult:
        assert connection_value is connection
        assert source_event_value is event
        return SourceEventInsertResult(
            event_id=501,
            inserted=True,
        )

    def fake_current(
        connection_value: object,
        advertisement: CurrentAdvertisementInput,
    ) -> CurrentAdvertisementResult:
        assert connection_value is connection
        raise RuntimeError("synthetic current-state failure")

    def fake_progress(
        connection_value: object,
        progress: FeedProgressInput,
    ) -> FeedProgressResult:
        nonlocal progress_called
        progress_called = True
        return progress_result()

    monkeypatch.setattr(
        nav_page_processing,
        "insert_source_event",
        fake_insert,
    )
    monkeypatch.setattr(
        nav_page_processing,
        "maintain_current_advertisement",
        fake_current,
    )
    monkeypatch.setattr(
        nav_page_processing,
        "save_feed_progress",
        fake_progress,
    )

    with pytest.raises(
        RuntimeError,
        match="synthetic current-state failure",
    ):
        nav_page_processing.persist_prepared_nav_page(
            connection=connection,  # type: ignore[arg-type]
            source_events=[event],
            progress=FeedProgressInput(
                feed_name="synthetic-feed",
            ),
        )

    assert progress_called is False
    assert connection.transaction_context.entered is True
    assert connection.transaction_context.exited is True
    assert connection.transaction_context.exception_type is RuntimeError
