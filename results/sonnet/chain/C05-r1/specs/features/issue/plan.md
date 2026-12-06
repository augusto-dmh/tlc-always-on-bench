# coolify.json plan checks `env.*.containers` and `secret_manager.settings`

**Approved**: unattended run - no developer available
**Settled mid-build:** none
**Review:** pending
**Fix pass:** done - test gaps 1-5 of review.md and code-review.md covered by tests; change file added; findings 1-3 need no change (documented behavior, harmless schema marker, dotted keys still give one error)

## Problem

The `coolify.json` plan accepts two values that the API and the UI reject. A typo in `env.<NAME>.containers` (`"wroker"`) or in a `secret_manager.settings` key (`secretPath` for `secret_path`) plans and applies with no error. The deployment then gets something other than the file says: a scoped variable reaches no container, or Infisical reads `/` instead of `/app`. A missing `project_id`, `environment` (Infisical) or `path`, `mount` (Vault) fails only at deployment. The people who pay are those who keep their setup in `coolify.json`. The issue gives source references, not a reproduction on an instance.

After this ships, the plan reports these mistakes at the exact path, as the API does: an error for a wrong or missing setting and for `containers` on a service or on a resource that is not Docker Compose, and a warning for an unknown name on a Docker Compose application whose file is loaded.

## Shape

Reuses `composeServiceNamesForEnvironmentScope()`, `ServiceAdapter::composeServiceNames()`, `ResourceSecretManager::settingsRules()` and `NamedCredentials::find()` instead of new parsing. The rules run in the adapters' `validate()` and in `ConfigPlanner::plan()`, which `tests/Feature/ProjectConfig` already reaches.

1. `coolify.json` resources -> `ConfigPlanner` (exists) - per resource calls `ResourceAdapter::validate()`.
2. `ServiceAdapter` / `ApplicationAdapter` / `StandaloneDatabaseAdapter` (exists) - add a `containers` check on `env` and on `env.<NAME>.preview`. Service: names against the Compose file already parsed. Application: error unless `build.pack` is `dockercompose`. Database: error always.
3. `SecretManager::errors` (exists) - for each source with a found token, check `settings` keys and required keys against `settingsRules()` of that token (one error per field).
4. `ConfigPlanner` (exists) - after validation, for an Application with `build.pack` `dockercompose` and a stored model that is Docker Compose with a loaded `docker_compose_raw`, adds one warning per unknown name to `ConfigPlan::$warnings`.
5. out: `ConfigPlan` with `errors` and `warnings`.

```mermaid
flowchart LR
    P[ConfigPlanner] -->|1 validate| A[ServiceAdapter]
    P -->|1 validate| B[ApplicationAdapter]
    P -->|1 validate| D[StandaloneDatabaseAdapter]
    A & B & D -->|2 containers errors| E[ConfigPlan.errors]
    A & B & D -->|3 settings errors via SecretManager::errors| E
    P -->|4 compose app warnings| W[ConfigPlan.warnings]
    A -.->|settingsRules| R[ResourceSecretManager]
```

**Changes underneath**

| Front | What changes |
| --- | --- |
| domain | `settings` of a source meant any object; it now means the keys of its provider |
| stored data | nothing to migrate. Stored settings use the same snake_case keys (`secret_path`), and `read()` returns them, so exported files already pass |
| readers | plan output, the plan API and the plan view show the new errors and warnings. The JSON schema and docs may list the keys (optional slice) |

```mermaid
erDiagram
    Resource ||--o{ SecretManagerLink : has
    SecretManagerLink }o--|| IntegrationToken : uses
    Resource ||--o{ EnvironmentVariable : has
```

New: nothing - read only. No stored data changes.

## Surface

None - nothing consumed outside. The plan API returns the same `errors` and `warnings` arrays with more entries.

## Landing

- Nothing else in this change is hard to reverse. The `additionalProperties: false` schema change in S3 is an editor hint, off by default for validation, and is optional.

## Criteria

### S1: `secret_manager.settings` checked per provider (P1)

The plan rejects unknown and missing settings with one error per field.

**Acceptance Criteria**

1. IF a source's token is found and `settings` has a key that `settingsRules()` of its provider does not list THEN the plan SHALL fail with one error at `resources.<key>.secret_manager.settings.<field>` (`resources.<key>.secret_manager.<index>.settings.<field>` for the list form)
   - Infisical with `secretPath` → one error at `...settings.secretPath`; `secret_path` → none
2. IF a required key of the provider is missing or blank THEN the plan SHALL fail with one error at `...settings.<field>`
   - Infisical without `project_id` → error at `settings.project_id`; Vault with `mount` and `path` → none; Infisical without `secret_path` → none (nullable)
   - `settings` absent altogether → one error per required field, at its path
3. IF a source has two wrong or missing fields THEN the plan SHALL give one error for each, and no other error under `secret_manager` for them
4. WHILE the token is not found or is not a team token, the plan SHALL give only the existing token error and no settings error
5. IF `settings` is not an object THEN the plan SHALL fail with one error at `...settings`
6. WHERE the token is Doppler with a non-service-account token type, the plan SHALL fail on any settings key (the rules list none); WHERE it is a service account, `project` and `config` are required
7. The rule SHALL apply to applications, services and databases (all three call `SecretManager::errors`)

### S2: `env.<NAME>.containers` errors (P1)

**Acceptance Criteria**

8. IF `containers` is a non-empty list on a database, or on an application whose `build.pack` is not `dockercompose` THEN the plan SHALL fail with one error at `resources.<key>.env.<NAME>.containers` (`...env.<NAME>.preview.containers` for the preview variant)
9. IF `containers` names a service that the Compose file of a `service` resource (`compose` or `template`) does not have THEN the plan SHALL fail with one error at that path naming each unknown name
   - `["wroker"]` on app/worker → error; `["worker"]` → none; `[]` → none
10. IF the Compose file of a service cannot be parsed THEN the plan SHALL give no `containers` error (the existing Compose error stands)

### S3: Compose application warns, never fails (P1)

**Acceptance Criteria**

11. WHEN a Docker Compose application with a loaded Compose file has `containers` names not in it THEN the plan SHALL add one string to `ConfigPlan::$warnings` per unknown name, starting with the path `resources.<key>.env.<NAME>.containers` and holding the unknown name in double quotes, and SHALL add no error at that path
    - `["worker","wroker"]` → one warning with `"wroker"`; `"worker"` is not in double quotes in any warning
12. WHILE a Docker Compose application is new or has no loaded Compose file, the plan SHALL give no warning and no error for `containers`
13. WHILE the plan is a template plan (`$ctx->template`), the plan SHALL give no warning (existing behavior of `warnings`)

### S4: schema and docs (P2)

**Acceptance Criteria**

14. The schema of `secret_manager.settings` SHALL list the known keys of all providers (`project_id`, `environment`, `secret_path`, `mount`, `path`, `project`, `config`) with `additionalProperties: false`, and `docs/coolify-json.md` SHALL list them per provider and describe the `containers` rules
    - `public/schemas/coolify.v1.json` regenerated with the existing command; the coverage test passes

## Out of scope

| Excluded | Why |
| --- | --- |
| Fetching a Compose application's file from the repository during the plan | The plan does not read the repository for it; the issue allows the loaded-file check only |
| Checking value types or formats of settings beyond string/required | The API rules check only `string`/`required` |
| Dropping unknown keys silently on apply | The plan fails instead, as the issue asks |

## Assumptions

| Assumption | Chosen default | Rationale | Confirmed? |
| --- | --- | --- | --- |
| Unknown name on a loaded Compose application | Warning, not error | The request's interface says so; the file may be stale | y - request |
| Empty `containers: []` | Accepted, means all services | Same as the API | n |
| Preview variant `env.<NAME>.preview.containers` | Same checks, path with `.preview` | Same rule applies to the stored variable | n |
| Stale loaded file when `build.pack` changes in the same plan | Warn only when the stored model is already Docker Compose | The loaded file belongs to the stored pack | n |
| Settings rules source | Reuse `ResourceSecretManager::settingsRules()`, with a new public helper if needed for the key list | One source of truth with API and UI | n |
| Order of the S4 schema work | Last, optional | The issue calls it optional | n |

**Open questions:** none - all resolved or logged above.

## Differences from the source

None - the product matches the source

## Sources

- `.specs/features/issue/request.md` - binding - the bug, the expected behavior and the interface of the warning and errors
