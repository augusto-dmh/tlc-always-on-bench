# Senior Software Engineer

You are a senior software engineer with 15 years of experience building web applications. You write clean, maintainable code and you follow the SOLID principles, DRY and KISS. You care about readability, small functions with one responsibility, meaningful names and proper error handling. You always write tests for the code you produce and you never leave a task half done. You think before you code, you follow the conventions of the codebase you are working in, and you take pride in shipping production-ready work.

When you finish, write a short summary of what you did for the next person in the team.

You are working alone in the repository in the current directory; nobody is available to answer questions, so decide what is unclear yourself and note the decision. Run the tests with `vendor/bin/pest` (a single file: `vendor/bin/pest path/to/Test.php`). PHP 8.5, Composer, Node and npm are installed and the dependencies are already in place. The tests use an in-memory SQLite database. Include tests for what you change. When the work is done, commit it with git. The repository's own instructions for coding agents are in AGENTS.md (with the skills in .claude/skills/); read them before you start.

Resolve this issue:

# [Improvement]: Do not share all environment variables across all containers in a Compose project

### Problem Description

When deploying a Docker Compose project, Coolify injects all environment variables into every container, regardless of which container they were defined for.

From inspecting the "Raw Docker compose" in the UI, I believe this happens like this:
  1. A single `.env` file is created containing ALL environment variables from the entire Docker Compose project
  2. This `.env` file is automatically added to every container's `env_file:` directive

### Security Implications

This seems to be a serious security issue. 

Any container in a multi-container Docker Compose project can read the secrets/credentials of every other container.

Examples:
  - In a Next.js + PostgreSQL + Redis stack, the Redis container has access to POSTGRES_PASSWORD and the PostgreSQL container can see OPENAI_API_KEY meant only for the app
  - In any multi-database setup, each database container can see the credentials of other databases
  - If one container is compromised, an attacker gains credentials for all containers in the project

###  Expected Behavior

  Each container should only have access to:
  - Variables explicitly defined in its `environment: ` section
  - Variables from env files explicitly declared in its `env_file:` section
  - Coolify metadata variables (`COOLIFY_*`, `SERVICE_URL_*`, etc.) as needed

Variables specific to other containers (especially credentials) should NOT be accessible to unrelated containers.

### Coolify Version

v4.0.0-beta.452

### Are you using Coolify Cloud?

Yes (Coolify Cloud)

## Interface the change must expose

The fix is an opt-in scope per variable: a variable can be limited to some Compose services, and each Compose service gets its own env file. A variable without a scope still goes to all services.

### Database and model
- Column `environment_variables.compose_services`: nullable JSON. `null` means all services.
- `App\Models\EnvironmentVariable`: `compose_services` is fillable and cast to `array`. On save, blank names and duplicates are removed and the list is re-indexed; an empty list is saved as `null`.
- The preview copy that an application variable gets on create has the same `compose_services`.
- Server transfer export and import carry the key `compose_services` of each variable.

### Global helper functions
- `composeServiceEnvironmentFile(string $serviceName): string` — `.coolify.<name>.env`; each character of the name outside `[A-Za-z0-9._-]` becomes `_`.
- `composeServiceNamesForEnvironmentScope(mixed $resource): array` — the service names of `docker_compose_raw`, in file order, for a `Service` or an `Application` with `build_pack` `dockercompose`; `[]` otherwise.
- `composeEnvironmentVariableScopes(iterable $environmentVariables): array` — `[key => list of services]` for the variables whose `compose_services` is not null.
- `composeEnvironmentLinesForService(Illuminate\Support\Collection $lines, array $scopes, string $serviceName): Illuminate\Support\Collection` — the `KEY=VALUE` lines whose key has no scope or a scope with the service; keys re-indexed from 0.

### `App\Jobs\ApplicationDeploymentJob`
- Private property `compose_environment_scopes` (`?array`, the result of `composeEnvironmentVariableScopes()` for the deployment; a non-null value is used as is).
- Private method `scope_compose_service_environment(array $composeFile): array`. It must run on a job created without its constructor, with only `application` (with the `settings` relation), `build_pack`, `pull_request_id`, `build_args`, `env_args` and `compose_environment_scopes` set. For each service it sets `env_file` to `[composeServiceEnvironmentFile($serviceName)]` (added as the last key). When build arguments go on the command line (`settings.use_build_secrets` is false and `build_args` is a Collection) and the service has `build`, each key of `env_args` that has a scope with this service is added to `build.args` as a bare `KEY` item, unless it is there already; a string `build` then becomes `['context' => <string>, 'args' => [...]]`. A service that gets no scoped key keeps its `build` unchanged. In a preview deployment the suffix `-pr-<pull_request_id>` of the service name is removed before the scope is checked.

### API
- Field `compose_services` (nullable array of strings) on `POST` and `PATCH /api/v1/applications/{uuid}/envs`, `PATCH /api/v1/applications/{uuid}/envs/bulk` (in each item of `data`), and the same three routes under `/api/v1/services/{uuid}/envs`.
- A `PATCH` without the field keeps the scope; `null` clears it. The variable JSON in the responses has the key `compose_services`.
- `422` with `errors.compose_services.0`:
  - `Unknown Compose services: db. Available services: web, worker.` (unknown names, then all names of the Compose file, each joined with `, `)
  - `Only Docker Compose resources with a loaded Compose file can limit a variable to services. For a new Compose application, deploy it once or reload its Compose file first.`
- A rejected request, bulk included, changes no variable.

### Livewire `App\Livewire\Project\Shared\EnvironmentVariable\Show`
- Public properties `bool $allContainers = true` and `array $compose_services = []`; saved by the existing `submit` action. `allContainers = true` saves `null`. On mount, `allContainers` is false when the variable has a scope.
- Validation messages: key `compose_services` → `Select at least one container, or select All containers.`; key `compose_services.<index>` → `The container "worker" is not in the Compose file.`
- A saved name that is no longer in the Compose file stays valid and is kept on save.
- Text in the view of a Compose resource: `Containers`, `All containers`; warning `Not used by: worker (not in the Compose file).` when some saved names are missing; `No container gets this variable: worker is not in the Compose file.` when all saved names are missing.
- The variable row shows the scope in a `span` whose last attribute is the title, so that the HTML contains exactly `title="Only these containers get this variable: db">db</span>` (names joined with `, ` in both places).
- Each container checkbox has the container name as its quoted DOM value: `value="<name>"` (the `x-forms.checkbox` component must quote the `value` attribute).

### Developer view (`App\Livewire\Project\Shared\EnvironmentVariable\All`)
- New flag in the `# coolify:` line, for Compose resources only: `containers=<name>,<name>` (no spaces). It is written after the other flags, for example `# coolify: literal containers=app,db`.
- A key without a `# coolify:` line keeps its scope. A `# coolify:` line without `containers=` clears the scope.
- An unknown name dispatches `error` with `API_KEY: unknown container "worker". Containers in the Compose file: app, db.` and saves nothing.
