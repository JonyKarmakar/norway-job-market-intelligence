# Architecture Decision Records

This document records important technical and scope decisions for the Norway Job Market Intelligence Platform.

## ADR-001 — Use the NAV pam-stilling-feed

### Status

Accepted

### Decision

The project will use the NAV `pam-stilling-feed` as its initial and only vacancy source for the local MVP.

The deprecated `pam-public-feed` will not be used.

### Reason

The stilling-feed is NAV's current official event-based vacancy feed and supports tracking advertisement updates and inactive states.

### Consequences

- The project must maintain its own advertisement state.
- Filtering and analytical classification must be implemented by the project.
- Feed pagination and polling progress must be persisted.
- Source limitations must be communicated clearly.

## ADR-002 — Separate source events from current advertisement state

### Status

Accepted

### Decision

Immutable source events will be retained separately from the latest clean state of each advertisement.

### Reason

A new feed entry can be generated whenever an advertisement changes. Historical events and current operational state serve different purposes.

### Consequences

- The ingestion layer must support append-only event storage.
- The current-state table must support idempotent updates.
- Advertisement UUIDs and feed-event identifiers must be modelled separately.
- Historical events can support replay, auditing and debugging.

## ADR-003 — Exclude personal contact data from persistent and analytical use

### Status

Accepted

### Decision

The source `contactList`, including names, email addresses, telephone numbers, roles and titles, will be removed before persistent storage.

Personal contact data will not be included in analytical models, dashboards, API responses, logs, test fixtures or AI retrieval.

### Reason

These fields are unnecessary for labour-market analysis and would increase privacy and retention risk.

### Consequences

- Privacy minimisation must occur before writing source payloads to PostgreSQL.
- The ingestion layer must record that minimisation was applied.
- Test fixtures must use redacted or synthetic contact data.
- Raw event records will be immutable after privacy minimisation.

## ADR-004 — Build the local MVP before a cloud extension

### Status

Accepted

### Decision

PostgreSQL, dbt, Prefect, FastAPI, Power BI and Docker Compose will form the core local system.

Microsoft Fabric, Copilot Studio or Power Automate will be introduced only after the local MVP is stable.

### Reason

The portfolio must demonstrate a complete end-to-end system without depending on temporary cloud access.

### Consequences

- Local development and reproducibility take priority.
- Cloud-specific architecture will not control the core design.
- Only one focused Microsoft ecosystem extension will be added later.

## ADR-005 — Publish explicit market-coverage limitations

### Status

Accepted

### Decision

All analytical outputs will state that the platform represents vacancies observed through NAV's feed rather than the complete Norwegian job market.

The project will not claim full vacancy coverage.

### Reason

NAV does not receive every publicly advertised vacancy, and FINN.no advertisements are excluded.

### Consequences

- Dashboard and API documentation must include the coverage limitation.
- Analytical conclusions must be described as dataset observations.
- Comparisons and trends must not be presented as complete national-market measurements.

## ADR-006 — Use separate NAV ingestion tables for events, current state and feed progress

### Status

Accepted

### Decision

The initial PostgreSQL ingestion model will use three separate tables:

- `nav_feed_events` for immutable, privacy-minimised source events
- `job_advertisements_current` for the latest known state of each advertisement
- `nav_feed_progress` for resumable polling and conditional-request metadata

Operational identifiers, statuses and timestamps will use typed columns.
Privacy-minimised source payloads will remain in JSONB until their live
structure and analytical requirements are verified.

The current-state table will reference its latest historical event using both
the event identifier and advertisement identifier.

### Reason

Historical events, current vacancy queries and feed recovery have different
storage and update requirements.

Separating them preserves source history, supports efficient current-state
queries and prevents feed progress from advancing independently of successful
event processing.

A composite relationship between current state and historical events prevents
an advertisement from referencing an event that belongs to another
advertisement.

### Consequences

- Historical source events are inserted rather than overwritten.
- Current advertisement rows may be updated as newer events are accepted.
- Feed progress must advance in the same transaction as successful event and
  current-state processing.
- Personal contact data must be removed before either JSONB payload is stored.
- Provisional source assumptions remain documented rather than enforced through
  unverified enums, triggers or complex analytical columns.
- The initial tables remain in PostgreSQL's `public` schema until a dedicated
  ingestion namespace is justified.

## ADR-007 — Keep the NAV HTTP client limited to one feed page

### Status

Accepted

### Decision

The initial NAV HTTP client will request and validate one feed page at a time.

Complete pagination, persistent progress tracking, database writes, scheduled
polling and orchestration will remain outside the client.

The client will disable automatic redirects and only send Bearer credentials
to URLs using the configured feed origin.

### Reason

A narrow client is easier to test, review and reuse without combining network,
privacy, database and orchestration responsibilities.

Same-origin enforcement and disabled redirects reduce the risk of forwarding
the NAV credential to an unexpected destination.

### Consequences

- Feed iteration will be implemented by a separate ingestion workflow.
- HTTP behaviour can be tested entirely through mocked transports.
- `next_url` values must be validated before later requests.
- Transport and response failures are translated into project exceptions.
- Database progress cannot advance inside the HTTP client.

## ADR-008 — Hash canonical payloads only after privacy minimisation

### Status

Accepted

### Decision

NAV advertisement payloads will be deep-copied and have their top-level
`contactList` removed before hashing or future persistence.

The minimised payload will be validated and serialized as canonical JSON using
sorted keys, compact separators and UTF-8 encoding. Its deterministic integrity
hash will use SHA-256.

### Reason

Hashing before privacy minimisation could create identifiers derived from data
that the project has explicitly decided not to retain.

Canonical serialization ensures that equivalent JSON objects produce the same
hash regardless of dictionary insertion order.

### Consequences

- Source objects are not mutated during minimisation.
- Payloads containing a top-level `contactList` cannot be hashed through the
  accepted hashing function.
- Non-JSON values and non-finite numbers are rejected.
- Equivalent minimised payloads produce the same deterministic hash.
- The hash supports integrity checking and diagnostics but is not currently the
  event uniqueness key.
- The source-event repository persists the calculated hash with the accepted
  privacy-minimised event.

## ADR-009 — Use a caller-owned Psycopg repository for source events

### Status

Accepted

### Decision

The source-event persistence boundary will use Psycopg 3 and parameterised SQL
to insert privacy-minimised events into `nav_feed_events`.

The repository will receive an existing database connection and will not commit,
roll back or close that connection.

Duplicate `source_event_id` values will use
`ON CONFLICT (source_event_id) DO NOTHING`. The repository will return a
structured duplicate result containing the existing internal event identifier
rather than treating an expected replay as an infrastructure failure.

The repository will not update `job_advertisements_current` or
`nav_feed_progress`.

### Reason

Caller-owned transactions allow later ingestion logic to compose source-event
insertion, current-state maintenance and feed-progress advancement into one
atomic unit.

Conflict-aware insertion preserves source-event immutability and supports
idempotent resumable processing without hiding unrelated database failures.

A narrow repository keeps HTTP, privacy, persistence and orchestration
responsibilities independently testable.

### Consequences

- `DATABASE_URL` is loaded only when database access is requested.
- Database credentials and complete payloads are excluded from public error
  messages.
- JSON payloads use Psycopg's JSONB adaptation.
- New source events return a generated internal event identifier.
- Repeated source events return the existing identifier without an update.
- Check-constraint and infrastructure failures remain visible as safe
  project-level persistence errors.
- The caller owns commit, rollback and connection closure.
- Current-state and feed-progress writes require later repository operations and
  an orchestration boundary.
- PostgreSQL integration tests run against an isolated temporary database.

## ADR-010 — Maintain current advertisement state using conservative source ordering

### Status

Accepted

### Decision

The current advertisement repository will receive an existing Psycopg
connection, a source advertisement identifier and the internal identifier of an
already-persisted candidate event.

Status, source timestamp, ingestion timestamp and payload will be loaded from
the immutable source event rather than supplied again by the caller.

The repository will use `source_updated_at` as the only currently verified
source-level ordering value.

Its outcomes will be:

- `CREATED` when no current-state row exists
- `UPDATED` when the candidate source timestamp is later
- `UNCHANGED` when the candidate is already current
- `STALE_EVENT_IGNORED` when the candidate timestamp is earlier
- `ORDERING_UNRESOLVED` for different events with equal timestamps or when
  either comparison timestamp is missing

The repository will not use internal event identifiers, ingestion timestamps,
feed order or source-event identifier ordering as chronological tie-breakers.

When a current row already exists, the repository will lock it with
`SELECT ... FOR UPDATE` before evaluating and applying an update.

The caller will continue to own commit, rollback and connection closure.

### Reason

The current NAV source contract does not provide a verified secondary ordering
value for events with equal or missing source timestamps.

Using platform storage order or source identifiers as chronology could replace
a valid current state with an event that is not demonstrably newer.

Deriving current-state values from the stored source event prevents callers
from supplying status, timestamp or payload values that disagree with the
referenced history.

Row-level locking protects the read-decide-write sequence for concurrent
updates to the same advertisement without introducing a complex locking
framework.

### Consequences

- First current state may be created even when the source timestamp is absent.
- A clearly newer source event may update current state.
- A clearly older event remains in history without becoming current.
- Equal or missing comparison timestamps do not replace current state.
- An inactive event may become current when it is demonstrably newer.
- `first_seen_at` is derived from the initial event ingestion time and preserved.
- `last_seen_at` advances using the accepted candidate ingestion time.
- A candidate without a usable status cannot become current state.
- The composite foreign key continues to enforce event ownership.
- Source-event insertion and current-state maintenance can be rolled back
  together by the caller.
- Feed-progress persistence is implemented through a separate repository
  boundary; page-level orchestration remains a later milestone.
- The ordering policy must be reviewed when the live NAV event contract provides
  stronger chronological evidence.

## ADR-011 — Treat feed progress as an opaque caller-supplied checkpoint

### Status

Accepted

### Decision

The `nav_feed_progress` repository will store operational polling checkpoints
supplied by a future ingestion caller.

The persistence boundary will expose separate read and save operations.

Missing progress will be represented as an expected not-found result rather
than as a database error.

For writes, the repository will return:

- `CREATED` when the feed has no stored checkpoint
- `UPDATED` when persisted checkpoint values change
- `UNCHANGED` when the supplied checkpoint is identical to the stored state

An unchanged save will not issue an update and therefore will not advance
`updated_at`.

When a row already exists, the repository will lock it with
`SELECT ... FOR UPDATE` before comparing and potentially updating the
checkpoint.

`next_url`, `etag` and `last_modified` will remain opaque nullable values at
the repository boundary. The repository will not decide whether a URL is safe
to request or interpret HTTP conditional-request semantics.

No repository-level monotonicity rule will currently be imposed on
`last_successful_poll_at` or `last_event_source_time`.

The repository will receive an existing Psycopg connection and will not
commit, roll back or close it.

### Reason

Feed progress is persistence state, not evidence that HTTP or vacancy
processing succeeded.

Only a higher-level ingestion caller can know whether all processing
represented by a checkpoint completed successfully.

Keeping HTTP interpretation outside the repository preserves the existing
separation between request safety, persistence and orchestration.

Avoiding an unnecessary write for an identical checkpoint keeps `updated_at`
meaningful as the time persisted checkpoint values actually changed.

The verified source contract does not yet establish sufficient chronology or
recovery semantics to justify rejecting earlier timestamp values inside the
persistence boundary.

Caller-owned transaction control allows source-event insertion, current-state
maintenance and progress persistence to be committed or rolled back as one
atomic unit.

### Consequences

- A configured feed can have no stored progress without this being an error.
- The first checkpoint creates one row keyed by `feed_name`.
- Later changed checkpoints update the existing row.
- Repeated identical checkpoints are idempotent and preserve `updated_at`.
- Concurrent save operations for the same feed use row-level locking during
  the compare-and-update path.
- `next_url` storage does not authorize that URL for an authenticated request.
- `ETag` and `Last-Modified` remain opaque persistence values.
- Nullable progress values remain valid according to the existing schema.
- Timestamp progression policy remains the responsibility of later ingestion
  semantics until stronger source evidence is available.
- The caller owns commit, rollback and connection closure.
- Source-event, current-state and progress persistence can participate in one
  caller-owned transaction.
- Pagination, retries, automatic polling and orchestration remain separate
  future concerns.
