# Contacts created through the API are missing from the global search

**Approved**: unattended run - no developer available
**Settled mid-build:** none
**Review:** not sent yet
**Fix pass:** done. Fixed code-review findings 1 (regression tests proving the sync and removal jobs wait for the transaction to commit) and 2 (a sentence in `configureSearch()` naming the after-commit guarantee). Left finding 3: re-running `boot()` matches the established pattern in the same file and a narrower hook would add production surface for a test-only concern; not a correctness defect.

## Problem

A contact created through the API does not appear in the global search (Ctrl K) of its vault. The
search field of the contacts tab finds it, because that one queries the names directly. Once the
contact changes again, by a photo, a field or a life event, it appears in the global search.

Who pays: anyone whose client writes contacts through the API, and anyone who creates a contact
through the web form and looks for it right away. What it costs: a contact that exists but cannot
be found in the global search until something about it changes a second time, which reads as a
data loss even though the row is there.

The cause is the timing of the search sync job. `CreateContact` runs in one transaction. Inside it,
`UpdateContactNameRepresentations` saves the name representation before it sets
`display_name_representation_id`, so `ContactNameRepresentation::keepTheContactInStep()` calls
`Contact::sendToSearch()`. That dispatches the sync job immediately, before the transaction
commits. The job is `MakeSearchableUniquely`, whose unique lock is held until a worker starts it,
so the sync the model observer dispatches after the commit is absorbed by the lock and never
queued. On a queue a worker reads at once (Redis, SQS), an idle worker can pick up the first job
before the commit, restore no row because the row is not committed yet, index nothing and release
the lock. The contact stays out of the index until its next change. An instance on the `database`
queue driver is not affected, because the job row commits with the transaction.

What is different when this ships: a contact created through the API or the web form appears in
the global search without a second edit, because the search sync and removal jobs are queued only
after the transaction commits.

## Shape

This reuses the Scout unique jobs rather than reimplementing them: two subclasses add the
`afterCommit` flag, and the existing `SearchesRecords::sendToSearch()` and `withdrawFromSearch()`
dispatch whatever job `Scout` is configured with. The rule that changes the outcome is the
`afterCommit` flag on the job classes, and the registration in `AppServiceProvider::configureSearch()`;
both sit in layers the unit tests reach directly.

1. `Contact::sendToSearch(Builder)` (exists) - chunks the query and calls `queueMakeSearchable()`
   on the first model of each chunk, as `SearchesRecords` does today.
2. `Searchable::queueMakeSearchable()` (exists) - builds `new Scout::$makeSearchableJob($models)`
   and dispatches it on the search queue and connection.
3. `SendRecordsToSearch` (new) - extends `Laravel\Scout\Jobs\MakeSearchableUniquely` with
   `afterCommit = true`, so a dispatch inside a transaction is deferred until the transaction
   commits.
4. out: after the commit, the worker runs the inherited `MakeSearchable::handle()` and indexes the
   committed rows through `searchableUsing()->update($models)`.

The removal path mirrors it:

1. `Contact::withdrawFromSearch(Builder)` (exists) - chunks the query and calls
   `queueRemoveFromSearch()`.
2. `Searchable::queueRemoveFromSearch()` (exists) - builds `new Scout::$removeFromSearchJob($models)`
   and dispatches it.
3. `WithdrawRecordsFromSearch` (new) - extends `Laravel\Scout\Jobs\RemoveFromSearchUniquely` with
   `afterCommit = true`.
4. out: after the commit, the worker runs the inherited `RemoveFromSearch::handle()` and removes
   the committed rows.

```mermaid
sequenceDiagram
    participant C as Contact::sendToSearch(Builder)
    participant Q as Searchable::queueMakeSearchable()
    participant J as SendRecordsToSearch
    participant W as Worker
    C->>Q: 1. chunk, then queueMakeSearchable(models)
    Q->>J: 2. dispatch Scout::$makeSearchableJob(models)
    Note over J: 3. afterCommit = true: deferred until commit
    J->>W: 4. after commit, handle() indexes the committed rows
```

```mermaid
sequenceDiagram
    participant C as Contact::withdrawFromSearch(Builder)
    participant Q as Searchable::queueRemoveFromSearch()
    participant J as WithdrawRecordsFromSearch
    participant W as Worker
    C->>Q: 1. chunk, then queueRemoveFromSearch(models)
    Q->>J: 2. dispatch Scout::$removeFromSearchJob(models)
    Note over J: 3. afterCommit = true: deferred until commit
    J->>W: 4. after commit, handle() removes the committed rows
```

**Changes underneath**

| Front | What changes |
| --- | --- |
| domain | None - no term changes meaning |
| stored data | Nothing to migrate - no schema change |
| readers | Every dispatch of a search sync or removal job, through `Searchable::queueMakeSearchable()` and `queueRemoveFromSearch()` (Contact, Entity and LifeEvent through `SearchesRecords`, plus the Scout model observer), now queues the new jobs. No call site changes: they all read `Scout::$makeSearchableJob` and `Scout::$removeFromSearchJob`. |

Data: none - no stored data is touched. The change is two job classes and their registration.

## Surface

None - nothing consumed outside. The change adds no route and changes no response shape. The
interface it exposes is the two job classes the request names, which are internal queue payloads.

## Landing

None - nothing here is one-way. Two new job classes and a two-line change to the Scout registration
are reversible refactors. No schema, no new dependency, no backfill, no contract a third party
consumes.

## Criteria

### S1: contacts created in a transaction reach the global search without a second edit (P1)

The outcome: the sync and removal jobs Scout runs are the two subclasses, each marked to dispatch
after the surrounding transaction commits, so a worker never reads a row that is not committed yet.

**Acceptance Criteria**

1. The `App\Jobs\SendRecordsToSearch` job SHALL extend `Laravel\Scout\Jobs\MakeSearchableUniquely` and SHALL set `afterCommit` to `true`.
2. The `App\Jobs\WithdrawRecordsFromSearch` job SHALL extend `Laravel\Scout\Jobs\RemoveFromSearchUniquely` and SHALL set `afterCommit` to `true`.
3. The `AppServiceProvider::configureSearch()` method SHALL register `SendRecordsToSearch::class` through `Scout::makeSearchableUsing()` and `WithdrawRecordsFromSearch::class` through `Scout::removeFromSearchUsing()`, replacing the direct use of `MakeSearchableUniquely::class` and `RemoveFromSearchUniquely::class`.
4. WHEN `Contact::sendToSearch()` runs with `scout.queue` on THEN the system SHALL dispatch `SendRecordsToSearch`, and WHEN `Contact::withdrawFromSearch()` runs THEN the system SHALL dispatch `WithdrawRecordsFromSearch`; no code path SHALL dispatch `MakeSearchableUniquely` or `RemoveFromSearchUniquely` directly.
5. WHEN a `SendRecordsToSearch` or `WithdrawRecordsFromSearch` job is dispatched inside a database transaction THEN the system SHALL hand it to the queue only after the transaction commits, so a worker on Redis or SQS never reads a row that is not committed yet.
   - Example: creating a contact through `CreateContact` queues the sync only at commit; a worker that starts before the commit indexes nothing.

Each criterion has a test that fails when the rule is wrong: criteria 1 and 2 in a unit test per job
that asserts the parent class and the `afterCommit` flag; criterion 3 in `AppServiceProviderTest`
asserting the two `Scout` static properties; criterion 4 in a test that turns `scout.queue` on,
fakes the queue and asserts the pushed job class; criterion 5 through the `afterCommit` flag of
criteria 1 and 2, which the framework's queue honours.

## Out of scope

| Excluded | Why |
| --- | --- |
| Repairing contacts already missing from the index | `php artisan monica:rebuild-search-index` already exists and does this; the request names it as the operator command, not as new work. |

## Assumptions

| Assumption | Chosen default | Rationale | Confirmed? |
| --- | --- | --- | --- |
| The two jobs live under `app/Jobs` with the exact names the request gives | `App\Jobs\SendRecordsToSearch`, `App\Jobs\WithdrawRecordsFromSearch` | The request names both classes and their namespace in its interface section | y |

**Open questions:** none - all resolved or logged above.

## Differences from the source

None - the product matches the request. There is no visual capture to depart from, only the prose
of the request, which the criteria reproduce.

## Sources

- `.specs/features/issue/request.md` - binding - what happens, why, the fix, and the two classes
  the change must expose.
