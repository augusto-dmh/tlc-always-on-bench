# Handoff — reviewer-01

Stage: **Code review** (bugs and regressions, single pass). Role: reviewer. Next: the fix pass (one pass, per the run's `cdv-apply-review`/fix stage).

## State (checked by command)

- HEAD: `902dc9d` (branch `main`), three commits on top of `2e38808`:
  - `5da3da2` `feat(project-config): check env containers names in the plan (S1, 1-6)`
  - `e69084f` `feat(project-config): check secret manager settings in the plan`
  - `902dc9d` `chore(project-config): add change file for the plan validation fix`
- Working tree: clean (`git status --porcelain` empty). I wrote only `.specs/features/issue/code-review.md` (and this handoff), both under `.specs/` and gitignored — no code changed, no commit made (standing order 5).

## Tests run

- `vendor/bin/pest tests/Feature/ProjectConfig/ConfigPlannerTest.php tests/Feature/ProjectConfig/ServiceAdapterTest.php tests/Feature/ProjectConfig/DatabaseAdaptersTest.php tests/Feature/ProjectConfig/ChildRecordsWriteTest.php --compact` → **92 passed, 1 skipped (246 assertions)**.
- Not run: the full suite (standing order 3 — only the touched files). Did not run Pint (review must not change code).

## Verdict

The feature is implemented correctly against the request interface: error vs warning split is right, the warning string starts with `resources.<key>.env.<NAME>.containers` and quotes the unknown name, and `secret_manager.settings` yields exactly one error per wrong/missing field. Four findings, all non-blocking; details in `.specs/features/issue/code-review.md`:

1. 🟠 `env.<NAME>.preview.containers` is not validated anywhere — the same silent-scope bug, one level deeper (schema + `writeRow` accept and store it; the three adapters + `containerWarnings` only read `$entry['containers']`).
2. 🟡 `containerWarnings` computes against the old model during a type conversion (service → compose application).
3. 🟡 No test covers the `preview` case (consequence of 1).
4. 🧹 Unused import `use App\Models\Application;` in `ConfigPlanner.php:6`.

## Not done (and why)

- No code changes, no commit (the code review never changes code — standing order 5).
- Did not read `.specs/features/issue/review.md` (the plan review), per the stage instructions.
- No card, ticket, PR, push, deploy, or browser (standing order 4).

## Next

Fix pass (one pass): take the findings above (optionally alongside the plan review in `review.md`), apply the ones agreed — in practice the nitpick (unused import) and the `preview.containers` gap if in scope — then commit, run the touched tests plus Pint, and write the next handoff. Findings 1–3 are non-blocking for merge; none prevent the feature from landing.
