# Handoff: reviewer-01

## State (checked by command)

- HEAD: `6d5b00b` (branch `main`). No commit made in this session.
- Working tree: clean before this stage. This stage wrote two untracked files under `.specs/` only: `.specs/features/issue/code-review.md` and this file. No source file changed.
- Review range: `314b3b6..6d5b00b`.

## Tests run (this session, read-only)

| Command | Result |
| --- | --- |
| `vendor/bin/pest` on ComposeServiceEnvironmentScopeTest, EnvDevViewContainersFlagTest, Api/ComposeServiceScopeApiTest, EnvironmentVariableContainerScopeTest, EnvironmentVariableDevViewContainersTest, ServiceComposeEnvironmentFilesTest, ServerTransferExporterImporterTest | 149 passed, 584 assertions |
| `vendor/bin/pest tests/Unit/ServerTransfer/ServerTransferCoverageTest.php` | 46 passed, 2 failed (see review findings 8 and 9) |
| `vendor/bin/pest` on ServerTransferCoverageTest + ServiceParserReferenceTest | 447 passed, 2 failed; output truncated, parser golden result not confirmed |

## Findings

Full list with file, line, evidence and fix suggestions: `.specs/features/issue/code-review.md`.

- 1 important: a build-time variable limited to one service is still passed as a global `--build-arg` to every service's build.
- 2 important: a multi-line scoped value leaks its continuation lines into every other service's env file.
- 3 low: the Livewire scope check is skipped when the Compose file has no services (no error, no name check; the API refuses).
- 4 low: `containers=` is silently not saved for multi-line and shown-once variables in the developer view.
- 5 low: the Compose YAML is parsed once per variable row.
- 6 nit: Application Compose files replace the user's own `env_file` entries (pre-existing behavior, but the two parsers now differ).
- 7 nit: one SSH write per service env file.
- 8 important (CI): the transfer round-trip test fails on the new `compose_services` column, because its fuzz value is not a list.
- 9 pre-existing (inferred, base not run): `LocalPersistentVolume.is_external` is not in the transfer bundle, so the coverage test fails.

## Next

- The fix pass (one pass, `cdv-apply-review`) should take findings 1, 2 and 8 first, then 3 and 4, and decide on 9 separately (not this change).
- Each fix needs a regression test: a scoped build argument absent from the global build command, a multi-line scoped value in the job and the Service env files, and a Livewire empty-selection case with no services.

## Not done

- No code changed, no commit, no push, no ticket, no pull request, no browser (standing orders 4 and 5).
- `tests/Feature/ServiceParserReferenceTest.php` not confirmed on its own.
- The `use_build_secrets` build path was not traced (finding 1 covers only the `--build-arg` path).
- Base commit not run to confirm finding 9.
- Decisions: none logged; no product question came up in this stage.
- The skill's comment-file output (`<pr_review_dir_prefix>`, `verify-anchors.sh`, GitHub posting) was not produced: the standing orders name `code-review.md` as the output, and this run has no PR, so the findings were written there with file and line anchors instead.
