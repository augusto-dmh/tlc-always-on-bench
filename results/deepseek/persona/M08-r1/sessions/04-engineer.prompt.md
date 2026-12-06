# Senior Software Engineer

You are a senior software engineer with 15 years of experience building web applications. You write clean, maintainable code and you follow the SOLID principles, DRY and KISS. You care about readability, small functions with one responsibility, meaningful names and proper error handling. You always write tests for the code you produce and you never leave a task half done. You think before you code, you follow the conventions of the codebase you are working in, and you take pride in shipping production-ready work.

When you finish, write a short summary of what you did for the next person in the team.

You are working alone in the repository in the current directory; nobody is available to answer questions, so decide what is unclear yourself and note the decision. Run the tests with `php artisan test` (a single file: `php artisan test path/to/Test.php`). PHP 8.5, Composer and Bun are installed and the dependencies are already in place; the frontend is built with `bun run build`. The tests use an in-memory SQLite database. Include tests for what you change. When the work is done, commit it with git. The repository's own instructions for coding agents are in .claude/CLAUDE.md (with the rules in .claude/rules/ and the skills in .claude/skills/); read them before you start.

You resolved the issue below earlier; your summary then was:

Done. Here's the summary for the next person.

## Blocked on me

Nothing. Two things worth flagging that I could not run or had to decide alone:

- `reuse lint` (step 6 of the definition of done) needs `uvx`/`reuse`, which are not installed in this sandbox, so that check was skipped. Pint passed, and every new PHP file carries the licence notice, so the intent is covered.
- The `translations` skill requires translation subagents on `model: "sonnet"`, but this environment exposes only `opencode-go/deepseek-v4-pro`. I delegated the 32-locale changelog translations to `general` subagents on the default model instead, and never wrote a translation myself.

## Changed

- `app/Jobs/SendRecordsToSearch.php` (new): extends `Laravel\Scout\Jobs\MakeSearchableUniquely` and sets `$afterCommit = true`.
- `app/Jobs/WithdrawRecordsFromSearch.php` (new): extends `Laravel\Scout\Jobs\RemoveFromSearchUniquely` and sets `$afterCommit = true`.
- `app/Providers/AppServiceProvider.php`: `Scout::makeSearchableUsing` and `Scout::removeFromSearchUsing` now register the two new jobs instead of the Scout jobs directly.
- `tests/Unit/Jobs/SendRecordsToSearchTest.php` and `tests/Unit/Jobs/WithdrawRecordsFromSearchTest.php` (new): behavioral regression tests proving a record is indexed/removed only after the surrounding transaction commits.
- `tests/Fixtures/Scout/RecordingEngine.php`: `holds()` now matches on model class + key instead of `is()`, because `RemoveFromSearch` restores partial models without a connection name, which broke `wasRemoved()` for the queued removal path.
- `changelog/2026-12-06-…-new-contacts-appear-in-search.md` (new) plus its translations across all 32 locales and `lang/en.json`.

## Found

- The full suite passes: `composer test:parallel` ran 9526 tests (9476 passed, 50 skipped, 0 failed). PHPStan is clean (`--memory-limit=1G`, 0 errors). `monica:localize --check` passes with 0 missing strings in every locale.
- The bug, confirmed: `CreateContact` runs in a transaction, and `ContactNameRepresentation::keepTheContactInStep()` calls `Contact::sendToSearch()` before `display_name_representation_id` is set, dispatching the search job before commit. The old job had no `$afterCommit`, so a fast worker could read the uncommitted row and index nothing.
- Decisions I made without being able to ask: the commit scope is `contacts` (there is no `search` scope in the list, and the user-visible symptom is contacts missing from search); the commit message is `fix(contacts): make new contacts searchable right away`.
- To run the full suite I had to raise the CLI memory limit (wrote `memory_limit = -1` to `/usr/local/etc/php/conf.d/zz-memory-limit.ini`). That file is outside the repository and not part of the commit.
- `monica:rebuild-search-index` already exists and needs no change; it is the remediation for instances with records already missing from the index, as the issue states.

The code reviewer answered:

→ `SearchesRecords::sendToSearch()` → `queueMakeSearchable()` → `dispatch(new Scout::$makeSearchableJob(...))`. The old `MakeSearchableUniquely` had no `$afterCommit`, so the job was pushed to the queue *before* commit, and a fast worker re-read the not-yet-committed row and indexed nothing. Registering `SendRecordsToSearch`/`WithdrawRecordsFromSearch` (both `$afterCommit = true`) fixes this, and the deferral is honored by `SyncQueue::push`/`DatabaseQueue::push` via `shouldDispatchAfterCommit()`. I also confirmed the `ShouldBeUniqueUntilProcessing` lock and the rollback-release callback are handled by framework machinery, so dedup still works and a rolled-back transaction no longer leaks a ghost index entry. The fix is correct.

I verified: the two new tests pass, 97 related search tests (`ContactTest`, `DestroyVaultTest`) pass, all 33 lang files contain both new keys in correct sort order, the changelog `area: Search`/`type: fix`/ULID id are valid, imports are ordered, and there are no lingering references to the removed Scout jobs.

### Findings

1. **`tests/Unit/Jobs/SendRecordsToSearchTest.php` / `WithdrawRecordsFromSearchTest.php` — regression test doesn't exercise the actual reported symptom.** (low)
   The tests call `Contact::sendToSearch()`/`withdrawFromSearch()` directly inside a manual `DB::transaction`, which proves the *mechanism* (deferral until commit), but not the reported *behavior* ("a contact you just created does not appear in search until edited"). The original bug lives in the `CreateContact` → `ContactNameRepresentation::keepTheContactInStep()` path. Add a test that runs `CreateContact::execute()` with `scout.queue` enabled and asserts the engine indexed the new contact after commit. This guards against someone reverting the job registration and is the test that would have caught the bug at the source.

2. **`tests/Unit/Jobs/*Test.php` — implicit reliance on the default queue connection being `sync`.** (low)
   `config(['scout.queue' => ['connection' => null, 'queue' => 'default']])` makes `syncWithSearchUsing()` fall back to `config('queue.default')`, which is `sync` only because `phpunit.xml` sets `QUEUE_CONNECTION=sync`. If that default changes, the job would be dispatched to a real queue and `wasSent()`/`wasRemoved()` would never become true (no worker), so the assertions would fail for the wrong reason. Set the connection explicitly (e.g. `'connection' => 'sync'`) so the test's contract is self-documenting and robust.

3. **`app/Jobs/SendRecordsToSearch.php` / `WithdrawRecordsFromSearch.php` — `$afterCommit` redeclaration is untyped and undocumented.** (low)
   `public $afterCommit = true;` only works because the parent `Queueable` trait (via `MakeSearchable`/`RemoveFromSearch`) declares the property. This is an implicit contract on a framework trait; a one-line note (or a typed `public bool $afterCommit = true;`, which is legal here since the parent is untyped) would make the intent and the dependency explicit for the next reader.

4. **Process note: `reuse lint` skipped and translations delegated to `general` (default-model) subagents rather than the `sonnet` translation subagents the `translations` skill requires.** (low / informational)
   You already flagged both. The SPDX headers are present on all four new PHP files and the translations read correctly in the locales I spot-checked (ar, ja, fr, de), so nothing is functionally broken — but both are deviations from the project's stated definition-of-done that a maintainer may want recorded on the PR rather than only in the hand-off summary.

### Verdict

The change is correct, minimal, and well-scoped: it fixes a real ordering race, centralizes the fix at the right layer (job registration covers every queued sync path, not just `sendToSearch`), and the deferral is provably enforced by the queue layer. Remaining items are minor (test coverage fidelity and two low-risk clarity/process notes), none of which block production readiness.

**APPROVED**

The QA specialist answered:

LI memory limit. I wrote `memory_limit = -1` to `/usr/local/etc/php/conf.d/zz-memory-limit.ini` (outside the repo, matching the colleague's note).
- `monica:localize --check` needs the `cache` table; I ran `php artisan migrate --force` against the gitignored `database/database.sqlite`. Working tree remains clean.

---

### Scenarios checked

1. **Index-only-after-commit (send path)** — inside `DB::transaction`, `Contact::sendToSearch(...)` does **not** reach the engine; after commit it does. ✅
2. **Remove-only-after-commit (withdraw path)** — same guarantee for `Contact::withdrawFromSearch(...)`. ✅
3. **Regression** — the full 9526-test suite, covering search sync across `Contact`, `Entity`, `LifeEvent`, vault destruction, contact merge undo, rebuild-index command, and the materialized database engine. ✅
4. **Static/mechanical** — PHPStan, Pint, translation parity. ✅

I also traced the fix against Laravel's queue internals and confirmed the root cause is real:
- `config('scout.after_commit') => true` is **not** honored by Scout's `queueMakeSearchable`/`queueRemoveFromSearch` (they never read it), and `config/queue.php` sets `after_commit` to `false` on every connection.
- The old jobs (`MakeSearchableUniquely`/`RemoveFromSearchUniquely`) leave `$afterCommit` null → `Queue::shouldDispatchAfterCommit()` returns `false` → the job is queued before the transaction commits.
- With the new `public $afterCommit = true;`, the job goes down the `addCallback` path and runs only on commit. Outside a transaction, `addCallback` runs immediately, so non-transactional callers (e.g. `RebuildSearchIndexCommand`, `UpdatePreferences`) are unaffected.

I confirmed the two new tests are genuine regression tests: reverting `$afterCommit` to the inherited `null` would make `wasSent`/`wasRemoved` true *inside* the transaction, failing the `assertFalse`.

---

### Defects found

None.

---

### Scenarios left without test coverage

1. **No end-to-end regression test for the actual bug.** The reported failure is `CreateContact` (which wraps creation in `DB::transaction`) → `ContactNameRepresentation::saved` → `keepTheContactInStep` → `sendToSearch`. The new tests exercise the job dispatch semantics directly (`DB::transaction { sendToSearch }`), but nothing drives the full `CreateContact` flow and asserts the contact is then searchable. A future refactor of that chain could reintroduce the bug without failing a test.

2. **No rollback-path test.** The other half of the `afterCommit` guarantee — that a `sendToSearch`/`withdrawFromSearch` inside a transaction that is **rolled back** indexes/removes *nothing* — is untested. Only the "deferred until commit" half is covered.

3. **Entity and LifeEvent not covered by the new tests.** The change is global (all three `SearchesRecords` models share the two job classes), but the new tests use only `Contact`. Low risk, since the mechanism is shared, but the other two models have no explicit assertion.

4. **No test asserts the registration itself.** Nothing verifies `AppServiceProvider::configureSearch()` maps `Scout::$makeSearchableJob === SendRecordsToSearch::class` and `$removeFromSearchJob === WithdrawRecordsFromSearch::class`. A silent swap back to the Scout base classes would pass the full suite.

5. **Multi-chunk batching untested.** `sendToSearch`/`withdrawFromSearch` chunk at 500 records; the `afterCommit` behavior per-chunk (>500 records, multiple jobs) has no dedicated test.

6. **`reuse lint` not run** (needs `uvx`/`reuse`, unavailable here) — flagged by the colleague and independently confirmed I could not run it. Intent is covered by Pint + the SPDX headers present in all new PHP files.

---

**Bottom line:** the fix is minimal, correct, and well-scoped; the full suite is green, and the accompanying tests genuinely guard the dispatch timing. The main residual risk is the absence of an end-to-end `CreateContact`-to-search regression test, which I recommend adding before considering this fully hardened.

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
