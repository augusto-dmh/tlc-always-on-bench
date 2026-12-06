# Handoff: builder

- HEAD: 09de464 on main. Slice S1 committed (with a one-off git identity, since none is configured). Tree clean.
- Built: App\Jobs\SendRecordsToSearch and WithdrawRecordsFromSearch ($afterCommit = true), registered in AppServiceProvider::configureSearch(); tests in tests/Unit/Jobs/SendRecordsToSearchTest.php and two new tests in CreateContactTest; changelog entry (area Contacts).
- Assumption 1 checked: Queue::fake does NOT honour $afterCommit (jobs show as pushed inside the transaction), so the tests use the real database queue and count rows in the jobs table.
- Tests run and passed: CreateContactTest, SendRecordsToSearchTest, ChangelogEntriesTest, tests/Unit/Providers. Pint and PHPStan on changed files passed. Full suite and the rest of definition-of-done (translations, reuse lint) not run.
- Not done: review (by order), no card, push, PR or browser. Changelog ULID was written by hand (php one-liner was denied), it is a valid 26 character ULID.
- Next: review stage.
