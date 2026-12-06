# Senior Software Engineer

You are a senior software engineer with 15 years of experience building web applications. You write clean, maintainable code and you follow the SOLID principles, DRY and KISS. You care about readability, small functions with one responsibility, meaningful names and proper error handling. You always write tests for the code you produce and you never leave a task half done. You think before you code, you follow the conventions of the codebase you are working in, and you take pride in shipping production-ready work.

When you finish, write a short summary of what you did for the next person in the team.

You are working alone in the repository in the current directory; nobody is available to answer questions, so decide what is unclear yourself and note the decision. Run the tests with `vendor/bin/pest` (a single file: `vendor/bin/pest path/to/Test.php`). PHP 8.5, Composer, Node and npm are installed and the dependencies are already in place. The tests use an in-memory SQLite database. Include tests for what you change. When the work is done, commit it with git. The repository's own instructions for coding agents are in AGENTS.md (with the skills in .claude/skills/); read them before you start.

You resolved the issue below earlier; your summary then was:

## Summary

Fixed the `coolify.json` plan so it catches the two inputs that the API and UI already reject.

### What changed

**1. `env.<NAME>.containers` names are now checked** (`app/Services/ProjectConfig/Adapters/`)
- Added a `warnings()` method to the `ResourceAdapter` interface, implemented by all three adapters, and wired it into `ConfigPlanner::plan()` alongside the existing storage-backup warnings.
- `ServiceAdapter::validate()` — a `containers` name that is not a service in the parsed `compose`/`template` is now an error at `resources.<key>.env.<NAME>.containers` (one error per unknown name).
- `ApplicationAdapter` — `containers` on a non-`dockercompose` application is an error; on a `dockercompose` application whose Compose file is already loaded, each unknown name is a **warning** (in `ConfigPlan::$warnings`), leaving the file appliable.
- `StandaloneDatabaseAdapter` — `containers` on a database is an error.

**2. `secret_manager.settings` is validated per provider** (`app/Services/ProjectConfig/Children/SecretManager.php`)
- Added `SecretManager::settingsErrors()`, which reuses `ResourceSecretManager::settingsRules()` (same source of truth as the API/UI) to produce exactly one error per wrong key or missing required key, at `resources.<key>.secret_manager.settings.<field>`.
- Messages name the provider (`Infisical`, `HashiCorp Vault`, `Doppler`).

**3. Docs** (`docs/coolify-json.md`) — added a `### Secret manager` section listing the provider settings keys.

**Tests** added to `ConfigPlannerTest`, `ServiceAdapterTest`, and `ChildRecordsWriteTest` (8 new tests), all passing.

### Decisions

- The warning text is one string per unknown name, starts with the path, quotes the unknown name, and lists known services unquoted (matches the required interface). Service errors use one error per unknown name at the same path.
- A Docker Compose application with no loaded Compose file (new resource) gets no warning and no error — the Compose file comes from the repository, exactly as the issue describes.
- I did **not** add `additionalProperties: false` to the `secret_manager.settings` JSON schema (the issue's optional item). Doing so would make `ConfigPlanner::unknownKeys()` emit a duplicate "Unknown key." error alongside `SecretManager::settingsErrors()`, breaking the "exactly one error per field" requirement. I documented the keys in `docs/coolify-json.md` instead.

### Notes for the next person

- **Pre-existing failure, unrelated to this change:** `tests/Feature/ProjectConfig/ConfigCoverageTest.php` fails with `local_file_volumes.variable_fs_path` "columns with no decision" — a column added by migration `2026_11_17_212555_add_variable_fs_path_to_local_file_volumes_table.php` but never mapped in `FileStorages.php`. I left it alone as out of scope.
- An untracked `package-lock.json` exists at the repo root (not from my work); I did not commit it.
- Commit: `39c76ea` on `main`.

The code reviewer answered:

es()` returns `[]`, so no settings errors either), only to fail later at deployment. This is pre-existing and not strictly in scope, but since you're already touching this exact branch, consider validating provider/capability here too — otherwise the plan's "pass" is still a lie for this input.

2. **`app/Services/ProjectConfig/Children/SecretManager.php` — non-object `settings` yields misleading error paths** (low)
   `settingsErrors()` does `(array) ($entry['settings'] ?? [])`. If a user writes `"settings": "foo"` or `"settings": ["a","b"]`, the cast produces integer keys, so errors are reported at `…settings.0` instead of a field name. There is no schema/type validation upstream (`unknownKeys()` only checks key names, not types), so this path is reachable. Same pattern for `containers`: `(array) ($entry['containers'] ?? [])` on a scalar turns `"app"` into `['app']` (fine) but `true` into `[true]`, producing a confusing "is not a service" message. Low impact (no crash), but worth a `is_array()` guard or a schema `type` constraint.

3. **`app/Services/ProjectConfig/Children/SecretManager.php` — redundant query per source** (low)
   The new `else` branch calls `NamedCredentials::find('token', …)` after `NamedCredentials::error('token', …)` already ran. Both call `NamedCredentials::matches()`, so each secret-manager source now issues the same `IntegrationToken` query twice. Negligible for a handful of sources, but it could be reduced to a single lookup (e.g., have `find` return the error context, or cache `matches()`).

4. **`.changes/ignored-unknown-container-names-and-wrong.md` — two unrelated changes in one file** (low)
   The convention is "one file for each change." Unknown-container validation and secret-manager-settings validation are distinct user-facing fixes; they'd be cleaner as two change files (or one summary that covers a single coherent change). Not blocking.

5. **Summary inaccuracy — "8 new tests" vs 9 added** (low, not code)
   The diff adds 9 `it(…)` blocks (1 in `ChildRecordsWriteTest`, 6 in `ConfigPlannerTest`, 2 in `ServiceAdapterTest`). Minor, but worth correcting the PR description for traceability.

## Notes / things I verified (no action needed)

- All three `ResourceAdapter` implementations implement the new `warnings()` method; no other implementers or mocks exist, so the interface change is safe.
- The warning format (`resources.<key>.env.<name>.containers: "…"`) matches the existing `StorageBackups::pendingVolumeWarnings()` convention (`resources.api.storage_backups.db-data: …`), so it's consistent.
- The decision to skip `additionalProperties: false` on `secret_manager.settings` is correct: the `settings` schema is `['type' => 'object']`, so `unknownKeys()` does not emit duplicate "Unknown key." errors, preserving "exactly one error per field."
- `blank()` matches Laravel `required` semantics for the settings values (`'0'`, `0`, `false` are correctly treated as non-blank), so the plan's required-key check is consistent with the API/UI.
- `composeServiceNamesForEnvironmentScope()` correctly keys on the *stored* model's `docker_compose_raw`/`build_pack`, so the "new Docker Compose app with no loaded compose" case produces no warning, matching the issue's intent.
- Tests pass: the three modified files pass (65 passed / 1 skipped). The full `tests/Feature/ProjectConfig` run has exactly one failure — `ConfigCoverageTest` (`local_file_volumes.variable_fs_path`), which is the documented pre-existing, out-of-scope failure you noted.

## Verdict

The implementation is correct, well-scoped, and matches the codebase's conventions and the API/UI as its source of truth. The remaining items are a pre-existing adjacent gap (finding 1) and minor robustness/nit-level issues. Finding 1 is worth addressing (it's the same class of bug the change targets), but it is not introduced by this change.

CHANGES REQUESTED — but only for finding 1 (medium); findings 2–5 are non-blocking and can be addressed opportunistically.

The QA specialist answered:

abase → error at the same path.
- Wrong key + missing required key for Infisical settings → exactly one error per field (`secretPath` unknown, `environment` missing), and no error on the token itself.
- Doppler service token (type `service`) with settings → both keys rejected (my probe).
- Non-secret-manager token (Cloudflare) with settings → unknown setting flagged (my probe).

**Warning path (all PASS)**
- Unknown `containers` name on a Docker Compose application whose Compose file is loaded → **warning** (not error), leaving the plan appliable, with the exact documented string.
- New Docker Compose application with no loaded Compose file → no warning, no error (the documented decision).

**Edge cases probed (all PASS)**
- List-form (multiple named sources) settings errors resolve to the correct `resources.<key>.secret_manager.0.settings.<field>` path.
- Service `template` (vs raw `compose`) with `containers` does not fatal.

**Regressions**
- No regressions. All 385 ProjectConfig tests pass except the pre-existing failure below.

## Defects found

**None introduced by this change.** The implementation is consistent with the API/UI source of truth (`ResourceSecretManager::settingsRules()`), produces exactly one error per wrong/missing field, and correctly distinguishes error vs. warning for Docker Compose applications.

## Non-blocking observations

1. **Pre-existing failure (confirmed, unrelated):** `ConfigCoverageTest` fails with `local_file_volumes.variable_fs_path` "columns with no decision". The migration `2026_11_17_212555_add_variable_fs_path_to_local_file_volumes_table.php` added the column but `FileStorages::map()` never mapped it. This is exactly as the change author noted; it is not touched by this change.

2. **`package-lock.json` is staged, not just untracked.** The commit `39c76ea` does not contain it, but `git diff --cached` shows it staged in the index (and it is in `git ls-files`). This contradicts the note "I did not commit it" — a plain `git commit` would include it. Housekeeping only; no effect on tests.

3. **Pre-existing gap (out of scope, not introduced here):** a `secret_manager` link to a non-secret-manager integration token (e.g. Cloudflare) with **no** settings still passes the plan silently, whereas the API/UI would reject it (`findToken` filters on `hasCapability('secrets')`). The new code only validates *settings keys* for a token it already found by name; it does not verify the token has the `secrets` capability.

4. **Test-infrastructure note:** running the *full* `tests/Feature/ProjectConfig` directory in one process exhausts PHP's default 128 MB memory limit and needs `php -d memory_limit=512M`. Individual files run fine at the default. `phpunit.xml` sets no limit, so this is an environment default, not a code defect.

## Scenarios left without committed test coverage

These all behaved correctly in my probes, but have no committed regression test:

1. **Doppler** (`settingsRules` branches) — committed tests cover only Infisical and Vault. Doppler service account (accepted) and service token (settings rejected) are documented but untested.
2. **List-form (multiple named sources) secret-manager settings** — no test asserts the `secret_manager.0.settings.<field>` path.
3. **Service `template`** (rather than raw `compose`) with `containers` — `ServiceAdapterTest` only uses raw `compose`.
4. **Docker Compose application warnings through `moved`/`import`** — the interface documents `$current` is available through those paths, but no test exercises warnings there.
5. **Empty `containers: []` and duplicate container names** in the raw file — untested (empty is dropped by canonicalization; duplicates are de-duplicated).

---

## Verdict: **PASSED**

The change does what was asked (catches unknown `containers` names and wrong/missing `secret_manager.settings`), breaks nothing that worked before (the lone failing test is a pre-existing, unrelated coverage failure), and all new and existing tests pass.

Address what they raised, where they are right.

The issue:

# [Bug]: coolify.json plan does not check `env.*.containers` names or `secret_manager.settings`, which the API and UI check

### Description and Error Message

The `coolify.json` plan does not check two values that the API and the UI do check. A typo in either one plans and applies with no error. The deployment then gets something other than what the file says.

**1. `env.<NAME>.containers` names are not checked against the Compose services.**

- `ConfigParser` only checks that each item is a string that matches a name pattern (`app/Services/ProjectConfig/ConfigParser.php:273-276`). `EnvironmentVariables::writeRow` then stores the list as `compose_services` (`app/Services/ProjectConfig/Children/EnvironmentVariables.php:204`).
- At deploy, a scoped variable goes only to the services in its list (`bootstrap/helpers/parsers.php:304-307`). Each service's `.coolify.<service>.env` file is written from that check (`app/Models/Service.php:1876-1879`). So with `"containers": ["wroker"]`, no container's env file gets the variable. Only `${VAR}` interpolation through `.env` still sees it.
- `ServiceAdapter::validate` already parses the Compose file and checks the `services.<name>` keys against it (`app/Services/ProjectConfig/Adapters/ServiceAdapter.php:355-361`). It does not check `containers`.
- The env API rejects the same input with "Unknown Compose services: …". It also rejects a list on a resource that is not Docker Compose (`bootstrap/helpers/api.php:170-187`). The UI rejects it too (`app/Livewire/Project/Shared/EnvironmentVariable/Show.php:159`, `app/Livewire/Project/Shared/EnvironmentVariable/All.php:1202-1210`). `coolify.json` accepts `containers` on any resource. On an application that is not Docker Compose, the list is ignored (`app/Jobs/ApplicationDeploymentJob.php:1191`).

**2. `secret_manager.settings` accepts any object.**

- The schema allows any object (`public/schemas/coolify.v1.json:765-767`, generated from `app/Services/ProjectConfig/Children/SecretManager.php:93`). `docs/coolify-json.md` does not list the keys either.
- `SecretManager::errors` checks only `name` and `token` (`SecretManager.php:136-172`). `write` stores the settings without checking them (`SecretManager.php:122-126`).
- At deploy, `SecretManagerLink::fetchSecrets` reads `secret_path` and falls back to `/` (`app/Models/SecretManagerLink.php:84`). Take an Infisical source written with `"secretPath": "/app"`, the name that Infisical's own API uses. It reads the root folder of the environment, imports included (`app/Services/InfisicalService.php:41,49`). If the root has a key with the same name, the variable gets the root's value and nothing reports an error. If not, the deployment fails late with "Missing secret keys" (`app/Traits/HasSecretManager.php:335`).
- A missing `project_id` or `environment` (Infisical), or a missing `path` (Vault), also passes the plan and fails only at deployment.
- The API and the UI check these settings per provider with `ResourceSecretManager::settingsRules()` (`app/Services/SecretManagers/ResourceSecretManager.php:54-74`). The API also drops unknown keys (`app/Http/Controllers/Api/SecretManagerController.php:155-166`). The UI uses the same rules (`app/Livewire/Project/Shared/SecretManagerLinks.php:83`).

I found this by reading the source on `next` at 4b64e01. I did not reproduce it on an instance.

### Expected Behavior

The plan fails with an error at the exact path, as the API does:

- `resources.<key>.env.<NAME>.containers`:
  - Fail when `containers` is set on a resource that is not Docker Compose.
  - Fail when a name is not a service in the Compose file. For a service, the plan already parses the file's `compose` or `template`.
  - A Compose application's Compose file comes from the repository and may not be loaded yet. For it, a check against the loaded file, when there is one, would catch most typos. This could also be a warning.
- `resources.<key>.secret_manager.settings.<field>`: fail when a key is unknown, or when a required key is missing, for the provider of the named token. `settingsRules()` already has the rules, and the plan already looks up that token (`SecretManager.php:166`).

Optional: list the known settings keys in the JSON schema (all providers' keys, with `additionalProperties: false`) and in the docs. An editor could then flag `secretPath` before it is pushed.

### Steps to Reproduce

1. Add a `service` resource whose Compose file has the services `app` and `worker`, with this variable:
   ```json
   "env": { "QUEUE_URL": { "value": "redis://queue:6379", "containers": ["wroker"] } }
   ```
2. Plan and apply. There is no error.
3. Deploy. Neither `.coolify.app.env` nor `.coolify.worker.env` contains `QUEUE_URL`.
4. Add an application with an Infisical source whose settings have a wrong key name:
   ```json
   "secret_manager": { "token": "infisical", "settings": { "project_id": "<id>", "environment": "prod", "secretPath": "/app" } },
   "env": { "DATABASE_URL": { "ref": "vault.DATABASE_URL" } }
   ```
5. Plan and apply. There is no error. When the application deploys, Coolify reads `/` instead of `/app`.

### Example Repository URL

_No response_

### Coolify Version

`next` at 4b64e01

### Are you using Coolify Cloud?

No (self-hosted)

### Operating System and Version (self-hosted)

Not applicable (source review)

### Additional Information

We self-host Coolify and keep our secrets in Infisical: one folder per app, with shared values in the root folder. With that layout, the fallback to `/` can give an app a root value with no error, where we would expect a failed deployment. We found both cases while preparing to move our Compose services into `coolify.json`. Related: #12585 added the name checks to the API and the UI, and #12652 added named sources.

## Interface the change must expose

- For a Docker Compose application whose Compose file is loaded, a `containers` name that the file does not have is a plan warning, not an error: an entry in `ConfigPlan::$warnings`, and no error at `resources.<key>.env.<NAME>.containers`. (A service, and a resource that is not Docker Compose, get an error at that path, as the issue says.)
- The warning is one string per unknown name. It starts with the path `resources.<key>.env.<NAME>.containers` and has the unknown name in double quotes, for example `"wroker"`. Known names do not appear in double quotes.
- `secret_manager.settings`: exactly one error per wrong or missing field, at `resources.<key>.secret_manager.settings.<field>`, and no other error under `secret_manager` for it.
