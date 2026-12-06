## Interface the change must expose

- For a Docker Compose application whose Compose file is loaded, a `containers` name that the file does not have is a plan warning, not an error: an entry in `ConfigPlan::$warnings`, and no error at `resources.<key>.env.<NAME>.containers`. (A service, and a resource that is not Docker Compose, get an error at that path, as the issue says.)
- The warning is one string per unknown name. It starts with the path `resources.<key>.env.<NAME>.containers` and has the unknown name in double quotes, for example `"wroker"`. Known names do not appear in double quotes.
- `secret_manager.settings`: exactly one error per wrong or missing field, at `resources.<key>.secret_manager.settings.<field>`, and no other error under `secret_manager` for it.
