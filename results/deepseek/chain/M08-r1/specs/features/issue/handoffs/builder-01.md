# Handoff - builder

## State checked by command

- `git rev-parse --short HEAD`: `0ed2885`
- Branch: `main`
- Working tree: clean. `git status --short` is empty.
- Commit: `fix(contacts): sync search after commit (S1, criteria 1-5)` (6 files, 145 insertions, 4 deletions).
- `python3 .claude/skills/tlc-spec-lean/scripts/check_commit.py --message "fix(contacts): sync search after commit (S1, criteria 1-5)"`: OK.

## What I did

Built the single slice (S1) of `.specs/features/issue/plan.md`, end to end, and committed it.

- `app/Jobs/SendRecordsToSearch.php` - extends `Laravel\Scout\Jobs\MakeSearchableUniquely`, sets `afterCommit` to `true`.
- `app/Jobs/WithdrawRecordsFromSearch.php` - extends `Laravel\Scout\Jobs\RemoveFromSearchUniquely`, sets `afterCommit` to `true`.
- `app/Providers/AppServiceProvider.php` - `configureSearch()` now registers the two new jobs through
  `Scout::makeSearchableUsing()` and `Scout::removeFromSearchUsing()`, replacing the direct use of the two
  vendor unique jobs. The two vendor `use` imports were dropped and the two job imports added.
- `tests/Unit/Jobs/SendRecordsToSearchTest.php` and `tests/Unit/Jobs/WithdrawRecordsFromSearchTest.php` -
  assert the parent class and the `afterCommit` flag (criteria 1 and 2).
- `tests/Unit/Providers/AppServiceProviderTest.php` - three new tests: the registration of the two jobs
  through `Scout` (criterion 3), and that `Contact::sendToSearch()` / `Contact::withdrawFromSearch()` with
  `scout.queue` on push `SendRecordsToSearch` / `WithdrawRecordsFromSearch` and never the vendor jobs
  (criterion 4).

### Decision taken (not a product decision, logged for the reviewer)

The planner's handoff said the subclasses would declare `public bool $afterCommit = true;`. PHP rejects a
typed override of the untyped `$afterCommit` the `Queueable` trait declares (`Type ... must be omitted to
match the parent definition`). The jobs declare `public $afterCommit = true;` untyped instead, which is the
only form PHP accepts and matches the trait's own untyped declaration.

## Tests

- `php artisan test tests/Unit/Jobs/SendRecordsToSearchTest.php tests/Unit/Jobs/WithdrawRecordsFromSearchTest.php tests/Unit/Providers/AppServiceProviderTest.php`: passed, 26 tests, 53 assertions.
- `vendor/bin/pint --dirty --format agent`: passed, no changes.
- `vendor/bin/phpstan analyse --no-progress --memory-limit=1G app/Jobs/SendRecordsToSearch.php app/Jobs/WithdrawRecordsFromSearch.php app/Providers/AppServiceProvider.php`: 0 errors.

Per the standing orders (rule 3), only the tests of the touched files and the formatter ran before the
commit. PHPStan on the changed files was run as extra insurance against a red CI and passed.

## What is next

The Review phase (`review.md`): a fresh sub-agent reviews the request, the plan and the commit. No code
change is expected from the builder.

## What was not done

- No changelog entry. This is a user-facing bug fix (contacts created through the API or the web form missing
  from the global search), so `changelog/` needs an entry under the `changelog` skill. It was left out of this
  build stage because a changelog entry's title, area and body become translation keys in all ~33 locales, and
  the `translations` skill requires every translation to be written by subagents launched with `model: sonnet`.
  That is a separate workflow from building the slices and belongs with the PR wrap-up (the `changelog` skill
  says to write the entry before the pull request is opened).
- No full test suite run (`composer test:parallel`), no `monica:localize --check`, no `reuse lint`. The standing
  orders (rule 3) narrow the pre-commit gate to the touched tests plus the formatter.
- No card, no ticket, no pull request, no push, no deploy, no browser: this repository has no ticket system and
  no running app in this run (standing orders rule 4).
- The repair of contacts already missing from the index is not new work: `php artisan monica:rebuild-search-index`
  already exists and is listed as out of scope in the plan.
