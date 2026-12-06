1. Unknown `containers` name on a loaded Docker Compose application is a warning, per the request's interface; other cases are errors.
2. S4 (schema and docs) is planned as P2 and last; the issue calls it optional.
1. S4 schema: added `x-provider-keys` annotation so the planner's generic unknown-key check skips settings (one error per field, criterion 3 of the request interface); schema still lists keys with additionalProperties false for editors.
