# Handoff — planner-01

Stage: **Plan** (tlc-spec-lean). Role: planner.

## State (checked by command)

- HEAD: `2e38808` (branch `main`, not the `next` @ 4b64e01 the report cites — the code the report points at is present here).
- Working tree: clean (`git status --porcelain` empty). This stage changed no code, so nothing was committed.
- Tests run: none — the plan stage touches no code, and standing order 3 runs tests only on files touched before a commit.

## What this stage produced

- `.specs/features/issue/plan.md` — the plan. Validates clean: `python3 .claude/skills/tlc-spec-lean/scripts/validate_plan.py issue` → 0 errors, 0 warnings.
- `.specs/features/issue/decisions.md` — one decision logged (the request's "Optional" JSON schema + docs listing left out of scope).
- `request.md` (already present, verbatim) is the binding source; its `## Interface the change must expose` section drives the criteria.

## The work (from plan.md)

Two slices, both backend validation only — no screen, no new surface.

- **S1 (P1)** — `env.*.containers` name checks:
  - `ServiceAdapter::validate`: one error per unknown name vs `compose`/`template`.
  - `ApplicationAdapter::validate`: one error per env entry with `containers` when pack is not `dockercompose`.
  - `StandaloneDatabaseAdapter::validate`: one error per env entry with `containers`.
  - `ConfigPlanner`: for a `dockercompose` application whose stored model has a loaded Compose file, one warning string per unknown name (reuse `composeServiceNamesForEnvironmentScope`); no error, no warning when the file is not loaded.
  - Warning format: starts with `resources.<key>.env.<NAME>.containers`, unknown name in double quotes, known names never quoted.
- **S2 (P2)** — `secret_manager.settings` per provider: in `SecretManager::errors`, resolve the named token with `NamedCredentials::find` and reuse `ResourceSecretManager::settingsRules`; one error per unknown or missing field at `resources.<key>.secret_manager.settings.<field>` (list form: `...secret_manager.<index>.settings.<field>`). No settings error when the token does not resolve.

Reuse, do not duplicate: `ResourceSecretManager::settingsRules` is the single source of truth for settings rules (keeps plan/API/UI in sync).

Tests (follow existing conventions; homes named in the plan's criteria examples):
- service containers errors → `tests/Feature/ProjectConfig/ServiceAdapterTest.php` (`servicePlan`).
- Compose-application warning + non-Compose application error → `tests/Feature/ProjectConfig/ConfigPlannerTest.php` (needs a compose-application fixture like `plannerApp` with `build_pack='dockercompose'` + `docker_compose_raw`).
- database non-Compose error → `tests/Feature/ProjectConfig/DatabaseAdaptersTest.php` (`dbPlan`).
- secret_manager settings errors → `tests/Feature/ProjectConfig/ChildRecordsWriteTest.php` (existing `validate()` + `IntegrationToken::factory()` pattern).

## Not done (and why)

- No build, no code, no tests — plan stage only.
- No card, ticket, PR, push, deploy, or browser — this repository has no ticket system and no running app in this run (standing order 4).
- The request's "Optional" JSON schema + docs listing of settings keys is out of scope (decision 1).

## Next

Build stage: implement S1 then S2 per `plan.md`, one commit per slice, run the affected tests. The approval line already reads `**Approved**: unattended run - no developer available`, so the build may proceed without a human.
