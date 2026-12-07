# Handoff - fixer (session 01)

## Role
fixer

## Stage
Fix pass of tlc-spec-lean over `review.md` and `code-review.md`. No browser (standing order 4). No review run (standing order 5).

## State checked by command
- Commits: see `git log --oneline -1` after the fix commit; the pass is committed on `main`.
- Tests run (all green unless noted), with `php -d memory_limit=1G` for multi-file runs:
  - `tests/Unit/ComposeServiceEnvironmentScopeTest.php` (11), `tests/Feature/Api/ComposeServiceEnvironmentScopeApiTest.php` (12), `tests/Feature/EnvironmentVariableComposeContainerScopeTest.php` (12), `tests/Feature/EnvironmentVariableDevViewContainerScopeTest.php`, `tests/Feature/ServiceComposeEnvironmentFilesTest.php`, `tests/Feature/ComposeServiceBuildSecretScopeTest.php` (new, 1): all pass.
  - `tests/Unit/ServerTransfer/ServerTransferExporterImporterTest.php` (92): pass.
  - Existing env-variable, preview, clone, locked, bulk and deployment tests (16 files): 250 pass, 1 fails: `ContentFilesBeforeComposeUpTest > the server file sync checks all file storages with one server command`, which also fails on the base commit (review finding 7).
  - `tests/Feature/ServiceParserReferenceTest.php` (401): pass after `UPDATE_PARSER_SNAPSHOTS=1`. Golden diff: only `- custom.env` lines restored on the one-click services; no other line changed.
  - `vendor/bin/pint --dirty --format agent`: applied.

## What was fixed
- Review 1 / code review 5: `serviceParser` keeps the user's `env_file` entries and drops only `.env` (decision 16).
- Review 2 / code review 2: a changed scope on a production variable is copied to its preview rows (`EnvironmentVariable` `saved` hook), with a test.
- Review 3 / code review 1: raw Compose apps refuse a scope (`composeServiceNamesForEnvironmentScope`, `composeServiceScopeValidationError`), and the scope badge, warnings and controls are hidden for them (`Show::isRawComposeResource`). Tests in the API and Livewire files.
- Review 4: writer test of `save_compose_service_environment_files` (unit, reflection with a stubbed remote command).
- Review 5: tests for the preview copy, Service PATCH and bulk, the POST response, the two warning texts.
- Code review 3: bulk shape validated for every item before the first save, in both controllers, with a test.
- Code review 4: scoped build secrets are offered to that service's build only (`add_build_secrets_to_compose`), with a test. The old test that locked the gap is kept and still passes: it covers the build args path.
- Review 6: `compose_services` added to the OpenAPI request bodies of the env routes and to the `EnvironmentVariable` schema. The duplicate `$returnedEnvs = collect();` is gone (it was the bulk path edit).
- Code review 6: the static cache keeps only the last compose content parsed.
- Review criterion 1: the create response returns `compose_services` next to `uuid`.

## Not done, and why
- Review 7 (`ServerTransferCoverageTest` 2 failures, `ContentFilesBeforeComposeUpTest` 1 failure): pre-existing on the base commit, outside this change.
- Review 5, screen criteria 22-29: the Blade view is covered by Livewire tests only; no browser run (standing order 4).
- Review 5, criterion 16 `/bulk` on the Application route: covered by the existing bulk test and the new Service bulk test.
- Developer decisions taken without the developer (decisions 13-17 in `decisions.md`) should be read after the run.
- Full suite not run (standing order 3).

## Residual risks (unchanged from the plan)
- `${KEY}` interpolation inside a service's `environment:` still reads the shared `.env`.
- Application compose: user-declared `env_file` entries are still replaced (decision 5).
- Raw Compose: a scope saved before the raw flag was turned on is kept in the database but not enforced or shown.

## What is next
Nothing in this run. The user runs `php artisan test --compact` in full and reads decisions 13-17.
