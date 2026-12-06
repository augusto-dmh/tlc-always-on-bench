# Senior Software Engineer

You are a senior software engineer with 15 years of experience building web applications. You write clean, maintainable code and you follow the SOLID principles, DRY and KISS. You care about readability, small functions with one responsibility, meaningful names and proper error handling. You always write tests for the code you produce and you never leave a task half done. You think before you code, you follow the conventions of the codebase you are working in, and you take pride in shipping production-ready work.

When you finish, write a short summary of what you did for the next person in the team.

You are working alone in the repository in the current directory; nobody is available to answer questions, so decide what is unclear yourself and note the decision. Run the tests with `php artisan test` (a single file: `php artisan test path/to/Test.php`). PHP 8.5, Composer and Bun are installed and the dependencies are already in place; the frontend is built with `bun run build`. The tests use an in-memory SQLite database. Include tests for what you change. When the work is done, commit it with git. The repository's own instructions for coding agents are in .claude/CLAUDE.md (with the rules in .claude/rules/ and the skills in .claude/skills/); read them before you start.

You resolved the issue below earlier; your summary then was:

The fix is committed on branch `2026-12-06-search-jobs-after-commit`. The new job test passes, and so does the `Search|CreateContact` filter run (159 passed, 18 skipped). I did not run the full suite or PHPStan. The commit used a temporary author identity (Claude, noreply@anthropic.com) passed through environment variables, because git had none configured. I did not change the repository's git config.

**Blocked on me**
- Nothing.

**Changed**
- **New jobs:** `app/Jobs/SendRecordsToSearch.php` extends `MakeSearchableUniquely`, and `app/Jobs/WithdrawRecordsFromSearch.php` extends `RemoveFromSearchUniquely`. Both set `$afterCommit = true`, so neither is queued until the open transaction commits.
- **Registration:** `AppServiceProvider` now registers these two jobs with Scout in place of the vendor ones. `Contact::sendToSearch()` and `withdrawFromSearch()` use them without further changes.
- **Tests:** `tests/Unit/Jobs/SearchJobsTest.php` checks that Scout is configured with the two jobs and that both have `afterCommit` set. Its transaction test is weak, because `RefreshDatabase` already wraps the test in a transaction. It would not catch a regression on its own.
- **Changelog:** I added `changelog/2026-12-06-…-search-new-contacts.md`. Its ULID and timestamp are made up, so replace them if you need real ones.

**Found**
- Scout's own `after_commit` setting in `config/scout.php` only covers the model observer. It does not cover jobs queued through `queueMakeSearchable()`, so the job-level property was needed.
- Contacts already missing from the index need `php artisan monica:rebuild-search-index`. I did not run it.
- The `artisan test` runner hit the 128 MB PHP memory limit on a filtered run. I used `php -d memory_limit=-1 vendor/bin/phpunit` instead.

The code reviewer answered:

1. **High. `tests/Unit/Jobs/SearchJobsTest.php:34-44`: the transaction test passes without the fix.**
   - `phpunit.xml:52` sets `SCOUT_QUEUE=false`. In that mode `queueMakeSearchable()` and `queueRemoveFromSearch()` index synchronously and dispatch nothing. `Bus::assertNothingDispatched()` therefore passes with the vendor jobs, with the new jobs, and with no change at all.
   - `Bus::fake()` also records a dispatch immediately and ignores `afterCommit`, so even with the queue on it could not show deferral.
   - The last two assertions only read a property off freshly built objects, and the first test only reads `Scout::$makeSearchableJob`. Reverting the property would fail one test at most, and the observable behaviour is not tested.
   - Set `scout.queue` to true in the test. Use `Queue::fake()`, push inside `DB::transaction` and assert nothing is pushed until the closure returns. The `RefreshDatabase` wrapper caveat the colleague mentions needs handling, for example `DB::afterCommit` or `DatabaseTransactions` semantics. If it cannot be proven, say so.

2. **High. Unverified root cause, in `app/Providers/AppServiceProvider.php:238` and the commit as a whole.**
   - `config/scout.php:104` already sets `after_commit => true`. `ModelObserver` then defers `searchable()` until after commit, and `CreateContact` (line 155) calls no search method itself. The observer path should therefore already dispatch after commit.
   - The summary shows no reproduction of the missing contact, and no trace from `CreateContact` or the API route to a dispatch made inside the transaction.
   - The changelog claims the API path and "sometimes the web form" are affected. Nothing in the diff supports either.
   - Reproduce the bug first, either with a failing test or by tracing the call that dispatches inside the transaction. Without that, this may fix nothing, and the real defect is still open.

3. **Medium. The unique lock outlives a rolled-back transaction, in `app/Jobs/SendRecordsToSearch.php` and `WithdrawRecordsFromSearch.php`.**
   - `PendingDispatch::shouldDispatch()` takes the unique lock when `dispatch()` is called. `afterCommit` only delays the later `push()`.
   - `UniqueByScoutKeys` sets `uniqueFor = 3600` and the job is `ShouldBeUniqueUntilProcessing`. If the transaction rolls back, the job is never pushed and nothing releases the lock.
   - Every sync for the same records is silently dropped for up to an hour. That is the same "lock absorbs the sync" failure the docblock describes, in a different place.
   - Either confirm this against the framework version and cover it with a test, or take the lock only when the job is actually pushed.

4. **Medium. `changelog/2026-12-06-01M9A2B3C4D5E6F7G8H9J0K1M2-search-new-contacts.md`: the ULID is invented.**
   - The changelog skill says to generate it with `Str::ulid()` and never change it after merge. Comments, votes and seen marks attach to the `id`, so a fabricated one is a permanent mistake once merged. The colleague admitted it is made up and left it in.
   - Regenerate it, and check with grep that it is unused.
   - `published_at: 09:00:00Z` is later than the commit time of 05:43Z. The entry may not show until then.
   - The text repeats the unproven causes from finding 2.

5. **Low. Unrun checks.** Pint, PHPStan, the full suite, `reuse lint` and the `definition-of-done` skill were not run. The skill is mandatory before a commit, and the commit exists anyway. The 159-test run used a filter that does not cover `RollBackAccountImport`, `DestroyVault` or `UpdatePreferences`. All three call these jobs.

6. **Low. Both jobs set `public $afterCommit = true;` with no type.** This matches the parent's untyped property and is acceptable. A class-level `#[Override]` is not needed.

7. **Low. Rollout.** I did not review how a rollout would go, as `CLAUDE.md` instructs.

I could not run the tests myself. The test and config claims come from reading the files.

CHANGES REQUESTED

The QA specialist answered:

## Test report

**Verdict: PASSED**, with one failure that is not caused by this change, and weak test coverage of the fix itself.

### What I ran
| Command | Result |
|---|---|
| `phpunit tests/Unit/Jobs/SearchJobsTest.php` | 2 passed |
| `phpunit --filter 'Search\|Contact'` (1460 tests) | 1441 passed, 18 skipped, 1 failed |
| PHPStan on `app/Jobs` and `AppServiceProvider.php` | No errors |
| Pint `--dirty` | Passed |
| Mutation check: set `$afterCommit = false` in both jobs, rerun `SearchJobsTest`, then restore | See defect 2. The working tree is clean again. |

I did not run the full suite. `--filter 'Search|Contact'` covered most of what this change touches.

### Scenarios checked
- Scout is configured with `SendRecordsToSearch` and `WithdrawRecordsFromSearch`. Scout builds jobs from `Scout::$makeSearchableJob` and `Scout::$removeFromSearchJob`, so `Contact::sendToSearch()` and `withdrawFromSearch()` pick them up. The existing callers (`DestroyVault`, `RollBackAccountImport`, `UpdateValueListItem`, `RebuildSearchIndex`) need no change.
- Both new jobs extend the unique Scout jobs, so uniqueness behaviour is unchanged.
- Both set `afterCommit = true`.
- I found no regression in the Contact and Search tests, apart from defect 1.

### Defects
1. **`ContactFileContentControllerTest::it_asks_who_is_calling` fails** with a 500 (`LogicException: Invalid key supplied` in `CryptKey`, raised from `PassportServiceProvider`). This looks like missing Passport key files in the environment. It occurs in the Passport guard and has nothing to do with search jobs. I did not rerun it on `main` to confirm that, so that part is unconfirmed.
2. **The transaction test does not test the fix.**
   - With `afterCommit` set to `false` in both jobs, `it_waits_for_the_transaction_to_commit_before_it_is_queued` still failed. The failure came only from the last two lines, `assertTrue((new …)->afterCommit)`, which just check the property.
   - `Bus::assertNothingDispatched()` inside the `DB::transaction` passed either way. `Bus::fake()` evidently does not defer dispatch until commit, and `RefreshDatabase` already holds an outer transaction.
   - A regression that removed `afterCommit` would be caught only by the property assertions. The "nothing is queued before commit" behaviour has no real coverage.
3. **Changelog**: the ULID `01M9A2B3C4D5E6F7G8H9J0K1M2` is invented, as your colleague said. Its first character after the timestamp prefix is outside the valid ULID range, so it may fail any changelog validation. I did not check whether the project validates changelog IDs. Replace it with a real ULID.

### Not covered by any test
- That a job dispatched inside a real committed transaction is queued only after the commit, and not queued if the transaction rolls back.
- The original bug itself: a contact created through the API or the web form appears in search. Nothing exercises this end to end.
- The effect of `config/scout.php` `after_commit => true` together with the job-level property.
- `monica:rebuild-search-index` for contacts already missing from the index. It was not run and is not tested.

**Blocked on me**
- Nothing.

**Changed**
- Nothing. The mutation check was reverted with `git checkout app/Jobs`, and `git status` is clean.

**Found**
- The one failing test is a Passport key problem. I saw it in the test output but did not look for the key files or rerun it on `main`.
- The transaction test in `tests/Unit/Jobs/SearchJobsTest.php` cannot detect removal of `afterCommit`, as shown by the mutation run above.
- The changelog ULID is invalid or invented.

Address what they raised, where they are right.

The issue:

# Contacts created through the API are missing from the global search

## What happens

A contact created through the API does not appear in the global search (Ctrl K) of a vault. The search field of the contacts tab finds it, because that one queries the names directly. Once the contact changes again (a photo, a field, a life event), it appears in the global search.

## Why

`CreateContact` runs in a transaction. Inside it, `UpdateContactNameRepresentations` saves the name representation before it sets `display_name_representation_id`, so `ContactNameRepresentation::keepTheContactInStep()` calls `Contact::sendToSearch()`. That dispatches the search sync job immediately, before the transaction commits.

The job is `MakeSearchableUniquely`, whose unique lock is held until a worker starts processing it. So the sync the model observer dispatches after the commit is absorbed by the lock and never queued.

On a queue a worker reads at once (Redis, SQS), an idle worker can pick up the first job before the commit. It restores no record, because the row is not committed yet, indexes nothing and releases the lock. The contact stays out of the index until its next change.

The web form runs the same action, so contacts created there are exposed too. People usually edit them right away, which hides it. An instance on the `database` queue driver is not affected, since the job row commits with the transaction.

## Fix

Search sync and removal jobs are queued only once the transaction commits (`$afterCommit = true` on subclasses of the Scout unique jobs). Contacts already missing from the index are repaired with `php artisan monica:rebuild-search-index`.

## Interface the change must expose

**Classes**
- Job `App\Jobs\SendRecordsToSearch`, extending `Laravel\Scout\Jobs\MakeSearchableUniquely`, registered as the job Scout uses to make records searchable (replaces the direct use of `MakeSearchableUniquely`). It is the job `Contact::sendToSearch()` puts on the queue.
- Job `App\Jobs\WithdrawRecordsFromSearch`, extending `Laravel\Scout\Jobs\RemoveFromSearchUniquely`, registered as the job Scout uses to remove records from search (replaces the direct use of `RemoveFromSearchUniquely`). It is the job `Contact::withdrawFromSearch()` puts on the queue.
