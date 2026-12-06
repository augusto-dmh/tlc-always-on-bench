# Handoff - planner

## State checked by command

- `git rev-parse --short HEAD`: `b17ac6f`
- Branch: `main`
- Working tree: clean (no tracked files changed). `git status --short` is empty.
- `.specs/features/issue/plan.md` and the handoff file are git-ignored, as the ephemeral-files rule expects.
- `python3 .claude/skills/tlc-spec-lean/scripts/validate_plan.py issue`: 0 errors, 0 warnings.

## What I did

The Plan phase for `.specs/features/issue/request.md`. Wrote `.specs/features/issue/plan.md`, which
validates clean. No code was changed, so nothing was committed.

The fix is fully specified by the request, so there was no product decision to ask and no
`.specs/features/issue/decisions.md` was created. The approval line reads
`**Approved**: unattended run - no developer available`, per the standing orders.

## What is next

The Build phase (`build.md`): one slice (S1), which is:

1. `app/Jobs/SendRecordsToSearch.php` - extends `Laravel\Scout\Jobs\MakeSearchableUniquely`, declares `public bool $afterCommit = true;`.
2. `app/Jobs/WithdrawRecordsFromSearch.php` - extends `Laravel\Scout\Jobs\RemoveFromSearchUniquely`, declares `public bool $afterCommit = true;`.
3. `app/Providers/AppServiceProvider.php` - in `configureSearch()`, replace
   `Scout::makeSearchableUsing(MakeSearchableUniquely::class)` with
   `Scout::makeSearchableUsing(SendRecordsToSearch::class)` and
   `Scout::removeFromSearchUsing(RemoveFromSearchUniquely::class)` with
   `Scout::removeFromSearchUsing(WithdrawRecordsFromSearch::class)`, dropping the two vendor
   `use` imports and adding the two job imports.
4. Tests: a unit test per job asserting the parent class and the `afterCommit` flag; an
   `AppServiceProviderTest` case asserting `Scout::$makeSearchableJob` and
   `Scout::$removeFromSearchJob`; a test turning `scout.queue` on and asserting `sendToSearch()` /
   `withdrawFromSearch()` dispatch the new job classes.

The two job classes share the SPDX licence header and `declare(strict_types=1);` used by every
file in `app/`. `MakeSearchableUniquely` extends `MakeSearchable` which uses
`Illuminate\Bus\Queueable`, so the inherited `afterCommit` property is untyped (`public
$afterCommit;`); declaring `public bool $afterCommit = true;` in the subclass is compatible.

## What was not done

- No code, no commit (plan phase is read-only).
- No tests were run: nothing in the app changed, so there is nothing to run yet. The build phase
  runs the tests.
- No card, ticket, pull request, push, deploy or browser (this repository has none in this run).
- The repair of already-missing contacts is not new work: `php artisan monica:rebuild-search-index`
  already exists (`app/Console/Commands/RebuildSearchIndexCommand.php`); it is listed as out of
  scope.
