# Handoff - verifier (session 01)

## Role
verifier

## Stage
Review of `.claude/skills/tlc-spec-lean/references/review.md` for `.specs/features/issue/request.md` and `plan.md`. Read-only on the code: no code change, no commit. Verdict and findings are in `.specs/features/issue/review.md`.

## State checked by command
- HEAD: `7e6fee6`, six commits on top of `2bc6e95 Starting point`, as the builder left them.
- `git status`: clean for tracked files. `.specs/` is git-ignored, so this handoff and `review.md` are not committed (standing order 1 says commit only when the stage changes code; this stage does not).
- Plan line `**Review:**` in `plan.md` left as the planner/builder wrote it (`not yet sent`). It is the sender's line, not the reviewer's; the fix pass sets it.
- Tests (run in `/work`):
  - Feature/unit tests the builder added: 10 + 7 + 1 + 9 + 5 = 32 passed.
  - `ServerTransferExporterImporterTest`: 92 passed.
  - `ServiceParserReferenceTest`: 401 passed.
  - `ServerTransferCoverageTest`: 2 failed (`every column…`, `every exported value…`). Same two fail on the base commit in an isolated copy with its own autoloader. Pre-existing, cause is `LocalPersistentVolume.is_external`.
  - Existing env, dev-view, deployment and Compose tests (209 cases in one run): 1 failed, `ContentFilesBeforeComposeUpTest > the server file sync checks all file storages with one server command`. Fails identically on the base commit. Pre-existing.
- The base copy `/tmp/base-review` was removed after use.

## What is next
The fix pass (one pass, the same rules as the build). The fixer reads `review.md` and decides on each finding:
1. Developer decision needed: a one-click service's declared `env_file` entries are now dropped (`parsers.php`, five golden fixtures lose `custom.env`). Not in the plan's assumptions as written.
2. Developer decision needed: a scope set on a production variable does not reach its preview copy (`EnvironmentVariable` `created` hook only).
3. Developer decision needed: raw Compose resources show the scope as enforced but the raw path does not enforce it. The UI and API do not check `is_raw_compose_deployment_enabled`.
4. Tests missing for the per-service writer `save_compose_service_environment_files()` (criteria 6, 7), the preview copy (10), the Service PATCH and bulk (16), and the two warning texts of criterion 26.
5. OpenAPI request schemas do not list `compose_services`; nit: duplicate `$returnedEnvs = collect();` at `ApplicationsController.php:4516`.

## Not done, and why
- No browser check of the screen. Standing order 4: no running app in this run. Criteria 22-29 are checked by Livewire tests and by reading the Blade view only.
- No `scripts/transfer-test/` end-to-end run and no real `docker compose` run: no dev instances in this run.
- `vendor/bin/pint --test` not run (the project rules say to run the formatter, not the test mode; no code was changed, so there is nothing new to format).
- Full suite not run (standing order 3: tests of the touched files). The user's own `php artisan test --compact` run is still needed before a release.
- No decision was taken on findings 1-3: they are product decisions and are listed for the developer, not for the fix pass to pick silently.
