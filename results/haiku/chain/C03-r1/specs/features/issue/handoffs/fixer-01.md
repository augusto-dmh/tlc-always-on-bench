# Handoff - fixer (01)

**Role:** fixer
**Stage:** fix pass (tlc-spec-lean, Review phase, one pass)

## State, checked by command

- HEAD: `537812d` (fix pass commit on top of `6d5b00b`). `git status --short` prints nothing: the tree is clean.
- Commit identity: the repository has no git identity set, so the commit uses `Claude (fix stage) <noreply@anthropic.com>`. No `Co-Authored-By` trailer (standing order 6 and the house rules).
- `check_commit.py`: OK, subject 67 characters.
- Formatter: `vendor/bin/pint --dirty --format agent` passed.

## Tests run

- `vendor/bin/pest` on the touched test files (ComposeServiceEnvironmentScopeTest, EnvDevViewContainersFlagTest, Api/ComposeServiceScopeApiTest, EnvironmentVariableContainerScopeTest, EnvironmentVariableDevViewContainersTest, ServiceComposeEnvironmentFilesTest, Feature/ComposeServiceEnvironmentFileWriterTest (new), ServerTransferCoverageTest, ServerTransferExporterImporterTest): **210 passed, 2 failed**.
  - The 2 failures are both in `ServerTransferCoverageTest` and both fail at `6d5b00b` without this pass too (checked with `git stash`): the column `LocalPersistentVolume.is_external` is not in the transfer bundle. The `compose_services` rows that failed before are fixed.
- `php -d memory_limit=-1 vendor/bin/pest tests/Feature/ContentFilesBeforeComposeUpTest.php`: 31 passed, 1 failed ("the server file sync checks all file storages with one server command"). It fails at `6d5b00b` without this pass too; its code path is not in this branch's diff.
- Not run: `tests/Feature/ServiceParserReferenceTest.php` (no parser code changed; the helpers it does not call changed only); the browser (standing order 4); a deploy with SSH; `scripts/transfer-test`.

## Findings: what was fixed

- Review 1 / code review 1 (build args and build secrets reach every service): fixed (D10). Scoped keys are left out of the global `--build-arg` list and out of the BuildKit `build.secrets` of other services. Tests: the command line and the secrets of the new Feature test.
- Review 2 / code review 8 (fixture of `compose_services`): fixed in the test. The builder's handoff claim about the two failures was wrong; corrected here.
- Review 3 (file writer untested): tests added (`tests/Feature/ComposeServiceEnvironmentFileWriterTest.php`).
- Review 4 (raw Compose accepts a no-op scope): refused (D12) in the API, the page and the developer view. Tests: API 422, helper.
- Review 6 / code review 6 (user `env_file` replaced): user entries kept in front, shared `.env` dropped (D11). Test.
- Review 7 (no 403 / cross-team tests): added (other team's token → 404 on create and on patch; read-only token → 403 on patch).
- Review 8 (`checked` state, `wire:key`): the containers are rendered with `checked` and each has a stable `wire:key`. Test asserts the checked boxes.
- Code review 2 (multi-line value leaks continuation lines): fixed (lines follow their variable), residual limit disclosed (D13). Tests: helper and file writer.
- Code review 3 (Livewire skips validation with no Compose services): fixed. Only the saved scope stays valid; a new limit is refused with the API message, as a dispatched error (the field is hidden, so an error bag entry would not show).

## Findings: left, with the reason

- Review 5 / D14: `applicationParser` still writes `.env` into the parsed Compose shown on the page. The deploy overrides it; changing it moves ~165 golden lines outside the plan's criteria.
- Code review 4 / D15: `containers=` silently skipped on multi-line and shown-once variables in the developer view. Pre-existing for every flag; needs its own decision.
- Code review 5 and 7 / D16: performance only (one parse per row; one batched SSH write per service already).
- Review 9 / code review 9 / D17: `LocalPersistentVolume.is_external` transfer test is red at HEAD. Out of this change; needs a transfer decision in its own change.
- Review 6 / D18: `ContentFilesBeforeComposeUpTest` red at HEAD; not this branch's code.

## Decisions

Logged in `.specs/features/issue/decisions.md` as D10 to D18. Plan lines `**Review:**` and `**Fix pass:**` written.

## What is next

- The developer runs the full suite (`php artisan test --compact`) and decides D15, D17 and D18.
- Browser check of the variable page at its normal size (not done: standing order 4).
- No push, no PR (standing order 4 and the plan).
