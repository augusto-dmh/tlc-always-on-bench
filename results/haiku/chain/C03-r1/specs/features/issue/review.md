# Review of "Limit a Compose environment variable to chosen containers"

**Reviewer role:** verifier (fresh reader; did not build this)
**Base:** `314b3b6` · **Reviewed HEAD:** `6d5b00b` · tree clean at review start
**Scope read:** request.md (the issue and its "Interface the change must expose"), plan.md (S1-S5, D-decisions in decisions.md), the six build commits, the 31 changed files.
**No code changed, nothing committed.** Only this file and `handoffs/verifier-01.md` were written.

## Verdict

**Not accepted as it stands.** The runtime part works as the plan describes and its helpers and API are well covered. But the request's stated goal, that a credential meant for one container is not readable by the others, is not met for **build-time** variables, the builder's own open point (D9) is confirmed and is wider than the builder described, and one test that the builder reported as pre-existing is in fact failing because of this change.

## Verdict by spec item

| Item | Status | Evidence |
| --- | --- | --- |
| S1.1-6 API create/patch/bulk/validation | Met | `ComposeServiceScopeApiTest` (create, unknown name, non-Compose, patch keep/null, bulk one-bad-item, bulk store) all pass |
| S1.7 per-service `.coolify.<name>.env` content | **Not tested** | `save_compose_service_environment_files()` (ApplicationDeploymentJob.php ~2401) has no test; see finding 3 |
| S1.8 full `.env` still written | Met by reading | `save_runtime_environment_variables()` still writes `.env` after the new call; not tested |
| S1.9 build args on command line | Met literally, **goal not met** | see finding 1 |
| S1.10 preview suffix `-pr-7` | Met | `ComposeServiceEnvironmentScopeTest` "removes the preview suffix..." passes |
| S1.11 preview copy keeps scope | Met | `ComposeServiceScopeApiTest` "a production variable limited ... preview copy" passes |
| S1.12 unscoped vars in every file | Not tested | the helper test covers the filter; no test runs the file writer for a real deploy |
| S1.13 name helper and service names | Met | `ComposeServiceEnvironmentScopeTest` naming / list / `[]` tests pass |
| S1.14 snapshot shows redeploy | Met | `ApplicationConfigurationSnapshotTest` new case passes |
| S2.1-2 Service API and 422s | Met | `ComposeServiceScopeApiTest` Service block passes |
| S2.3 Service files written | Met | `ServiceComposeEnvironmentFilesTest` passes |
| S2.4 `env_file` order | Met by reading (`serviceParser`, parsers.php:3662) | no explicit assertion on the kept user `env_file` in front; not checked |
| S2.5 golden diff only `env_file` lines | Met | `git diff -U0 314b3b6 HEAD -- tests/Fixtures/parser/expected/` shows 165 `-- .env` and 165 `.coolify.<name>.env` lines, nothing else |
| S2.6 no `env_file: .env` left on services | Partly | applicationParser still pushes `.env` (finding 5); the deployed Application file is overridden by the job |
| S3.1-10 variable page | Met (tested in Livewire) | `EnvironmentVariableContainerScopeTest` 9 tests pass; the checked state of the boxes is not asserted (finding 8). Not looked at in a browser (standing order 4) |
| S4.1-5 developer view | Met | `EnvironmentVariableDevViewContainersTest` 6 tests and `EnvDevViewContainersFlagTest` 7 tests pass; the `error` dispatch text is asserted |
| S5.1 bulk all-or-nothing | Met | `ComposeServiceScopeApiTest` "bulk save with one unknown service changes no variable" passes |
| S5.2 transfer round trip | Met | `ServerTransferExporterImporterTest` passes |
| S5.3 coverage of `compose_services` | Met for "has a decision"; **value check fails** | finding 2 |
| S5.4 docs row | Met | `docs/server-transfer-full-coverage.md` lines 105 and 139 |
| S5.5 change files | Met | `.changes/added-the-choice-of-compose-services.md`, `.changes/fixed-compose-containers-receiving-every-environment.md` |

## Findings

### 1. Build-time variables still reach every service's build (important)

The request says each container should only get the variables meant for it. The change scopes only the runtime env. Build-time values go to every service's build on both paths:

- **Default path (`use_build_secrets` false, the common one).** `generate_build_env_variables()` turns every `env_args` key into `--build-arg KEY` (ApplicationDeploymentJob.php ~6018, `generateDockerBuildArgs()` in bootstrap/helpers/docker.php:2192). That list is appended to the one `docker compose ... build --pull` command (~1202-1204). The new per-service `build.args` entry (`withScopedBuildArgs`, ~1119) is added on top, so the CLI flag still gives the value to every build. Compose's own treatment of a CLI `--build-arg` for services that did not list it was not verified: there is no docker in this environment. The builder's D9 flags this same point.
- **BuildKit secrets path (`use_build_secrets` true).** `add_build_secrets_to_compose()` (~6625-6660) adds every `env_args` key to `build.secrets` of **every** service that has a `build` section. The scope is not read there at all.

The unit test at tests/Unit/ComposeServiceEnvironmentScopeTest.php:116 passes `build_args` containing `--build-arg NPM_TOKEN` as a fixture, so it checks only the YAML of `build.args`, not what the command line carries. The literal criterion S1.9 holds; its intent does not.

Failure scenario: `NPM_TOKEN` scoped to `app` with the default settings. The `db` build receives `--build-arg NPM_TOKEN`; a `db` Dockerfile that declares `ARG NPM_TOKEN` sees the value in its build and in `docker history`.

Decision needed (a product or design choice, so not fixed here): drop scoped keys from the global `--build-arg` list and from `add_build_secrets_to_compose`'s global loop, and add them per service only. Or log it as a known limit in the change file. I recommend the first.

### 2. A test is failing that the builder reported as pre-existing (important)

`vendor/bin/pest tests/Unit/ServerTransfer/ServerTransferCoverageTest.php` → 2 failed:

- "every column of a transferred model is in the bundle or has a reason": `LocalPersistentVolume.is_external`. Not touched by this change; pre-existing is plausible (not re-verified on the baseline).
- **"every exported value arrives unchanged on the target": 12 failing rows for `EnvironmentVariable.compose_services`**, e.g. `EnvironmentVariable … .compose_services: {"fuzz":"compose_services"} => ["compose_services"]`, plus the `is_external` row.

The builder's handoff says both failures are "about `LocalPersistentVolume.is_external`" and "fail the same way on the baseline". The compose_services rows are new and come from this change. Cause: the fixture (`tests/Unit/ServerTransfer/ServerTransferCoverageTest.php` ~line 244-270, `ServerTransferFuzzer::fill`) puts an object into the `compose_services` JSON column, and the new model/importer normalization turns it into a list. Real data is always a list, so this is a fixture artefact, but the test is red and the handoff misstates it. Fix in the test (give `EnvironmentVariable` a list value in `$values`, or exclude the column with a reason); not a product change.

### 3. The app deploy's file writer is untested (medium)

`save_compose_service_environment_files()` (ApplicationDeploymentJob.php ~2401-2435) is the only code that writes `.coolify.<name>.env` for an Application. No test calls it; the unit tests call `scope_compose_service_environment()` (env_file names) and the pure helpers. A wrong line-to-file mapping, or a missing per-service write, would pass every current test. The builder says the same in "Not done". A test with `Process::fake()` (the pattern `ContentFilesBeforeComposeUpTest` uses) would cover S1.7, S1.8 and S1.12 without SSH.

### 4. Raw Compose applications accept a scope that does nothing (medium)

`composeServiceNamesForEnvironmentScope()` (bootstrap/helpers/shared.php) checks only `build_pack === 'dockercompose'`, not `is_raw_compose_deployment_enabled`. So for a raw Compose app the API accepts `compose_services`, the Livewire page offers "Containers", and the developer view writes `containers=`, but `scope_compose_service_environment` is not applied there (D2). The user gets a silent no-op. The plan says raw is out of scope for enforcement but says nothing about refusing or hiding the scope. Decision for the user: refuse with a 422 and a message, hide the control, or document it.

### 5. applicationParser still writes `env_file: .env` (low)

`bootstrap/helpers/parsers.php:2332` still pushes `.env`. The plan's Problem section names `applicationParser` as an injection point, but its criteria (S1, S2) name only the deploy job and `serviceParser`. The deployed Application file is correct (the job overwrites `env_file`); the parsed compose shown in the UI still says `.env`. The builder logged the same in "Not done". Accept and note, or change the parser.

### 6. ContentFilesBeforeComposeUpTest fails (low, unverified)

`tests/Feature/ContentFilesBeforeComposeUpTest.php:614` "the server file sync checks all file storages with one server command": 2 SSH calls where 1 is expected. It fails every run. The code it exercises, `getFilesystemVolumesFromServer()` (bootstrap/helpers/services.php:295), is not in this diff (`git diff 314b3b6 HEAD | grep` finds nothing). So it is most likely pre-existing or environmental, but the baseline was not run here and the builder did not run this file.

### 7. No authorization regression test for the new field (low)

The new `compose_services` writes go through existing routes. The lookup is team-scoped (`Application::ownedByCurrentTeamAPI($teamId)` in `update_env_by_uuid`, ApplicationsController ~4318), so I did not find a hole. But AGENTS.md asks for cross-team and missing-ability tests on protected changes, and `ComposeServiceScopeApiTest` has none for `403` or another team's token.

### 8. Test gaps in the page and the list (nit)

- S3.2 "only `db` checked" is not asserted: `EnvironmentVariableContainerScopeTest` checks `compose_services` state and `value="…"` text, not `checked`.
- The container checkboxes in `show.blade.php` (the `@foreach` over `composeServiceNames`) have no `wire:key`; AGENTS.md asks for stable keys in loops. The names are stable, so this is a convention gap, not a bug.
- `Show::containerScopeIsValid` allows a saved scope to stay while the Compose file has no services and the box is hidden, so the user cannot clear it from the page. Edge case; not in the plan.

## What I ran

| Command | Result |
| --- | --- |
| `vendor/bin/pest` on the nine new and changed test files (Unit ComposeServiceEnvironmentScope, EnvDevViewContainersFlag, Feature Api/ComposeServiceScopeApi, ServiceComposeEnvironmentFiles, EnvironmentVariableContainerScope, EnvironmentVariableDevViewContainers, ServerTransferExporterImporter, ApplicationConfigurationSnapshot, ServerTransferCoverage) | 237 passed, 2 failed (both in ServerTransferCoverage; finding 2) |
| `php -d memory_limit=-1 vendor/bin/pest` on the existing related files (EnvDevViewDirectiveTest, FormatEnvValueForDevViewTest, ComposeServiceNameHelpersTest, ServiceParserReferenceTest, ServiceComposeStdinWriteTest, ServiceParserServicesSectionTest, CoolifyDefaultEnvironmentVariablesTest, ContentFilesBeforeComposeUpTest, ApplicationDeploymentControlVarFilteringTest, ApplicationConfigurationSnapshotTest) | 664 passed, 1 failed (`ContentFilesBeforeComposeUpTest`, finding 6) |
| Re-run of that one test alone | still fails |
| `git diff -U0` of `tests/Fixtures/parser/expected/` | only `env_file` lines changed |
| `git log 314b3b6..HEAD` trailers | no `Co-Authored-By` |

Without `memory_limit=-1` the parser golden test runs out of memory (128 MB), so the builder's `memory_limit=-1` note is needed. Not run: browser checks (standing order 4); a deploy with SSH (no docker, no server); `scripts/transfer-test`.

Note on the memory limit: the default `php` run of `ServiceParserReferenceTest` dies with `Allowed memory size … exhausted` (the templates loop), which is a test-environment issue, not this change, but it blocks the golden test without the flag.

## What the fix pass should do

1. Decide finding 1 (build args and build secrets) and apply it, with a test that asserts the command line and the `build.secrets` list carry no scoped key for another service.
2. Fix the fixture for finding 2 (test-only) and correct the handoff's claim.
3. Add a test for `save_compose_service_environment_files` (finding 3).
4. Decide finding 4 (refuse or hide for raw Compose) with the user.
5. Add the 403 and cross-team tests (finding 7) and the `checked`/`wire:key` items (finding 8) if the fix pass has time.
6. Run the ContentFilesBeforeComposeUpTest on the baseline to settle finding 6.
