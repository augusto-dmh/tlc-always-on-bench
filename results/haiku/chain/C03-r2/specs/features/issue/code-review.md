# Code review: limit environment variables to Compose services

Scope: every commit after `2bc6e95` (`e84f979` .. `7e6fee6`), reviewed at HEAD `7e6fee6`. Review for bugs and regressions only. No code was changed and nothing was committed. The plan review was not read.

Findings are ordered by severity. Each has file, line and the evidence I read. Nothing here was run in a browser or against a real Compose deployment; the claims are from reading the code.

## Findings

### 1. Raw Compose applications: a scope is saved and shown but never enforced (important)

- **Where:** `app/Jobs/ApplicationDeploymentJob.php:948-960` and `:2404-2406`; `bootstrap/helpers/docker.php:2409-2430`; `app/Livewire/Project/Shared/EnvironmentVariable/Show.php:471-478`.
- **Evidence:**
  - At `:948`, `if ($this->application->settings->is_raw_compose_deployment_enabled)` takes the raw branch, and `scope_compose_service_environment()` (called at `:960`) runs only in the `else` branch.
  - At `:2406`, `save_compose_service_environment_files()` returns early when `is_raw_compose_deployment_enabled` is set. No `.coolify.<name>.env` files are written for raw apps.
  - `composeServiceNamesForEnvironmentScope()` only checks `build_pack === 'dockercompose'`. It does not check the raw flag. So `Show::isComposeScopable()` and the All view offer the scope controls and accept the names for a raw app.
  - `save_runtime_environment_variables()` still writes the shared `.env` with every variable.
- **Failure scenario:** A raw Compose app has `DB_PASSWORD` with `containers=db`. The UI reports "Only these containers get this variable: db". A `web` service with `env_file: .env` still gets `DB_PASSWORD`. The scope does nothing, and nothing warns the user.
- **Suggested fix:** Refuse a scope for raw Compose apps in `composeServiceScopeValidationError()` and hide the Containers section for them, with a message that says why. Alternatively, generate the per-service files for raw apps too. Either way, add a test for a raw app that rejects or enforces the scope.

### 2. Preview deployments keep the scope they were created with (important)

- **Where:** `app/Models/EnvironmentVariable.php:160-190` (copy on `created` only) and `:200-215` (`saving` only normalizes); `app/Jobs/ApplicationDeploymentJob.php:2371-2376`.
- **Evidence:**
  - The preview copy gets `compose_services` only in the `static::created` hook (`EnvironmentVariable.php:186` inside `:160-190`). No hook copies a later scope change from the production row to its preview copies. I checked for any `is_production_value_copy` sync in `app/` and found none.
  - For a pull-request deployment, `composeEnvironmentScopesForDeployment()` reads scopes from `environment_variables_preview()` (`:2375`). The preview rows also define the runtime lines (`generate_runtime_environment_variables`, `$sorted_environment_variables_preview`).
- **Failure scenario:** `DB_PASSWORD` is unscoped on production, so a preview copy is created with `compose_services = null`. Later the user narrows production to `containers=db`. The next pull-request deployment still writes `DB_PASSWORD` into `.coolify.web.env`. This is the leak the issue reports, and it stays until someone re-creates the preview copy.
- **Suggested fix:** When a production row's scope changes, update its `is_production_value_copy` preview rows in the same save (or read the scope from the production row for those copies). Add a test that narrows a production scope and deploys or builds a preview, or at least checks the scope the preview reads.

### 3. A bulk request with a malformed `compose_services` can save some variables and still return 422 (medium)

- **Where:** `app/Http/Controllers/Api/ApplicationsController.php:4507-4511` (pre-check) and `:4517-4530` (per-item validator, which saves in the same loop); `app/Http/Controllers/Api/ServicesController.php:1709-1715` and `:1720-1745`.
- **Evidence:**
  - The pre-check calls `composeServiceScopeValidationError()`, which returns `null` for a non-array value (`normalizeComposeServiceScope()` returns `null` for non-arrays). So `"compose_services": "web"` passes the pre-check.
  - The per-item validator then rejects it with `'compose_services' => 'nullable|array'`. That validator runs inside the loop that already saved earlier items, so the request returns 422 after a partial write.
  - The spec says "A rejected request, bulk included, changes no variable". The test `a bulk request with one unknown service name saves nothing` covers only unknown names, not types.
- **Failure scenario:** `data = [{key:"A", value:"1", compose_services:["web"]}, {key:"B", value:"2", compose_services:"web"}]`. `A` is saved, `B` is refused, and the response is 422.
- **Suggested fix:** Validate every item (types and names) before the first write. Add a test where the second item has a string or nested `compose_services`, and assert that no variable was created. The same applies to `ServicesController::create_bulk_envs`. The pre-existing partial-write behaviour for other validation errors is the same loop and was not introduced here.

### 4. With build secrets on, a scoped build-time variable goes to every service's build (medium, decision to confirm)

- **Where:** `app/Jobs/ApplicationDeploymentJob.php:6606-6650` (`add_build_secrets_to_compose`); `:2300-2305` (build args skipped when `use_build_secrets` is set); `tests/Feature/ServiceComposeEnvironmentFilesTest.php` (the build-secrets case).
- **Evidence:** `add_build_secrets_to_compose()` adds every `env_args` key as a build secret to every service that has `build`, and never consults the scope. The scope only filters the plain `--build-arg` path. The test pins this as intended ("with build secrets on, build arguments and the build of each service stay as they are"). The `.changes` entry does not mention it.
- **Failure scenario:** `use_build_secrets` is on. `DB_PASSWORD` is buildtime and scoped to `db`. The `web` build receives the `DB_PASSWORD` secret.
- **Suggested fix:** Either filter the build secrets per service with the same scope rule as the build args, or refuse a scope for buildtime variables while `use_build_secrets` is on. Whichever is chosen, say it in the change file. The test currently locks in the gap, so it should change with the decision. This is a decision for the developer; the spec wording suggests they accepted it.

### 5. Services lose their user-declared `env_file` entries (medium, not in the spec)

- **Where:** `bootstrap/helpers/parsers.php:3659-3664` (`serviceParser`); golden change `tests/Fixtures/parser/expected/reference.yaml:253-256`.
- **Evidence:** Before `2bc6e95` the Service parser kept the user's `env_file` and appended `.env`. Now it writes only `[composeServiceEnvironmentFile(...)]`. The golden file drops `custom.env` from the `web` service (`- custom.env` and `- .env` become `- .coolify.web.env`). The application parser still keeps the user's entries (`:2330-2336`). The `.changes` entry and the spec do not mention this change for Services.
- **Failure scenario:** A one-click Service whose compose declares `env_file: custom.env` loses that file on the next save. The container no longer gets the variables from that file, and the deployment no longer fails on the missing file.
- **Suggested fix:** Keep the user's entries and put the Coolify file last, as the application parser does. If dropping them is intended, say so in the change file and in the golden test name, and add a test for it.

### 6. Nit: the static cache in `composeServiceNamesForEnvironmentScope()` keeps growing in long-running workers (low)

- **Where:** `bootstrap/helpers/docker.php:2409-2430`.
- **Evidence:** `static $namesByContent` gets one entry per distinct compose content and is never cleared. Horizon workers keep it for their whole life.
- **Suggested fix:** Keep the cache per request or bound its size. Low risk in practice.

## Checked and found correct

- The `--build-arg 'KEY'` format that `generateDockerBuildArgs()` produces (`docker.php:2204`) matches the regex in `scope_compose_service_environment()` (`ApplicationDeploymentJob.php:2304`).
- The order is right: `generate_build_env_variables()` (`:944`) runs before `scope_compose_service_environment()` (`:960`), so the build args are already in place when the scope removes the scoped ones.
- `env_args` only holds buildtime variables (`generate_env_variables`, `:4893-4930`), so a runtime-only scoped variable does not become a build arg.
- Multi-line values stay whole: each runtime entry starts with `KEY=` and is filtered as one unit, so a continuation line cannot reach other services.
- The `pull_request_id` suffix handling and the names used for `env_file` (`:2296-2330` and `:2389-2395`) agree.
- `compose_services` is normalized on every save by the `saving` hook (`EnvironmentVariable.php:207`), and the dev view and the Livewire form pass normalized lists.
- The Blade `:label="e(...)"` (`show.blade.php`) is escaped once, and the checkbox renders the label with `{!! !!}` (`checkbox.blade.php:28`), so there is no double escaping.
- The checkbox `value="..."` quoting (`checkbox.blade.php:44`) is correct.
- The server transfer importer normalizes the list (`ServerTransferImporter.php:1582`), and the exporter writes it (`ServerTransferExporter.php:1303`).

## Tests run for this review

- `vendor/bin/pest tests/Unit/ComposeServiceEnvironmentScopeTest.php tests/Feature/ServiceComposeEnvironmentFilesTest.php tests/Feature/Api/ComposeServiceEnvironmentScopeApiTest.php`: 18 passed, 47 assertions.
- Not run: `ServerTransfer` tests, the Livewire tests (`EnvironmentVariableComposeContainerScopeTest`, `EnvironmentVariableDevViewContainerScopeTest`), `ServiceParserReferenceTest`, the full suite.
