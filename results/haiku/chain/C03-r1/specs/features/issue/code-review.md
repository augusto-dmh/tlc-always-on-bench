# Code review: scope environment variables to Compose services

Reviewer role. Range: `314b3b6..6d5b00b` (commits `bae7d61` to `6d5b00b`, 31 files). Read-only: no source changed, no commit.
Method: read the diff of the job, the helpers, the model, the API controllers, the Livewire components and the transfer code; traced the compose build path and the env file writers to their call sites; ran the new tests.

## Findings

### 1. Important: a build-time variable limited to one service still reaches every service's image build

- File: `app/Jobs/ApplicationDeploymentJob.php:1164-1169` and `:1202-1204` (global build args), `:5996-6018` (population), `bootstrap/helpers/docker.php:2192-2206` (`generateDockerBuildArgs`), `:1102-1131` (the new `withScopedBuildArgs`).
- Evidence: `build_args` holds `--build-arg KEY` for every build-time variable of the deployment, with no scope applied (`generateDockerBuildArgs` maps all `$variables`). The compose build command appends that whole list to `docker compose ... build` (line 1204) or injects it after `build` (line 1169). Those are global flags: Compose applies them to every service it builds. `withScopedBuildArgs` only adds per-service `build.args` entries; it never removes a key from the global list, so the scope does not restrict the build.
- Failure scenario: a build-time variable `NPM_TOKEN` is limited to `web` (`compose_services = ["web"]`). `web` and `worker` both have a `build:` section and both Dockerfiles declare `ARG NPM_TOKEN`. The deployment runs `docker compose build --build-arg NPM_TOKEN ...`; `worker`'s image gets the value in its build args and image history. This is the leak the issue asks to close.
- Not checked: the `use_build_secrets` path (`generate_build_secrets($variables)` at `:5993`) also uses all build-time variables; I did not trace whether BuildKit secrets are per service.
- Fix suggestion: when the scope is set, build the global `--build-arg` list per service (or drop scoped keys from the global list and keep only the per-service `build.args` entries added by `withScopedBuildArgs`), and add a regression test that a scoped build argument is absent from the global build command.

### 2. Important: a multi-line scoped value leaks its continuation lines into every other service's env file

- File: `bootstrap/helpers/shared.php:1490-1497` (`composeEnvironmentLinesForService`), with the lines produced at `app/Jobs/ApplicationDeploymentJob.php:2329-2349` (`runtimeEnvironmentAssignment`) and `app/Models/Service.php:1733-1736` (`composeEnvironmentFileLine`).
- Evidence: the filter works per line: `$key = explode('=', $line, 2)[0]`, then keep the line when the key has no scope or the service is in the scope. A value with a newline is written as several lines: the non-exact path writes the raw value (`:2332`), and `escapeComposeEnvFileValue` keeps newlines inside the quotes (`bootstrap/helpers/docker.php:2126-2135`). A continuation line of the value has no `KEY=` in front, so its "key" is the text of that line. It is not in `$scopes`, so it is kept for every service.
- Failure scenario: `SIGNING_KEY` (a multi-line PEM) is limited to `api`. The line `SIGNING_KEY="-----BEGIN ...` is removed from `worker`'s file, but `MIIEow...`, `...`, `-----END ...`" stay in it. `worker` receives the body of a key it is not allowed to have, and its env file is malformed.
- Fix suggestion: group the lines by variable (scope the value, not the line): build the per-service list from the variables, not from the already-joined lines, or treat a line without a `KEY=` prefix as belonging to the previous line's key. Add a test with a multi-line scoped value in the job and in `Service::saveComposeServiceEnvironmentFiles`.

### 3. Low: the Livewire scope check is skipped when the Compose file has no services, unlike the API

- File: `app/Livewire/Project/Shared/EnvironmentVariable/Show.php:479-483` (`containerScopeIsValid`).
- Evidence: the early return `$services === []` runs before the "Select at least one container" check and before name validation. With no Compose services, an unchecked list is saved as `null` (every container) with no error, and any name is accepted and stored. The API refuses the same request with 422 (`composeServiceScopeErrorMessage`, `ApplicationsController`/`ServicesController`).
- Failure scenario: a user with no loaded Compose file unchecks every container and saves; the variable silently goes to all services. Or the user sends `compose_services = ["anything"]` and it is stored.
- Fix suggestion: when `$services === []` and the variable is not shared, return the same error for an empty selection and keep the name check on the saved list (the spec's API message fits the Livewire path too).

### 4. Low: `containers=` is silently not saved for multi-line and shown-once variables in the developer view

- File: `app/Livewire/Project/Shared/EnvironmentVariable/All.php:1421-1424` (`updateOrCreateVariables`: `if (! $found->is_shown_once && ! $found->is_multiline ...)`).
- Evidence: an existing multi-line or shown-once variable is skipped, so `$found->fill($data['settings'])` never runs and its `containers=` change is dropped without an error. The other flags have the same gap, so it predates this change, but the new flag is the one a user is most likely to set here.
- Fix suggestion: at least report the skipped flag change (for example through the existing error dispatch) or document it in the view's help text.

### 5. Low (performance): the Compose YAML is parsed for every variable row

- File: `app/Livewire/Project/Shared/EnvironmentVariable/Show.php` (`#[Computed] composeServiceNames`, which calls `composeServiceNamesForEnvironmentScope`, `bootstrap/helpers/shared.php`, which calls `parseDockerComposeYaml`), used in `resources/views/livewire/project/shared/environment-variable/show.blade.php:274`.
- Evidence: each `Show` component parses the resource's Compose file when it renders, so a page with N variables parses it N times per render. `$this->env->resourceable` is also loaded per row.
- Fix suggestion: pass the service names from `All` (which parses once) or cache them per resource id for the request.

### 6. Nit (pre-existing, consistency): Application Compose files replace the user's own `env_file` entries

- File: `app/Jobs/ApplicationDeploymentJob.php:1045-1047` (`$service['env_file'] = [composeServiceEnvironmentFile(...)]`).
- Evidence: the previous code replaced it with `['.env']`, so this is not a regression. The service parser (`bootstrap/helpers/parsers.php`, the `env_file` push) keeps the user's entries in front, so the two paths now differ. The issue expects variables from a service's own `env_file` to stay available.
- Fix suggestion: keep the user's `env_file` entries in front, as the service parser does, and add a test.

### 7. Nit: one SSH write per service

- File: `app/Models/Service.php:1713-1724` and `app/Jobs/ApplicationDeploymentJob.php:2407-2440`.
- Evidence: each service's env file is a separate `instant_remote_write_file` / `execute_remote_command`. This is correct but slow for a large Compose file. A single command or one batched write would be enough.

## Checked and fine

- Migration `2026_12_06_234741`: nullable JSON, `down()` drops it.
- Model `normalizeComposeServices`: applied on save; preview copies inherit `compose_services` (`app/Models/EnvironmentVariable.php:188`).
- API `PATCH` without the field keeps the scope; `null` clears it; bulk validation runs for every item before the first write (`ApplicationsController::create_bulk_envs`, `ServicesController::create_bulk_envs`).
- Server transfer: export carries `compose_services`; import normalizes it and does not copy a raw service ID.
- Checkbox `value="..."` quoting (`resources/views/components/forms/checkbox.blade.php`).
- The `title=` attribute is the last attribute in the variable span (`show.blade.php`), as the spec requires.

## Tests run (read-only, this session)

- `vendor/bin/pest` on `tests/Unit/ComposeServiceEnvironmentScopeTest.php`, `tests/Unit/EnvDevViewContainersFlagTest.php`, `tests/Feature/Api/ComposeServiceScopeApiTest.php`, `tests/Feature/EnvironmentVariableContainerScopeTest.php`, `tests/Feature/EnvironmentVariableDevViewContainersTest.php`, `tests/Feature/ServiceComposeEnvironmentFilesTest.php`, `tests/Unit/ServerTransfer/ServerTransferExporterImporterTest.php`: **149 passed, 584 assertions**.
- `tests/Unit/ServerTransfer/ServerTransferCoverageTest.php`: **46 passed, 2 failed** (`vendor/bin/pest` on that file alone).
- `tests/Feature/ServiceParserReferenceTest.php`: not run on its own. The combined run of it with the coverage file (`447 passed, 2 failed`) printed only the coverage failure, and its output was truncated, so the parser golden result is not confirmed.

## Failing tests

### 8. Important (CI failure): the transfer round-trip test fails on the new `compose_services` column

- File: `tests/Unit/ServerTransfer/ServerTransferCoverageTest.php:307` (test "every exported value arrives unchanged on the target"), fixture values at `:244-259`.
- Evidence: the generated value for the `environment_variables.compose_services` column is `{"fuzz":"compose_services"}`. The exporter carries it; the importer (`ServerTransferImporter.php`, `EnvironmentVariable::normalizeComposeServices`) turns a non-list into `["compose_services"]`. The snapshot diff reports 11 unexplained `EnvironmentVariable .compose_services` changes.
- Failure: the importer's normalization is correct behavior for a bundle with a non-list value, so the test input is wrong, not the importer.
- Fix suggestion: give the test's `EnvironmentVariable` fixture a valid list (for example `['fuzz-service']`) for `compose_services`, or list the column in `$changedOnPurpose` with the reason that the import normalizes it. Add the fuzz value for the array column to the fixture rather than relying on the generic value.

### 9. Pre-existing (not a change of this branch, not run at the base): `LocalPersistentVolume.is_external` is not in the transfer bundle

- File: `tests/Unit/ServerTransfer/ServerTransferCoverageTest.php:225` (test "every column of a transferred model is in the bundle or has a reason").
- Evidence: `is_external` is a fillable column of `app/Models/LocalPersistentVolume.php:34` on the base commit `314b3b6`, and neither the base nor HEAD exports it (`git grep` in `app/Services/ServerTransfer`). The branch did not touch that model or the coverage lists. I did not run the base to confirm the failure there; this is inferred from the source.
- Fix suggestion: out of scope for this change. Decide the transfer of `is_external` (export it with a round-trip test, or add it to `NOT_EXPORTED_COLUMNS` with a reason) in its own change.
