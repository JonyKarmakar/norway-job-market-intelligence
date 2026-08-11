# NAV Feed-Progress Repository

## Purpose

The feed-progress repository stores resumable polling state in
`nav_feed_progress`.

It is an operational persistence boundary. It does not store vacancy contents
and does not decide whether a NAV page was processed successfully.

The future ingestion caller is responsible for deciding when a checkpoint is
safe to save.

The repository does not:

- fetch NAV data
- follow `next_url`
- attach authentication headers
- interpret HTTP conditional-request semantics
- inspect source events
- maintain current advertisement state
- commit, roll back or close the caller's database connection
- implement pagination, retries, polling or orchestration

## Processing position

The intended ingestion sequence is:

1. Fetch and validate one NAV feed page.
2. Privacy-minimise each accepted advertisement payload.
3. Validate the minimised payload.
4. Calculate its deterministic hash.
5. Insert the immutable source event.
6. Maintain the current advertisement state.
7. Save the feed-progress checkpoint after the corresponding persistence work
   has succeeded.
8. Let the caller commit the complete database transaction.

The progress repository implements only step 7.

The caller must be able to place source-event persistence, current-state
maintenance and progress persistence inside one transaction so a failure before
commit can roll back all three.

## Schema

The repository uses the existing `nav_feed_progress` schema:

| Column | Meaning |
|---|---|
| `feed_name` | Stable configured-feed identifier and primary key |
| `next_url` | Nullable next feed location |
| `etag` | Nullable opaque HTTP `ETag` value |
| `last_modified` | Nullable opaque HTTP `Last-Modified` value |
| `last_successful_poll_at` | Time the caller considers the feed successfully processed |
| `last_event_source_time` | Latest successfully processed source timestamp when available |
| `updated_at` | Time the checkpoint row was last changed |

`feed_name` must not be blank because the database schema enforces that
constraint.

The remaining progress values are nullable because the existing schema does
not require them to be present.

## Public operations

### Read progress

The repository exposes:

`get_feed_progress(connection, feed_name)`

It returns:

- `FeedProgressRecord` when the configured feed has stored progress
- `None` when no checkpoint exists

Missing progress is an expected state, not a database failure.

A read does not:

- create a row
- update `updated_at`
- advance progress
- make an HTTP request
- commit or roll back the transaction

### Save progress

The repository exposes:

`save_feed_progress(connection, progress)`

The caller supplies a `FeedProgressInput` containing:

- `feed_name`
- `next_url`
- `etag`
- `last_modified`
- `last_successful_poll_at`
- `last_event_source_time`

The operation returns a `FeedProgressResult`.

## Save outcomes

### `CREATED`

Returned when no checkpoint exists for the feed.

The repository inserts the first row and PostgreSQL supplies the initial
`updated_at`.

### `UPDATED`

Returned when a checkpoint already exists and at least one persisted
checkpoint value differs.

The repository updates the stored values and explicitly sets:

`updated_at = NOW()`

### `UNCHANGED`

Returned when every caller-supplied checkpoint value already matches the
stored row.

No `UPDATE` is issued.

`updated_at` is therefore preserved because no checkpoint value changed.

## Concurrency

When an insert conflicts with an existing `feed_name`, the repository reads
the existing row using:

`SELECT ... FOR UPDATE`

The lock protects the compare-and-update sequence against concurrent writers
for the same feed.

The repository then:

1. compares the existing checkpoint with the supplied checkpoint
2. returns `UNCHANGED` when they match
3. otherwise updates the locked row and returns `UPDATED`

No broader locking framework is introduced.

## Transaction ownership

The repository receives an existing caller-owned Psycopg connection.

It does not call:

- `commit()`
- `rollback()`
- `close()`

This allows the future ingestion service to compose:

    insert source event
            ↓
    maintain current state
            ↓
    save feed progress
            ↓
    caller commit

If any operation fails before the caller commits, the complete transaction can
be rolled back.

Feed progress is therefore a checkpoint participating in the transaction, not
an independently committed activity.

## Checkpoint responsibility

The repository cannot determine whether a feed page was processed
successfully.

It stores the checkpoint that the caller supplies.

The future ingestion service must call `save_feed_progress()` only after the
source-event and current-state work represented by that checkpoint has
succeeded.

This separation prevents the persistence layer from advancing progress merely
because an HTTP response was received.

## `next_url` responsibility

`next_url` is stored as an opaque nullable string.

The repository does not:

- decide whether the URL is same-origin
- attach a NAV Bearer token
- inspect query parameters
- follow the URL
- decide whether `None` means polling is complete

Request-safety validation remains at the HTTP-client boundary before a URL is
followed.

The current NAV client already owns credential and same-origin request safety.

## `ETag` and `Last-Modified`

`etag` and `last_modified` are persisted as opaque nullable text.

The repository does not parse or reinterpret either value.

The responsibility split is:

- HTTP client: understands conditional-request mechanics
- progress repository: persists caller-supplied metadata
- future ingestion service: connects HTTP results to safe checkpoint updates

The correct progress behaviour for live `304 Not Modified` responses remains
an open source-contract question.

## Timestamp semantics

### `last_successful_poll_at`

Represents the time the caller considers feed processing successfully
completed.

It is not a source chronology field.

### `last_event_source_time`

Represents the latest successfully processed source timestamp when such a
timestamp is available.

It is not replaced by PostgreSQL insertion time.

### `updated_at`

Represents when persisted checkpoint values last changed.

It is set automatically by the table default on creation and explicitly to
`NOW()` on an actual update.

An unchanged save preserves the existing value.

## No repository-level monotonicity rule

The repository currently does not reject an earlier:

- `last_successful_poll_at`
- `last_event_source_time`

The existing schema and verified NAV contract do not yet establish enough
semantics for the persistence layer to impose such a rule safely.

Any later progression policy must be justified by the ingestion contract and
documented separately.

## Parameterisation

All caller-supplied values are passed through Psycopg query parameters.

No SQL string interpolation is used for:

- feed names
- URLs
- ETags
- Last-Modified values
- timestamps

## Failure behaviour

Psycopg failures are translated to `FeedProgressPersistenceError`.

Public error messages do not include:

- database credentials
- database connection URLs
- NAV tokens
- complete URLs supplied as progress
- ETags
- Last-Modified values
- vacancy payloads
- contact information

The original Psycopg exception remains available as the internal exception
cause for testing and diagnostics.

Expected absence from `get_feed_progress()` is represented by `None` rather
than an exception.

## Testing

### Non-PostgreSQL tests

Focused unit tests verify:

- `FeedProgressResult.changed`
- explicit not-found behaviour
- typed row mapping
- create-result mapping
- unchanged-result mapping
- update-result mapping
- row-lock SQL presence
- preservation of `updated_at` for unchanged state
- missing database-result handling
- safe read-error translation
- safe write-error translation
- repository SQL isolation from vacancy tables

The feed-progress unit suite currently contains 13 passing pytest cases.

### PostgreSQL integration tests

The repository shares the established isolated PostgreSQL test infrastructure.

The feed-progress PostgreSQL tests verify:

- missing progress does not create a row
- creation persists every progress field
- stored rows are returned as typed records
- an existing checkpoint is updated in place
- an identical checkpoint remains unchanged
- two configured feeds remain independent
- blank feed names remain rejected by the real database constraint
- caller rollback removes a progress write
- source event, current state and progress can be rolled back together
- progress-only operations do not modify vacancy tables
- database failures expose safe project-level errors

The complete shared PostgreSQL repository suite currently passes with 33
tests.

## Current project test baseline

After this repository implementation:

- 98 non-PostgreSQL tests pass
- 33 PostgreSQL integration tests pass
- 131 total tests pass

## Non-goals

This repository does not implement:

- live NAV ingestion
- pagination loops
- HTTP retries
- automatic polling
- multi-page processing
- background scheduling
- Prefect flows
- the complete HTTP-to-database ingestion service
- interpretation of `304 Not Modified`
- retry or polling-run history
- monotonic checkpoint validation
- URL request authorization

Those responsibilities belong to later ingestion and orchestration
milestones.
