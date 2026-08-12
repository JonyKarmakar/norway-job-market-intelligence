"""Coordinate persistence for one already prepared NAV feed page."""

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import psycopg

from norway_job_market_intelligence.database.repositories.current_advertisements import (
    CurrentAdvertisementInput,
    CurrentAdvertisementOperation,
    maintain_current_advertisement,
)
from norway_job_market_intelligence.database.repositories.nav_feed_progress import (
    FeedProgressInput,
    FeedProgressResult,
    save_feed_progress,
)
from norway_job_market_intelligence.database.repositories.nav_source_events import (
    NavSourceEventInput,
    insert_source_event,
)


@dataclass(frozen=True, slots=True)
class PageEventPersistenceResult:
    """Persistence outcome for one prepared source event."""

    source_event_id: str
    source_job_id: str
    event_id: int
    inserted: bool
    current_operation: CurrentAdvertisementOperation

    @property
    def duplicate(self) -> bool:
        """Report whether the source event already existed."""

        return not self.inserted


@dataclass(frozen=True, slots=True)
class NavPageProcessingResult:
    """Observable outcome from persisting one prepared NAV page."""

    events: tuple[PageEventPersistenceResult, ...]
    progress: FeedProgressResult

    @property
    def events_received(self) -> int:
        return len(self.events)

    @property
    def events_inserted(self) -> int:
        return sum(event.inserted for event in self.events)

    @property
    def duplicates(self) -> int:
        return sum(event.duplicate for event in self.events)

    @property
    def current_created(self) -> int:
        return self._count_current_operation(CurrentAdvertisementOperation.CREATED)

    @property
    def current_updated(self) -> int:
        return self._count_current_operation(CurrentAdvertisementOperation.UPDATED)

    @property
    def current_unchanged(self) -> int:
        return self._count_current_operation(CurrentAdvertisementOperation.UNCHANGED)

    @property
    def stale_events(self) -> int:
        return self._count_current_operation(CurrentAdvertisementOperation.STALE_EVENT_IGNORED)

    @property
    def ordering_unresolved(self) -> int:
        return self._count_current_operation(CurrentAdvertisementOperation.ORDERING_UNRESOLVED)

    def _count_current_operation(
        self,
        operation: CurrentAdvertisementOperation,
    ) -> int:
        return sum(event.current_operation is operation for event in self.events)


def persist_prepared_nav_page(
    connection: psycopg.Connection[tuple[Any, ...]],
    source_events: Sequence[NavSourceEventInput],
    progress: FeedProgressInput,
) -> NavPageProcessingResult:
    """Persist one prepared page atomically and save progress last."""

    event_results: list[PageEventPersistenceResult] = []

    with connection.transaction():
        for source_event in source_events:
            insert_result = insert_source_event(
                connection,
                source_event,
            )

            current_result = maintain_current_advertisement(
                connection,
                CurrentAdvertisementInput(
                    source_job_id=source_event.source_job_id,
                    candidate_event_id=insert_result.event_id,
                ),
            )

            event_results.append(
                PageEventPersistenceResult(
                    source_event_id=source_event.source_event_id,
                    source_job_id=source_event.source_job_id,
                    event_id=insert_result.event_id,
                    inserted=insert_result.inserted,
                    current_operation=current_result.operation,
                )
            )

        progress_result = save_feed_progress(
            connection,
            progress,
        )

    return NavPageProcessingResult(
        events=tuple(event_results),
        progress=progress_result,
    )
