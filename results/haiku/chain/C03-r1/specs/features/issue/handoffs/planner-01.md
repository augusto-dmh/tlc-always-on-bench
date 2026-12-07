# Handoff - planner (01)

**Role:** planner
**Stage:** plan (tlc-spec-lean, Plan phase)

## State, checked by command

- HEAD: `314b3b6` (unchanged; no commit made in this stage - the plan files live under `.specs/`, which `.git/info/exclude` ignores)
- Working tree: clean for tracked files (`git status --short` printed nothing); the new files are `.specs/features/issue/plan.md`, `.specs/features/issue/decisions.md` and this handoff, all ignored
- Tests: none run - this stage writes no code. `validate_plan.py issue` exits 0 with 0 errors and 0 warnings.

## What was written

- `.specs/features/issue/plan.md` - the plan: problem, shape (deploy path, Service path, mermaid drawings, data), surface (six env routes), three one-way doors plus the dev-view flag, five slices S1-S5 with EARS criteria, out of scope, assumptions, sources. `**Approved**` line reads `unattended run - no developer available`, as the standing orders require.
- `.specs/features/issue/decisions.md` - five decisions, D1-D5, each with its reason.

## Decisions taken (see decisions.md)

- D1: one-click Services get the per-service env files too (S2). The request's interface does not list the Service path, but its API and helpers accept Services and both parsers inject the same `.env`. This is the largest addition beyond the request's own interface.
- D2: raw Compose deployments are not changed (out of scope).
- D3: `COOLIFY_*` and `SERVICE_URL_*` stay in every service.
- D4: no capture, so the page keeps its existing responsive layout.
- D5: existing variables keep a null scope; no backfill.

## What is next

- The build stage, starting at S1 (application deploy and API), slice by slice, one commit per slice.
- The plan must be re-read before building: the parser change in S2 needs `./scripts/parser-snapshot-diff save` before the change and `baseline` after it, and every changed `env_file` line is reviewed.
- Change files (`scripts/change.sh`) are part of S5.

## Not done

- No build, no tests, no commit, no change file (planning only).
- `.specs/STATE.md` does not exist in this repository, so no `AD-NNN` decisions were written; the run's decisions are in `decisions.md`.
- Gray areas the developer may want to revisit: D1 (Services in scope), D2 (raw Compose out of scope), and whether `.env` stays on disk with every key for Compose interpolation (criterion S1-8).
