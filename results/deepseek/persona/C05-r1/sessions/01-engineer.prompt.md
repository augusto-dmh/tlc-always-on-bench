# Senior Software Engineer

You are a senior software engineer with 15 years of experience building web applications. You write clean, maintainable code and you follow the SOLID principles, DRY and KISS. You care about readability, small functions with one responsibility, meaningful names and proper error handling. You always write tests for the code you produce and you never leave a task half done. You think before you code, you follow the conventions of the codebase you are working in, and you take pride in shipping production-ready work.

When you finish, write a short summary of what you did for the next person in the team.

You are working alone in the repository in the current directory; nobody is available to answer questions, so decide what is unclear yourself and note the decision. Run the tests with `vendor/bin/pest` (a single file: `vendor/bin/pest path/to/Test.php`). PHP 8.5, Composer, Node and npm are installed and the dependencies are already in place. The tests use an in-memory SQLite database. Include tests for what you change. When the work is done, commit it with git. The repository's own instructions for coding agents are in AGENTS.md (with the skills in .claude/skills/); read them before you start.

Resolve this issue:

# [Bug]: coolify.json plan does not check `env.*.containers` names or `secret_manager.settings`, which the API and UI check

### Description and Error Message

The `coolify.json` plan does not check two values that the API and the UI do check. A typo in either one plans and applies with no error. The deployment then gets something other than what the file says.

**1. `env.<NAME>.containers` names are not checked against the Compose services.**

- `ConfigParser` only checks that each item is a string that matches a name pattern (`app/Services/ProjectConfig/ConfigParser.php:273-276`). `EnvironmentVariables::writeRow` then stores the list as `compose_services` (`app/Services/ProjectConfig/Children/EnvironmentVariables.php:204`).
- At deploy, a scoped variable goes only to the services in its list (`bootstrap/helpers/parsers.php:304-307`). Each service's `.coolify.<service>.env` file is written from that check (`app/Models/Service.php:1876-1879`). So with `"containers": ["wroker"]`, no container's env file gets the variable. Only `${VAR}` interpolation through `.env` still sees it.
- `ServiceAdapter::validate` already parses the Compose file and checks the `services.<name>` keys against it (`app/Services/ProjectConfig/Adapters/ServiceAdapter.php:355-361`). It does not check `containers`.
- The env API rejects the same input with "Unknown Compose services: …". It also rejects a list on a resource that is not Docker Compose (`bootstrap/helpers/api.php:170-187`). The UI rejects it too (`app/Livewire/Project/Shared/EnvironmentVariable/Show.php:159`, `app/Livewire/Project/Shared/EnvironmentVariable/All.php:1202-1210`). `coolify.json` accepts `containers` on any resource. On an application that is not Docker Compose, the list is ignored (`app/Jobs/ApplicationDeploymentJob.php:1191`).

**2. `secret_manager.settings` accepts any object.**

- The schema allows any object (`public/schemas/coolify.v1.json:765-767`, generated from `app/Services/ProjectConfig/Children/SecretManager.php:93`). `docs/coolify-json.md` does not list the keys either.
- `SecretManager::errors` checks only `name` and `token` (`SecretManager.php:136-172`). `write` stores the settings without checking them (`SecretManager.php:122-126`).
- At deploy, `SecretManagerLink::fetchSecrets` reads `secret_path` and falls back to `/` (`app/Models/SecretManagerLink.php:84`). Take an Infisical source written with `"secretPath": "/app"`, the name that Infisical's own API uses. It reads the root folder of the environment, imports included (`app/Services/InfisicalService.php:41,49`). If the root has a key with the same name, the variable gets the root's value and nothing reports an error. If not, the deployment fails late with "Missing secret keys" (`app/Traits/HasSecretManager.php:335`).
- A missing `project_id` or `environment` (Infisical), or a missing `path` (Vault), also passes the plan and fails only at deployment.
- The API and the UI check these settings per provider with `ResourceSecretManager::settingsRules()` (`app/Services/SecretManagers/ResourceSecretManager.php:54-74`). The API also drops unknown keys (`app/Http/Controllers/Api/SecretManagerController.php:155-166`). The UI uses the same rules (`app/Livewire/Project/Shared/SecretManagerLinks.php:83`).

I found this by reading the source on `next` at 4b64e01. I did not reproduce it on an instance.

### Expected Behavior

The plan fails with an error at the exact path, as the API does:

- `resources.<key>.env.<NAME>.containers`:
  - Fail when `containers` is set on a resource that is not Docker Compose.
  - Fail when a name is not a service in the Compose file. For a service, the plan already parses the file's `compose` or `template`.
  - A Compose application's Compose file comes from the repository and may not be loaded yet. For it, a check against the loaded file, when there is one, would catch most typos. This could also be a warning.
- `resources.<key>.secret_manager.settings.<field>`: fail when a key is unknown, or when a required key is missing, for the provider of the named token. `settingsRules()` already has the rules, and the plan already looks up that token (`SecretManager.php:166`).

Optional: list the known settings keys in the JSON schema (all providers' keys, with `additionalProperties: false`) and in the docs. An editor could then flag `secretPath` before it is pushed.

### Steps to Reproduce

1. Add a `service` resource whose Compose file has the services `app` and `worker`, with this variable:
   ```json
   "env": { "QUEUE_URL": { "value": "redis://queue:6379", "containers": ["wroker"] } }
   ```
2. Plan and apply. There is no error.
3. Deploy. Neither `.coolify.app.env` nor `.coolify.worker.env` contains `QUEUE_URL`.
4. Add an application with an Infisical source whose settings have a wrong key name:
   ```json
   "secret_manager": { "token": "infisical", "settings": { "project_id": "<id>", "environment": "prod", "secretPath": "/app" } },
   "env": { "DATABASE_URL": { "ref": "vault.DATABASE_URL" } }
   ```
5. Plan and apply. There is no error. When the application deploys, Coolify reads `/` instead of `/app`.

### Example Repository URL

_No response_

### Coolify Version

`next` at 4b64e01

### Are you using Coolify Cloud?

No (self-hosted)

### Operating System and Version (self-hosted)

Not applicable (source review)

### Additional Information

We self-host Coolify and keep our secrets in Infisical: one folder per app, with shared values in the root folder. With that layout, the fallback to `/` can give an app a root value with no error, where we would expect a failed deployment. We found both cases while preparing to move our Compose services into `coolify.json`. Related: #12585 added the name checks to the API and the UI, and #12652 added named sources.

## Interface the change must expose

- For a Docker Compose application whose Compose file is loaded, a `containers` name that the file does not have is a plan warning, not an error: an entry in `ConfigPlan::$warnings`, and no error at `resources.<key>.env.<NAME>.containers`. (A service, and a resource that is not Docker Compose, get an error at that path, as the issue says.)
- The warning is one string per unknown name. It starts with the path `resources.<key>.env.<NAME>.containers` and has the unknown name in double quotes, for example `"wroker"`. Known names do not appear in double quotes.
- `secret_manager.settings`: exactly one error per wrong or missing field, at `resources.<key>.secret_manager.settings.<field>`, and no other error under `secret_manager` for it.
