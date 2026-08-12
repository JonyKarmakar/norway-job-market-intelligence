# Checkpoint 0007 — NAV page ingestion vertical slice

## Date

2026-08-13

## Current branch

`docs/nav-page-ingestion-slice-checkpoint`

## Current goal

Record the completed first runnable NAV page-ingestion persistence slice that
connects prepared NAV events to source-event history, current advertisement
state and resumable feed progress in one atomic PostgreSQL transaction.

## Outcome

The project now has its first runnable end-to-end persistence slice for one
already-fetched NAV feed page.

A new ingestion preparation boundary converts NAV feed-event metadata and an
already-fetched detailed advertisement payload into the existing typed
`NavSourceEventInput`.

The preparation boundary:

- validates the feed item as a JSON object
- extracts the feed-event ID
- extracts the advertisement UUID
- extracts the source advertisement status
- validates an optional feed-page identifier
- requires an optional source timestamp to be timezone-aware
- applies the existing privacy-minimisation boundary
- removes top-level `contactList`
- calculates the existing deterministic payload hash
- returns the typed source-event persistence input

The exact live NAV chronology field is intentionally not selected by this
milestone. `source_updated_at` is supplied after source chronology has been
resolved by the caller.

A new page-processing coordinator accepts already-prepared source events and a
typed feed-progress checkpoint.

For every event in the page it:

1. persists the immutable source event
2. maintains the latest advertisement state using the persisted event ID
3. records the typed current-state outcome

Only after all page events have been processed successfully does the
coordinator persist feed progress.

All source-event, current-state and feed-progress operations participate in one
Psycopg transaction.

If any operation fails, the transaction exits with an exception and PostgreSQL
rolls the entire page back. Feed progress therefore does not advance past a
page whose persistence did not complete.

The page-processing result exposes observable metrics for:

- events received
- events inserted
- duplicate events
- current advertisements created
- current advertisements updated
- unchanged current advertisements
- stale events
- unresolved event ordering
- feed-progress persistence outcome

Duplicate source events reuse the existing immutable event ID and still pass
through current-state maintenance. This leaves ordering and current-state
decisions inside the existing current-advertisement repository rather than
duplicating that policy in orchestration.

The PostgreSQL integration coverage verifies:

- one new active advertisement
- duplicate event handling
- a newer inactive event updating current state
- stale events remaining in history without replacing newer current state
- equal source timestamps producing `ORDERING_UNRESOLVED`
- whole-page rollback when feed-progress persistence fails

A safe development demonstration was also added.

`make ingestion-slice-demo` creates a temporary PostgreSQL database, applies
the real ingestion schema, processes three synthetic events through the real
preparation and persistence boundaries, prints the resulting metrics and
database state, and removes the temporary database afterward.

The demonstration produced:

- 3 historical events
- 2 current advertisements
- 1 feed checkpoint
- 0 persisted `contactList` fields
- 2 current-state creations
- 1 current-state update
- a committed page transaction

No live NAV request is made by the demonstration.

## Files changed

### Application code

- `src/norway_job_market_intelligence/ingestion/nav_event_preparation.py`
- `src/norway_job_market_intelligence/orchestration/nav_page_processing.py`
- `src/norway_job_market_intelligence/development.py`

### Tests

- `tests/test_nav_event_preparation.py`
- `tests/test_nav_page_processing.py`
- `tests/integration/test_nav_page_ingestion_slice_postgres.py`

### Development tooling

- `Makefile`

## Commands run

    make quality
    make sql-analysis
    make db-schema-test
    make db-repository-test
    make dependency-check
    make ingestion-slice-demo
    git diff --check
    gh pr checks 14
    gh pr merge 14 --squash
    gh run watch 31648188071 --exit-status

## Tests and checks

| Check | Result | Notes |
|---|---|---|
| Ruff lint | Passed | Complete project |
| Ruff format | Passed | 53 files already formatted |
| Strict MyPy | Passed | 34 configured source files |
| Non-PostgreSQL Pytest | Passed | 109 tests |
| PostgreSQL integration tests | Passed | 39 tests |
| Total tests | Passed | 148 tests |
| NAV event-preparation tests | Passed | 8 focused cases |
| Page-processing coordinator tests | Passed | 3 focused cases |
| NAV page-slice PostgreSQL tests | Passed | 6 integration cases |
| Analytical SQL | Passed | Existing analytical suite |
| Schema verification | Passed | Positive lifecycle and negative constraints |
| Dependency integrity | Passed | No broken requirements |
| Docker PostgreSQL | Passed | PostgreSQL 16 Alpine |
| Duplicate handling | Passed | Existing source event reused without duplicate history row |
| Newer inactive event | Passed | Current state updated to inactive |
| Stale-event protection | Passed | History retained while newer current state remained authoritative |
| Equal source timestamps | Passed | Current state preserved with `ORDERING_UNRESOLVED` |
| Whole-page rollback | Passed | Source event, current state and progress all rolled back after progress failure |
| Privacy minimisation | Passed | Synthetic `contactList` absent from persisted payload |
| Development demonstration | Passed | Real schema and repositories against temporary PostgreSQL database |
| Live NAV request | Not run | Slice remains synthetic/already-fetched by design |
| Pull-request CI | Passed | Two required jobs |
| Post-merge CI | Passed | Run 31648188071 |
| Git diff validation | Passed | No whitespace errors |

## Commit status

- Feature commit:
  - `906c3c9` — `feat: add NAV page ingestion vertical slice`
- Pull request: #14
- Pull-request CI: Passed
- Squash merge commit: `77b0acfac0d87e447ce6a8becca113e8563bfc73`
- Post-merge CI run: `31648188071`
- Post-merge CI: Passed

## Decisions made

- Keep NAV-specific feed-event preparation in the ingestion layer.
- Keep PostgreSQL-specific persistence behavior inside the existing repository
  layer.
- Put page-level transaction coordination in the orchestration layer.
- Require the page coordinator to receive already-prepared source events rather
  than performing HTTP requests inside the database transaction.
- Perform source-event persistence before current-state maintenance.
- Pass the persisted or existing source-event database ID to current-state
  maintenance.
- Continue current-state maintenance for duplicate source events instead of
  introducing duplicate-specific ordering policy in orchestration.
- Persist feed progress only after all page events have completed successfully.
- Treat one prepared page as one atomic PostgreSQL transaction.
- Preserve the existing current-state outcomes instead of collapsing them into
  a generic success result.
- Expose page-level metrics derived from typed event outcomes.
- Keep source chronology resolution outside the preparation boundary until the
  live NAV timestamp contract is verified.
- Reuse the existing privacy-minimisation and deterministic hashing boundary.
- Keep HTTP activity outside the database transaction.
- Use only synthetic data for the development demonstration.
- Run the demonstration against a temporary isolated PostgreSQL database.
- Do not introduce pagination, retries or workflow orchestration as part of
  this slice.

## Known limitations

- The exact live NAV source chronology field is not yet resolved automatically.
- Detailed advertisement retrieval is not implemented by this slice.
- One live NAV page is not yet automatically converted into prepared events.
- Pagination loops are not implemented.
- HTTP retry orchestration is not implemented.
- Automatic polling is not implemented.
- Prefect flows are not implemented.
- Live NAV bulk ingestion is not implemented.
- Connection pooling is not included.
- The development demonstration uses synthetic data only.
- Feed-page preparation currently relies on caller-supplied detailed payloads.
- Persisted `next_url` values remain opaque and are not followed by the
  persistence coordinator.

## Next exact task

Resume the next milestone from the existing project plan.

This checkpoint records the completed vertical slice and does not redefine or
expand the previously planned next scope.

## Next command

    git switch main
