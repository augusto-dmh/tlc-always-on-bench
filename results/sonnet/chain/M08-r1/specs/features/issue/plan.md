# Search sync queued only after the transaction commits

**Approved**: unattended run - no developer available
**Settled mid-build:** none
**Review:** pending
**Fix pass:** done. Fixed: review 1 (lang files hold the changelog entry, translated by sonnet subagents), review 2 and code-review L2 (rollback tests now assert the unique lock is released and fail with `$afterCommit = false`), code-review L1 (payload string match dropped). Left: review 3 (the lock is covered by the rollback test; asserting a cache lock directly adds nothing more).

## Problem

A contact created through the API or the web form is missing from the global search (Ctrl K) of its vault until the contact changes again. `CreateContact` runs in a transaction. Inside it `UpdateContactNameRepresentations` saves the name representation, and `ContactNameRepresentation::keepTheContactInStep()` calls `Contact::sendToSearch()`, which dispatches the search sync job at once, before the commit. The job is unique until a worker starts it, so the sync the model observer dispatches after the commit is absorbed by the lock. On a queue a worker reads at once (Redis, SQS) the first job can run before the commit, find no row, index nothing and release the lock. The contact stays out of the index. The contact tab search is not affected because it queries names directly, and an instance on the `database` queue driver is not affected because the job row commits with the transaction. The request gives no other evidence.

When this ships, a contact created through the API or the form appears in the global search without a further edit, on every queue driver.

## Shape

This reuses Scout's own unique jobs by subclassing them and registering the subclasses where `AppServiceProvider::configureSearch()` registers them today. The rule (a job is queued only once the surrounding transaction commits) runs in the job class, which Laravel's dispatcher reads, and is tested at the job and at the action.

1. `CreateContact` (exists) opens a transaction and saves the name representation -> `ContactNameRepresentation::keepTheContactInStep()` (exists)
2. `Contact::sendToSearch()` / `withdrawFromSearch()` (exists, `SearchesRecords`) dispatch `Scout::$makeSearchableJob` / `Scout::$removeFromSearchJob`, which now are `SendRecordsToSearch` / `WithdrawRecordsFromSearch` (door 1)
3. The Laravel dispatcher (exists) holds a job whose `$afterCommit` is true until the outermost transaction commits, and queues it then. Outside a transaction it queues at once.
4. out: after the commit a worker restores the committed row and indexes it; the observer's own after-commit sync is no longer absorbed by an earlier lock

```mermaid
sequenceDiagram
    participant A as CreateContact
    participant N as ContactNameRepresentation::keepTheContactInStep()
    participant D as Queue dispatcher
    participant W as Worker
    A->>N: 1. save representation inside transaction
    N->>D: 2. dispatch SendRecordsToSearch (WithdrawRecordsFromSearch on removal)
    D-->>D: 3. hold until commit
    A->>D: 3. commit
    D->>W: 4. queue job, row is committed
```

**Changes underneath**

| Front | What changes |
| --- | --- |
| domain | The two Scout jobs are replaced by project subclasses. Every caller of `sendToSearch`, `withdrawFromSearch` and the observer goes through `Scout::$makeSearchableJob` and `Scout::$removeFromSearchJob`, so all of them now queue after commit: `UpdatePreferences`, `RebuildSearchIndexCommand`, `RebuildSearchIndex`, `DestroyVault`, `RollBackAccountImport`, `UpdateValueListItem`, `Contact`. |
| stored data | Nothing to migrate. Contacts already missing are repaired with `php artisan monica:rebuild-search-index`, which exists. |
| readers | The global search and `SearchRecords`, which now find the contact. |

```mermaid
erDiagram
    Contact ||--o{ ContactNameRepresentation : "has"
```

New: nothing, no stored data touched.

## Surface

None - nothing consumed outside

## Landing

| One-way door | Literal shape | Alternative rejected |
| --- | --- | --- |
| Two job classes the queue serialises | `App\Jobs\SendRecordsToSearch extends MakeSearchableUniquely` and `App\Jobs\WithdrawRecordsFromSearch extends RemoveFromSearchUniquely`, each with `public $afterCommit = true;` | Setting `scout.after_commit` alone: it covers only the model observer and not `sendToSearch`, which is the path that fails. Moving the `sendToSearch` call out of the transaction: it keeps the rule in every caller instead of one place. |

- A job already on a queue under the old class name is a job of the vendor class, which still exists, so nothing else is hard to reverse.

## Criteria

### S1: A contact created inside a transaction is queued for search only after the commit (P1)

The two Scout jobs become project jobs that wait for the commit, and `CreateContact` proves it.

**Acceptance Criteria**

1. WHEN the application boots THEN `Scout::$makeSearchableJob` SHALL be `App\Jobs\SendRecordsToSearch` and `Scout::$removeFromSearchJob` SHALL be `App\Jobs\WithdrawRecordsFromSearch`
2. The system SHALL declare `$afterCommit = true` on `SendRecordsToSearch` and on `WithdrawRecordsFromSearch`, and SHALL keep them subclasses of the Scout unique jobs, so the unique lock of one contact still absorbs a second sync of the same records
3. WHEN `Contact::sendToSearch()` or `Contact::withdrawFromSearch()` runs inside an open transaction THEN the system SHALL push no job before the commit and SHALL push exactly one `SendRecordsToSearch` (or `WithdrawRecordsFromSearch`) after it
   - dispatched in a transaction, not yet committed → nothing pushed; after commit → one pushed; dispatched outside any transaction → pushed at once
4. WHEN `CreateContact` creates Michael Scott THEN the system SHALL push no search job until the action's transaction commits, and SHALL have pushed a `SendRecordsToSearch` for his contact id once it has
   - the unique lock is not taken before the commit, so the observer's sync after the commit is still queued
5. IF the `CreateContact` transaction rolls back THEN the system SHALL queue no search job for the contact
6. WHERE the queue driver is `sync` or the scout queue is off THEN the system SHALL index as before, unchanged

## Out of scope

| Excluded | Why |
| --- | --- |
| A repair job run on its own for existing missing contacts | The request names `monica:rebuild-search-index`, which exists |
| Changing `RebuildSearchIndex` or the `database` driver path | Not affected, per the request |
| Changing the observer's `scout.after_commit` setting | Already `true` in `config/scout.php` |

## Assumptions

| Assumption | Chosen default | Rationale | Confirmed? |
| --- | --- | --- | --- |
| Test of criterion 3 and 4 can observe the deferral with `Queue::fake()` | Builder checks that the fake honours `$afterCommit`; if not, it uses the real `sync`-less `database` queue and counts job rows | Laravel's fake version decides it | n |
| A changelog entry is written | One entry, per the `changelog` skill, since people see contacts missing from search | Project rule for a fix people notice | n |

**Open questions:** none - all resolved or logged above.

## Differences from the source

None - the product matches the source

## Sources

- `.specs/features/issue/request.md` - binding - the cause, the fix and the two job class names
