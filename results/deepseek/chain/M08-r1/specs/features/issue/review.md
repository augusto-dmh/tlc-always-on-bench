# Review

**Verdict:** pass. The request and the plan are implemented correctly and completely. No problem found.

**Reviewed work:** commit `0ed2885` (`fix(contacts): sync search after commit (S1, criteria 1-5)`), the only commit after `b17ac6f`. Working tree clean, nothing uncommitted.

## What was built

Two job subclasses and their registration, exactly as the request's interface names them:

- `App\Jobs\SendRecordsToSearch` extends `Laravel\Scout\Jobs\MakeSearchableUniquely` and declares `public $afterCommit = true;`.
- `App\Jobs\WithdrawRecordsFromSearch` extends `Laravel\Scout\Jobs\RemoveFromSearchUniquely` and declares `public $afterCommit = true;`.
- `AppServiceProvider::configureSearch()` registers the two classes through `Scout::makeSearchableUsing()` and `Scout::removeFromSearchUsing()`, replacing the two vendor unique jobs.

`configureSearch()` runs from `AppServiceProvider::boot()`, so the registration is live for every dispatch path that reads `Scout::$makeSearchableJob` / `Scout::$removeFromSearchJob` (`SearchesRecords::sendToSearch()` / `withdrawFromSearch()`, used by `Contact`, `Entity` and `LifeEvent`, and the Scout model observer).

## The fix is real

The `afterCommit` flag is honoured by the framework. `Illuminate\Queue\Queue::shouldDispatchAfterCommit()` returns `true` for an object whose `afterCommit` property is set and truthy, and `enqueueUsing()` then defers the push to the `db.transactions` manager. `DatabaseTransactionsManager::addCallback()` runs the callback immediately when no transaction is open, so the non-transactional paths (`monica:rebuild-search-index`, and any dispatch outside a transaction) still queue normally. This closes the race the request describes: a worker can no longer pick up the sync job before the row is committed, because the job is not put on the queue until the commit.

## Criteria, one by one

For each criterion I read its test and checked whether the test would fail if the rule were wrong.

1. `SendRecordsToSearch` extends `MakeSearchableUniquely` and sets `afterCommit` to `true`.
   - Test: `tests/Unit/Jobs/SendRecordsToSearchTest::it_extends_the_scout_unique_job_and_waits_for_the_transaction_to_commit` asserts `assertInstanceOf(MakeSearchableUniquely::class, $job)` and `assertTrue($job->afterCommit)`.
   - Would it fail if the rule were wrong? Yes: a wrong parent class fails the instance assertion; a missing or `false` flag fails the boolean assertion. The code matches.

2. `WithdrawRecordsFromSearch` extends `RemoveFromSearchUniquely` and sets `afterCommit` to `true`.
   - Test: `tests/Unit/Jobs/WithdrawRecordsFromSearchTest` (same shape, mirrored).
   - Would it fail if the rule were wrong? Yes, for the same reasons. The code matches.

3. `configureSearch()` registers both classes through `Scout::makeSearchableUsing()` / `Scout::removeFromSearchUsing()`.
   - Test: `tests/Unit/Providers/AppServiceProviderTest::it_registers_jobs_that_sync_search_after_the_transaction_commits` boots the provider and asserts `Scout::$makeSearchableJob === SendRecordsToSearch::class` and `Scout::$removeFromSearchJob === WithdrawRecordsFromSearch::class`.
   - Would it fail if the rule were wrong? Yes: pointing either static property at the vendor class, or not registering, fails the `assertSame`. The code matches.

4. `Contact::sendToSearch()` dispatches `SendRecordsToSearch`, `Contact::withdrawFromSearch()` dispatches `WithdrawRecordsFromSearch`, and no path dispatches the vendor jobs directly.
   - Test: `it_queues_the_new_job_when_a_contact_is_sent_to_search` and `it_queues_the_new_job_when_a_contact_is_withdrawn_from_search` turn `scout.queue` on, fake the queue, run the two methods, and assert `Queue::assertPushed(<new job>)` plus `Queue::assertNotPushed(<vendor job>)`.
   - Would it fail if the rule were wrong? Yes: if the configured job were still a vendor unique job, `assertPushed` on the new class fails and `assertNotPushed` on the vendor class fails. The code matches. A whole-repository grep found no `new MakeSearchableUniquely` / `new RemoveFromSearchUniquely` anywhere in `app/`, `tests/`, `config/` or `routes/`; the only imports of the vendor jobs are the `extends` clauses in the two new subclasses, which is expected.

5. A job dispatched inside a transaction is handed to the queue only after commit.
   - Test: this criterion is covered by the `afterCommit` flag assertions of criteria 1 and 2, which is the approach the plan names ("criterion 5 through the `afterCommit` flag ... which the framework's queue honours").
   - Would it fail if the rule were wrong? The flag assertions fail if `afterCommit` is removed or set to `false`, so the proxy fails. The framework-level deferral itself is not asserted by a dedicated test, but that is the plan's stated decision, not a defect: the framework's `afterCommit` handling is verified above and is a framework guarantee, not code this change owns.

## Notes, not problems

- The planner handoff suggested `public bool $afterCommit = true;`, but `Illuminate\Bus\Queueable` declares the inherited `afterCommit` untyped, and PHP rejects a typed override of an untyped property. The builder correctly declared `public $afterCommit = true;` untyped. The plan only says "set `afterCommit` to `true`", so this deviates from the planner handoff, not from the plan, and the untyped form is the only valid one. I confirmed the `Fatal error` with a one-line PHP repro.

## Tests run

- `php artisan test tests/Unit/Jobs/SendRecordsToSearchTest.php tests/Unit/Jobs/WithdrawRecordsFromSearchTest.php tests/Unit/Providers/AppServiceProviderTest.php`: passed, 26 tests, 53 assertions.
- `php artisan test tests/Unit/Jobs tests/Unit/Providers`: passed, 231 tests, 1092 assertions.

## Out of scope, correctly left alone

- Repair of contacts already missing from the index: `monica:rebuild-search-index` exists (`app/Console/Commands/RebuildSearchIndexCommand.php`) and is listed out of scope; no new work was added for it.
- No changelog entry: the builder's handoff explains it was deferred to PR wrap-up because it spawns translation work. Not a correctness defect in this stage.
