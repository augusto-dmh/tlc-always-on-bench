# Code review — search sync after commit

Scope: every commit after `b17ac6f` (single commit `0ed2885 fix(contacts): sync search after commit (S1, criteria 1-5)`).

Changed files (6):

- `app/Jobs/SendRecordsToSearch.php`
- `app/Jobs/WithdrawRecordsFromSearch.php`
- `app/Providers/AppServiceProvider.php`
- `tests/Unit/Jobs/SendRecordsToSearchTest.php`
- `tests/Unit/Jobs/WithdrawRecordsFromSearchTest.php`
- `tests/Unit/Providers/AppServiceProviderTest.php`

## Verdict

The change is correct and complete. It is the textbook Laravel fix for the reported race: `SendRecordsToSearch` and `WithdrawRecordsFromSearch` extend Scout's unique jobs and set `public $afterCommit = true`, and `AppServiceProvider::configureSearch()` registers them with `Scout::makeSearchableUsing()` / `Scout::removeFromSearchUsing()`. Because both the model observer and the manual `sendToSearch()` / `withdrawFromSearch()` calls go through `queueMakeSearchable()` / `queueRemoveFromSearch()` (which dispatch `Scout::$makeSearchableJob` / `Scout::$removeFromSearchJob`), the fix covers every dispatch path, including `ContactNameRepresentation::keepTheContactInStep()` that triggers the bug. No other code in `app/` instantiates `MakeSearchableUniquely` or `RemoveFromSearchUniquely` directly.

I verified the mechanism against the installed framework, not by assumption:

- `Illuminate\Queue\Queue::shouldDispatchAfterCommit()` (`vendor/laravel/framework/src/Illuminate/Queue/Queue.php:404-415`) returns `$job->afterCommit` for any object that declares the property.
- `Queue::enqueueUsing()` (`Queue.php:374-389`) defers the push through `db.transactions->addCallback()` when a transaction is active, and `DatabaseTransactionsManager::addCallback()` (`DatabaseTransactionsManager.php:215-222`) runs the callback immediately when no transaction is open, so a dispatch outside a transaction is unaffected.
- The unique lock is acquired in `PendingDispatch::shouldDispatch()` (`vendor/laravel/framework/src/Illuminate/Foundation/Bus/PendingDispatch.php:222`) at dispatch time, and released on rollback through `Queue::registerRollbackCallbacksForJobsThatDispatchAfterCommit()` (`Queue.php:441-458`). Deferring only the push therefore preserves the "one sync per records" uniqueness that `configureSearch()`'s docblock relies on.

Result: 0 bugs found, 0 regressions found. One coverage gap below, plus two nitpicks.

## Findings

### 1. No regression test reproduces the fixed behavior — 🟠 Medium — testing

- `tests/Unit/Providers/AppServiceProviderTest.php:375` and `:389`
- `tests/Unit/Jobs/SendRecordsToSearchTest.php:22-26`
- `tests/Unit/Jobs/WithdrawRecordsFromSearchTest.php:22-26`

The three new tests assert the class is registered, the job class is the one pushed, and the `$afterCommit` property is `true`. None of them exercises the behavior that actually fixes the bug: that a job dispatched inside a transaction is not handed to the queue until the transaction commits.

Evidence: the two `it_queues_...` tests run under `Queue::fake()` (`AppServiceProviderTest.php:375` and `:389`). `Illuminate\Support\Testing\Fakes\QueueFake::push()` (`vendor/laravel/framework/src/Illuminate/Support/Testing/Fakes/QueueFake.php:655-689`) records the job immediately and never calls `shouldDispatchAfterCommit()`, so it short-circuits the exact code path this change relies on. Those two tests would still pass if `public $afterCommit = true;` were deleted from both jobs. The property assertion in the job tests is the only thing that would catch such a deletion, and it does not prove the dispatch is deferred.

The reported symptom ("a contact created through the API is missing from the global search until it changes again") has no test reproducing it.

Fix sugerido: add one test that proves the job is deferred until commit. The practical form is a feature test that runs `CreateContact` (which wraps everything in `DB::transaction`) and asserts the contact ends up in the search index after the queue runs, plus a lower-level test that dispatches inside `DB::transaction` and asserts nothing reaches the queue before the transaction commits. `Queue::fake()` cannot observe this, so use a real queue connection (e.g. `database`) or listen to the `JobQueueing` / `JobQueued` events, and assert the queue is empty before commit and populated after.

### 2. `configureSearch()` docblock no longer states the after-commit guarantee — 🧹 Nitpick — documentation

- `app/Providers/AppServiceProvider.php:232-235`

The docblock describes only the uniqueness behavior ("saved five times in a minute ... once"). The deferred-until-commit guarantee lives only on the two job classes, not on the method that wires them. A reader of `configureSearch()` does not see why these job classes were introduced. Suggest one sentence naming that the registered jobs wait for the surrounding transaction to commit.

### 3. Re-running the whole `boot()` to assert two statics — 🧹 Nitpick — test design

- `tests/Unit/Providers/AppServiceProviderTest.php:364`

`it_registers_jobs_that_sync_search_after_the_transaction_commits` calls `$this->app->getProvider(AppServiceProvider::class)->boot()`, re-running every side-effectful `configure*()` step just to read `Scout::$makeSearchableJob` and `Scout::$removeFromSearchJob`. It works and passes, but a narrower hook (for example asserting on a freshly resolved provider, or exposing the search configuration) would not re-run unrelated configuration in a unit test.

## Gates that ran

- Touched tests: `php artisan test tests/Unit/Jobs/SendRecordsToSearchTest.php tests/Unit/Jobs/WithdrawRecordsFromSearchTest.php tests/Unit/Providers/AppServiceProviderTest.php` — 26 tests, 26 passed.
- Full suite: `php -d memory_limit=1G vendor/bin/phpunit` — 9529 tests, 9479 passed, 50 skipped, 0 failures. (`php artisan test` aborts on the default 128 MB limit at `tests/Unit/ViewModels/Vaults/ReminderHistoryTest.php:25`; raising the limit runs it clean.)

No source changed, nothing committed.
