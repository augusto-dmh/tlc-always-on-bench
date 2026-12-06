# Review

Reviewed HEAD 33cc146 (3 commits after 73084b0, clean tree). Read the diff against request.md and plan.md.

## Verdict

The request and criteria 1-14 are implemented and correct. The remaining issues are test gaps, not defects.

## Checked

- `vendor/bin/pest tests/Feature/ProjectConfig` (needs `php -d memory_limit=2G`; the default 128M runs out): 390 passed, 1 skipped, 1 failed.
- The failure is `ConfigCoverageTest > gives every column of every adapter a field class` (`local_file_volumes.variable_fs_path`). It fails the same way on 73084b0, so it is pre-existing and unrelated.
- The "published schema in sync" test passes with the regenerated `public/schemas/coolify.v1.json`. The diff there is the 7 provider keys repeated per resource type, with `additionalProperties: false`.

## Rule by rule: would the test fail if the rule were wrong?

- 1, 2, 3, 5, 6 (per-field settings errors, list-form path, missing and unknown together, not an object, Doppler): each has an exact-array `toBe` on the error paths. Breaking the key list, the required rule or the one-error-per-field shape would fail them. Strong.
- 4 (token not found gives only the token error): tested with `toBe(['...token'])`. The "token is not a team token" branch is not tested. It relies on `NamedCredentials::error`.
- 7 (applies to services and databases): only the application path is tested. The service and database adapters already called `SecretManager::errors`, so the shared code is covered, but nothing proves the wiring on those two adapters. Minor gap.
- 8 (containers on a database and on a non-compose application): `toContain` on both paths. It would fail if either check were dropped. The `.preview.containers` path is tested only for services (criterion 9), not for the error of criterion 8. Minor.
- 9 (service names): checks the exact paths, including preview, that the message names `"wroker"`, and that `["worker"]` and `[]` give no error. Strong.
- 10 (unparseable Compose gives no containers error): tested with `not->toContain`. It would fail if the check ran without names. OK.
- 11 (warning, one per unknown name, quoted, no error): asserts the count is 1, that `"wroker"` is quoted and `"worker"` is not, and that there is no error. Strong. Its `.preview` warning path is untested.
- 12 (new or unloaded application gives nothing): both cases are tested. OK.
- 13 (template plan gives no warning): no test. It holds only through the existing `$ctx->template ? [] : ...` expression. Weak coverage: a regression there would not fail any new test.
- Assumption "warn only when the stored model is already Docker Compose" (`$model->build_pack !== 'dockercompose'` guard in `ConfigPlanner::containerWarnings`): no test. Removing the guard would not fail anything.
- 14 (schema and docs): the sync test covers the schema. The docs were read and match the rules (the Doppler service token has no keys; `secret_path` is optional).

## Findings

None are defects. Test-gap nits:

1. No test for criterion 13 (template plan gives no warning).
2. No test for the stale `build_pack` guard.
3. No test of `secret_manager` settings on a service or a database.
4. The preview variants of the application warning and of the criterion 8 error are untested.

## Notes on the code

- `x-provider-keys` is a custom schema marker. It makes `ConfigPlanner::unknownKeys` skip `settings`, so the generic unknown-key error does not duplicate the per-field one. This meets "one error per field". The marker also appears in the published JSON schema, which is harmless to editors.
- `ServiceAdapter` passes `null` names when the Compose file has no services, so the names are not checked. This is consistent with criterion 10.
