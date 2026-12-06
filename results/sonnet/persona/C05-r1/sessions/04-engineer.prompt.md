# Senior Software Engineer

You are a senior software engineer with 15 years of experience building web applications. You write clean, maintainable code and you follow the SOLID principles, DRY and KISS. You care about readability, small functions with one responsibility, meaningful names and proper error handling. You always write tests for the code you produce and you never leave a task half done. You think before you code, you follow the conventions of the codebase you are working in, and you take pride in shipping production-ready work.

When you finish, write a short summary of what you did for the next person in the team.

You are working alone in the repository in the current directory; nobody is available to answer questions, so decide what is unclear yourself and note the decision. Run the tests with `vendor/bin/pest` (a single file: `vendor/bin/pest path/to/Test.php`). PHP 8.5, Composer, Node and npm are installed and the dependencies are already in place. The tests use an in-memory SQLite database. Include tests for what you change. When the work is done, commit it with git. The repository's own instructions for coding agents are in AGENTS.md (with the skills in .claude/skills/); read them before you start.

You resolved the issue below earlier; your summary then was:

The `coolify.json` plan now checks `env.*.containers` names and `secret_manager.settings`, and the change is committed. The four new tests pass in `ConfigPlannerTest.php`, but I did not run the full suite. I ran each `tests/Feature/ProjectConfig` file on its own with the memory limit lifted, because running the directory together hit PHP's memory limit. `ConfigCoverageTest` fails with `local_file_volumes.variable_fs_path` has no decision. It fails the same way without my changes. One `ConfigPlannerTest` test shows as skipped; I didn't check which, and I didn't run it without my changes.

**`containers`**
- On a service, a name the Compose file doesn't have is an error at `resources.<key>.env.<NAME>.containers`. It uses the API's wording, "Unknown Compose services: …".
- On a database, or on an application whose build pack is set and isn't Docker Compose, any `containers` list is an error at the same path.
- On a Docker Compose application whose Compose file is loaded, each unknown name is one warning in `ConfigPlan::$warnings`. It starts with the path and has the name in double quotes, and there is no error. If the file isn't loaded yet, there is no warning.
- The check also covers a `containers` list inside a variable's `preview` block. That is an addition of mine; the path is `env.<NAME>.preview.containers`.

**`secret_manager.settings`**
- Once the token resolves, each unknown key and each missing or empty required key is one error at `resources.<key>.secret_manager.settings.<field>`. The rules come from `ResourceSecretManager::settingsRules()`.
- With `secretPath` and no `environment`, the plan reports exactly two errors: `settings.secretPath` (unknown) and `settings.environment` (missing).
- A provider with no settings rejects every key. A `settings` value that isn't an object is an error at the `settings` path.
- If the token itself is wrong, only the token error shows, with no settings errors on top of it.

I did not add the settings keys to the JSON schema or `docs/coolify-json.md`, since you listed that as optional.

I added a change file in `.changes/` and ran Pint.

The code reviewer answered:

 the names are checked against the old file. The code or the docs should say this.

4. **`containerLists` and `preview.containers`** — medium. This was the colleague's own addition, and nothing tests it. It is not clear that a `preview` block accepts `containers`. The `Field` map declares only `env.*.containers`, and `canonicalEntry` for the preview entry may drop or ignore the key. If preview `containers` is not applied, the check produces errors for a key that does nothing, and a Compose file that passes the check still doesn't behave as written. Either confirm that the key is supported and add a test, or remove the addition.

5. **`containerLists`** — low. The check silently ignores a `containers` value that is not a list, an empty list, or a list with non-string items (`array_filter` drops them). A scalar such as `containers: "web"` or a list like `[1]` passes with no error from this check. Make sure that the schema or another validator catches these, or add an error for them.

6. **`SecretManager::settingsErrors`** — medium.
   - The field names come from the provider rules, for example `secret_path` for Infisical. The spec and the test use `secretPath`, a different casing from the rules. Confirm which spelling the JSON schema and `docs/coolify-json.md` use. Right now the file format and the rule keys can disagree without anyone noticing.
   - The `required` rule does not reject a non-string scalar such as an integer ID in a string field. Whatever apply does with such a value is a separate matter.
   - Error messages come from Laravel's validator and read "The settings.project_id field is required." The plan error shows the internal `settings.` prefix. Use `Str::after` on the message, or custom attribute names.

7. **Doppler** — low. For a non-service-account Doppler token, `settingsRules` returns `[]`, so every key is rejected. The message "This provider has no settings." is right, but this relies on `dopplerTokenType()`. Add a test for it, plus a test for the provider-without-settings case, the non-object `settings` case, and the "token is wrong, so only the token error" case. The summary lists all of these as behavior, but only one settings test exists.

8. **Test quality (`ConfigPlannerTest.php`)** — medium.
   - `test()->fx['team']->id ?? 0` hides a missing fixture: a bad fixture falls back to team 0 and may pass for the wrong reason. Use the real team ID from the helper.
   - The database test case is missing. `StandaloneDatabaseAdapter` was changed but has no test.
   - The Compose-warning test asserts only one path. Add a test for the "file not loaded, no warning" case, which the summary states as behavior.
   - The service test expects `$plan->warnings` to be `[]`. That could break when other warnings are added. Assert on the filtered list.

9. **Verification** — medium. I ran `ConfigPlannerTest.php`: 24 pass, 1 is skipped ("keydb has an adapter"), and the skip looks intentional. The colleague did not run the full suite, so the other `ProjectConfig` tests that rely on the `containers` and `settings` examples are unchecked (the memory-limit problem should be fixed rather than worked around). The `ConfigCoverageTest` failure on `local_file_volumes.variable_fs_path` is unexplained, and "fails without my changes" is not shown. Check it on the parent commit and report that.

10. **Change file** — low. The summary line "Accepted unknown … without an error" fits the Fixed rule, but the details are written in the past tense ("The plan fails…" is present tense, fine). The file name is truncated by the generator. The change file does not link an issue, which is optional. It should also mention the `docs/coolify-json.md` and JSON schema follow-up if that is expected.

11. **Docs and schema** — low. The colleague skipped the schema and docs update for the `settings` keys, which the task listed as optional. With the stricter plan, users cannot learn from the docs which keys are valid. Add it as a follow-up.

CHANGES REQUESTED

The QA specialist answered:

**Test report**

**Run**
- `ConfigPlannerTest.php`: 24 passed, 1 skipped. The skip is "it reports a resource type without an adapter → keydb has an adapter". It is a hard-coded skip in an existing test, not caused by this change.
- Every other file in `tests/Feature/ProjectConfig` (37 files), run one at a time with the memory limit lifted: all pass except `ConfigCoverageTest`.
- `ConfigCoverageTest` fails with `local_file_volumes.variable_fs_path` has no decision. It fails the same way at the base commit `b0d67ec`, so the change did not cause it.
- I did not run the full suite outside `ProjectConfig`. Pint was not re-run.

**Scenarios I probed**
I used a throwaway test, which I deleted afterwards.
- Infisical with valid settings: no errors.
- Infisical with an empty `project_id`: one error at `settings.project_id`.
- Infisical with no `settings`: two errors, for `project_id` and `environment`.
- Unknown token name: only the token error shows, with no settings errors.
- `settings` as a list or a string: one error at the `settings` path.
- Doppler with a key: "Unknown setting. This provider has no settings."
- `env.A.preview.containers` on a non-Compose application: error at the preview path.
- `containers` on a database: error.
- `containers` on an application with no build pack set: error.
- A Compose application whose file is not loaded: no error and no warning.
- Parser-level rejection of non-list or non-string `containers`: this was already in place and still works.

**Defects**
1. **Cosmetic, minor.** Required-field messages read "The settings.project id field is required." The path is correct, but the text comes from the validator attribute name, so it is awkward. Steps: set `secret_manager.settings` to `{project_id: ''}` on an Infisical source. Expected: a message like "project_id is required". Actual: "The settings.project id field is required."
2. **Repository hygiene.** `package-lock.json` (about 1,900 lines) is in the diff and is also staged. The summary does not mention it, and the change does not need it. It looks accidental, and the repo uses `aube`. I did not check whether it is tracked in `HEAD`.
3. I accidentally ran `git stash`, which removed the staged `package-lock.json`. I restored it with `git stash pop`, and the stash list is empty. The working tree is back to its original state.

**Not covered by any test**
- Doppler, Vault and unknown-provider settings.
- A missing required key, the "settings is not an object" case, and a bad token. I checked these only by hand.
- Database `containers`, `preview.containers`, and an application with no build pack set.
- Compose applications: an unloaded file producing no warning, and a database `secret_manager` with `checkRefs: false`.
- Service and database adapters with `secret_manager` settings.
- No test for the change file or Pint.

**Verdict: PASSED.** The new behavior works as described, and the only failing test fails the same way without the change. Please remove or explain `package-lock.json`.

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
