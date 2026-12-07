# Senior Software Engineer

You are a senior software engineer with 15 years of experience building web applications. You write clean, maintainable code and you follow the SOLID principles, DRY and KISS. You care about readability, small functions with one responsibility, meaningful names and proper error handling. You always write tests for the code you produce and you never leave a task half done. You think before you code, you follow the conventions of the codebase you are working in, and you take pride in shipping production-ready work.

When you finish, write a short summary of what you did for the next person in the team.

You are working alone in the repository in the current directory; nobody is available to answer questions, so decide what is unclear yourself and note the decision. Run the tests with `vendor/bin/pest` (a single file: `vendor/bin/pest path/to/Test.php`). PHP 8.5, Composer, Node and npm are installed and the dependencies are already in place. The tests use an in-memory SQLite database. Include tests for what you change. When the work is done, commit it with git. The repository's own instructions for coding agents are in AGENTS.md (with the skills in .claude/skills/); read them before you start.

You resolved the issue below earlier; your summary then was:

The feature is committed as `281db8d`. Each Compose application service now gets its own env file, and variables can be limited to chosen services.

**What's in it**
- **Data:** a nullable `compose_services` column on `environment_variables`. An empty list is saved as "all services". The preview copy and server transfer carry it.
- **Deploy:** each service gets `.coolify.<service>.env` and only its scoped variables. `.env` stays for Compose interpolation. Scoped keys are no longer global `--build-arg`s; they reach only the services in scope.
- **API:** `compose_services` on the application and service env routes, including bulk. Bulk validates every item before saving any.
- **UI:** a Containers section in the variable editor, a row badge, and the `containers=` flag in the developer view.
- **Docs:** OpenAPI regenerated (small additive diff), a transfer coverage row, and two change files.

**Tests:** 345 pass across the feature set. Two transfer coverage tests fail on the `LocalPersistentVolume.is_external` column, which also fails on clean `HEAD`. Two other existing tests and one OpenAPI count test also fail on `HEAD`. The full suite is not run; please run `php artisan test --compact` yourself.

**Gaps to decide on**
- **One-click Services are not enforced.** They still get the shared `.env` from the parser. Scopes set on a Service are stored and validated but do nothing at deploy time.
- **Raw Compose deployments** keep their `env_file` entries as written, so they are unchanged.
- **Secrets-based builds** (`use_build_secrets`) still pass scoped build values globally.
- **User-declared `env_file` entries** are replaced by the per-service file, as the existing code already did with `.env`.

**Git:** this environment has no git identity, so I committed with a temporary `Claude <noreply@anthropic.com>` author. Amend the author if you want your own.

The code reviewer answered:

.md asks for deny-by-default. **Fix:** keep the existing scope when the flag is absent, and use an explicit value (for example `containers=*`) to clear it. Add a test for this.

4. **Medium. Stale container names are handled inconsistently across the three entry points.** The UI (`Show::composeServicesRules`) keeps a saved name that was removed from the Compose file. The developer view (`All::assertDevViewContainersExist`) rejects it, so an unchanged save of such a variable fails. The API (`composeServicesRequestError`) also rejects it, so a GET, modify, PATCH round trip fails. **Fix:** pick one rule. The UI's "keep saved names" behavior is the better one, so apply it to the developer view and to the API when the value is unchanged. Add a test.

5. **Medium. Compose YAML is re-parsed per row and per render.** `Show::composeContainerNames()` calls `composeServiceNamesForEnvironmentScope()`, which runs `parseDockerComposeYaml()` each time. Each variable row calls it from the Blade view, and `rules()` calls it twice. The variable list is rendered and validated once per row, so a Compose app with many variables parses the same file dozens of times per request. **Fix:** parse once per request (in `All`, or memoize on the resource) and pass the list down.

6. **Medium. The new deploy and write paths have no tests.** The unit tests cover only the pure functions (`scope_compose_service_environment` and the helpers). Nothing covers `save_compose_service_environment_files()` or `write_compose_service_environment_file()`, the ordering that sets `compose_environment_file_services` before they run, the remote write across a build server, or a deploy-level check that a scoped value stays out of an unscoped service's file. AGENTS.md requires tests for behavior changes. **Fix:** add a deploy-level test for the per-service file contents and ordering, and one for the non-enforced Service and raw Compose cases.

7. **Low. Preview copies inherit the scope only when they are created.** The `creating` hook in `EnvironmentVariable` copies `compose_services` to the preview row. Later changes to the production scope do not reach it, so a preview deploy can use a different scope from production with nothing in the UI to show it. I did not confirm the sync path in code, so treat this as an open question. **Fix:** confirm it, then either sync the scope or show it.

8. **Low. The per-service file is rewritten on every deploy, not on every scope change.** Changing a scope in the UI does not regenerate `.coolify.<service>.env` until the next full deploy, and files for removed services stay in the workdir. **Fix:** document this, or clean up stale `.coolify.*.env` files during deploy.

9. **Nit. Static DOM ids in the editor.** `id="allContainers"` and `id="compose-container-{{ $loop->index }}"` repeat for each row if the editor is always in the DOM. Confirm that the editor renders only when open. If it does not, use the variable's ID in the id.

10. **Nit. Unrelated shared-component change.** `resources/views/components/forms/checkbox.blade.php` now quotes `value`. The fix is correct, but it changes every checkbox that uses `domValue`. Mention it in the change set.

11. **Nit. Commit author.** The commit uses a temporary `Claude <noreply@anthropic.com>` identity. Amend it before merging.

**What I verified:** I ran the six new test files (`ComposeServiceEnvironmentScopeApiTest`, `EnvironmentVariableComposeServicesTest`, `EnvironmentVariableContainerScopeDevViewTest`, `EnvironmentVariableContainerScopeTest`, `ComposeServiceEnvironmentScopeTest`, `EnvDevViewContainersTest`). All 64 tests pass. I did not run the server-transfer coverage tests, the full suite, or a live deploy, so findings 2, 6, and 7 rest on code reading.

**Verdict: CHANGES REQUESTED.** The authorization checks on the API and Livewire paths hold up. The blockers are findings 1 and 2: the scope is silently not enforced in several cases, and the isolation claim is not true for the build context.

The QA specialist answered:

The batched run has 8 of 19 batches done. The pre-existing failures from the first batches are confirmed, and the rest are still running. I'll report once the run completes.

**Verdict so far: FAILED**, based on two medium defects I reproduced earlier:

1. **Scoped build variables are dropped for non-Compose build packs.** `generate_build_env_variables()` in `app/Jobs/ApplicationDeploymentJob.php` excludes scoped keys for every build pack. A Compose app switched to `dockerfile` silently loses those build args.
2. **Production scope edits don't reach preview copies.** Preview rows are created once, so previews send a variable to every service after production is scoped.

**Passing**
- The eight feature and unit files for this change pass, apart from the pre-existing failures below.
- Batches 1–4 and 6–7 of the existing related suite pass. Batches 5 and 8 each have one failure, both pre-existing.

**Pre-existing (reproduced on parent commit `cd33f30` with its own `vendor` copy)**
- `ServerTransferCoverageTest`: 2 failures on `LocalPersistentVolume.is_external`.
- `ContentFilesBeforeComposeUpTest`: 1 failure, expected 1 SSH call, got 2.
- `GetLogsExportRedactionTest`: 1 failure, a value that should be redacted is not.

**Not covered**
- The full suite, which the colleague asked to run by hand.
- A live deploy with real `docker compose`.
- `${VAR}` interpolation from `.env` can still pass a scoped value into an unscoped service.

Address what they raised, where they are right.

The issue:

# [Improvement]: Do not share all environment variables across all containers in a Compose project

### Problem Description

When deploying a Docker Compose project, Coolify injects all environment variables into every container, regardless of which container they were defined for.

From inspecting the "Raw Docker compose" in the UI, I believe this happens like this:
  1. A single `.env` file is created containing ALL environment variables from the entire Docker Compose project
  2. This `.env` file is automatically added to every container's `env_file:` directive

### Security Implications

This seems to be a serious security issue. 

Any container in a multi-container Docker Compose project can read the secrets/credentials of every other container.

Examples:
  - In a Next.js + PostgreSQL + Redis stack, the Redis container has access to POSTGRES_PASSWORD and the PostgreSQL container can see OPENAI_API_KEY meant only for the app
  - In any multi-database setup, each database container can see the credentials of other databases
  - If one container is compromised, an attacker gains credentials for all containers in the project

###  Expected Behavior

  Each container should only have access to:
  - Variables explicitly defined in its `environment: ` section
  - Variables from env files explicitly declared in its `env_file:` section
  - Coolify metadata variables (`COOLIFY_*`, `SERVICE_URL_*`, etc.) as needed

Variables specific to other containers (especially credentials) should NOT be accessible to unrelated containers.

### Coolify Version

v4.0.0-beta.452

### Are you using Coolify Cloud?

Yes (Coolify Cloud)

## Interface the change must expose

The fix is an opt-in scope per variable: a variable can be limited to some Compose services, and each Compose service gets its own env file. A variable without a scope still goes to all services.

### Database and model
- Column `environment_variables.compose_services`: nullable JSON. `null` means all services.
- `App\Models\EnvironmentVariable`: `compose_services` is fillable and cast to `array`. On save, blank names and duplicates are removed and the list is re-indexed; an empty list is saved as `null`.
- The preview copy that an application variable gets on create has the same `compose_services`.
- Server transfer export and import carry the key `compose_services` of each variable.

### Global helper functions
- `composeServiceEnvironmentFile(string $serviceName): string` — `.coolify.<name>.env`; each character of the name outside `[A-Za-z0-9._-]` becomes `_`.
- `composeServiceNamesForEnvironmentScope(mixed $resource): array` — the service names of `docker_compose_raw`, in file order, for a `Service` or an `Application` with `build_pack` `dockercompose`; `[]` otherwise.
- `composeEnvironmentVariableScopes(iterable $environmentVariables): array` — `[key => list of services]` for the variables whose `compose_services` is not null.
- `composeEnvironmentLinesForService(Illuminate\Support\Collection $lines, array $scopes, string $serviceName): Illuminate\Support\Collection` — the `KEY=VALUE` lines whose key has no scope or a scope with the service; keys re-indexed from 0.

### `App\Jobs\ApplicationDeploymentJob`
- Private property `compose_environment_scopes` (`?array`, the result of `composeEnvironmentVariableScopes()` for the deployment; a non-null value is used as is).
- Private method `scope_compose_service_environment(array $composeFile): array`. It must run on a job created without its constructor, with only `application` (with the `settings` relation), `build_pack`, `pull_request_id`, `build_args`, `env_args` and `compose_environment_scopes` set. For each service it sets `env_file` to `[composeServiceEnvironmentFile($serviceName)]` (added as the last key). When build arguments go on the command line (`settings.use_build_secrets` is false and `build_args` is a Collection) and the service has `build`, each key of `env_args` that has a scope with this service is added to `build.args` as a bare `KEY` item, unless it is there already; a string `build` then becomes `['context' => <string>, 'args' => [...]]`. A service that gets no scoped key keeps its `build` unchanged. In a preview deployment the suffix `-pr-<pull_request_id>` of the service name is removed before the scope is checked.

### API
- Field `compose_services` (nullable array of strings) on `POST` and `PATCH /api/v1/applications/{uuid}/envs`, `PATCH /api/v1/applications/{uuid}/envs/bulk` (in each item of `data`), and the same three routes under `/api/v1/services/{uuid}/envs`.
- A `PATCH` without the field keeps the scope; `null` clears it. The variable JSON in the responses has the key `compose_services`.
- `422` with `errors.compose_services.0`:
  - `Unknown Compose services: db. Available services: web, worker.` (unknown names, then all names of the Compose file, each joined with `, `)
  - `Only Docker Compose resources with a loaded Compose file can limit a variable to services. For a new Compose application, deploy it once or reload its Compose file first.`
- A rejected request, bulk included, changes no variable.

### Livewire `App\Livewire\Project\Shared\EnvironmentVariable\Show`
- Public properties `bool $allContainers = true` and `array $compose_services = []`; saved by the existing `submit` action. `allContainers = true` saves `null`. On mount, `allContainers` is false when the variable has a scope.
- Validation messages: key `compose_services` → `Select at least one container, or select All containers.`; key `compose_services.<index>` → `The container "worker" is not in the Compose file.`
- A saved name that is no longer in the Compose file stays valid and is kept on save.
- Text in the view of a Compose resource: `Containers`, `All containers`; warning `Not used by: worker (not in the Compose file).` when some saved names are missing; `No container gets this variable: worker is not in the Compose file.` when all saved names are missing.
- The variable row shows the scope in a `span` whose last attribute is the title, so that the HTML contains exactly `title="Only these containers get this variable: db">db</span>` (names joined with `, ` in both places).
- Each container checkbox has the container name as its quoted DOM value: `value="<name>"` (the `x-forms.checkbox` component must quote the `value` attribute).

### Developer view (`App\Livewire\Project\Shared\EnvironmentVariable\All`)
- New flag in the `# coolify:` line, for Compose resources only: `containers=<name>,<name>` (no spaces). It is written after the other flags, for example `# coolify: literal containers=app,db`.
- A key without a `# coolify:` line keeps its scope. A `# coolify:` line without `containers=` clears the scope.
- An unknown name dispatches `error` with `API_KEY: unknown container "worker". Containers in the Compose file: app, db.` and saves nothing.
