# Handoff - builder (session 01)

## Role
builder

## Stage
Build phase of tlc-spec-lean for `.specs/features/issue/request.md`, slices S1-S6 of `plan.md`. No review was run (standing order 5 leaves it to the next stage).

## State checked by command
- HEAD: `7e6fee6`; six commits on top of `2bc6e95 Starting point`. `git status`: clean for tracked files (`.specs/` is excluded locally).
- Commits, in order:
  - `e84f979` feat(env): limit a variable to Compose services - S1, criteria 1-13 (migration, model, helpers, env API for applications and services, deployment job, transfer export/import)
  - `f836ee1` feat(compose): one-click service env files - S2, criteria 14-17 (`Service::saveComposeConfigs`, `serviceParser`, parser golden snapshots, change to the coverage fixture)
  - `699e459` test(compose): build arguments with build secrets on - S3, criteria 18-21. The scoping code itself was written with the job in S1 (`e84f979`); this commit adds the missing branch test.
  - `c8fef85` feat(env): editor Containers control - S4, criteria 22-29
  - `95cea4e` feat(env): developer view `containers=` flag - S5, criteria 30-33
  - `7e6fee6` docs(env): transfer coverage doc and `.changes/limited-a-variable-to-the-compose.md` (security) - S6, criteria 34-35
- Tests run, all green unless noted:
  - New: `tests/Feature/Api/ComposeServiceEnvironmentScopeApiTest.php` (7), `tests/Unit/ComposeServiceEnvironmentScopeTest.php` (10), `tests/Feature/ServiceComposeEnvironmentFilesTest.php` (1), `tests/Feature/EnvironmentVariableComposeContainerScopeTest.php` (9), `tests/Feature/EnvironmentVariableDevViewContainerScopeTest.php` (5). Together 32 passed in one run.
  - Touched existing: `ServerTransferExporterImporterTest` (92 passed, with the new round-trip test), `EnvironmentVariableBulkCommentApiTest`, `EnvironmentVariableUpdateApiTest`, `EnvironmentVariableEditorTest`, `EnvironmentVariableCopyValueTest`, `LockedEnvironmentVariableUpdateTest`, `EnvironmentVariableBulkAvailabilityTest`, the three `EnvironmentVariableDevView*` tests, `SharedVariableDevViewTest`, `tests/Unit/EnvDevViewDirectiveTest.php`, `ApiTokenLivewireAuthorizationTest`, `IntegrationTokenPolicyResourceTeamTest`, the three `saveComposeConfigs` tests (36 passed).
  - `tests/Feature/ServiceParserReferenceTest.php`: passes (exit 0) after `UPDATE_PARSER_SNAPSHOTS=1`. Diff checked: every changed line is an `env_file` entry (`.env` or `custom.env` out, `.coolify.<name>.env` in). The diff file is `storage/framework/testing/parser-snapshot-diff.diff`.
  - Formatter: `vendor/bin/pint --dirty` run on every changed PHP file.
- Known failing, not caused by this change: `tests/Unit/ServerTransfer/ServerTransferCoverageTest.php`, 2 tests (`every column...`, `every exported value...`). Both fail only on `App\Models\LocalPersistentVolume.is_external`. Checked against base code (the same failure appears with this change's code stashed). This change's own `compose_services` checks pass.

## Not done, and why
- No browser check: standing order 4 (no running app in this run). The screens were covered by Livewire component tests only, and nothing was looked at in Chrome.
- No `scripts/transfer-test/` end-to-end run: no two dev instances in this run.
- No real Docker Compose run: the `env_file` behaviour of `docker compose` was not reproduced; it rests on the code and the plan's assumption.
- Full suite not run (standing order 3: touched files only). The user's own `php artisan test --compact` run is still needed.
- Review: not started (standing order 5, the next stage).
- Plan line `**Review:**` left as `not yet sent`, `**Fix pass:**` left as `not yet made`. Nothing was written to `request.md`.

## Decisions and deviations to note
- Git identity: this environment had no `user.name` or `user.email`. Commits were made with `git -c user.name="Claude" -c user.email="noreply@anthropic.com"` for each commit; no config was changed. No `Co-Authored-By` trailer.
- `serviceParser` replaces a user-declared `env_file` on a one-click service. Before this change it kept the user's entries and added `.env`. Criterion 15 requires `['.coolify.<name>.env']` alone, so a `custom.env` entry in a service is no longer loaded. The reference fixture shows it (`reference-with-application-settings.yaml`, service `web`). This is a behaviour change for existing one-click services that declare `env_file`; the plan logged the replacement for applications (decision 5) but not for this serviceParser case. Worth a look before release.
- Bulk API: a scope error is checked for every item before any item is saved, and the 422 key is `data.<index>.compose_services`, the flat key the Laravel validator produces for bulk items.
- Build args: when a variable is scoped, its key is taken off the command-line `--build-arg` list (so it reaches only the service it names), and added as a bare `KEY` to the `build.args` of each named service. For a `build.args` written as a map, `KEY` is added with a null value, not as a list item. This is a judgement call I made; the plan gives only the list form.
- `containers=` is parsed only when the resource is Compose; elsewhere the flag is ignored (plan assumption, decision 7).
- `composeServiceNamesForEnvironmentScope` memoises the parsed names per content hash, because the variable list renders one component per row.
- Residual risks, unchanged from the plan: `${KEY}` interpolation inside a service's `environment:` still reads the shared `.env`; user-declared `env_file` in applications is still replaced.

## What is next
Review (tlc-spec-lean review stage, a fresh sub-agent), then the fix pass. Before a release: run `php artisan test --compact` in full, the transfer end-to-end scripts if the dev instances are available, and a browser check of the Containers control.
