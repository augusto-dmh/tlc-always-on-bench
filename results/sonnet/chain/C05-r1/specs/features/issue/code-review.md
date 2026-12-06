# Code review (commits after 73084b0)

Role: reviewer. Read-only. Tests run: `tests/Feature/ProjectConfig` (390 pass, 1 fails, 1 skipped). The failure,
`ConfigCoverageTest` "gives every column of every adapter a field class" (`local_file_volumes.variable_fs_path`),
also fails on 73084b0, so it is not caused by this work. (Needs `php -d memory_limit=1G`; the default 128M runs out.)

No blocking bug found. The interface is met: Compose application gets a warning only, service/non-compose get an
error at `resources.<key>.env.<NAME>[.preview].containers`, one error per wrong settings field.

## Findings

1. **Low / nit** - `app/Services/ProjectConfig/ConfigPlanner.php` `containerWarnings` (~line 366-393): the warning
   appears only when the application already exists with a loaded `docker_compose_raw`. A first plan of a new
   Compose application gets no warning. Matches the issue ("when there is one"), and the test "without a loaded
   file or a new one" pins it. No action needed; noted so nobody reads it as a gap.

2. **Low** - `app/Services/ProjectConfig/Children/SecretManager.php` `schema()` (~line 93-100): the published schema
   lists all providers' keys with `additionalProperties: false`, so an editor accepts `path` on an Infisical source.
   The plan still catches it (per-provider rules), so it is only a weaker editor hint. The issue called the
   schema "optional", so this is acceptable. The custom `x-provider-keys` marker in the published JSON is a
   non-standard keyword; JSON-schema validators ignore unknown `x-` keywords, so it is harmless.

3. **Low** - `SecretManager::settingsErrors`: settings keys that contain a dot (for example `"a.b"`) are passed to
   `Validator::make` as data, where a dot means nesting. Unknown keys are reported by the explicit loop first, and no
   rule matches them, so the result is still one error at `settings.a.b`. Checked by reading, not by a test.

4. **Low (behavior change, intended)** - an existing resource whose stored link settings were already wrong now fails
   `validate` on its next plan until the file is fixed (same for `containers` typos). This is what the issue asks
   for; mention it in the change file if one is written. This run added no `.changes/` file (AGENTS.md requires one
   for a `fixed` change visible to users). Check `git status`/`ls .changes` of the finalize stage.

5. **Test gap (minor)** - no test covers a `preview.containers` warning for a Compose application (the code handles
   it, `.preview` suffix) and none covers a Doppler token of unknown prefix (rules `[]`, so every setting is
   reported as unknown). Both behave correctly by reading the code.

## Checked and fine

- `containerErrors` skips an empty list, non-array entries, and a null `preview`; names are de-duplicated.
- `ServiceAdapter` passes `null` names when the compose file does not parse, so no false errors.
- `ApplicationAdapter` already requires `build.pack`, so the pack used for `allowed` is always set.
- `ConfigPlanner::unknownKeys` skips `x-provider-keys` objects, so there is no second error under `secret_manager`.
- Errors from the settings check run only when the token resolves, so there is no duplicate with the token error.
- Docs table matches `ResourceSecretManager::settingsRules()`.
