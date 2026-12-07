# Handoff: reviewer, stage 1 (code review)

Role: reviewer

## State (checked by command)

- HEAD: `7e6fee6` (`docs(env): list scoped variables in the transfer coverage`)
- Tree: clean before this stage (`git status --short` empty). After this stage the only new file is `.specs/features/issue/code-review.md` and this handoff, both untracked. No source file was changed and no commit was made.
- Tests run in this stage (read-only, no code change):
  - `vendor/bin/pest tests/Unit/ComposeServiceEnvironmentScopeTest.php tests/Feature/ServiceComposeEnvironmentFilesTest.php tests/Feature/Api/ComposeServiceEnvironmentScopeApiTest.php`: 18 passed, 47 assertions.
- Not run: ServerTransfer tests, the Livewire scope tests, `ServiceParserReferenceTest`, the full suite.

## Result

`.specs/features/issue/code-review.md` holds six findings, ordered by severity:

1. Raw Compose apps: a scope is saved and shown but not enforced (important).
2. Preview deployments keep the scope from creation and do not follow production changes (important).
3. Bulk API: a malformed `compose_services` can save earlier items and still return 422 (medium; spec says no write on rejection).
4. Build secrets on: a scoped build-time variable reaches every service's build (medium; a decision to confirm, the test locks it in).
5. Services lose user-declared `env_file` entries; the golden file was regenerated without a note (medium; not in the spec).
6. Nit: static cache in `composeServiceNamesForEnvironmentScope()` (low).

## What is next

- The fix pass (one pass, per the plan) takes the code-review list together with the plan review. Findings 1, 2 and 3 are concrete defects with a test gap each. Finding 5 needs a decision: keep the user's entries, or record that they are dropped. Finding 4 is a product decision for the developer; under the unattended run, the recommended option is to refuse scoping of buildtime variables while build secrets are on, and log that in `decisions.md`.

## What was not done

- The reviewer did not read `.specs/features/issue/review.md` (plan review), per the standing orders.
- No browser check, no live Compose deployment, no real build with `docker compose`. Claims are from reading the code, and the evidence for each finding is in the review file.
- The reviewer did not verify whether `docker compose build` tolerates an `env_file` that is written after the build (the env files are written at `ApplicationDeploymentJob.php:988-991`, after `build_docker_compose_images`). The old `.env` had the same ordering, so this is probably not a new risk, but it was not verified.
- Changelog wording was not checked against the change-file rules beyond a read.
