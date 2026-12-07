# Handoff - verifier (01)

**Role:** verifier
**Stage:** review (tlc-spec-lean, Review phase)

## State, checked by command

- HEAD: `6d5b00b`; `git status --short` prints nothing before this stage wrote its files. Both files written here are under `.specs/`, which `.git/info/exclude` ignores.
- Code changed by this stage: none. No commit made (the user asked for none; this stage changes no code, so standing order 1's commit does not apply).
- Verdict: **not accepted as it stands**. Details and evidence in `.specs/features/issue/review.md`.

## Tests run by this stage

- Nine touched test files: 237 passed, 2 failed. Both failures are in `ServerTransferCoverageTest`:
  - "every column ... has a reason": `LocalPersistentVolume.is_external` (not in this diff; pre-existing is plausible, baseline not re-run).
  - "every exported value arrives unchanged on the target": 12 rows for `EnvironmentVariable.compose_services`, caused by this change (fixture object normalized to a list on import), plus the `is_external` row. The builder's handoff said these failures were only about `is_external`; that is wrong.
- Related existing files, `php -d memory_limit=-1`: 664 passed, 1 failed. The failure is `ContentFilesBeforeComposeUpTest` "the server file sync checks all file storages with one server command" (2 SSH calls, 1 expected). Its code path (`getFilesystemVolumesFromServer`, bootstrap/helpers/services.php:295) is not in the diff. Not re-run on the baseline. The builder did not run this file.
- Without `memory_limit=-1`, `ServiceParserReferenceTest` runs out of memory in the templates loop.
- Parser fixtures: `git diff -U0 314b3b6 HEAD -- tests/Fixtures/parser/expected/` changes only `env_file` lines.

## What is next

- Fix pass (one pass, per review.md and the standing orders), in this order:
  1. Decide finding 1: scoped build-time keys reach every service's build, through the global `--build-arg` list (default path) and the global `build.secrets` loop of `add_build_secrets_to_compose()` (BuildKit path). The builder's D9 is confirmed and is wider. Recommended fix: scoped keys only per service.
  2. Fix the test fixture for finding 2 (`EnvironmentVariable.compose_services` value in `ServerTransferCoverageTest`) and correct the claim in `builder-01.md`.
  3. Add a test for `save_compose_service_environment_files()` (finding 3).
  4. Ask the user about finding 4 (raw Compose applications accept a scope that has no effect): refuse, hide, or document.
  5. Add 403 and cross-team tests for the new field (finding 7); the `checked` and `wire:key` items (finding 8) if time allows.
  6. Run `ContentFilesBeforeComposeUpTest` on the baseline to settle finding 6.
- Not done by this stage: browser checks (standing order 4), any deploy with SSH (no docker here), `scripts/transfer-test`, the baseline run of the two failures above.
- The `**Review:**` and `**Fix pass:**` lines in `plan.md` are the builder's and the fix pass's to write; this stage left `plan.md` unchanged.
