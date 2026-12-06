# Code review — coolify.json plan checks for `env.*.containers` and `secret_manager.settings`

Reviewed commits after `2e38808`:

- `5da3da2` feat(project-config): check env containers names in the plan (S1, 1-6)
- `e69084f` feat(project-config): check secret manager settings in the plan
- `902dc9d` chore(project-config): add change file for the plan validation fix

## State checked

- Branch `main`, tree clean, no uncommitted files.
- Diff `2e38808..HEAD`: 10 files, +178/-1 (3 adapters, `ConfigPlanner`, `SecretManager`, a change file, 4 test files).
- Tests run (touched files only, per standing orders): `vendor/bin/pest tests/Feature/ProjectConfig/ConfigPlannerTest.php tests/Feature/ProjectConfig/ServiceAdapterTest.php tests/Feature/ProjectConfig/DatabaseAdaptersTest.php tests/Feature/ProjectConfig/ChildRecordsWriteTest.php --compact` → **92 passed, 1 skipped (246 assertions)**.
- Did not read `.specs/features/issue/review.md` (per instructions). Full suite not run (standing orders: only the files touched).

## What the change does, in brief

- `ServiceAdapter::validate` rejects a `containers` name that is not a service of the parsed Compose/template (error at `resources.<key>.env.<NAME>.containers`).
- `ApplicationAdapter::validate` and `StandaloneDatabaseAdapter::validate` reject `containers` on any resource that is not Docker Compose.
- `ConfigPlanner::containerWarnings` adds a non-blocking warning (not an error) for a Docker Compose application whose loaded Compose file is missing a `containers` name.
- `SecretManager::errors` now validates `settings` against `ResourceSecretManager::settingsRules` for the named token: one error per unknown or missing required field at `resources.<key>.secret_manager.settings.<field>`.

The core behavior matches the request interface (error vs warning split, path format, one error per field). Two gaps follow.

---

## Findings

### 1. `env.<NAME>.preview.containers` escapes every new check — same silent-failure bug, one level deeper

- Severity: 🟠 Medium · Category: bug
- Files/lines: `app/Services/ProjectConfig/Adapters/ApplicationAdapter.php:440`, `app/Services/ProjectConfig/Adapters/ServiceAdapter.php:372`, `app/Services/ProjectConfig/Adapters/StandaloneDatabaseAdapter.php:359`, `app/Services/ProjectConfig/ConfigPlanner.php:401`

**Evidence**

All four new checks iterate `$desired['env'][$name]` and read only `$entry['containers']`:

```php
// ApplicationAdapter.php:440 — and the identical shape in the other three sites
foreach (($desired['env'] ?? []) as $name => $entry) {
    if (filled($entry['containers'] ?? [])) { ... }
}
```

None of them inspects `$entry['preview']['containers']`. But the preview sub-entry is a first-class holder of `containers`:

- The parser accepts `containers` inside `preview`: `app/Services/ProjectConfig/ConfigParser.php:273-279` calls `checkEnvEntry` recursively for `preview` and the `containers` check is not gated by `allowPreview`.
- The writer stores it: `app/Services/ProjectConfig/Children/EnvironmentVariables.php:204` (`$row->compose_services = $entry['containers'] ?? null;` runs for preview rows too, via the `preview` branch of `write`).
- It round-trips: `EnvironmentVariables::entry()` emits `containers` for preview rows, and `copyToPreview` copies `compose_services` from production.

So `{"env": {"QUEUE_URL": {"value": "...", "preview": {"value": "...", "containers": ["wroker"]}}}}` plans and applies with no error and no warning, and the preview variable is silently scoped to no container — exactly the failure mode the issue fixes, for the preview copy. The same gap also means `containers` inside `preview` on a non-Compose application is not rejected.

**Fix sugerido:** extend the three adapter loops and `ConfigPlanner::containerWarnings` to also walk `$entry['preview']['containers']` (the same `filled`/`in_array` logic, with the warning path `resources.<key>.env.<NAME>.preview.containers`), matching how the schema and `EnvironmentVariables` already treat the preview entry as an env entry of its own.

### 2. `containerWarnings` computes against the old model during a type conversion

- Severity: 🟡 Low · Category: bug
- File/line: `app/Services/ProjectConfig/ConfigPlanner.php:395` (`$available = composeServiceNamesForEnvironmentScope($model);`)

**Evidence**

`containerWarnings` is invoked with `$current[1] ?? null` at `ConfigPlanner.php:107`, before the type-change branch at `ConfigPlanner.php:120-124`. When a resource key changes type — e.g. a `service` converted to a Docker Compose `application` — `$desired['type']` is `application` and `$desired['build']['pack']` is `dockercompose`, so the guard passes, but `$model` is still the old `Service`. `composeServiceNamesForEnvironmentScope` then returns the *old service's* compose names (its `instanceof Service` branch), so the warning is computed against the wrong compose file. Since a converted-to-Compose application has no loaded file yet, the correct result is "no warning"; instead a spurious (or wrongly absent) warning can be emitted. Impact is low because warnings are non-blocking, but the message can be misleading.

**Fix sugerido:** guard the warning to the current model being the same resource, e.g. `$model instanceof Application` (with `build_pack === 'dockercompose'`) before calling `composeServiceNamesForEnvironmentScope`, so a type conversion that has not loaded the new Compose file yields no warning.

### 3. No test covers the `preview` case (consequence of finding 1)

- Severity: 🟡 Low · Category: tests
- File/line: `tests/Feature/ProjectConfig/ConfigPlannerTest.php:237` (the new warning tests) and `tests/Feature/ProjectConfig/ServiceAdapterTest.php:151`

The new tests exercise production `containers` only (`wroker`, `web`/`worker`, empty list, non-Compose resource). There is no case with `containers` under `preview`, which is why finding 1 slipped through. Once finding 1 is fixed, add a regression test for a typo in `preview.containers` (error on a service, warning on a loaded Compose application).

---

### 4. Unused import left by the `ConfigPlanner` change

- Severity: 🧹 Nitpick · Category: maintainability
- File/line: `app/Services/ProjectConfig/ConfigPlanner.php:6` (`use App\Models\Application;`)

**Evidence**

The diff adds `use App\Models\Application;`, but `containerWarnings` never references the `Application` class — it uses the global `composeServiceNamesForEnvironmentScope()` helper and compares `$desired['type']` to the string `'application'`. `grep` for `Application` in the file returns only this import line.

**Fix sugerido:** remove the unused `use App\Models\Application;` import. (Pint does not flag unused imports, so it does not surface on format.)

---

## Not flagged

- Doppler `service`/`null` token types return `[]` from `settingsRules`, so any provided settings are reported as unknown. This is the same rule set the API and UI already use (`ResourceSecretManager::settingsRules`), so it is consistent behavior, not a regression introduced here.
- The double error when `build.pack` is missing and `containers` is set (`ApplicationAdapter.php:426` + `:439`) is harmless and self-consistent.
