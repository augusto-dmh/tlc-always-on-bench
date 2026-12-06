# Review — coolify.json plan checks `env.*.containers` names and `secret_manager.settings`

**Verdict: PASS.** Everything the request and the plan ask for is implemented, and implemented correctly. The three commits after `2e38808` (`5da3da2`, `e69084f`, `902dc9d`) plus the (clean) working tree fully cover S1 and S2. The tree is clean and no uncommitted work exists.

## What was checked

- Read `request.md` sentence by sentence, then the plan's 11 acceptance criteria, against the diff of the three commits.
- Confirmed the plan-time validation only (no write path, no migration, no new module), as the plan's "Shape"/"Landing" promise.
- Confirmed the plan reuses the existing `ResourceSecretManager::settingsRules()` (the same rules the API/UI use) and the existing `composeServiceNamesForEnvironmentScope()` helper.
- Ran the touched test files; ran the full `tests/Feature/ProjectConfig` directory; ran Pint `--test` on every changed PHP file.

## Test results

| Command | Result |
| --- | --- |
| `vendor/bin/pest tests/Feature/ProjectConfig/ConfigPlannerTest.php tests/Feature/ProjectConfig/ServiceAdapterTest.php tests/Feature/ProjectConfig/DatabaseAdaptersTest.php tests/Feature/ProjectConfig/ChildRecordsWriteTest.php` | **92 passed, 1 skipped** |
| `php -d memory_limit=512M vendor/bin/pest tests/Feature/ProjectConfig` | **384 passed, 1 failed, 1 skipped** (the failure is pre-existing and unrelated — see below) |
| `vendor/bin/pint --test --format agent <changed files>` | **passed** |

## Per-rule test assessment (would it fail if the rule were wrong?)

**S1 — `env.*.containers`**

1. *Service, unknown name → one error per name at `resources.<key>.env.<NAME>.containers`, name in double quotes; known names → no error.*
   Test: `ServiceAdapterTest` → "checks containers names against the Compose services" (asserts `['wroker']` → exactly `['resources.s.env.QUEUE_URL.containers']` with `"wroker"` in the message, `['web','worker']` and `[]` → no errors). **Would fail if wrong:** yes — removing the check makes `['wroker']` produce no error; quoting the name wrongly or flagging known names also fails. Note the test uses `web`/`worker` as services instead of the plan's `app`/`worker`, but the semantics are identical.

2. *Non-Compose application, or a standalone database, with `containers` → one error.*
   Tests: `ConfigPlannerTest` → "rejects containers on an application that is not Docker Compose" (`resources.api.env.URL.containers`), and `DatabaseAdaptersTest` → "rejects containers on a database variable" (`resources.db.env.URL.containers`). **Would fail if wrong:** yes — without the adapter check the error path would be absent; the dockercompose-exemption is also exercised separately so a too-broad check would be caught.

3. *dockercompose application with a loaded Compose file and an unknown name → one warning, no error.*
   Test: `ConfigPlannerTest` → "warns about a containers name not in the loaded Compose file of a compose application" (asserts the exact warning string and asserts the error path is absent). **Would fail if wrong:** yes — it pins both the warning presence and the absence of an error at the same path.

4. *Warning format (starts with the path, unknown name in double quotes, known names not quoted).*
   Same test as #3 asserts the exact full string `resources.api.env.QUEUE_URL.containers: The Compose file has no service "wroker".`, which forces the path prefix and the quoted unknown name and excludes any quoted known name. **Would fail if wrong:** yes.

5. *dockercompose application with no loaded Compose file → no error or warning.*
   Test: `ConfigPlannerTest` → "does not warn about containers when a compose application has no loaded Compose file" (warnings empty, error path absent). **Would fail if wrong:** yes.

6. *Empty `containers` list → no error or warning.*
   Tests: `ConfigPlannerTest` → "does not warn about an empty containers list" (both warnings empty and error path absent), and `ServiceAdapterTest`'s `$errors([]) === []`. **Would fail if wrong:** yes.

**S2 — `secret_manager.settings`**

7. *Unknown settings key → one error at the object path or the indexed list path.*
   Tests: `ChildRecordsWriteTest` → "rejects unknown and missing secret manager settings for the provider of the token" (`secretPath` → `resources.api.secret_manager.settings.secretPath`) and "reports secret manager settings errors at the indexed path for a list source" (`resources.api.secret_manager.1.settings.secretPath`). **Would fail if wrong:** yes — the assertions are exact (`toBe`), so a wrong field name, a missing check, or a wrong index fails.

8. *Required settings field absent/blank → one error.*
   Same test asserts Infisical without `environment` → `resources.api.secret_manager.settings.environment`, and Vault without `path` → `resources.api.secret_manager.settings.path`. **Would fail if wrong:** yes.

9. *Exactly one error per wrong/missing field, no other error under `secret_manager`.*
   Same test asserts `->toBe(['resources.api.secret_manager.settings.secretPath'])` — an exact single-element array, so an extra token error or a duplicated settings error fails. **Would fail if wrong:** yes.

10. *Settings match the provider rules → no `secret_manager.settings` error.*
    Same test asserts the `secret_path` (correct key) case → `toBe([])`. **Would fail if wrong:** yes.

11. *Token that does not resolve → only the existing token error, no settings error.*
    Same test asserts `'nope'` → `['resources.api.secret_manager.token']` (no settings error). **Would fail if wrong:** yes.

## Problems found

1. **Unused import (nit, not a bug).** `app/Services/ProjectConfig/ConfigPlanner.php:6` adds `use App\Models\Application;` but the new `containerWarnings()` method works through the global `composeServiceNamesForEnvironmentScope()` helper and `Model`, and never references `Application`. It is dead code. Pint does not flag it (its Laravel preset does not remove unused imports). Cosmetic only; no functional impact.

2. **Pre-existing, unrelated test failure (not caused by this change).** `tests/Feature/ProjectConfig/ConfigCoverageTest.php:32` fails with "application has columns with no decision" for `local_file_volumes.variable_fs_path`. This is about the `FileStorages` field map (`app/Services/ProjectConfig/Children/FileStorages.php`) vs the `LocalFileVolume` model (`variable_fs_path` column), neither of which this change touches (the last commit touching them is the base `2e38808`). It is outside this feature's scope and should not be fixed as part of this change's fix pass.

No other problems found. The change file (`.changes/ignored-unknown-env-containers-names-and.md`, `type: fixed`) conforms to the repository's change-file format and wording rules.
