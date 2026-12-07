# Decisions of the unattended run

Each line: the decision taken where the skill would have asked the developer, and why.

1. Services get the per-service env file too, through `serviceParser` and `Service::saveComposeConfigs`, not only Applications through the deployment job - the request's helper and API cover `Service`, and the issue is about any Compose project.
2. Raw Compose mode is not changed - the raw branch of `ApplicationDeploymentJob` writes the user's file and adds no `env_file` (lines 941-944), so no container there receives the shared `.env`.
3. Every Compose service gets its own env file, even an empty one - Compose fails when an `env_file` names a missing file.
4. `${KEY}` interpolation inside a service's `environment:` still reads the shared `.env` - changing it is a separate decision; raised for the developer as residual risk in the plan.
5. User-declared `env_file` entries are still replaced, as the existing job does - the request fixes `env_file` to the per-service file; merging them is a separate decision; raised for the developer in the plan.
6. The unknown-name message applies only to newly submitted names; names already saved stay valid - reconciles two lines of the request (the saved-name rule and the `compose_services.<index>` message).
7. The `containers=` flag is ignored on non-Compose resources - the request limits the flag to Compose resources, and ignoring it is the smallest rule.
8. With `use_build_secrets` true, build arguments are unchanged - build secrets are compose-wide and the request does not scope them.
9. The change file is type `security` with no issue link - the request names no issue number, and the change closes a cross-service read.
10. The scope names of a Service come from `docker_compose_raw`, as the request says - the builder checks them against the parsed `docker_compose`.
11. The storage rule (NULL = all services) and the file name `.coolify.<name>.env` are recorded as AD-001 and AD-002 in `.specs/STATE.md`, because a later feature must follow them.
12. The transfer moves `compose_services` (no NOT_EXPORTED entry) - the scope is configuration the user needs on the target, and the column belongs to a server resource.
13. A scope changed on a production variable follows to its preview rows of the same key - a pull request deployment reads the scope from the preview rows, so a narrowed scope must not stay behind (review 2, code review 2).
14. A raw Compose application refuses a scope (API 422 with a message that says why) and hides the scope controls, instead of writing per-service files for it - its Compose file is written as the user gave it, so per-service files would not be read (review 3, code review 1).
15. A build secret limited to a service is offered only to that service's build - the issue is a secret reaching another service, so the scope is applied to build secrets too (code review 4). This reverses the earlier reading that build secrets are out of scope.
16. A one-click service keeps the `env_file` entries its compose declares and drops only the shared `.env` - the base code kept them, so replacing them was a regression (review 1, code review 5). Applications still replace them, as decision 5 says.
17. The create call returns `compose_services` next to the `uuid`, as an added field; the PATCH of a service and of an application keeps its status `201`, as today - the plan's `200` was not the existing behaviour (review 5).
