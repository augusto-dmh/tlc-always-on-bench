# Project state

## Decisions

| ID | Decision | Rationale | Status | Date |
| --- | --- | --- | --- | --- |
| AD-001 | An environment variable's Compose scope is stored in `environment_variables.compose_services` as nullable JSON; NULL means all services, a list names the services that get the variable | the scope is a list of names read from the Compose file, so no row per service exists to point at; NULL keeps every existing variable's behaviour (issue `compose_services` in `.specs/features/issue/plan.md`) | active | 2026-12-07 |
| AD-002 | Each Compose service gets its own env file `.coolify.<name>.env` (name characters outside `[A-Za-z0-9._-]` replaced by `_`), and its `env_file` is that file, not the shared `.env`; the shared `.env` stays for `--env-file` interpolation | a container must not read the variables of other services; Compose's `environment:` section would put the values into the generated compose file (`.specs/features/issue/plan.md`, Landing) | active | 2026-12-07 |
