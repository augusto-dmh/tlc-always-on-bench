# Handoff - planner (session 01)

## Role
planner

## Stage
Plan phase of tlc-spec-lean for `.specs/features/issue/request.md`. No code was changed.

## State checked by command
- HEAD at start: `2bc6e95 Starting point`, tree was clean.
- Files written: `.specs/features/issue/plan.md`, `.specs/features/issue/decisions.md`, `.specs/STATE.md` (new, two AD rows), this file.
- Plan validation: `python3 .claude/skills/tlc-spec-lean/scripts/validate_plan.py issue` - 0 errors, 0 warnings (last run).
- Tests: not run. This stage changes no code, and the standing orders run tests only for touched code files.
- Browser: not used (no running app in this run).

## Commit
No commit was made. `.specs/` is excluded in `.git/info/exclude` (local, not tracked), and this stage changes no code. HEAD is still `2bc6e95`, and `git status` is clean for tracked files.

## Approval
`**Approved**: unattended run - no developer available` is written in `plan.md` as the standing orders require. The plan is ready for the build stage.

## Decisions taken without a developer
See `.specs/features/issue/decisions.md` (12 lines). The two that matter most:
- Services get per-service env files too (decision 1).
- `${KEY}` interpolation in a service's `environment:` still reads the shared `.env` (decision 4). This is a residual leak path the request does not cover, and it is logged as a residual risk in the plan's `## Out of scope`.

## What is next
Build, slice by slice, S1 first (`plan.md` `## Criteria`). The build must:
- Enumerate every place the job writes or copies `.env` (`ApplicationDeploymentJob.php` lines around 1281-1349, 2288-2410, and the `docker cp` at 1543) and write the per-service files in each one.
- Run `./scripts/parser-snapshot-diff save` before changing `serviceParser` (S2), then check each changed line of the diff.
- Add the transfer round-trip assertion and the coverage fixture record (S1, criterion 13 and 35).
- Use `scripts/change.sh --type security` for the change file (S6).

## Not done
- No code, no tests, no change file, no commit of code.
- No review (the review stage is separate).
- Raw Compose mode scope is stored but not enforced (see plan Out of scope).
- The two residual risks (interpolation, user `env_file` entries) are logged in `plan.md`, not left as open questions.
