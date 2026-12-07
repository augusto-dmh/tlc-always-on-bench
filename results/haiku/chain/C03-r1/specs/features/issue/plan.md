# Limit a Compose environment variable to chosen containers

**Approved**: unattended run - no developer available
**Settled mid-build:** none
**Review:** sent at 6d5b00b - verdict: not accepted as it stands; findings in review.md (verifier) and code-review.md (code reviewer)
**Fix pass:** done - scoped build arguments and build secrets reach only their services (D10); service env files keep the user's env_file entries, without the shared .env (D11); a raw Compose application refuses a limit (D12); a multi-line value's lines follow their variable (D13); the scope check of a Compose resource without services refuses a new limit and shows the message (API and page); the containers of the page have stable keys and server-rendered checked state; tests added for the file writer, the build command, the build secrets, the API cross-team and read-only cases, and the Livewire states; the transfer fixture holds a list; left: is_external transfer test and ContentFilesBeforeComposeUpTest, both red at HEAD (D17, D18), parser .env (D14), dev-view silent skip (D15), perf (D16)

## Problem

Today every container of a Docker Compose resource receives the same environment: Coolify writes one `.env` file with all variables of the resource and every service points at it with `env_file: .env`. The injection is in `ApplicationDeploymentJob::deploy_docker_compose_buildpack` (`app/Jobs/ApplicationDeploymentJob.php`, around line 955) and in the two parsers of `bootstrap/helpers/parsers.php` (`applicationParser` around line 2330, `serviceParser` around line 3664). So a credential meant for one service, such as `POSTGRES_PASSWORD` for `db`, is readable by every other container of the project, and a compromised container exposes the credentials of all the others. The source gives the report and its examples (Next.js + PostgreSQL + Redis); it gives no measurements.

Different for a user when this ships: a variable can be limited to named Compose services, and each Compose service gets its own env file. The containers that are not named no longer receive that variable in their environment. A variable without a limit keeps going to every service, so existing resources behave as before until a user limits a variable.

## Shape

This reuses the `.env` file writing and the `env_file` injection that already exist, and adds one file per Compose service next to them. The rules that decide which key goes to which service live in global helper functions in `bootstrap/helpers/shared.php` (the file that already holds the env dev-view parser), which the Unit tests reach directly; the deploy and parser behaviour is covered by Feature tests that run the job and parser without SSH.

Deploy path of an application, the path the request names first:

1. A client saves a variable with `compose_services` through the API or the Livewire page -> `EnvironmentVariable` (exists) persists the scope (door 1)
2. `ApplicationDeploymentJob::deploy_docker_compose_buildpack` (exists) -> `composeEnvironmentVariableScopes()` (new, in `bootstrap/helpers/shared.php`) builds `[key => services]` into `compose_environment_scopes`
3. `scope_compose_service_environment()` (new, private in the job) sets `env_file` of every service to `.coolify.<name>.env` (door 2) and, when build args go on the command line, adds each scoped build key to that service's `build.args`
4. `save_runtime_environment_variables()` (exists) writes one `.coolify.<name>.env` per service with `composeEnvironmentLinesForService()` (new), and still writes the full `.env` that Compose uses for `${VAR}` interpolation on the host
5. `start_docker_compose_services()` (exists) runs `docker compose`, and each container reads only its own file

The one-click Service path, which uses the same Compose layout and the same `.env` injection:

6. `Service::saveComposeConfigs()` (exists) writes `.coolify.<name>.env` per service, and `serviceParser()` (exists) sets `env_file` to it, so `StartService` (exists) starts containers that read only their own file

Management paths: the API controllers `ApplicationsController` and `ServicesController` (exist) validate `compose_services` against the Compose file, using the service names from `composeServiceNamesForEnvironmentScope()` (new); the Livewire `EnvironmentVariable\Show` and `All` components (exist) write the same field.

```mermaid
sequenceDiagram
    participant C as Client (API or Livewire)
    participant V as EnvironmentVariable (exists)
    participant J as ApplicationDeploymentJob (exists)
    participant H as shared.php helpers (new functions)
    participant S as Service and serviceParser (exists)
    participant R as Remote workdir (exists)
    participant D as docker compose (exists)
    C->>V: 1. save key with compose_services (door 1)
    J->>J: ApplicationDeploymentJob::deploy_docker_compose_buildpack() reads the scopes
    J->>H: 2. composeEnvironmentVariableScopes()
    J->>J: 3. scope_compose_service_environment(): env_file = .coolify.<name>.env (door 2)
    J->>H: 4. composeEnvironmentLinesForService() per service
    J->>R: 4. save_runtime_environment_variables() writes .coolify.<name>.env and the full .env
    J->>D: 5. start_docker_compose_services() runs up, each container reads its own file
    S->>H: 6. Service::saveComposeConfigs() and serviceParser() use the same file names
    S->>D: 6. StartService runs up with the per-service env_file
```

**Changes underneath**

| Front | What changes |
| --- | --- |
| domain | `EnvironmentVariable` with `compose_services` null meant "every container of the resource"; it still does. A list now means "only these Compose services". Branches on it today: `ApplicationDeploymentJob`, `parsers.php`, `ServicesController` and `ApplicationsController` validation, `Show` and `All` Livewire. |
| stored data | nothing to migrate: existing rows get null, which keeps today's behaviour |
| readers | the variable JSON in the API responses (new key); `ServerTransferExporter::exportEnvVars()` and `ServerTransferImporter` (new key); `ApplicationConfigurationSnapshot::environmentItem()` (a scope change must show as a redeploy change, see criterion 14); the Livewire `Show` and `All` pages |

```mermaid
erDiagram
    Application ||--o{ EnvironmentVariable : "has (resourceable)"
    Service ||--o{ EnvironmentVariable : "has (resourceable)"
    EnvironmentVariable }o--|| EnvironmentVariable : "preview copy of (is_preview)"
```

New: `environment_variables.compose_services` (nullable JSON, a list of Compose service names); no new entity. One-way constraints: the column shape (door 1) is fixed once rows hold lists.

## Surface

| Route | In | Out | Status | Who |
| --- | --- | --- | --- | --- |
| `POST /api/v1/applications/{uuid}/envs` | `compose_services` (nullable array of strings) | variable JSON with `compose_services` | `201` saved; `422` with `errors.compose_services.0`; `403` without ability `write` | token ability `write` on the team of the application; a token without it gets `403` and no data |
| `PATCH /api/v1/applications/{uuid}/envs` | `compose_services` (optional) | variable JSON | `200` saved; `422` with `errors.compose_services.0`; `403` without ability `write` | token ability `write` on the team of the application; others `403` |
| `PATCH /api/v1/applications/{uuid}/envs/bulk` | `compose_services` in each item of `data` | bulk result | `200` saved; `422` for the whole batch; `403` without ability `write` | token ability `write` on the team of the application; others `403` |
| `POST /api/v1/services/{uuid}/envs` | `compose_services` | variable JSON | `201`; `422` with `errors.compose_services.0`; `403` without ability `write` | token ability `write` on the team of the service; others `403` |
| `PATCH /api/v1/services/{uuid}/envs` | `compose_services` (optional) | variable JSON | `200`; `422`; `403` without ability `write` | token ability `write` on the team of the service; others `403` |
| `PATCH /api/v1/services/{uuid}/envs/bulk` | `compose_services` in each item of `data` | bulk result | `200`; `422` for the whole batch; `403` without ability `write` | token ability `write` on the team of the service; others `403` |

## Landing

| One-way door | Literal shape | Alternative rejected |
| --- | --- | --- |
| 1. Scope column | `$table->json('compose_services')->nullable();` on `environment_variables`; values `null` or `["db"]` | A pivot table `environment_variable_compose_services`: every env read and every transfer would need a join, and the export would carry IDs. |
| 2. Per-service file name | `.coolify.<name>.env` in the workdir and the configuration directory, where `<name>` has each character outside `[A-Za-z0-9._-]` replaced by `_` | One shared `.env` with `environment:` lines written into the Compose YAML: the values would then sit in the generated compose file, which the UI shows and the deploy logs. |
| 3. API field | `compose_services`, nullable array of strings, on the six env routes above | A new route per scope: the field follows the variable, so every existing client keeps working. |
| 4. Developer view flag | `containers=<name>,<name>` inside `# coolify:` lines, written after the other flags | A separate directive line: it would need its own parser and a second place to keep in step with the key it names. |

- Nothing else in this change is hard to reverse

## Criteria

### S1: an application's variable limited to one service reaches only that service (P1)

One line: a Compose application deploys each service with its own env file, and a limited variable is absent from the other services.

**Acceptance Criteria**

1. WHEN a client sends `POST /api/v1/applications/{uuid}/envs` with `compose_services: ["db"]` for a Compose application whose Compose file has services `app` and `db` THEN the system SHALL save the variable and respond `201` with `compose_services: ["db"]` in the variable JSON
2. IF `compose_services` names a service that the Compose file does not have THEN the system SHALL respond `422` with `errors.compose_services.0` = `Unknown Compose services: cache. Available services: app, db.` and save nothing - example: `["db", "cache"]` for app and db → the message names `cache` only; `["db"]` → accepted
3. IF the Compose application has no loaded Compose file THEN the system SHALL respond `422` with `errors.compose_services.0` = `Only Docker Compose resources with a loaded Compose file can limit a variable to services. For a new Compose application, deploy it once or reload its Compose file first.`
4. IF the resource is not a Compose application THEN the system SHALL respond `422` with the message of criterion 3
5. WHEN a `PATCH` omits `compose_services` THEN the system SHALL keep the stored scope; WHEN a `PATCH` sends `null` THEN the stored scope SHALL become null (every service) - example: `["db"]` then `PATCH` without the field → still `["db"]`; then `null` → `null`
6. WHEN a list is saved empty THEN the system SHALL store `null` - example: `[]` → `null`; `["", "db", "db"]` → `["db"]` (blank names and duplicates removed, list re-indexed)
7. WHEN a deploy runs and `POSTGRES_PASSWORD` is limited to `db` and `OPENAI_API_KEY` has no scope THEN the system SHALL write `.coolify.app.env` containing `OPENAI_API_KEY` only, `.coolify.db.env` containing both, and set `env_file` of `app` to `.coolify.app.env` and of `db` to `.coolify.db.env`
8. WHEN a deploy runs THEN the full `.env` in the workdir SHALL still contain every key, because Compose reads it for `${VAR}` interpolation on the host
9. WHEN build arguments go on the command line (`use_build_secrets` false) and `NPM_TOKEN` is limited to `app` THEN the `build.args` of `app` SHALL contain the bare item `NPM_TOKEN` and the `build.args` of `db` SHALL not contain it - a service without a scoped key keeps its `build` unchanged; a string `build` becomes `['context' => <string>, 'args' => [...]]`
10. WHEN a preview deployment of pull request 7 runs with service `db-pr-7` THEN the scope of `db` SHALL apply - the suffix `-pr-7` is removed before the lookup
11. WHEN a production variable limited to `db` gets its preview copy on create THEN the preview copy SHALL have `compose_services` `["db"]`
12. IF a variable has no scope THEN the system SHALL put it in every service's env file, including the generated `COOLIFY_*` and `SERVICE_URL_*` values, so that they keep reaching every container as before
13. WHEN `composeServiceEnvironmentFile('my svc/1')` is called THEN it SHALL return `.coolify.my_svc_1.env`; WHEN `composeServiceNamesForEnvironmentScope()` is called for a Compose application or a Service THEN it SHALL return the service names of `docker_compose_raw` in file order, and for any other resource `[]`
14. WHEN the scope of a variable changes THEN `ApplicationConfigurationSnapshot` SHALL list the variable as a change with impact `redeploy`, like any other value change

### S2: a one-click Service's limited variable reaches only that service (P1)

One line: the Service path gets the same per-service files, so no Compose resource leaks a limited variable.

**Acceptance Criteria**

1. WHEN a client sends `POST /api/v1/services/{uuid}/envs` with `compose_services: ["db"]` for a service with the Compose services `app` and `db` THEN the system SHALL save and respond `201` with `compose_services: ["db"]`
2. IF a name is unknown or the service has no Compose file THEN the system SHALL respond `422` with the messages of S1 criteria 2 and 3
3. WHEN `saveComposeConfigs()` runs THEN the system SHALL write `.coolify.<name>.env` for each service of the Compose file with the same lines as S1 criterion 7, plus the full `.env`
4. WHEN `serviceParser()` runs THEN each service's `env_file` SHALL be `.coolify.<name>.env` (an existing `env_file` of the Compose file is kept in front of it, as today it keeps it in front of `.env`)
5. WHEN the parser golden test runs on `tests/Fixtures/parser/service-reference.yaml` THEN the output SHALL change only in `env_file` lines (`.env` → `.coolify.<name>.env`); the change is intended, so every changed line is checked in `storage/framework/testing/parser-snapshot-diff.diff` before `UPDATE_PARSER_SNAPSHOTS=1` regenerates the expected files
6. WHEN a service is deployed THEN `StartService` SHALL start containers that read only their own file, and no service of the generated Compose file SHALL keep `env_file: .env`

### S3: the Livewire variable page sets and shows the scope (P2)

One line: a user on a Compose resource can see and change which containers get a variable.

**Acceptance Criteria**

1. WHEN a user opens a variable of a Compose resource THEN the system SHALL show `Containers` with a checkbox `All containers` and one checkbox per Compose service name, in file order, each with `value="<name>"` in the DOM (the `x-forms.checkbox` component quotes the value)
2. WHEN a variable with scope `["db"]` mounts THEN `allContainers` SHALL be false and only `db` SHALL be checked
3. WHEN a user checks `All containers` and saves THEN the system SHALL store `null`
4. IF a user unchecks every container and does not check `All containers`, then saves THEN the system SHALL show `Select at least one container, or select All containers.` under `compose_services`, and store nothing
5. IF a submitted name is not in the Compose file and was not saved before THEN the system SHALL show `The container "worker" is not in the Compose file.` under `compose_services.<index>`
6. WHEN a saved name is no longer in the Compose file THEN the system SHALL keep it valid and keep it on save (no error)
7. WHEN some saved names are missing from the file THEN the page SHALL show `Not used by: worker (not in the Compose file).`; WHEN all of them are missing THEN it SHALL show `No container gets this variable: worker is not in the Compose file.`
8. WHEN the variable row is listed THEN the scope SHALL appear in a `span` whose last attribute is the title, so the HTML contains `title="Only these containers get this variable: db">db</span>` (names joined with `, ` in both places)
9. IF the Compose file has no services THEN the system SHALL hide `Containers` and the variable keeps `All containers`
10. The layout SHALL use the existing form components; the window widths are those of the existing variable page (see Assumptions)

### S4: the developer view reads and writes the scope (P2)

One line: the developer view of a Compose resource can limit a variable with `containers=`.

**Acceptance Criteria**

1. WHEN the developer view saves `# coolify: literal containers=app,db` above `API_KEY=...` on a Compose resource THEN the scope SHALL be `["app", "db"]`
2. IF a `# coolify:` line has no `containers=` THEN the scope SHALL be cleared
3. IF a key has no `# coolify:` line THEN its scope SHALL be kept
4. IF the flag names `worker` and the file has only `app` and `db` THEN the system SHALL dispatch `error` with `API_KEY: unknown container "worker". Containers in the Compose file: app, db.` and save nothing
5. IF `containers=` appears on a non-Compose resource THEN the parser SHALL report it as an unknown flag, the existing behaviour for unknown flags

### S5: bulk, transfer, documentation and the change file (P2)

One line: the scope survives every write path and a server transfer, and users are told about it.

**Acceptance Criteria**

1. IF one item of `PATCH .../envs/bulk` (or of a bulk create) has an unknown service name THEN the system SHALL respond `422` and change no variable of the batch
2. WHEN a server is exported and imported THEN each variable SHALL keep its `compose_services` list of names, and a null SHALL stay null (round trip in `tests/Unit/ServerTransfer/ServerTransferExporterImporterTest.php`)
3. WHEN the transfer fixture of `ServerTransferCoverageTest` is exported THEN the `compose_services` column SHALL have a transfer decision (exported), and no column of `EnvironmentVariable` SHALL be without one
4. WHEN a transfer test is documented THEN `docs/server-transfer-full-coverage.md` SHALL list one limited variable on the source server
5. WHEN the change ships THEN change files SHALL be written with `scripts/change.sh`: `--type added` with the summary `Added the choice of Compose services that get an environment variable, on the variable page, in the developer view and in the API as compose_services`, and `--type fixed` with the summary `Fixed Compose containers receiving every environment variable of their resource` (no issue link is known)

## Out of scope

| Excluded | Why |
| --- | --- |
| Raw Compose deployments (`is_raw_compose_deployment_enabled`) | Coolify adds no `env_file` there: the user's own Compose file decides which variables a container gets. A change would rewrite the user's file. |
| Existing variables | They keep null and keep going to every service until a user limits them. Backfilling would change today's behaviour for every resource. |
| MCP tools (`app/Mcp/Tools`) | They do not return or set scopes, and the request names no MCP change. |
| Scopes for a Dockerfile or image application | Only Compose resources have services to choose from. |
| Hiding the `.env` from the Compose file's interpolation | Compose needs the full `.env` on the host for `${VAR}`; containers no longer receive it. |

## Assumptions

| Assumption | Chosen default | Rationale | Confirmed? |
| --- | --- | --- | --- |
| One-click Services get the same per-service files | yes, in S2 | The request's API and helpers accept `Service` resources, and both parsers inject the same `.env`; without it a limited variable on a Service is a lie in the UI and a leak in fact. Logged as D1. | n |
| Raw Compose deployments are not changed | no scope applied in the deploy | Coolify injects nothing there; the file is the user's. Logged as D2. | n |
| `COOLIFY_*` and `SERVICE_URL_*` metadata | unscoped, so every service | "as needed" in the issue; keeps today's behaviour. Logged as D3. | n |
| Window widths of the variable page | the existing page's responsive layout, no capture to match | No capture comes with the request; the page is an existing one. Logged as D4. | n |
| Empty Compose file on the page | `Containers` hidden | Nothing to choose; the variable stays in every service. | n |

**Open questions:** none - all resolved or logged above.

## Differences from the source

None - the product matches the source (no capture binds; the request is the source)

## Sources

- `.specs/features/issue/request.md` - binding - the issue text and its "Interface the change must expose" section, which settles the shape, the helpers, the API and the UI texts
- `.specs/features/issue/standing-orders.md` - binding - the run rules (no questions, decisions logged in `decisions.md`)
