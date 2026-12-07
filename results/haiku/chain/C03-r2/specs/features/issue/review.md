# Review of the Compose environment scope (issue)

**Reviewer role:** verifier (fresh reader; did not build it)
**Reviewed:** commits `e84f979`..`7e6fee6` on `main` (base `2bc6e95`), tree clean at review time
**Scope read:** `request.md` sentence by sentence, `plan.md` criteria 1-35, the Interface section of `request.md`
**Browser:** not run. Standing order 4 (no running app in this run). Screen criteria 22-29 are checked by Livewire component tests and by reading the Blade view only. Nothing was looked at in a browser.
**Code:** not changed, not committed.

## Verdict

The mechanism is built and works as far as the tests and the code read. Every interface item in the request exists: the column, the model cast and normalisation, the four helpers, the API fields and 422 messages, the Livewire controls, the dev-view flag, the transfer keys. The per-service env files are written for applications (deployment job) and for one-click services (`Service::saveComposeConfigs`), and `env_file` points at them.

It is not ready to accept as it stands. Three behaviours need a decision by the developer (findings 1-3), two of them change what a user relies on, and several criteria have no test that would fail if the rule were wrong (findings 4-6).

## Tests run

| Command | Result |
| --- | --- |
| `vendor/bin/pest --compact` on `ComposeServiceEnvironmentScopeTest.php` (unit) | 10 passed |
| same, `Api/ComposeServiceEnvironmentScopeApiTest.php` | 7 passed |
| same, `ServiceComposeEnvironmentFilesTest.php` | 1 passed |
| same, `EnvironmentVariableComposeContainerScopeTest.php` | 9 passed |
| same, `EnvironmentVariableDevViewContainerScopeTest.php` | 5 passed |
| same, `ServerTransferExporterImporterTest.php` | 92 passed |
| same, `ServiceParserReferenceTest.php` | 401 passed (passes alone at the default memory limit; a multi-file run hit the 128 MB limit, which I did not chase) |
| same, `ServerTransferCoverageTest.php` | **2 failed**: `every column…`, `every exported value…`. Both also fail on the base commit (finding 7) |
| existing env-variable, dev-view, deployment and Compose tests (`EnvDevViewDirectiveTest`, `EnvironmentVariableDevView*`, `SharedVariableDevViewTest`, `EnvironmentVariableEditorTest`, `EnvironmentVariableBulk*`, `EnvironmentVariableCopyValueTest`, `LockedEnvironmentVariableUpdateTest`, `ContentFilesBeforeComposeUpTest`, `CloneApplicationEnvironmentVariablesTest`, `PreviewEnvironmentVariableProductionValuesTest`, `ApplicationDeploymentCustomBuildCommandTest`, `DockerComposeRawSeparationTest`, `DatabaseEnvironmentVariableComposeTest`) | 209 passed, **1 failed**: `ContentFilesBeforeComposeUpTest > the server file sync checks all file storages with one server command`. Also fails on the base commit in an isolated copy with its own autoloader (finding 7) |

Golden snapshot: every changed line in `tests/Fixtures/parser/expected/` is an `env_file` line (checked with grep; 0 other lines).

Base comparison: a copy of `2bc6e95` was made in `/tmp/base-review` with its own `vendor` (removed afterwards). A symlinked vendor loads the working tree's classes, so the first base run proved nothing. The isolated run is the valid one.

## Findings

### 1. Important: a one-click service loses the `env_file` entries the user declared

- **Evidence:** `bootstrap/helpers/parsers.php`, base `:3662-3669`: `serviceParser` kept the user's `env_file` and appended `.env`. The change replaces it with `[composeServiceEnvironmentFile(...)]` alone (`parsers.php` in `e84f979`/`f836ee1`). The golden diff shows it: `tests/Fixtures/parser/expected/reference-with-application-settings.yaml`, service `web`: `- custom.env` removed (also in `reference.yaml`, `reference-with-exact-*`, `reference-with-migrated-services.yaml`).
- **Why it matters:** a user's `env_file: custom.env` on a one-click service stops being loaded on the next save or deploy. The container loses variables it had. Nothing in the change file says so.
- **Plan and decisions do not cover it:** `plan.md` Assumptions says "Missing `env_file` entries declared by the user: still replaced as today", and decision 5 covers only the application job. For applications, base `ApplicationDeploymentJob` did replace the list, so that part is true. For services, base kept it, so "as today" is false here. Criterion 15 does say "exactly that change", so the spec as written produces this, but the consequence is not recorded anywhere.
- **Needed:** a developer decision. Either keep the user's entries (per-service file added to them), or accept the drop and say so in `.changes/limited-a-variable-to-the-compose.md`, possibly as `--breaking`. The builder's handoff names this same issue.

### 2. Important: a scope set on a production variable does not reach its preview copy

- **Evidence:** `app/Models/EnvironmentVariable.php` `booted()`: the `created` hook copies `compose_services` to the preview row once. There is no `updated` hook, so a later scope change on the production row leaves the preview row with the old scope. `ApplicationDeploymentJob::composeEnvironmentScopesForDeployment()` reads the preview rows for PR deployments.
- **Failure scenario:** a user creates `DB_PASSWORD` unscoped (the preview copy is unscoped too). They then limit it to `db` on production. A PR deployment still gives `DB_PASSWORD` to `web`, because the preview row has no scope. The user believes the variable is limited.
- **Plan:** criterion 10 requires the copy on create only, so the code matches the letter of the plan. The plan does not consider the later change, and the same copy-once behaviour already applies to `is_runtime`, `is_buildtime` and the others.
- **Needed:** a developer decision: propagate scope changes to the preview copy, or state in the Containers control and the change file that previews keep the scope of their own row.

### 3. Important: raw Compose resources show a scope that is not enforced

- **Evidence:** `ApplicationDeploymentJob.php:948` takes the raw branch, which adds no `env_file` and does not call `scope_compose_service_environment`, and `save_compose_service_environment_files` returns early at its raw check. Nothing in the UI or the API checks `is_raw_compose_deployment_enabled`: `composeServiceNamesForEnvironmentScope()` returns names for any `dockercompose` application, so `Show.php`'s `isComposeScopable()` and the `title="Only these containers get this variable: …"` span show for raw resources too.
- **Why it matters:** the plan's Out of scope says the scope "is stored and not enforced" for raw mode. The screen does not say so. The user sees "Only these containers get this variable" for a value that the raw path enforces by no mechanism at all. `${KEY}` interpolation in the user's own compose file would still put the value into the container that names it.
- **Needed:** a developer decision: hide or disable the Containers control and the API field for raw resources, or show a note that the scope does not apply there. Not fixed here (product call, and it touches the screen).

### 4. Important (tests): criteria 6, 7 and 8 for applications have no test that would fail if they broke

- The per-service writer `ApplicationDeploymentJob::save_compose_service_environment_files()` (private, `:2399-2437`) is not exercised by any test. The unit tests cover `composeEnvironmentLinesForService()` (the filter) and `scope_compose_service_environment()` (the `env_file` rewrite). A change that wrote the wrong file, skipped the configuration directory, skipped the empty file for a service with no lines, or looped over the wrong names would pass the suite.
- Criterion 8 (the `env_file` value) is covered by `scope_compose_service_environment()` in `tests/Unit/ComposeServiceEnvironmentScopeTest.php:76`. That one would fail.
- **Needed:** a test of the writer, asserting the `base64` payload per service in the workdir and the configuration directory, with an empty file for a service that has no line.

### 5. Missing tests for criteria the plan names

| Criterion | Gap |
| --- | --- |
| 10 preview copy keeps `compose_services` | no test; removing the line in the `created` hook would pass |
| 16 services `PATCH` and `/bulk` | only `POST` is tested (`ComposeServiceEnvironmentScopeApiTest.php:139`); the Service `PATCH` (`ServicesController.php:1587`) and bulk (`:1706`) branches are untested |
| 1 response carries `compose_services` | the `POST` test checks the stored value, not the response JSON |
| 26 `Not used by: …` and `No container gets this variable: …` | no test asserts either text; `grep` for both returns nothing in `tests/` |
| 22-29 screen | Livewire tests cover behaviour. The Blade view is only read; the `x-forms.checkbox` `value="…"` change (criterion 28) is asserted by `assertSee('value="db"')` |

The member, cross-team and session-switch tests for criterion 11 are present and meaningful: `EnvironmentVariableComposeContainerScopeTest.php:110`, `:121`, `:134`. The `:134` test would fail if the policy read the session team, since the member owns the other team.

### 6. Documentation gap (plan Readers)

- The plan's Readers table names "the OpenAPI schema of `EnvironmentVariable`". The request-body schemas for the env routes (`ApplicationsController.php:4271` and `:4431`, and the Services routes) do not list `compose_services`. The `OA` attributes were not changed in the diff.
- Nit: `ApplicationsController.php:4516` repeats `$returnedEnvs = collect();` (already at `:4506`).

### 7. Pre-existing failures, not caused by this change

- `ServerTransferCoverageTest`: `LocalPersistentVolume.is_external` is not in the bundle or `NOT_EXPORTED_COLUMNS`. `is_external` comes from migration `2026_11_19_130000`, which is in the base commit. The feature touches neither `ServerTransferCoverage.php` nor `LocalPersistentVolume.php`. Fails identically on base.
- `ContentFilesBeforeComposeUpTest > the server file sync checks all file storages with one server command` (expects 1 SSH call, gets 2). The code path `getFilesystemVolumesFromServer()` is untouched by the diff. Fails identically on base in the isolated copy.

## Criteria checked against their tests

| Criteria | Test that would fail if the rule were wrong |
| --- | --- |
| 1, 2, 3, 4, 5 (API) | `ComposeServiceEnvironmentScopeApiTest` lines 58-120, 139-162 |
| 6, 7 (writer) | **none** (finding 4) |
| 8 (env_file rewrite) | `ComposeServiceEnvironmentScopeTest.php:76` |
| 9 (PR suffix) | `ComposeServiceEnvironmentScopeTest.php:114` |
| 10 (preview copy) | **none** (finding 5) |
| 11 (team, cross-team) | `EnvironmentVariableComposeContainerScopeTest.php:110,121,134`; API `:123` |
| 12 (file name) | `ComposeServiceEnvironmentScopeTest.php:8` |
| 13 (transfer round trip) | `ServerTransferExporterImporterTest.php` new test |
| 14 (Service files) | `ServiceComposeEnvironmentFilesTest.php` (checks the content of each `mv`) |
| 15 (serviceParser) | golden snapshot (only `env_file` lines changed) |
| 16 (Service API) | `POST` only (finding 5) |
| 17 | `ComposeServiceEnvironmentScopeApiTest.php:139` |
| 18-21 (build args) | `ComposeServiceEnvironmentScopeTest.php:93,130` |
| 22-25 (screen) | `EnvironmentVariableComposeContainerScopeTest.php:44,52,64,79,89,99` |
| 26 (warnings) | **none** (finding 5) |
| 27, 28 (title, value) | `EnvironmentVariableComposeContainerScopeTest.php:48-49` |
| 29 (direct submit) | `EnvironmentVariableComposeContainerScopeTest.php:110,134` |
| 30-32 (dev view) | `EnvironmentVariableDevViewContainerScopeTest.php:40,53,64,74` |
| 33 (ignored on non-Compose) | `EnvironmentVariableDevViewContainerScopeTest.php:87` |
| 34 (docs, change file) | checked by reading: `docs/server-transfer-full-coverage.md` has the row; `.changes/limited-a-variable-to-the-compose.md` is `type: security`, past-tense summary |
| 35 (fixture) | `ServerTransferCoverageTest` `COVERAGE_SCOPED` record (the test fails for the pre-existing reason in finding 7 only) |

## Other things I checked and found right

- Line filter on multi-line values: each runtime assignment is one collection item, so a multi-line scoped value is filtered as a whole. I probed it; a scoped `SECRET` does not leak its body lines to other services.
- Build args: the `--build-arg 'KEY'` regex matches what `generateDockerBuildArgs()` produces. Scoped keys are removed from the global list before the build reads it (`scope_compose_service_environment` runs at `:960`, the build after it).
- `save_runtime_environment_variables()` writes the per-service files before its empty-environment branch, so an empty service still gets its file.
- The dev-view `containers=` parsing: no `containers=` on a key line clears the scope; a key without a directive keeps it (`All.php` `$found->fill($data['settings'])`).
- The `.specs/STATE.md` records AD-001 and AD-002 as the decisions say.
