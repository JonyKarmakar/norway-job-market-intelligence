# Checkpoint 0006 — NAV feed-progress repository

## Date

2026-08-11

## Current branch

`docs/nav-feed-progress-repository-checkpoint`

## Current goal

Record the completed PostgreSQL repository milestone for reading and persisting
resumable NAV feed checkpoints in `nav_feed_progress`.

## Outcome

The project now has a tested PostgreSQL persistence boundary for reading,
creating and updating one operational feed-progress checkpoint per configured
feed.

The repository exposes a typed read operation and a typed save operation.
Missing progress is an expected state and is returned without creating a row or
raising a persistence error.

Save operations return explicit outcomes for:

- `CREATED` when a checkpoint does not yet exist
- `UPDATED` when stored checkpoint values change
- `UNCHANGED` when the supplied checkpoint is identical to the stored state

An unchanged save performs no update and preserves `updated_at`. A changed save
updates the checkpoint values and writes a new `updated_at`.

Existing progress rows are locked with `SELECT ... FOR UPDATE` before the
compare-and-update path.

The repository stores `next_url`, ETag and Last-Modified as opaque nullable
values. It does not authorize URLs, follow pagination links or interpret HTTP
conditional-request semantics.

No repository-level monotonicity rule is imposed on
`last_successful_poll_at` or `last_event_source_time` because the available
source contract does not provide enough evidence for such a rule.

Commit, rollback and connection closure remain under caller ownership. This
allows source-event insertion, current-state maintenance and feed-progress
persistence to participate in the same database transaction.

The feed-progress repository does not decide whether processing succeeded or
whether a checkpoint is safe to advance. That decision belongs to a future
higher-level ingestion caller.

## Files changed

### Application code

- `src/norway_job_market_intelligence/database/exceptions.py`
- `src/norway_job_market_intelligence/database/repositories/nav_feed_progress.py`

### Tests

- `tests/test_nav_feed_progress_repository.py`
- `tests/integration/test_nav_feed_progress_repository_postgres.py`

### Documentation

- `README.md`
- `docs/current-advertisement-repository.md`
- `docs/data-model-v0.md`
- `docs/data-source-notes.md`
- `docs/decisions.md`
- `docs/nav-feed-client.md`
- `docs/nav-feed-progress-repository.md`
- `docs/nav-source-event-repository.md`

## Commands run

    make quality
    make sql-analysis
    make db-schema-test
    make db-repository-test
    make dependency-check
    git diff --check
    gh pr checks 12
    gh pr merge 12 --squash --delete-branch

## Tests and checks

| Check | Result | Notes |
|---|---|---|
| Ruff lint | Passed | Complete project |
| Ruff format | Passed | Complete project |
| Strict MyPy | Passed | 28 configured source files |
| Non-PostgreSQL Pytest | Passed | 98 tests |
| PostgreSQL integration tests | Passed | 33 tests |
| Total tests | Passed | 131 tests |
| Feed-progress unit tests | Passed | 13 focused cases |
| Feed-progress PostgreSQL cases | Passed | 11 cases |
| Analytical SQL | Passed | Existing analytical suite |
| Schema verification | Passed | Positive lifecycle and negative constraints |
| Dependency integrity | Passed | No broken requirements |
| Docker PostgreSQL | Passed | PostgreSQL 16 Alpine |
| Transaction rollback | Passed | Source event, current state and feed progress verified under caller-owned transactions |
| Live NAV request | Not run | All NAV HTTP tests remained mocked |
| Pull-request CI | Passed | Two required jobs |
| Post-merge CI | Passed | Run 31487138270 |
| Git diff validation | Passed | No whitespace errors |

## Commit status

- Feature commits:
  - `e9064c6` — `feat: add NAV feed-progress repository`
  - `d76c8e0` — `test: verify NAV feed-progress persistence`
  - `0dbd092` — `docs: document NAV feed-progress checkpoint semantics`
- Pull request: #12
- Pull-request CI: Passed
- Squash merge commit: `e78f0980dedb61611528dcaca103f522743fdc8a`
- Post-merge CI run: `31487138270`
- Post-merge CI: Passed

## Decisions made

- Use `feed_name` as the identifier for one operational progress row per
  configured feed.
- Expose separate typed read and save operations.
- Represent missing feed progress as an expected result rather than a database
  error.
- Return `CREATED`, `UPDATED` and `UNCHANGED` for persistence outcomes.
- Treat identical checkpoint saves as no-ops and preserve `updated_at`.
- Update `updated_at` only when checkpoint values change.
- Lock an existing progress row with `SELECT ... FOR UPDATE` before comparison
  and mutation.
- Store `next_url` as an opaque nullable persistence value.
- Keep URL authorization and same-origin enforcement outside the repository.
- Store ETag and Last-Modified as opaque nullable HTTP metadata.
- Do not introduce unsupported monotonicity rules for source or polling
  timestamps.
- Keep commit, rollback and connection closure under caller ownership.
- Allow source-event, current-state and feed-progress persistence to be composed
  in one caller-owned transaction.
- Translate Psycopg failures into a safe feed-progress persistence exception
  while retaining the original exception as the cause.
- Keep complete URLs and other potentially sensitive database values out of
  safe public persistence-error messages.
- Record the checkpoint-boundary design in ADR-011.

## Known limitations

- The repository does not determine whether feed-page processing succeeded.
- Complete feed-page transaction orchestration is not implemented.
- Pagination loops are not implemented.
- HTTP retry orchestration is not implemented.
- Automatic polling is not implemented.
- Prefect flows are not implemented.
- Live NAV ingestion is not implemented.
- Connection pooling is not included.
- Persisted `next_url` values are not authorized or followed by this repository.
- No validated timestamp contract currently justifies repository-level
  monotonicity enforcement.

## Next exact task

Resume the next milestone from the existing project plan.

This checkpoint does not redefine or expand the previously planned next scope.

## Next command

    git switch main
