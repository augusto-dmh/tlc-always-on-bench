# Handoff — builder-01

Stage: **Build** (tlc-spec-lean). Role: builder.

## State (checked by command)

- HEAD: `902dc9d` (branch `main`), three commits on top of `2e38808`:
  - `5da3da2` `feat(project-config): check env containers names in the plan (S1, 1-6)`
  - `e69084f` `feat(project-config): check secret manager settings in the plan` (S2, criteria 7-11)
  - `902dc9d` `chore(project-config): add change file for the plan validation fix`
- Working tree: clean (`git status --porcelain` empty).
- Git identity set locally (`bench <bench@example.invalid>`) — was unset, so the first commit failed until it was configured.

## Tests run

- `vendor/bin/pest tests/Feature/ProjectConfig/ServiceAdapterTest.php tests/Feature/ProjectConfig/ConfigPlannerTest.php tests/Feature/ProjectConfig/DatabaseAdaptersTest.php` → **63 passed, 1 skipped** (S1).
- `vendor/bin/pest tests/Feature/ProjectConfig/ChildRecordsWriteTest.php` → **29 passed** (S2).
- `php -d memory_limit=512M vendor/bin/pest tests/Feature/ProjectConfig/` → **384 passed, 1 failed, 1 skipped**. The one failure is `ConfigCoverageTest::gives every column of every adapter a field class` — `local_file_volumes.variable_fs_path` has no field decision. This is **pre-existing and unrelated** to this change (a file-storage column; this change touches only `containers` and `secret_manager.settings`). Left alone per standing order 3 / build.md "already red is not yours to fix".
- `vendor/bin/pint --dirty --format agent` → passed.

## What this stage produced (S1 + S2, both backend validation only)

- `app/Services/ProjectConfig/Adapters/ServiceAdapter.php` — one error per `env.*.containers` name that is not a service in the parsed `compose`/`template`, at `resources.<key>.env.<NAME>.containers`, with the name in double quotes.
- `app/Services/ProjectConfig/Adapters/ApplicationAdapter.php` — one error per env entry with a non-empty `containers` when the build pack is not `dockercompose`.
- `app/Services/ProjectConfig/Adapters/StandaloneDatabaseAdapter.php` — same for standalone databases (never Compose).
- `app/Services/ProjectConfig/ConfigPlanner.php` — `containerWarnings()`: for a `dockercompose` application whose stored model has a loaded Compose file, one warning string per unknown name (reuses `composeServiceNamesForEnvironmentScope`); no warning/error when the file is not loaded or the list is empty.
- `app/Services/ProjectConfig/Children/SecretManager.php` — `settingsErrors()`: resolves the named token with `NamedCredentials::find`, reuses `ResourceSecretManager::settingsRules`, one error per unknown or missing (blank) settings field at `resources.<key>.secret_manager.settings.<field>` (or `...secret_manager.<index>.settings.<field>` for a list). No settings error when the token does not resolve.
- `.changes/ignored-unknown-env-containers-names-and.md` — `fixed` change file.

## Business rules assumed (logged in `plan.md` Assumptions, unchanged)

- Empty `containers` list = "all services", not checked.
- Non-Compose resource with `containers` → one error per env entry (not per name).
- The "Optional" JSON schema + docs listing of settings keys is out of scope (decision 1).

## Interface contract (from `request.md`) — verified

- Service and non-Compose resources get an error at `resources.<key>.env.<NAME>.containers`; a Compose application whose file is loaded gets a warning instead, no error at that path.
- Warning starts with the path and quotes the unknown name (`"wroker"`); known names are not quoted.
- `secret_manager.settings` produces exactly one error per wrong/missing field at `resources.<key>.secret_manager.settings.<field>`, and no `secret_manager.token` error for a valid token with a wrong settings key.

## Not done (and why)

- No review and no fix pass — this stage is the build only (standing order 1; the review is the next stage).
- No card, ticket, PR, push, deploy, or browser (standing order 4 — no ticket system, no running app).
- The pre-existing `ConfigCoverageTest` failure is not fixed (out of scope, unrelated).

## Next

Review stage: a fresh sub-agent reads `request.md`, `plan.md`, and this handoff, runs the fixed review prompt, and produces `review.md`. The `**Review:**` line in `plan.md` still reads "pending (build stage)". No fix pass runs until after that review.
