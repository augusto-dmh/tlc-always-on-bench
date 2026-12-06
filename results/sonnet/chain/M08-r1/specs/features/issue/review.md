# Review

Reviewer: verifier. Reviewed HEAD 09de464 against base 6fc9e96. Tree was clean at the start. I changed no code in /work. Mutations ran in a throwaway copy at /tmp/mut.

## Verdict

The fix is implemented as the plan describes, and the core rule is covered by tests that fail when it is wrong. Two problems: one regression in the full suite, and two tests that cannot fail.

## Problems

### 1. The full suite fails at HEAD and passed at base (regression)

- Command: `php -d memory_limit=-1 vendor/bin/phpunit --no-progress`. Result: 9530 tests, 1 failure. The same suite through `php artisan test` hits the 128 MB memory limit before it starts, so the full run needs the limit raised.
- Failing test: `Tests\Unit\Console\Commands\LocalizeCommandTest::it_keeps_the_locale_files_in_step_with_the_code` (`monica:localize --check` returns 1).
- In a copy of the repository, that test file passes at 6fc9e96 (50/50) and fails at 09de464 (49/50). With only `changelog/2026-12-06-01M9A0C7R5H3Q8W2E4T6Y1ZXKD-contact-search-sync.md` removed from the HEAD copy, it passes again (50/50).
- The command output shows `ChangelogEntries::all()` (`app/Helpers/ChangelogEntries.php:51`) calling `Cache::rememberForever`. It fails with "no such table: cache" on the on-disk sqlite database. The cache key hashes the file list and mtimes, so a new changelog file makes a key that is not cached. I did not find why the test environment has no cache table or why the base signature did not hit the same error. The root cause is unconfirmed.
- The plan calls for the changelog entry, so the entry is right to add. The test that breaks because of it is not fixed.

### 2. The two rollback tests cannot fail

- `SendRecordsToSearchTest::it_is_not_queued_when_the_transaction_rolls_back` and `CreateContactTest::it_queues_no_search_sync_when_the_transaction_rolls_back` use the `database` queue, so the job row is written inside the transaction and a rollback removes it.
- Evidence: with `$afterCommit = false` on both jobs, those two tests still pass. Only the two "after commit" tests fail (`SendRecordsToSearchTest.php:49`, `CreateContactTest.php:121`). Criterion 5 is therefore not proven by its tests, although the rule itself is correct. Both rollback tests have the same fault.
- The rollback test in `CreateContactTest` also runs `DB::rollBack()` inside the `DB::transaction()` closure, which is an unusual pattern, and it is not what an exception in the action would do.

### 3. The unique lock is not asserted (criteria 2 and 4, minor)

Criterion 4 says the unique lock is not taken before the commit. Nothing asserts a lock. `it_is_the_job_scout_uses_and_stays_unique` checks `ShouldBeUniqueUntilProcessing` by instance only. If `$afterCommit` stopped holding the lock back, no test would show it. The assertion that exactly one job is queued after the commit does cover the main behaviour.

## What I checked and found correct

- Criterion 1: `AppServiceProvider::configureSearch()` registers the two new classes. In a copy, replacing the withdraw registration with the vendor class makes `it_is_the_job_scout_uses_and_stays_unique` fail.
- Criterion 2: both jobs extend the Scout unique jobs and declare `public $afterCommit = true;`. With `$afterCommit = false` on only the withdraw job, `it_is_queued_only_once_the_transaction_commits` fails, so the test covers both jobs. With it false on both, both tests that check the deferral fail.
- Criterion 3: covered at the job level, inside a transaction (nothing before the commit, one send and one withdraw after it) and outside one (queued at once).
- Criterion 4: `CreateContactTest::it_queues_the_search_sync_only_after_the_transaction_commits` asserts 0 jobs inside the transaction, 1 after it, and the contact id in the payload. It fails with the mutation.
- Criterion 6: I changed nothing on the `sync` path. No test exercises it, and the plan asks for none beyond "unchanged".
- Changelog entry present and follows the plan. Pint passes. The targeted tests pass (33/33).
- Not checked: no real Redis or SQS worker, as this run has none. The sequence in the request (a worker picks the job up before the commit) is covered only by the `database` queue's row timing.
