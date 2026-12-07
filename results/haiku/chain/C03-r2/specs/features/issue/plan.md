# Compose environment variables limited per service

**Approved**: unattended run - no developer available
**Settled mid-build:** none
**Review:** not yet sent
**Fix pass:** made - fixer, 2026-12-07: review findings 1-6 and code review findings 1-6 fixed, decisions 13-17 in decisions.md; review 7 and the two failing tests in review 7 left (pre-existing on the base commit); screen criteria 22-29 kept at Livewire-test level (no browser run)

## Problem

Today a Compose project gives every service the same environment. Coolify writes one shared `.env` with every variable of the resource and adds `env_file: ['.env']` to each service, so a container such as Redis or a second database reads the credentials meant for another service. The code path is `ApplicationDeploymentJob::deploy_docker_compose_buildpack` (`app/Jobs/ApplicationDeploymentJob.php:952-956`, which sets `env_file` to `['.env']` on every parsed service) and, for Compose services, `serviceParser` (`bootstrap/helpers/parsers.php:2330-2336`, which pushes `.env` into every service's `env_file`). The evidence is the reporter's inspection of the generated Compose file and the code above. No running app was available in this run, so the leak was read from the code, not reproduced.

The Compose file that Coolify generates is also the file the user sees, so a limit that exists only in the UI would be invisible to the person who needs it.

What is different for a user when this ships: a variable can be limited to the Compose services that need it. A service without a scope keeps today's behaviour, and a service with a scope does not receive variables scoped to other services. Existing variables keep working unchanged, because a variable without a scope stays available to every service.

## Shape

This reuses the existing `.env` generation: the same `KEY=VALUE` lines are written once per Compose service and filtered by that service's scope. The shared `.env` stays for Compose interpolation (`--env-file`), so `${KEY}` still resolves. The rules that change an outcome (scope normalisation, which service names are valid, the per-service file name, the filter of lines for a service, the build-arg filter) run in global helpers in `bootstrap/helpers/` and in `EnvironmentVariable`, which the Pest unit and feature tests reach.

1. API client `PATCH|POST /api/v1/{applications|services}/{uuid}/envs[/bulk]` -> `ApplicationsController` / `ServicesController` (exists) - validates `compose_services` against the resource's own Compose service names, through the new helper `composeServiceNamesForEnvironmentScope` (new, placed in an existing helpers file by the builder)
2. `EnvironmentVariable` (exists) - persists `compose_services` (door 1), copies it to the preview row in the `created` hook
3. out: the variable JSON with `compose_services`, and the Livewire `Show` / `All` views (exists) read the same column on the next request
4. `ApplicationDeploymentJob` (exists) - its `save_runtime_environment_variables` writes `.env` as today and one `.coolify.<name>.env` per Compose service in the workdir and the configuration directory (door 2)
5. `ApplicationDeploymentJob` (exists, new private method `scope_compose_service_environment`) - rewrites each service's `env_file` to its own file, and adds scoped keys to `build.args` when build arguments go on the command line, before the compose file is written to the server
6. `docker compose` (exists) on the server - each container reads only its own `env_file`
7. `Service` (exists) - its `saveComposeConfigs` writes the same per-service files from the lines it already builds
8. `serviceParser` (exists, `parsers.php:2440`) - sets each Compose service's `env_file` to its own file; a Service has no deployment job, so the parser is where its rewrite happens
9. `StartService` (exists) - keeps the `touch` of `.env` and runs the compose with the files written in step 7
10. `ServerTransferExporter` / `ServerTransferImporter` (exists) - carry the key `compose_services` of each variable

```mermaid
flowchart TD
    A["1. API client PATCH envs with compose_services"] --> B["ApplicationsController / ServicesController (exists)"]
    B --> C["2. EnvironmentVariable (exists) saves the scope (door 1)"]
    C --> D["3. out: variable JSON with compose_services"]
    C --> E["4. ApplicationDeploymentJob save_runtime_environment_variables (exists) writes .env and .coolify.name.env (door 2)"]
    E --> F["5. ApplicationDeploymentJob scope_compose_service_environment (new) rewrites env_file"]
    F --> G["6. docker compose (exists) on the server, each container reads its env_file"]
    H["7. Service saveComposeConfigs (exists) writes the same files"] --> I["8. serviceParser (exists) sets env_file"]
    I --> J["9. StartService (exists) runs compose"]
    J --> G
    K["10. ServerTransferExporter / ServerTransferImporter (exists) carry compose_services"]
```

**Changes underneath**

| Front | What changes |
| --- | --- |
| domain | `EnvironmentVariable` meant one value per key and resource, now means one value per key and resource, optionally limited to Compose services. Branches today: the `.env` writers, the preview copy, the API serializer, the transfer exporter and importer |
| stored data | nothing to migrate - NULL keeps today's behaviour for every existing row |
| readers | `ApplicationDeploymentJob` (`.env` writer, compose rewrite, build args), `Service::saveComposeConfigs`, `serviceParser`, `StartService`, `ServerTransferExporter` / `ServerTransferImporter`, Livewire `Project\Shared\EnvironmentVariable\Show` and `All`, the envs API routes and the OpenAPI schema of `EnvironmentVariable` |

```mermaid
erDiagram
    Application ||--o{ EnvironmentVariable : "resourceable, preview rows too"
    Service ||--o{ EnvironmentVariable : "resourceable"
    EnvironmentVariable }o--o{ Application : "scope names read from docker_compose_raw"
```

New: column `environment_variables.compose_services` (nullable JSON, a list of service-name strings). No new entity. One-way constraints: `compose_services` nullable JSON, NULL means all services (door 1).

## Surface

| Route | In | Out | Status | Who |
| --- | --- | --- | --- | --- |
| `POST /api/v1/applications/{uuid}/envs` | `compose_services` (nullable string array) | variable JSON with `compose_services` | `201` (as today), `422` with `errors.compose_services.0`, `401` without a valid token, `404` for an application outside the token's team | token with the `write` ability (the route's own check); a token of another team gets `404` |
| `PATCH /api/v1/applications/{uuid}/envs` | `compose_services`: absent keeps the scope, `null` clears it | variable JSON | `200` (as today), `422` as above, `401`, `404` as above | token with the `write` ability; another team gets `404` |
| `PATCH /api/v1/applications/{uuid}/envs/bulk` | `compose_services` in each item of `data` | the updated items | `201` (as today) when all items save, `422` names the failing item's index, and nothing changes; `401`, `404` as above | token with the `write` ability; another team gets `404` |
| `POST /api/v1/services/{uuid}/envs`, `PATCH /api/v1/services/{uuid}/envs`, `PATCH /api/v1/services/{uuid}/envs/bulk` | as the application routes | as the application routes | `201` for `POST` and bulk, `200` for `PATCH`, `422`, `401`, `404` as the application routes | token with the `write` ability; another team gets `404` |

## Landing

| One-way door | Literal shape | Alternative rejected |
| --- | --- | --- |
| Column `environment_variables.compose_services` | nullable JSON; NULL = all services; otherwise a JSON array of service-name strings, normalised on save (blank and duplicate names removed, re-indexed, empty array saved as NULL) | a pivot table with one row per variable and service: Compose service names exist only in the YAML, not as rows, so a pivot would keep a second copy that a Compose edit breaks |
| Per-service env file name and `env_file` value | `.coolify.<name>.env`, `<name>` with every character outside `[A-Za-z0-9._-]` replaced by `_`; `env_file: ['.coolify.<name>.env']` | putting the values into the `environment:` section of the generated compose file: the values then sit in the file the UI shows, and the `env_file` split the issue asks for is gone |

- Nothing else in this change is hard to reverse
- The storage rule and the file name also reach future features: they are recorded as AD-001 and AD-002 in `.specs/STATE.md`

## Criteria

### S1: A Compose application's service gets only the variables its scope allows (P1)

One line: an application deployed from a Compose file writes one env file per service, and a scoped variable reaches only the services it names.

**Acceptance Criteria**

1. WHEN an API client sends `compose_services: ["db"]` on `POST /api/v1/applications/{uuid}/envs` THEN the system SHALL store `["db"]` and return `compose_services: ["db"]` on the variable
   - `["db"]` → stored; `null` → stored NULL; `[]` → stored NULL
2. IF a `compose_services` name is not a service of the Compose file THEN the system SHALL respond `422` with `errors.compose_services.0` = `Unknown Compose services: <unknown names>. Available services: <all names of the file>.` and change no variable
   - `["db", "cache"]` with `cache` unknown → 422 lists `cache` only; a bulk request with one bad item → nothing in the bulk is saved
3. IF the application has no loaded Compose file, or is not a Compose application THEN the system SHALL respond `422` with `errors.compose_services.0` = `Only Docker Compose resources with a loaded Compose file can limit a variable to services. For a new Compose application, deploy it once or reload its Compose file first.`
   - a Dockerfile application with `["web"]` → 422 with that text
4. WHEN a save receives `compose_services` with blank or duplicate names THEN the system SHALL remove them and re-index the list before it validates and stores it
   - `["", "db", "db"]` → stored `["db"]`
5. WHEN `PATCH .../envs` omits `compose_services` THEN the system SHALL keep the stored scope, and WHEN it sends `null` THEN the system SHALL clear it
6. WHEN a Compose application deployment writes its environment THEN the system SHALL write `.coolify.<name>.env` for every Compose service, in the workdir and in the configuration directory, holding only the `KEY=VALUE` lines of keys with no scope or a scope naming that service
   - `db` scoped `DB_PASSWORD`, `web` unscoped `APP_NAME` → `.coolify.web.env` holds `APP_NAME` only; `.coolify.db.env` holds both
7. IF a Compose service has no line for it THEN the system SHALL still write its file, empty, so that `env_file` never names a missing file
8. WHEN the deployment prepares the compose file THEN the system SHALL set each service's `env_file` to `['.coolify.<name>.env']` and no longer to `['.env']`
   - service `web` → `env_file: ['.coolify.web.env']`; the shared `.env` still appears in `--env-file` and interpolation
9. WHEN a pull-request deployment prepares the compose file THEN the system SHALL remove the `-pr-<id>` suffix of the service name before it looks up the scope
   - service `db-pr-12` scoped to `db` → gets the `DB_PASSWORD` line; its file is `.coolify.db-pr-12.env`
10. WHEN a preview copy of an application variable is created THEN the system SHALL copy `compose_services` to the preview row
11. IF the caller's token belongs to another team, or the caller cannot update the application THEN the system SHALL return the status the route gives today (`404` for another team, `403` for a member without update rights in the web UI) and change no variable; a regression test covers a member of the application's team whose session is switched to another team after mount
12. WHEN a Compose service name is turned into a file name THEN the system SHALL replace every character outside `[A-Za-z0-9._-]` with `_`
    - `my svc` → `.coolify.my_svc.env`; `a/b` → `.coolify.a_b.env`
13. WHEN a server is exported and imported THEN each variable SHALL keep its `compose_services`, and a NULL SHALL stay NULL, with a round-trip assertion in `tests/Unit/ServerTransfer/ServerTransferExporterImporterTest.php`

### S2: A Compose service's containers get only their scoped variables (P1)

One line: the same rule holds for a Service (a one-click Compose stack), which has no deployment job.

14. WHEN a Service's compose file is saved THEN `Service::saveComposeConfigs` SHALL write `.coolify.<name>.env` for every service name of `docker_compose_raw`, from the same lines it writes to `.env`, with the same filter as criterion 6
15. WHEN a Service's compose is parsed THEN `serviceParser` SHALL set each service's `env_file` to `['.coolify.<name>.env']`, and the `serviceParser` golden snapshot SHALL show exactly that change (`./scripts/parser-snapshot-diff save` before, `baseline` after, every changed line checked)
16. WHEN a Service's `compose_services` is set through `POST|PATCH /api/v1/services/{uuid}/envs` (and `/bulk`) THEN the same rules as criteria 1-5 apply, with the same messages
17. IF a Service has no `docker_compose_raw` THEN `compose_services` SHALL be rejected with the message of criterion 3

### S3: Scoped build arguments follow the scope (P2)

One line: a build argument limited to one service is not passed to another service's build.

18. WHEN build arguments go on the command line (`use_build_secrets` is false) and a `build` service has a key scoped to it THEN the system SHALL add a bare `KEY` item to that service's `build.args`, unless it is there already
   - `SECRET` scoped to `db`, build on `web` → not in `web`'s args; build on `db` → `SECRET` in `db`'s args
19. IF a service's `build` is a string THEN the system SHALL write it as `['context' => <string>, 'args' => [...]]`
20. IF no scoped key applies to a service THEN its `build` SHALL stay unchanged
21. IF `use_build_secrets` is true THEN build arguments SHALL stay as they are today (out of scope, see below)

### S4: The variable screen shows and saves the scope (P2)

No capture came with the request, so the screen is outcome-only: what a user sees and does, not where things sit.

22. WHEN a user opens a variable of a Compose resource THEN the system SHALL show a `Containers` control with `All containers` checked, unless the variable has a scope; WHEN it has a scope THEN `All containers` SHALL be unchecked and the scoped containers checked
23. WHEN a user unchecks `All containers` and checks no container and saves THEN the system SHALL show `Select at least one container, or select All containers.` and save nothing
24. WHEN a user checks containers with `All containers` unchecked and saves THEN the system SHALL save those names; `All containers` checked SHALL save NULL
25. IF a name is submitted that is not in the Compose file and was not already saved THEN the system SHALL show `The container "worker" is not in the Compose file.` on that checkbox and save nothing
26. IF a saved name is no longer in the Compose file THEN the system SHALL keep the name on save and show `Not used by: worker (not in the Compose file).` beside the variable; WHEN every saved name is missing THEN the system SHALL show `No container gets this variable: worker is not in the Compose file.`
27. WHEN a variable has a scope THEN its row SHALL contain `title="Only these containers get this variable: db">db</span>`, names joined with `, `
28. Each container checkbox SHALL carry the container name as its quoted DOM value `value="<name>"` (the `x-forms.checkbox` component quotes the attribute)
29. A user who is not allowed to update the resource SHALL NOT see the save control (existing behaviour) and a direct `submit` SHALL be refused by the existing authorisation (regression test with the cross-team session switch of criterion 11)

### S5: The developer view writes and reads the scope (P2)

30. WHEN a Compose resource's `# coolify:` line contains `containers=app,db` THEN the system SHALL store the scope `["app","db"]` in that order and write the flag after the other flags: `# coolify: literal containers=app,db`
31. IF a key has no `# coolify:` line THEN its scope SHALL stay; IF its `# coolify:` line has no `containers=` THEN its scope SHALL be cleared
32. IF a name in `containers=` is not in the Compose file THEN the system SHALL dispatch `error` with `API_KEY: unknown container "worker". Containers in the Compose file: app, db.` and save nothing
33. WHEN the view is of a non-Compose resource THEN the `containers=` flag SHALL be ignored and not written (assumption, see below)

### S6: Documentation and the change file (P2)

34. `docs/server-transfer-full-coverage.md` lists the scope on a variable, and `.changes/` holds one `security` file for the change, written with `scripts/change.sh --type security`, summary in the past tense, naming the Compose service the value reaches
35. The `ServerTransferCoverage` fixture (`tests/Unit/ServerTransfer/ServerTransferCoverageTest.php`) carries one variable with a scope; no decision is needed for the column, because it is moved (criterion 13)

## Out of scope

| Excluded | Why |
| --- | --- |
| Raw Compose mode (`is_raw_compose_deployment_enabled`) | the raw branch of the job writes the user's compose file unchanged and adds no `env_file` (`ApplicationDeploymentJob.php:941-944`), so no container there receives the shared `.env`; the scope is stored and not enforced |
| `${KEY}` interpolation inside a service's `environment:` in the compose file | Compose reads interpolation from the project `.env`, which keeps every variable; a line `- X=${DB_PASSWORD}` under `web` still puts the value in `web`. Remains a residual path, raised below |
| `env_file` entries the user declared in the compose file | the criteria fix `env_file` to the per-service file, as the existing job already replaces it; this is today's behaviour, raised below |
| `use_build_secrets` = true (BuildKit secrets) | build secrets are compose-wide; scope does not apply to them |
| Migrating existing rows | NULL already means today's behaviour |
| Log and `docker inspect` output of the container environment | unchanged; the container still has the variables it is given |

## Assumptions

| Assumption | Chosen default | Rationale | Confirmed? |
| --- | --- | --- | --- |
| Services get the per-service file too | yes, S2 | the request's helper covers `Service` and the issue is about any Compose project | n |
| Raw Compose mode | scope stored, not enforced | the raw branch never adds `.env` (see Out of scope) | n |
| An empty service still gets a file | yes, empty file | Compose fails on a missing `env_file` | n |
| Missing `env_file` entries declared by the user | still replaced as today | the criteria fix `env_file`; fixing it means a second rule that the interface does not give | n |
| Saved names missing from the file | kept on save, shown as a warning | the request says so; the message of criterion 25 applies only to newly submitted names | n |
| `containers=` on a non-Compose resource | ignored and not written | the request limits the flag to Compose resources; ignoring it is the smallest rule | n |
| Restart on upgrade | the first deploy after the change may recreate Compose containers whose `env_file` path changed | Compose may compare the file path in its config; the builder checks this in the test and states it in the change file | n |
| Change file type | `security`, without an issue link | the request names no issue number, and the change closes a cross-service read | n |
| Scope names for a Service | the names of `docker_compose_raw`, as the request says | `saveComposeConfigs` reads the parsed `docker_compose`; the two agree on names, and the builder checks it | n |

**Open questions:** none - all resolved or logged above. Two residual risks are logged for the developer to weigh after the run, and neither blocks the build: `${KEY}` interpolation in a service's `environment:` still reads the shared `.env` (Out of scope), and user-declared `env_file` entries are still replaced as today (Assumptions).

## Differences from the source

None - the request has no capture or frame.

## Sources

- `.specs/features/issue/request.md` - the issue text and the interface it must expose - binding - the interface in `## Interface the change must expose` is taken as written, with the gaps above decided and logged in `.specs/features/issue/decisions.md`
- `app/Jobs/ApplicationDeploymentJob.php`, `bootstrap/helpers/parsers.php`, `app/Models/Service.php`, `app/Models/EnvironmentVariable.php` - the code the change reads - binding - current behaviour that the criteria change
