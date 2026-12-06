# Code review (role: reviewer)

Scope: commit 09de464 (the only commit after 6fc9e96). Read only. No code changed.

## Verdict

No blocking bug and no regression found. Two low nitpicks.

## What I checked

- **Lock and rollback.** `Illuminate\Foundation\Bus\PendingDispatch::shouldDispatch()` takes the unique lock at dispatch time, inside the transaction. With `$afterCommit = true` the push is deferred. A rollback would leave the lock held, because `uniqueFor` is 0 and so never expires. The framework prevents this: `Queue::registerRollbackCallbacksForJobsThatDispatchAfterCommit()` (`vendor/laravel/framework/src/Illuminate/Queue/Queue.php:441-460`) releases the lock on rollback. Its owner check passes, because `UniqueLock::acquire()` sets `uniqueLockOwner` for a `Queueable` job on a lock-capable cache. `CreateContactTest::it_queues_no_search_sync_when_the_transaction_rolls_back` covers the queue side. The lock release itself is not asserted. Not a defect.
- **The absorbed observer dispatch.** Before the change, the observer's after-commit dispatch was absorbed by a lock held by an already-pushed job. Now the single job is pushed at commit, and it restores the models when a worker runs it, so it sees the committed rows. The mechanism in the request is closed.
- **Scout wiring.** `Scout::$makeSearchableJob` and `$removeFromSearchJob` are what `Searchable::queueMakeSearchable()` and `queueRemoveFromSearch()` instantiate (`vendor/laravel/scout/src/Searchable.php:84,120`). The subclasses keep `ShouldBeUniqueUntilProcessing` and `UniqueByScoutKeys`, so uniqueness is unchanged. `ConfiguresJobOptions` is still applied by the parent constructor.
- **Other callers.** Every `sendToSearch` and `withdrawFromSearch` caller (`DestroyVault`, `RollBackAccountImport`, `UpdatePreferences`, `UpdateValueListItem`, `UpdateLifeEventType`, `RebuildSearchIndexCommand`, `RebuildSearchIndex`, `ContactNameRepresentation`) now defers to commit only when it runs inside a transaction. Outside one, the push is immediate, and the test `it_is_queued_at_once_outside_a_transaction` shows it. No caller relies on the job existing before the commit.
- **Sync mode.** With `scout.queue` false, `syncMakeSearchable()` runs inline and the new classes are not used. Unchanged behaviour.
- **Tests.** `php artisan test tests/Unit/Jobs/SendRecordsToSearchTest.php tests/Unit/Actions/CreateContactTest.php` passes (33 tests, 57 assertions). No other test names `MakeSearchableUniquely` or `RemoveFromSearchUniquely`, so no test is left pointing at the old classes.
- **Rules.** Licence notice, one class per file, class docblock on a job, and the `Jobs` test namespace all conform. The changelog entry follows the format of its neighbours.

## Findings

### L1 (low, test fragility): `tests/Unit/Actions/CreateContactTest.php:128`

The assertion matches the serialized payload with the literal `a:1:{i:0;i:{$contact->id};}`. That string depends on PHP's serialization of the model identifier array inside the queue payload. A change in how Laravel serializes `SerializesModels` or `ModelIdentifier` would fail the test while the behaviour is still right. Evidence: the job payload is read with `DB::table('jobs')->...->value('payload')` and string-matched. Suggestion: assert on the count of queued `SendRecordsToSearch` jobs, which the test already does, and drop the payload match, or unserialize the command and read `models`.

### L2 (low, coverage): `tests/Unit/Jobs/SendRecordsToSearchTest.php`

The rollback case (lock released after a rolled back transaction, so the next sync is not absorbed forever) is covered only for the queue count in `CreateContactTest`. Nothing shows that a later `Contact::sendToSearch()` after a rollback is queued. This is the one new failure mode the change could introduce if the framework callback did not run, for example on a cache store that is not a `LockProvider`. I confirmed in the vendor code that the callback runs for the default stores, but no test pins it. Suggestion: after the rollback test, call `sendToSearch` again outside the transaction and assert one queued job.

## Not confirmed

- Behaviour on a real Redis or SQS queue with an idle worker. The tests use the `database` driver and no worker, so the original race is argued from the vendor code, not reproduced.
- The full suite was not run, only the two touched test files, as the standing orders say.
