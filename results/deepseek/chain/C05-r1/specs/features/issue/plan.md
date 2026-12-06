# coolify.json plan checks `env.*.containers` names and `secret_manager.settings`

**Approved**: unattended run - no developer available
**Settled mid-build:** none
**Review:** pending (build stage)
**Fix pass:** 2026-12-06 — applied all code-review findings except the pre-existing `ConfigCoverageTest` failure: (1) `env.<NAME>.preview.containers` is now checked in all three adapters and `ConfigPlanner` (warning for a loaded Compose application, error for a service and a non-Compose resource), with regression tests; (2) `containerWarnings` no longer reads service names from a pre-conversion model (guard `$model instanceof Application && build_pack === 'dockercompose'`), which also makes the previously-unused `Application` import used; (3) added the preview regression tests. Left the unrelated `ConfigCoverageTest` failure (see review.md #2).

## Problem

A typo in a `coolify.json` file plans and applies with no error, and the deployment then gets something other than the file says. Two values are checked by the API and the UI but not by the plan:

1. `env.<NAME>.containers` — `ConfigParser` only checks that each item is a string matching a name pattern (`ConfigParser.php:273-276`). It never checks the names against the Compose services. At deploy a scoped variable reaches only the listed services (`bootstrap/helpers/parsers.php:304-307`, `app/Models/Service.php:1876-1879`), so `"containers": ["wroker"]` silently writes no per-container env file and the variable is lost except for `${VAR}` interpolation. `coolify.json` also accepts `containers` on any resource, while the env API and the UI reject it on a resource that is not Docker Compose (`bootstrap/helpers/api.php:170-187`, `ApplicationDeploymentJob.php:1191`).

2. `secret_manager.settings` — the schema allows any object, and `SecretManager::errors` checks only `name` and `token`. A wrong key such as Infisical's `secretPath` (its real key is `secret_path`) is stored and later read with a fallback to `/`, which can import the wrong folder or fail late with "Missing secret keys". A missing required key (`project_id`, `environment`, `path`) also passes and fails only at deploy. The API and UI validate these per provider with `ResourceSecretManager::settingsRules()`.

The source is a read of the code on `next` @ 4b64e01; it gives no capture, frame, or live site.

When this ships, a wrong or missing `containers` name and a wrong or missing `secret_manager.settings` field fail the plan at the exact path — a Compose application whose file is loaded warns instead of failing for an unknown name — so the file no longer plans-and-applies a configuration that the deployment cannot honor.

## Shape

This adds validation, not a write path. It reuses the API/UI settings rules (`ResourceSecretManager::settingsRules`) and the existing Compose service-name helpers, and it runs in the plan layer the Feature tests exercise directly: each adapter's `validate()` for errors, and `ConfigPlanner` for the one warning. No new module is created.

1. `env.*.containers` enters -> `ConfigParser` (exists) - keeps the structural check (each name is a string matching the name pattern) and passes the resource on unchanged.
2. `ConfigPlanner` (exists) - calls each adapter's `validate()` for the semantic checks and folds the Compose-application warning into `ConfigPlan::$warnings`.
3. `ServiceAdapter` (exists) - reads the Compose service names from `compose`/`template` and returns one error per unknown `containers` name.
4. `ApplicationAdapter` (exists) - returns one error per env entry with `containers` when the build pack is not `dockercompose`; for `dockercompose` it leaves the name check to step 6.
5. `StandaloneDatabaseAdapter` (exists) - returns one error per env entry with `containers` (a database is never Compose).
6. `ConfigPlanner` (exists) - for a `dockercompose` application whose stored model has a loaded Compose file, adds one warning string per unknown `containers` name (via the existing `composeServiceNamesForEnvironmentScope` helper).
7. `SecretManager` (exists) - resolves the named token with `NamedCredentials::find`, reuses `ResourceSecretManager` (exists) `settingsRules`, and returns one error per unknown or missing `secret_manager.settings.<field>`.

```mermaid
flowchart TD
    ConfigParser["ConfigParser (exists): structure only"] -->|"2"| ConfigPlanner["ConfigPlanner (exists): plan"]
    ConfigPlanner -->|"3"| ServiceAdapter["ServiceAdapter (exists): error per unknown name"]
    ConfigPlanner -->|"4"| ApplicationAdapter["ApplicationAdapter (exists): error when not dockercompose"]
    ConfigPlanner -->|"5"| StandaloneDatabaseAdapter["StandaloneDatabaseAdapter (exists): error"]
    ConfigPlanner -->|"6"| ConfigPlanner2["ConfigPlanner (exists): warning per unknown name when file loaded"]
    ConfigPlanner -->|"7"| SecretManager["SecretManager (exists): settings errors"]
    SecretManager -->|"7"| ResourceSecretManager["ResourceSecretManager (exists): settingsRules"]
```

**Changes underneath**

| Front | What changes |
| --- | --- |
| domain | no term changes meaning; `containers` (stored as `compose_services`) gains a plan-time check it did not have |
| stored data | nothing to migrate - the plan still stores `compose_services` and `secret_manager_links.settings` exactly as today; only the plan-time validation is added |
| readers | the plan and apply views already render `ConfigPlan::$errors` and `ConfigPlan::$warnings`; they show the new errors and warning with no change |

Data: none - read only; the plan reads the stored resource (its Compose file and its secret manager links/tokens) and writes no entity, relation, or column.

## Surface

None - nothing consumed outside; the plan and apply views already render `ConfigPlan::$errors` and `ConfigPlan::$warnings`, and this change only fills them. No route or signature is added or changed.

## Landing

None - the change adds plan-time validation only. There is no persisted schema, no new dependency (`ResourceSecretManager` and the Compose name helpers already exist), no consumed contract, and no backfill. Removing a check reverses the change.

## Criteria

### S1: the plan checks `env.*.containers` names (P1)

One error per unknown name for a service and per env entry for a non-Compose resource; one warning per unknown name for a Compose application whose file is loaded.

**Acceptance Criteria**

1. WHEN a `service` resource has an env entry whose `containers` lists a name that is not a service in its Compose file (`compose` or `template`) THEN the plan SHALL report one error per such name at `resources.<key>.env.<NAME>.containers`, with the unknown name in double quotes.
   - Compose services `app`, `worker`; `containers: ["wroker"]` → one error at `resources.s.env.QUEUE_URL.containers`; `containers: ["app", "worker"]` → no error.
2. IF an `application` whose build pack is not `dockercompose`, or a standalone database resource, has an env entry with a non-empty `containers` list THEN the plan SHALL report one error at `resources.<key>.env.<NAME>.containers`.
   - `postgresql` with `containers: ["app"]` → one error at `resources.db.env.URL.containers`; `dockerfile` application with `containers: ["app"]` → one error at `resources.api.env.URL.containers`.
3. WHEN a `dockercompose` application whose stored Compose file is loaded has an env entry whose `containers` lists a name the file does not have THEN the plan SHALL add one warning per such name to `ConfigPlan::$warnings` and SHALL NOT report an error at `resources.<key>.env.<NAME>.containers`.
   - stored Compose services `app`, `worker`; `containers: ["wroker"]` → one warning, no error at `resources.api.env.QUEUE_URL.containers`.
4. The warning for an unknown name SHALL start with the path `resources.<key>.env.<NAME>.containers` and put the unknown name in double quotes; known names SHALL NOT appear in double quotes.
   - the warning for `"wroker"` starts with `resources.api.env.QUEUE_URL.containers` and contains `"wroker"`, and does not quote `app` or `worker`.
5. WHEN a `dockercompose` application has no loaded Compose file (a new application, or one not yet deployed) THEN the plan SHALL NOT report an error or a warning for `containers`.
6. WHEN an env entry has an empty `containers` list THEN the plan SHALL NOT report an error or a warning for it.

### S2: the plan checks `secret_manager.settings` per provider (P2)

One error per unknown or missing settings field, for the provider of the named token.

**Acceptance Criteria**

7. IF a `secret_manager` source names a token whose provider does not accept a settings key THEN the plan SHALL report one error at `resources.<key>.secret_manager.settings.<field>` (or `resources.<key>.secret_manager.<index>.settings.<field>` for a list source).
   - Infisical token with `settings: { project_id: "<id>", environment: "prod", secretPath: "/app" }` → one error at `resources.api.secret_manager.settings.secretPath`.
8. IF a required settings field for the token's provider is absent or blank THEN the plan SHALL report one error at `resources.<key>.secret_manager.settings.<field>`.
   - Infisical without `environment` → one error at `resources.api.secret_manager.settings.environment`; Vault without `path` → one error at `resources.api.secret_manager.settings.path`.
9. The plan SHALL report exactly one error per wrong or missing settings field, and no other error under `secret_manager` for it.
   - the `secretPath` case produces only `resources.api.secret_manager.settings.secretPath`, not a `secret_manager.token` error.
10. WHEN the settings match the token's provider rules THEN the plan SHALL NOT report a `secret_manager.settings` error.
    - Infisical with `project_id`, `environment`, and `secret_path` → no `secret_manager.settings` error.
11. IF the named token does not resolve to one integration token THEN the plan SHALL keep reporting only the existing token error and no settings error.

## Out of scope

| Excluded | Why |
| --- | --- |
| Listing the settings keys in the JSON schema and `docs/coolify-json.md` (the request's "Optional" item) | The runtime plan check is what the binding interface requires; the schema/doc change is editorial and marked optional in the request |
| Checking `containers` inside a preview (`resources.<key>.env.<NAME>.preview.containers`) | The binding interface names only the top-level `env.<NAME>.containers` path |

## Assumptions

| Assumption | Chosen default | Rationale | Confirmed? |
| --- | --- | --- | --- |
| Error granularity for a non-Compose resource with `containers` | One error per env entry, not per name | The names cannot be checked against any file, so the whole list is invalid; matches the request's "fail when `containers` is set" | n |
| Empty `containers` list | Treated as "all services" and not checked | The canonical form already drops an empty list, and the API treats empty as no scope | n |
| The "Optional" JSON schema and docs listing | Not built in this change | The runtime plan check is the part the binding interface states; the schema/doc listing is editorial and optional | n |

**Open questions:** none - all resolved or logged above.

## Sources

- `.specs/features/issue/request.md` - the bug report; its `## Interface the change must expose` section states the exact error and warning contract these criteria pin down.
- The report cites source locations on `next` @ 4b64e01; no capture, frame, or live site accompanies the request.
