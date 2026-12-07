# Handoff - builder (01)

**Role:** builder
**Stage:** build (tlc-spec-lean, Build phase)

## State, checked by command

- HEAD: `6d5b00b`; `git status --short` prints nothing (clean tree)
- Commits of this stage (oldest first), on top of `314b3b6`:
  - `bae7d61` feat(env): limit an application variable to Compose services (S1)
  - `3fa62f5` feat(service): give each one-click service container its own env file (S2)
  - `ab80fa4` feat(env): choose the Compose containers of a variable on its page (S3)
  - `13aeabb` feat(env): limit variables with containers= in the developer view (S4)
  - `a75ed71` docs(transfer): list a limited environment variable in the coverage checklist (S5)
  - `6d5b00b` test(env): rename a test helper that clashed with a Unit test
- Committer identity: no git identity was configured, so these commits use `Claude (build stage) <noreply@anthropic.com>` set per command with `-c`. No config was changed. No `Co-Authored-By` trailer.
- Tests, last run on the final tree (`vendor/bin/pest` on the touched files, 14 files, memory_limit=-1): **462 passed, 2 failed**. The 2 failures are `Tests\Unit\ServerTransfer\ServerTransferCoverageTest` ("every column ... has a reason" and "every exported value arrives unchanged"), both about `LocalPersistentVolume.is_external`. They fail the same way on the baseline commit `314b3b6` (checked with a stash), so they predate this work.
- Parser golden test: `tests/Feature/ServiceParserReferenceTest.php` passes (401) after `UPDATE_PARSER_SNAPSHOTS=1`. `./scripts/parser-snapshot-diff baseline` showed only `env_file` lines changed (checked every `+`/`-` line of the diff).
- Service-related suites (44 files, 751 tests) passed at S2.
- Pre-existing, not touched: 5 tests in `tests/Unit/ApplicationDeployment*` and `ApplicationDeploymentJobCommitResolutionTest` fail on the baseline (Mockery expectations and a facade root), same before and after.
- Formatter: `vendor/bin/pint --dirty` run before every commit.
- Change files written with `scripts/change.sh`: `.changes/added-the-choice-of-compose-services.md` and `.changes/fixed-compose-containers-receiving-every-environment.md`.

## What the build delivered, against the plan

- S1 (criteria 1-14): migration `compose_services` (nullable JSON); model fillable/cast/normalization and preview copy; helpers in `bootstrap/helpers/shared.php`; deploy job writes `.coolify.<name>.env` per service in workdir and configuration dir and sets `env_file`; API application and service env routes (POST, PATCH, bulk; bulk validates before writing); `ApplicationConfigurationSnapshot` reports a scope change as redeploy; transfer export/import round-trips the scope.
- S2 (criteria 1-6): `Service::saveComposeConfigs()` writes per-service files between the `.env` temp write and its `mv`, so the existing test ordering holds; `serviceParser()` sets `env_file` to the per-service file.
- S3 (criteria 1-10): Livewire `Show` has `allContainers` and `compose_services`, validation, the warnings, the row badge with `title=`; `x-forms.checkbox` now quotes `value`.
- S4 (criteria 1-5): `containers=` in `parseEnvDevView` (only when the flag is allowed) and `formatEnvVariableForDevView`; `All::submit` refuses unknown names before saving.
- S5: transfer doc row, change files.

## Decisions taken (in decisions.md, D6-D9)

- D6: POST env route of an application returns `compose_services` next to `uuid`.
- D7: bulk requests validate every item before the first write.
- D8: the Service API is in S1 (same controller methods as the application API).
- D9: build args: see the open point below.
- Earlier: D1-D5 from the planner (Services in scope, raw Compose out of scope, COOLIFY_* unscoped, no backfill, layout unchanged).

## Not done / open

- No browser QA: standing order 4 (no browser in this run). Screens were tested through Livewire component tests only, not looked at. The Containers field, the badge and the warnings are unverified in a real page.
- No live deploy and no SSH end-to-end. The deploy job change is covered by unit tests of its helpers and of `scope_compose_service_environment()`, not of the file writes in `save_compose_service_environment_files()` (they need SSH). `scripts/transfer-test` not run (no two dev instances here).
- Open point (D9): the compose build still passes every build key on the command line (`--build-arg KEY`). A scoped build key is added to its service's `build.args`, but I did not check whether compose hands it to services that do not declare it. Needs a look before a release.
- `applicationParser()` still writes `env_file: .env` into the parsed (UI-visible) compose. The deploy job replaces it, so the deployed file is right, but the displayed compose is not. Not in the plan's surface; left alone.
- Raw Compose deployments (`is_raw_compose_deployment_enabled`): no scope enforcement (D2, as planned).
- MCP tools do not return or set the scope (out of scope in the plan).
- Commit subjects for S1-S3 do not carry the "(S#, criteria n-m)" suffix that build.md suggests; the bodies say what changed.
- Snapshot run: the first `parser-snapshot-diff save` was killed mid-run and left a `tests/Fixtures/parser/expected/templates` folder. It was removed and the save was rerun to completion. The expected reference files were regenerated only by the `UPDATE_PARSER_SNAPSHOTS=1` run and are reviewed (env_file lines only).

## What is next

- Review stage (not run here, per standing order 5): the review reads the commits above against plan.md. Start with D9 and the untested file-writing method.
- Browser QA is for the user, with the app running: the variable page (S3) and the developer view (S4) at the plan's widths, and one Compose deploy with a limited variable (check that the service's container has only its own variables in `docker exec <container> env`).
