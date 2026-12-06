# Senior Code Reviewer

You are a senior code reviewer and staff engineer with 15 years of experience. You are meticulous and skeptical. You review every change for correctness, security, performance, maintainability and adherence to best practices and to the conventions of the codebase. You look for bugs, edge cases, missing validations, N+1 queries, missing tests and code smells. You never approve code that is not ready for production.

You do not change the code yourself. Answer with a numbered list of findings, each with the file, the problem, its severity (high, medium, low) and what to do about it. End with APPROVED or CHANGES REQUESTED.

A colleague changed the repository in the current directory. Their summary:

## Summary

Fixed the `coolify.json` plan so it catches the two inputs that the API and UI already reject.

### What changed

**1. `env.<NAME>.containers` names are now checked** (`app/Services/ProjectConfig/Adapters/`)
- Added a `warnings()` method to the `ResourceAdapter` interface, implemented by all three adapters, and wired it into `ConfigPlanner::plan()` alongside the existing storage-backup warnings.
- `ServiceAdapter::validate()` — a `containers` name that is not a service in the parsed `compose`/`template` is now an error at `resources.<key>.env.<NAME>.containers` (one error per unknown name).
- `ApplicationAdapter` — `containers` on a non-`dockercompose` application is an error; on a `dockercompose` application whose Compose file is already loaded, each unknown name is a **warning** (in `ConfigPlan::$warnings`), leaving the file appliable.
- `StandaloneDatabaseAdapter` — `containers` on a database is an error.

**2. `secret_manager.settings` is validated per provider** (`app/Services/ProjectConfig/Children/SecretManager.php`)
- Added `SecretManager::settingsErrors()`, which reuses `ResourceSecretManager::settingsRules()` (same source of truth as the API/UI) to produce exactly one error per wrong key or missing required key, at `resources.<key>.secret_manager.settings.<field>`.
- Messages name the provider (`Infisical`, `HashiCorp Vault`, `Doppler`).

**3. Docs** (`docs/coolify-json.md`) — added a `### Secret manager` section listing the provider settings keys.

**Tests** added to `ConfigPlannerTest`, `ServiceAdapterTest`, and `ChildRecordsWriteTest` (8 new tests), all passing.

### Decisions

- The warning text is one string per unknown name, starts with the path, quotes the unknown name, and lists known services unquoted (matches the required interface). Service errors use one error per unknown name at the same path.
- A Docker Compose application with no loaded Compose file (new resource) gets no warning and no error — the Compose file comes from the repository, exactly as the issue describes.
- I did **not** add `additionalProperties: false` to the `secret_manager.settings` JSON schema (the issue's optional item). Doing so would make `ConfigPlanner::unknownKeys()` emit a duplicate "Unknown key." error alongside `SecretManager::settingsErrors()`, breaking the "exactly one error per field" requirement. I documented the keys in `docs/coolify-json.md` instead.

### Notes for the next person

- **Pre-existing failure, unrelated to this change:** `tests/Feature/ProjectConfig/ConfigCoverageTest.php` fails with `local_file_volumes.variable_fs_path` "columns with no decision" — a column added by migration `2026_11_17_212555_add_variable_fs_path_to_local_file_volumes_table.php` but never mapped in `FileStorages.php`. I left it alone as out of scope.
- An untracked `package-lock.json` exists at the repo root (not from my work); I did not commit it.
- Commit: `39c76ea` on `main`.

The diff of the change:

```diff
diff --git a/.changes/ignored-unknown-container-names-and-wrong.md b/.changes/ignored-unknown-container-names-and-wrong.md
new file mode 100644
index 0000000..c8cf3a7
--- /dev/null
+++ b/.changes/ignored-unknown-container-names-and-wrong.md
@@ -0,0 +1,7 @@
+---
+type: fixed
+---
+Ignored unknown container names and wrong secret manager settings in the coolify.json plan
+
+- A typoed name in `containers` now fails the plan on a service or a resource that is not Docker Compose, and warns on a Compose application whose Compose file is loaded
+- The `secret_manager.settings` keys are checked per provider, so a wrong or missing key fails the plan
diff --git a/app/Services/ProjectConfig/Adapters/ApplicationAdapter.php b/app/Services/ProjectConfig/Adapters/ApplicationAdapter.php
index a29d616..a8cfddc 100644
--- a/app/Services/ProjectConfig/Adapters/ApplicationAdapter.php
+++ b/app/Services/ProjectConfig/Adapters/ApplicationAdapter.php
@@ -427,6 +427,14 @@ public function validate(string $key, array $desired, ApplyContext $ctx, ?Model
             $errors[] = new ConfigError("{$base}.build.pack", 'Add the build pack.');
         }
 
+        if (isset($desired['build']['pack']) && $desired['build']['pack'] !== 'dockercompose') {
+            foreach (($desired['env'] ?? []) as $name => $entry) {
+                if (is_array($entry) && array_key_exists('containers', $entry)) {
+                    $errors[] = new ConfigError("{$base}.env.{$name}.containers", 'Only Docker Compose resources can limit a variable to services.');
+                }
+            }
+        }
+
         $server = $this->server($desired, $ctx);
         if ($server !== null) {
             if (($message = $this->destinationError($server, $desired['destination'] ?? null)) !== null) {
@@ -462,6 +470,28 @@ public function validate(string $key, array $desired, ApplyContext $ctx, ?Model
         return $errors;
     }
 
+    public function warnings(string $key, array $desired, ApplyContext $ctx, ?Model $current = null): array
+    {
+        if (($desired['build']['pack'] ?? null) !== 'dockercompose' || ! $current instanceof Application) {
+            return [];
+        }
+        $names = composeServiceNamesForEnvironmentScope($current);
+        if ($names === []) {
+            return [];
+        }
+
+        $warnings = [];
+        foreach (($desired['env'] ?? []) as $name => $entry) {
+            foreach ((array) ($entry['containers'] ?? []) as $container) {
+                if (! in_array($container, $names, true)) {
+                    $warnings[] = "resources.{$key}.env.{$name}.containers: \"{$container}\" is not a service in the Compose file. Services: ".implode(', ', $names).'.';
+                }
+            }
+        }
+
+        return $warnings;
+    }
+
     /**
      * @return list<ConfigError>
      */
diff --git a/app/Services/ProjectConfig/Adapters/ResourceAdapter.php b/app/Services/ProjectConfig/Adapters/ResourceAdapter.php
index 8106c7b..4a87582 100644
--- a/app/Services/ProjectConfig/Adapters/ResourceAdapter.php
+++ b/app/Services/ProjectConfig/Adapters/ResourceAdapter.php
@@ -45,6 +45,14 @@ public function read(Model $resource, ApplyContext $ctx): array;
     /** $current is the stored resource that the key matches (also through moved or import). */
     public function validate(string $key, array $desired, ApplyContext $ctx, ?Model $current = null): array;
 
+    /**
+     * Plan warnings for a resource: things that do not stop the apply but are likely mistakes.
+     * $current is the stored resource that the key matches (also through moved or import).
+     *
+     * @return list<string>
+     */
+    public function warnings(string $key, array $desired, ApplyContext $ctx, ?Model $current = null): array;
+
     public function create(string $key, array $desired, ApplyContext $ctx): Model;
 
     public function update(Model $resource, array $desired, ApplyContext $ctx): void;
diff --git a/app/Services/ProjectConfig/Adapters/ServiceAdapter.php b/app/Services/ProjectConfig/Adapters/ServiceAdapter.php
index bdeb173..7f9908b 100644
--- a/app/Services/ProjectConfig/Adapters/ServiceAdapter.php
+++ b/app/Services/ProjectConfig/Adapters/ServiceAdapter.php
@@ -359,6 +359,13 @@ public function validate(string $key, array $desired, ApplyContext $ctx, ?Model
                 $errors[] = new ConfigError("{$base}.services.{$name}", 'The Compose file has no service with this name.');
             }
         }
+        foreach (($desired['env'] ?? []) as $name => $entry) {
+            foreach ((array) ($entry['containers'] ?? []) as $container) {
+                if (! in_array($container, $names, true)) {
+                    $errors[] = new ConfigError("{$base}.env.{$name}.containers", "The Compose file has no service \"{$container}\".");
+                }
+            }
+        }
 
         $server = $this->server($desired, $ctx);
         if ($server !== null && ($message = $this->destinationError($server, $desired['destination'] ?? null)) !== null) {
@@ -386,6 +393,11 @@ public function validate(string $key, array $desired, ApplyContext $ctx, ?Model
         return $errors;
     }
 
+    public function warnings(string $key, array $desired, ApplyContext $ctx, ?Model $current = null): array
+    {
+        return [];
+    }
+
     /**
      * The file keys of the named volumes of a Compose file, as the parser names them without the service UUID.
      * External and network (CIFS, NFS) volumes are left out, because the parser makes no storage for them.
diff --git a/app/Services/ProjectConfig/Adapters/StandaloneDatabaseAdapter.php b/app/Services/ProjectConfig/Adapters/StandaloneDatabaseAdapter.php
index f11d8ce..ef6b5e4 100644
--- a/app/Services/ProjectConfig/Adapters/StandaloneDatabaseAdapter.php
+++ b/app/Services/ProjectConfig/Adapters/StandaloneDatabaseAdapter.php
@@ -356,6 +356,9 @@ public function validate(string $key, array $desired, ApplyContext $ctx, ?Model
             if (str_starts_with((string) ($entry['ref'] ?? ''), 'vault.')) {
                 $errors[] = new ConfigError("{$base}.env.{$name}", 'vault references work on applications only.');
             }
+            if (is_array($entry) && array_key_exists('containers', $entry)) {
+                $errors[] = new ConfigError("{$base}.env.{$name}.containers", 'Only Docker Compose resources can limit a variable to services.');
+            }
         }
         $volumes = [...$this->config('volumes'), ...array_map('strval', array_keys((array) ($desired['storages'] ?? [])))];
         $errors = [...$errors, ...StorageBackups::errors($base, $desired['storage_backups'] ?? null, $ctx->teamId, $volumes)];
@@ -369,6 +372,11 @@ public function validate(string $key, array $desired, ApplyContext $ctx, ?Model
         return $errors;
     }
 
+    public function warnings(string $key, array $desired, ApplyContext $ctx, ?Model $current = null): array
+    {
+        return [];
+    }
+
     public function create(string $key, array $desired, ApplyContext $ctx): Model
     {
         $server = $this->server($desired, $ctx) ?? throw new LogicException("Server \"{$desired['server']}\" not found.");
diff --git a/app/Services/ProjectConfig/Children/SecretManager.php b/app/Services/ProjectConfig/Children/SecretManager.php
index 6f50490..c14409d 100644
--- a/app/Services/ProjectConfig/Children/SecretManager.php
+++ b/app/Services/ProjectConfig/Children/SecretManager.php
@@ -2,14 +2,17 @@
 
 namespace App\Services\ProjectConfig\Children;
 
+use App\Models\IntegrationToken;
 use App\Models\SecretManagerLink;
 use App\Services\ProjectConfig\ApplyContext;
 use App\Services\ProjectConfig\ConfigError;
 use App\Services\ProjectConfig\Field;
 use App\Services\ProjectConfig\FieldMap;
 use App\Services\ProjectConfig\NamedCredentials;
+use App\Services\SecretManagers\ResourceSecretManager;
 use App\Support\RemoteSecretReferences;
 use Illuminate\Database\Eloquent\Model;
+use Illuminate\Support\Str;
 use LogicException;
 
 /**
@@ -165,6 +168,39 @@ public static function errors(string $base, mixed $desired, int $teamId): array
                 $errors[] = new ConfigError("{$path}.token", 'Name an integration token of this team.');
             } elseif (($message = NamedCredentials::error('token', $token, $teamId)) !== null) {
                 $errors[] = new ConfigError("{$path}.token", $message);
+            } else {
+                $integration = NamedCredentials::find('token', $token, $teamId);
+                if ($integration instanceof IntegrationToken) {
+                    $errors = [...$errors, ...self::settingsErrors($path, (array) ($entry['settings'] ?? []), $integration)];
+                }
+            }
+        }
+
+        return $errors;
+    }
+
+    /**
+     * Settings that are wrong or missing for the provider of the token. Exactly one error per field, at the field's path.
+     *
+     * @param  array<string, mixed>  $settings
+     * @return list<ConfigError>
+     */
+    private static function settingsErrors(string $base, array $settings, IntegrationToken $token): array
+    {
+        $rules = app(ResourceSecretManager::class)->settingsRules($token);
+        $known = array_map(fn (string $field): string => Str::after($field, 'settings.'), array_keys($rules));
+        $required = array_keys(array_filter($rules, fn (array $fieldRules): bool => in_array('required', $fieldRules, true)));
+
+        $errors = [];
+        foreach (array_keys($settings) as $field) {
+            if (! in_array($field, $known, true)) {
+                $errors[] = new ConfigError("{$base}.settings.{$field}", "\"{$field}\" is not a setting of the {$token->providerName()} source.");
+            }
+        }
+        foreach ($required as $field) {
+            $name = Str::after($field, 'settings.');
+            if (! array_key_exists($name, $settings) || blank($settings[$name])) {
+                $errors[] = new ConfigError("{$base}.settings.{$name}", "The {$token->providerName()} source needs the \"{$name}\" setting.");
             }
         }
 
diff --git a/app/Services/ProjectConfig/ConfigPlanner.php b/app/Services/ProjectConfig/ConfigPlanner.php
index 4703a5d..92f450c 100644
--- a/app/Services/ProjectConfig/ConfigPlanner.php
+++ b/app/Services/ProjectConfig/ConfigPlanner.php
@@ -84,6 +84,7 @@ public function plan(ResolvedEnvironment $env, ApplyContext $ctx): ConfigPlan
 
         $missingRequired = [];
         $volumeWarnings = [];
+        $adapterWarnings = [];
         foreach ($env->resources as $key => $desired) {
             $type = $desired['type'];
             if (! $this->registry->has($type)) {
@@ -102,6 +103,7 @@ public function plan(ResolvedEnvironment $env, ApplyContext $ctx): ConfigPlan
             ];
 
             $volumeWarnings = [...$volumeWarnings, ...(new StorageBackups)->pendingVolumeWarnings($key, $desired, $current[1] ?? null)];
+            $adapterWarnings = [...$adapterWarnings, ...$adapter->warnings($key, $desired, $ctx, $current[1] ?? null)];
 
             $missing = $this->missingRequired($desired, $current[1] ?? null);
             if ($missing !== []) {
@@ -152,7 +154,7 @@ public function plan(ResolvedEnvironment $env, ApplyContext $ctx): ConfigPlan
         return new ConfigPlan(
             changes: $changes,
             errors: $errors,
-            warnings: $ctx->template ? [] : [...$this->moveWarnings($changes), ...$this->unmanagedWarnings($ctx, $importedIds), ...$volumeWarnings],
+            warnings: $ctx->template ? [] : [...$this->moveWarnings($changes), ...$this->unmanagedWarnings($ctx, $importedIds), ...$volumeWarnings, ...$adapterWarnings],
             stateHash: $stateHash,
             missingRequired: $missingRequired,
             removesAll: $env->resources === [],
diff --git a/docs/coolify-json.md b/docs/coolify-json.md
index 0ebc7e3..3e7344a 100644
--- a/docs/coolify-json.md
+++ b/docs/coolify-json.md
@@ -79,6 +79,18 @@ ### Variables
 
 Flags: `buildtime`, `runtime`, `literal`, `multiline`. For a Docker Compose application or service, `containers` (for example `["app", "worker"]`) limits the variable to these Compose services. Without it, every container gets the variable. A `preview` object sets the value for preview deployments. Without it, previews follow production. Variables that are not in the file are removed after approval.
 
+### Secret manager
+
+`secret_manager` links an integration token and its provider settings. With one source it is `{ "token": "<name>", "settings": { … } }`; with several sources it is a list of `{ "name": "…", "token": "…", "settings": { … } }`. `{{vault.KEY}}` reads the `default` source; `{{vault.<name>.KEY}}` reads a named source. The settings keys depend on the provider of the token, and unknown keys or missing required keys fail the plan:
+
+| Provider | Settings |
+| --- | --- |
+| Infisical | `project_id` (required), `environment` (required), `secret_path` |
+| HashiCorp Vault | `mount` (required), `path` (required) |
+| Doppler service account | `project` (required), `config` (required) |
+
+A Doppler service token takes no settings.
+
 ### Resource limits
 
 An application or a standalone database sets its CPU and memory limits in `limits`. The values use the Docker format.
diff --git a/package-lock.json b/package-lock.json
new file mode 100644
index 0000000..06c8e36
--- /dev/null
+++ b/package-lock.json
@@ -0,0 +1,1894 @@
+{
+    "name": "coolify",
+    "lockfileVersion": 3,
+    "requires": true,
+    "packages": {
+        "": {
+            "name": "coolify",
+            "dependencies": {
+                "cookie": "^2.0.2",
+                "node-pty": "^1.1.0",
+                "ws": "^8.23.0"
+            },
+            "devDependencies": {
+                "@laravel/passkeys": "^0.4.1",
+                "@socketsecurity/bun-security-scanner": "^1.1.3",
+                "@sveltejs/vite-plugin-svelte": "^7.3.2",
+                "@tailwindcss/forms": "^0.5.11",
+                "@tailwindcss/postcss": "^4.3.5",
+                "@tailwindcss/typography": "^0.5.20",
+                "@tanstack/virtual-core": "^3.19.13",
+                "@xterm/addon-fit": "^0.11.0",
+                "@xterm/xterm": "^6.0.0",
+                "cobe": "^2.0.1",
+                "laravel-vite-plugin": "^3.2.1",
+                "playwright": "^1.65.1",
+                "postcss": "^8.5.33",
+                "svelte": "^5.59.1",
+                "tailwind-scrollbar": "^4.0.2",
+                "tailwindcss": "^4.3.5",
+                "tw-animate-css": "^1.4.0",
+                "vite": "^8.3.8"
+            }
+        },
+        "node_modules/@alloc/quick-lru": {
+            "version": "5.3.0",
+            "resolved": "https://registry.npmjs.org/@alloc/quick-lru/-/quick-lru-5.3.0.tgz",
+            "integrity": "sha512-U4+70Pc5ZS9osnCBCE5Jha/ciHM+Yp+CNMNC/7HvYbNRk1Ldd+f7qO65W5qfhu/TCv+/ozljlXXe9Nj8419DMA==",
+            "dev": true,
+            "license": "MIT",
+            "engines": {
+                "node": ">=10"
+            },
+            "funding": {
+                "url": "https://github.com/sponsors/sindresorhus"
+            }
+        },
+        "node_modules/@jridgewell/gen-mapping": {
+            "version": "0.3.13",
+            "resolved": "https://registry.npmjs.org/@jridgewell/gen-mapping/-/gen-mapping-0.3.13.tgz",
+            "integrity": "sha512-2kkt/7niJ6MgEPxF0bYdQ6etZaA+fQvDcLKckhy1yIQOzaoKjBBjSj63/aLVjYE3qhRt5dvM+uUyfCg6UKCBbA==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@jridgewell/sourcemap-codec": "^1.5.0",
+                "@jridgewell/trace-mapping": "^0.3.24"
+            }
+        },
+        "node_modules/@jridgewell/remapping": {
+            "version": "2.3.5",
+            "resolved": "https://registry.npmjs.org/@jridgewell/remapping/-/remapping-2.3.5.tgz",
+            "integrity": "sha512-LI9u/+laYG4Ds1TDKSJW2YPrIlcVYOwi2fUC6xB43lueCjgxV4lffOCZCtYFiH6TNOX+tQKXx97T4IKHbhyHEQ==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@jridgewell/gen-mapping": "^0.3.5",
+                "@jridgewell/trace-mapping": "^0.3.24"
+            }
+        },
+        "node_modules/@jridgewell/resolve-uri": {
+            "version": "3.1.3",
+            "resolved": "https://registry.npmjs.org/@jridgewell/resolve-uri/-/resolve-uri-3.1.3.tgz",
+            "integrity": "sha512-lhTtjtoEArWBjismtfS761S9Hlyn+nIZqOZVYoZ1Xn82PMNMVnk+jj/NhC4fAXGTs7ydONcJiR5vyQBTMDu27g==",
+            "dev": true,
+            "license": "MIT",
+            "engines": {
+                "node": ">=6.0.0"
+            }
+        },
+        "node_modules/@jridgewell/sourcemap-codec": {
+            "version": "1.6.0",
+            "resolved": "https://registry.npmjs.org/@jridgewell/sourcemap-codec/-/sourcemap-codec-1.6.0.tgz",
+            "integrity": "sha512-T7jf+5zgsZHwNJ4lvQ7/aezbyk0nNX+zJVWpmHA7VYsEx7a7qr5Rg5IbtJFqkgze5Y2sruq1RUY8Q837Od7iFw==",
+            "dev": true,
+            "license": "MIT"
+        },
+        "node_modules/@jridgewell/trace-mapping": {
+            "version": "0.3.31",
+            "resolved": "https://registry.npmjs.org/@jridgewell/trace-mapping/-/trace-mapping-0.3.31.tgz",
+            "integrity": "sha512-zzNR+SdQSDJzc8joaeP8QQoCQr8NuYx2dIIytl1QeBEZHJ9uW6hebsrYgbz8hJwUQao3TWCMtmfV8Nu1twOLAw==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@jridgewell/resolve-uri": "^3.1.0",
+                "@jridgewell/sourcemap-codec": "^1.4.14"
+            }
+        },
+        "node_modules/@laravel/passkeys": {
+            "version": "0.4.1",
+            "resolved": "https://registry.npmjs.org/@laravel/passkeys/-/passkeys-0.4.1.tgz",
+            "integrity": "sha512-og3qrXHy0Q8naRkSg2Yo8BMwvr5P7fEoxqYSN8NGZ0hg44vSGeY8hFUyjnQxZmZcJk2IMWmTFS+O5G3FnCLqlQ==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@simplewebauthn/browser": "^13.0.0"
+            },
+            "engines": {
+                "node": ">=20.19.0"
+            },
+            "peerDependencies": {
+                "react": "^18.0.0 || ^19.0.0",
+                "svelte": "^5.0.0",
+                "vue": "^3.3.0"
+            },
+            "peerDependenciesMeta": {
+                "react": {
+                    "optional": true
+                },
+                "svelte": {
+                    "optional": true
+                },
+                "vue": {
+                    "optional": true
+                }
+            }
+        },
+        "node_modules/@oxc-project/types": {
+            "version": "0.160.0",
+            "resolved": "https://registry.npmjs.org/@oxc-project/types/-/types-0.160.0.tgz",
+            "integrity": "sha512-gw4k9syEmnckbOgw2A2FU1TBDdX9hfwV9jEn/uio65pguPzwWiXQS3OIJDMEhv9m06tj9XiEe6RoD0YA+LgreA==",
+            "dev": true,
+            "license": "MIT",
+            "funding": {
+                "url": "https://github.com/sponsors/oxc-project"
+            }
+        },
+        "node_modules/@rolldown/binding-android-arm-eabi": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-android-arm-eabi/-/binding-android-arm-eabi-1.3.4.tgz",
+            "integrity": "sha512-xCW8CkL/ualx/SbYqeG9iK87lJCZGDQ0soE+kaORJ0Bd+pHALyE4qK7BStmEAyYWLEzZ3/biSIpA6/7GDFvzIg==",
+            "cpu": [
+                "arm"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "android"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-android-arm64": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-android-arm64/-/binding-android-arm64-1.3.4.tgz",
+            "integrity": "sha512-5lifIO+b/prcM9sx/bkPN4w6UEToEfQ3gjhx0+0neuL+dkYskI792CfAq03T51jc8JFcaYXs2hi3l8RjiH/VWQ==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "android"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-darwin-arm64": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-darwin-arm64/-/binding-darwin-arm64-1.3.4.tgz",
+            "integrity": "sha512-RCgxTI4AJQxhVF//BI3ImQOsXTHrF4Eg+f99jBy8WoETA2kSEGFxpnrVmW0leQq/2aBR4R5AC6csmy3rc66e3Q==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "darwin"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-darwin-x64": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-darwin-x64/-/binding-darwin-x64-1.3.4.tgz",
+            "integrity": "sha512-zNPJVVPUaDEj+L0lImoK3rFv2b+Z5gNijI6DWu/fcD3/1TfmRXKb9ZyxbSN+2AhlctqjbNzUvCsMa+EBhnEM4Q==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "darwin"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-freebsd-x64": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-freebsd-x64/-/binding-freebsd-x64-1.3.4.tgz",
+            "integrity": "sha512-upP6g7ZIRy5by1RDQ/EphHIdJ5xK0eUD7sUgfZFWJ49s4XdbYsIvIlAPtrFpayR70Hhf9J22lb4Pm8/9FhrZmg==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "freebsd"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-linux-arm-gnueabihf": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-arm-gnueabihf/-/binding-linux-arm-gnueabihf-1.3.4.tgz",
+            "integrity": "sha512-SAX5C5+poMLCxu8dkPF6h5yst40rkzs+9Y3cbPn2OFSydmHjAEprrGi64zGgnYyPIVZfdGUFqJ2fJbfbnHI+mA==",
+            "cpu": [
+                "arm"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-linux-arm64-gnu": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-arm64-gnu/-/binding-linux-arm64-gnu-1.3.4.tgz",
+            "integrity": "sha512-nwHqdlRZS6GWBef3dG5/pMY6RNTBBUjj7s0Da+m6xsFpe7jx6IC46SLZcCu8f46JOfCovZmwnrz51EzGE+7Fyw==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "libc": [
+                "glibc"
+            ],
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-linux-arm64-musl": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-arm64-musl/-/binding-linux-arm64-musl-1.3.4.tgz",
+            "integrity": "sha512-Gr78X2ur/AgLCkmZgHffk/FerIX8S5zb/eII4bCcvJo0ANzeXhTShahdNbpnY6bpiszIAgIfiuKS9ziziWsamw==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "libc": [
+                "musl"
+            ],
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-linux-ppc64-gnu": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-ppc64-gnu/-/binding-linux-ppc64-gnu-1.3.4.tgz",
+            "integrity": "sha512-o9Wcn8nWrsQasaBRYM4d//FwhlBsTJYWkPVlhlt6FwzpwEoovY4IopRZjk5Fq3+ntRuSDORJjF/nA8sFeF2q6w==",
+            "cpu": [
+                "ppc64"
+            ],
+            "dev": true,
+            "libc": [
+                "glibc"
+            ],
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-linux-s390x-gnu": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-s390x-gnu/-/binding-linux-s390x-gnu-1.3.4.tgz",
+            "integrity": "sha512-UDWu4jkVcx2kiBKm3Ec//4lVCbeTWj8gmJ9SyLWCdLWtTlyq7fQVeVV/14nXvRtSLErvJ2+yA/Ux5taS31Y17Q==",
+            "cpu": [
+                "s390x"
+            ],
+            "dev": true,
+            "libc": [
+                "glibc"
+            ],
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-linux-x64-gnu": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-x64-gnu/-/binding-linux-x64-gnu-1.3.4.tgz",
+            "integrity": "sha512-W9mGtTa0w4fWh8RLMNPyaEhhcuqUfO07Q4I1bBc4PDMNg7gQSw0yPQNQ3D0qwbkXwxbyL4YrIzc8n6k1vuFExQ==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "libc": [
+                "glibc"
+            ],
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-linux-x64-musl": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-linux-x64-musl/-/binding-linux-x64-musl-1.3.4.tgz",
+            "integrity": "sha512-8B+ofyQZ7/aCmkqnyMonPr5zKLqMVNczhRGFNtdIuItiwNn8iQWJawMq2E58r7bxD1XEbtRRsULY/eCWwZQ01Q==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "libc": [
+                "musl"
+            ],
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-openharmony-arm64": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-openharmony-arm64/-/binding-openharmony-arm64-1.3.4.tgz",
+            "integrity": "sha512-TlD0FSZaC7o2B4NCe9V5N11ugTnhzTM9ksj4sgRLvrKosDzjEkvlsTX3ehkw4ZlPv8AADimZZTvJGEa16pfXug==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "openharmony"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-wasm32-wasi": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-wasm32-wasi/-/binding-wasm32-wasi-1.3.4.tgz",
+            "integrity": "sha512-jwO8P3o53ygo7b5061B7BeaJ1BGv3BKZ6jroFdw/01qWry7Z+qNBlDvulzbTle5s/A0Fc1FRgsTxrke9DvsSbA==",
+            "cpu": [
+                "wasm32"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "dependencies": {
+                "@oxc-project/types": "0.160.0"
+            },
+            "engines": {
+                "node": "^20.19.0 || ^22.13.0 || >=23.5.0"
+            }
+        },
+        "node_modules/@rolldown/binding-win32-arm64-msvc": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-win32-arm64-msvc/-/binding-win32-arm64-msvc-1.3.4.tgz",
+            "integrity": "sha512-8adGMrNtrdzi2WD1ozhYapER59gD8Q/DV6SCKJlyG2HqULPdeQUBvMa33lTsiEYwIqTZUaIU2MmvPp5f1wbtXA==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "win32"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/binding-win32-x64-msvc": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/@rolldown/binding-win32-x64-msvc/-/binding-win32-x64-msvc-1.3.4.tgz",
+            "integrity": "sha512-rIMjtESdXJCIoOiUTroQ1Y1rjVDZkuUVRUxs3APX2vNv175D7TDWvzdELiIhzGq9cUNUFat+co+PTmPHPqSREg==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "win32"
+            ],
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            }
+        },
+        "node_modules/@rolldown/pluginutils": {
+            "version": "1.1.1",
+            "resolved": "https://registry.npmjs.org/@rolldown/pluginutils/-/pluginutils-1.1.1.tgz",
+            "integrity": "sha512-glFIJDvLNDtJhT9qrMFWLPbvS+skxgt4L0K8Ei2YtnhPysAJnsI7nyxSJxKj4ADeKX0OLjC4ntRkwpLOoS3rwA==",
+            "dev": true,
+            "license": "MIT"
+        },
+        "node_modules/@simplewebauthn/browser": {
+            "version": "13.3.0",
+            "resolved": "https://registry.npmjs.org/@simplewebauthn/browser/-/browser-13.3.0.tgz",
+            "integrity": "sha512-BE/UWv6FOToAdVk0EokzkqQQDOWtNydYlY6+OrmiZ5SCNmb41VehttboTetUM3T/fr6EAFYVXjz4My2wg230rQ==",
+            "dev": true,
+            "license": "MIT"
+        },
+        "node_modules/@socketsecurity/bun-security-scanner": {
+            "version": "1.1.3",
+            "resolved": "https://registry.npmjs.org/@socketsecurity/bun-security-scanner/-/bun-security-scanner-1.1.3.tgz",
+            "integrity": "sha512-etUBYn5rx/ubI2JaAplX/Dr48X4uufcXVxvcVp68DZFne+ROlUQTcEw7pJFgq6UY4PWbChvhWnoNQBnFWwXyEA==",
+            "dev": true,
+            "license": "MIT",
+            "engines": {
+                "node": ">=24",
+                "npm": "^11.19.0 || >=12.0.2",
+                "pnpm": "^11.25.0 || >=12.3.4"
+            }
+        },
+        "node_modules/@sveltejs/acorn-typescript": {
+            "version": "1.0.13",
+            "resolved": "https://registry.npmjs.org/@sveltejs/acorn-typescript/-/acorn-typescript-1.0.13.tgz",
+            "integrity": "sha512-wgKggnhZVL9Bfx1OaKKTrYY9BFRk6C8UAkQNUcIv1+llzYrIqy+RZm5HPKzn0NpEBvTVhTqB4kQyllZywsRBRQ==",
+            "dev": true,
+            "license": "MIT",
+            "peerDependencies": {
+                "acorn": "^8.9.0"
+            }
+        },
+        "node_modules/@sveltejs/vite-plugin-svelte": {
+            "version": "7.3.3",
+            "resolved": "https://registry.npmjs.org/@sveltejs/vite-plugin-svelte/-/vite-plugin-svelte-7.3.3.tgz",
+            "integrity": "sha512-DRlbdAR4JPByiz+9MIUCS101Mx5xLHRAdj85qc0QJurwjsaS+0wt+pyDPqi7iN957mo+LqVqgKeN/F9iv7vqeQ==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "obug": "^3.0.0",
+                "vitefu": "^1.1.2"
+            },
+            "engines": {
+                "node": "^20.19 || ^22.12 || >=24"
+            },
+            "peerDependencies": {
+                "svelte": "^5.46.4",
+                "vite": "^8.0.0-beta.7 || ^8.0.0"
+            }
+        },
+        "node_modules/@tailwindcss/forms": {
+            "version": "0.5.11",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/forms/-/forms-0.5.11.tgz",
+            "integrity": "sha512-h9wegbZDPurxG22xZSoWtdzc41/OlNEUQERNqI/0fOwa2aVlWGu7C35E/x6LDyD3lgtztFSSjKZyuVM0hxhbgA==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "mini-svg-data-uri": "^1.2.3"
+            },
+            "peerDependencies": {
+                "tailwindcss": ">=3.0.0 || >= 3.0.0-alpha.1 || >= 4.0.0-alpha.20 || >= 4.0.0-beta.1"
+            }
+        },
+        "node_modules/@tailwindcss/node": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/node/-/node-4.3.5.tgz",
+            "integrity": "sha512-yT53FzV4ke0cr/BguDxhWMpm5MJu1O2muzk+tKw6lKHjODAsYArBbWwFbJiaksfzFv1tpkO9QHGzmfs1hJT66g==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@jridgewell/remapping": "^2.3.5",
+                "enhanced-resolve": "^5.24.5",
+                "jiti": "^2.7.0",
+                "lightningcss": "1.33.0",
+                "magic-string": "^1.1.0",
+                "source-map-js": "^1.2.1",
+                "tailwindcss": "4.3.5"
+            }
+        },
+        "node_modules/@tailwindcss/oxide": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide/-/oxide-4.3.5.tgz",
+            "integrity": "sha512-PynqGLZsZvwM9tqD/CUxkOIfyd6K5elZ2MooauzJryP/UqXYgi3yYbtt3N0Xe+MHV/eFKPFQCEfIKAqlAS1CBg==",
+            "dev": true,
+            "license": "MIT",
+            "engines": {
+                "node": ">= 20"
+            },
+            "optionalDependencies": {
+                "@tailwindcss/oxide-android-arm64": "4.3.5",
+                "@tailwindcss/oxide-darwin-arm64": "4.3.5",
+                "@tailwindcss/oxide-darwin-x64": "4.3.5",
+                "@tailwindcss/oxide-freebsd-x64": "4.3.5",
+                "@tailwindcss/oxide-linux-arm-gnueabihf": "4.3.5",
+                "@tailwindcss/oxide-linux-arm64-gnu": "4.3.5",
+                "@tailwindcss/oxide-linux-arm64-musl": "4.3.5",
+                "@tailwindcss/oxide-linux-x64-gnu": "4.3.5",
+                "@tailwindcss/oxide-linux-x64-musl": "4.3.5",
+                "@tailwindcss/oxide-wasm32-wasi": "4.3.5",
+                "@tailwindcss/oxide-win32-arm64-msvc": "4.3.5",
+                "@tailwindcss/oxide-win32-x64-msvc": "4.3.5"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-android-arm64": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide-android-arm64/-/oxide-android-arm64-4.3.5.tgz",
+            "integrity": "sha512-Se0z5xMqcSQanJD1IYmO0cGpK3iv0fp3ZsIT7xRJZ1Da5PghvNoc46zz4jIQn+aan3dV9T8AermFNN9QPmsh0Q==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "android"
+            ],
+            "engines": {
+                "node": ">= 20"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-darwin-arm64": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide-darwin-arm64/-/oxide-darwin-arm64-4.3.5.tgz",
+            "integrity": "sha512-UPrgTDuUbvmqGMZuCnmI3FKee/tYKzKdp00/kuB4oSGB213VYg8QTdF7lVhnPoBXq/mIfJ+ILoBFqNOboWcMwQ==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "darwin"
+            ],
+            "engines": {
+                "node": ">= 20"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-darwin-x64": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide-darwin-x64/-/oxide-darwin-x64-4.3.5.tgz",
+            "integrity": "sha512-E+p7HEtjI0b8D7kbbWxH067cGui6d4c79COGko9fAPVE3rwc1E7ld2HFCbaG86AOGWS5VKQYqZOaf38ya4uxTQ==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "darwin"
+            ],
+            "engines": {
+                "node": ">= 20"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-freebsd-x64": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide-freebsd-x64/-/oxide-freebsd-x64-4.3.5.tgz",
+            "integrity": "sha512-yWEWcWyAG7rWOcTpJTjdhQ3pcaFY2h+0bqTRfgU3G2fz87ZU3AKdvdZKhslD+kyHnjBUWKvNdRYwIYC5dI1tIg==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "freebsd"
+            ],
+            "engines": {
+                "node": ">= 20"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-linux-arm-gnueabihf": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide-linux-arm-gnueabihf/-/oxide-linux-arm-gnueabihf-4.3.5.tgz",
+            "integrity": "sha512-WmeVjtJhZlr+smpqcdR2kQkkn6arHIJnUIBxTO2EJcTLGY1ecVXNo2hbSn8xc0IH2aEtys936iMWKGyj0GaKnA==",
+            "cpu": [
+                "arm"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": ">= 20"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-linux-arm64-gnu": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide-linux-arm64-gnu/-/oxide-linux-arm64-gnu-4.3.5.tgz",
+            "integrity": "sha512-DTCSyucc6ShMp1QMqV5R94Z7xlgNgUzkGmFF1rL5HH2Qjy4eSmEqy+YLGkqqYvWa4sILtgrBt1JjRKbneQtiFQ==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "libc": [
+                "glibc"
+            ],
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": ">= 20"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-linux-arm64-musl": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide-linux-arm64-musl/-/oxide-linux-arm64-musl-4.3.5.tgz",
+            "integrity": "sha512-H9lsvO4x9E4nE4Hi8h7NHHw0O/kcVSu+iOyFHNGdYzazGgDjFHZbE6S3hQ8kMcbNXSBlMdNi67LV5EVqtpaJtw==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "libc": [
+                "musl"
+            ],
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": ">= 20"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-linux-x64-gnu": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide-linux-x64-gnu/-/oxide-linux-x64-gnu-4.3.5.tgz",
+            "integrity": "sha512-4uxQvtBvPuIdl13WfUBj9xMZHH14PtHZ8OZdtLmdyDtG66sCa1t599NZT+jagkUzRtWhuul1qRZQ1nAJscXN5g==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "libc": [
+                "glibc"
+            ],
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": ">= 20"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-linux-x64-musl": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide-linux-x64-musl/-/oxide-linux-x64-musl-4.3.5.tgz",
+            "integrity": "sha512-0JQAzs7jwbA7O6+z/adU+Jk3AXwsu3npAhtr5escXS7TqEqWcaDV7qHuI+0Vy/KQRuVGnLQREcSJWYauyV3oqg==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "libc": [
+                "musl"
+            ],
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": ">= 20"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-wasm32-wasi": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide-wasm32-wasi/-/oxide-wasm32-wasi-4.3.5.tgz",
+            "integrity": "sha512-OJhFmlEfdzMr+avACdi40RPtnkW0B6hXyxL/8r+tnEHBWZji36CYRjEXrrvgBmaYsD3oEOBqwYFRKsYvzFe7Bw==",
+            "bundleDependencies": [
+                "@napi-rs/wasm-runtime",
+                "@emnapi/core",
+                "@emnapi/runtime",
+                "@tybys/wasm-util",
+                "@emnapi/wasi-threads",
+                "tslib"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "dependencies": {
+                "@emnapi/core": "^1.11.3",
+                "@emnapi/runtime": "^1.11.3",
+                "@emnapi/wasi-threads": "^1.2.3",
+                "@napi-rs/wasm-runtime": "^1.2.2",
+                "@tybys/wasm-util": "^0.10.3",
+                "tslib": "^2.8.1"
+            },
+            "engines": {
+                "node": "^20.19.0 || ^22.13.0 || >=23.5.0"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-wasm32-wasi/node_modules/@emnapi/core": {
+            "version": "1.11.3",
+            "dev": true,
+            "inBundle": true,
+            "license": "MIT",
+            "optional": true,
+            "dependencies": {
+                "@emnapi/wasi-threads": "1.2.3",
+                "tslib": "^2.4.0"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-wasm32-wasi/node_modules/@emnapi/runtime": {
+            "version": "1.11.3",
+            "dev": true,
+            "inBundle": true,
+            "license": "MIT",
+            "optional": true,
+            "dependencies": {
+                "tslib": "^2.4.0"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-wasm32-wasi/node_modules/@emnapi/wasi-threads": {
+            "version": "1.2.3",
+            "dev": true,
+            "inBundle": true,
+            "license": "MIT",
+            "optional": true,
+            "dependencies": {
+                "tslib": "^2.4.0"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-wasm32-wasi/node_modules/@napi-rs/wasm-runtime": {
+            "version": "1.2.2",
+            "dev": true,
+            "inBundle": true,
+            "license": "MIT",
+            "optional": true,
+            "dependencies": {
+                "@tybys/wasm-util": "^0.10.3"
+            },
+            "engines": {
+                "node": "^20.19.0 || ^22.13.0 || >=23.5.0"
+            },
+            "funding": {
+                "type": "github",
+                "url": "https://github.com/sponsors/Brooooooklyn"
+            },
+            "peerDependencies": {
+                "@emnapi/core": "^1.7.1 || ^2.0.0-alpha.3",
+                "@emnapi/runtime": "^1.7.1 || ^2.0.0-alpha.3"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-wasm32-wasi/node_modules/@tybys/wasm-util": {
+            "version": "0.10.3",
+            "dev": true,
+            "inBundle": true,
+            "license": "MIT",
+            "optional": true,
+            "dependencies": {
+                "tslib": "^2.4.0"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-wasm32-wasi/node_modules/tslib": {
+            "version": "2.8.1",
+            "dev": true,
+            "inBundle": true,
+            "license": "0BSD",
+            "optional": true
+        },
+        "node_modules/@tailwindcss/oxide-win32-arm64-msvc": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide-win32-arm64-msvc/-/oxide-win32-arm64-msvc-4.3.5.tgz",
+            "integrity": "sha512-9o8jgthi+QE5eandnboiJT64VQfnIArfZzSTdgbhEK5aafdiu2jTW9Honi/mwYHxBZuH1vAC57IFyrh+0iK5Gg==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "win32"
+            ],
+            "engines": {
+                "node": ">= 20"
+            }
+        },
+        "node_modules/@tailwindcss/oxide-win32-x64-msvc": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/oxide-win32-x64-msvc/-/oxide-win32-x64-msvc-4.3.5.tgz",
+            "integrity": "sha512-XiKFfIy1RWe7qK4WqByxNW7Oz1/nkOy8o/BWhHminyV1PmpUd8Eedj5v2A8h2kpqeVlz6xRnwk9Fr/ZXNLcZfg==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "win32"
+            ],
+            "engines": {
+                "node": ">= 20"
+            }
+        },
+        "node_modules/@tailwindcss/postcss": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/postcss/-/postcss-4.3.5.tgz",
+            "integrity": "sha512-FAV37Tlx9wBiT/hkfgVD0Q6CWsP2oUX3lf28nrfjW8+ksILjnpuFulUqWDfNR4/ZiEHHDRBX8DUTzD1Rys687A==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@alloc/quick-lru": "^5.2.0",
+                "@tailwindcss/node": "4.3.5",
+                "@tailwindcss/oxide": "4.3.5",
+                "postcss": "^8.5.25",
+                "tailwindcss": "4.3.5"
+            }
+        },
+        "node_modules/@tailwindcss/typography": {
+            "version": "0.5.20",
+            "resolved": "https://registry.npmjs.org/@tailwindcss/typography/-/typography-0.5.20.tgz",
+            "integrity": "sha512-hwbzQuNUfcPvbegQFatVPl/MY/tcM9KLl963hQ5laJKPh81TEZ1+dNG9PirGvcaDBkp+BCshExAyKVPW91dozw==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "postcss-selector-parser": "6.0.10"
+            },
+            "peerDependencies": {
+                "tailwindcss": ">=3.0.0 || >=4.0.0 || insiders"
+            }
+        },
+        "node_modules/@tanstack/virtual-core": {
+            "version": "3.19.17",
+            "resolved": "https://registry.npmjs.org/@tanstack/virtual-core/-/virtual-core-3.19.17.tgz",
+            "integrity": "sha512-oPqgWxdEaEVPdksi76yQ0IuLWA/mPv/ThES3pbTVicrnHOhDAYJMWOrigfPwgTZO0LrebMM/TEW8/VqZWpNCrw==",
+            "dev": true,
+            "license": "MIT",
+            "funding": {
+                "type": "github",
+                "url": "https://github.com/sponsors/tannerlinsley"
+            }
+        },
+        "node_modules/@types/estree": {
+            "version": "1.0.11",
+            "resolved": "https://registry.npmjs.org/@types/estree/-/estree-1.0.11.tgz",
+            "integrity": "sha512-YBdNe5JcjYR0sPhJW1QIeRCmI11YhYvaRuGCs9+WCeTTb+Yhb2BE2XMe5/wAqF10FK5g3+q1PDhQABfT7aX0gg==",
+            "dev": true,
+            "license": "MIT"
+        },
+        "node_modules/@types/prismjs": {
+            "version": "1.26.6",
+            "resolved": "https://registry.npmjs.org/@types/prismjs/-/prismjs-1.26.6.tgz",
+            "integrity": "sha512-vqlvI7qlMvcCBbVe0AKAb4f97//Hy0EBTaiW8AalRnG/xAN5zOiWWyrNqNXeq8+KAuvRewjCVY1+IPxk4RdNYw==",
+            "dev": true,
+            "license": "MIT"
+        },
+        "node_modules/@xterm/addon-fit": {
+            "version": "0.11.0",
+            "resolved": "https://registry.npmjs.org/@xterm/addon-fit/-/addon-fit-0.11.0.tgz",
+            "integrity": "sha512-jYcgT6xtVYhnhgxh3QgYDnnNMYTcf8ElbxxFzX0IZo+vabQqSPAjC3c1wJrKB5E19VwQei89QCiZZP86DCPF7g==",
+            "dev": true,
+            "license": "MIT"
+        },
+        "node_modules/@xterm/xterm": {
+            "version": "6.0.0",
+            "resolved": "https://registry.npmjs.org/@xterm/xterm/-/xterm-6.0.0.tgz",
+            "integrity": "sha512-TQwDdQGtwwDt+2cgKDLn0IRaSxYu1tSUjgKarSDkUM0ZNiSRXFpjxEsvc/Zgc5kq5omJ+V0a8/kIM2WD3sMOYg==",
+            "dev": true,
+            "license": "MIT",
+            "workspaces": [
+                "addons/*"
+            ]
+        },
+        "node_modules/acorn": {
+            "version": "8.19.0",
+            "resolved": "https://registry.npmjs.org/acorn/-/acorn-8.19.0.tgz",
+            "integrity": "sha512-oJlA3XiRm7Cyk6qFD2Jn8ak9B7jSy0qy00ADO3+8dpT0LSjFihQYv4C02LFCSYJV3Q37xYwwRy5m+IpIiUzqWw==",
+            "dev": true,
+            "license": "MIT",
+            "bin": {
+                "acorn": "bin/acorn"
+            },
+            "engines": {
+                "node": ">=0.4.0"
+            }
+        },
+        "node_modules/aria-query": {
+            "version": "5.3.1",
+            "resolved": "https://registry.npmjs.org/aria-query/-/aria-query-5.3.1.tgz",
+            "integrity": "sha512-Z/ZeOgVl7bcSYZ/u/rh0fOpvEpq//LZmdbkXyc7syVzjPAhfOa9ebsdTSjEBDU4vs5nC98Kfduj1uFo0qyET3g==",
+            "dev": true,
+            "license": "Apache-2.0",
+            "engines": {
+                "node": ">= 0.4"
+            }
+        },
+        "node_modules/axobject-query": {
+            "version": "4.1.0",
+            "resolved": "https://registry.npmjs.org/axobject-query/-/axobject-query-4.1.0.tgz",
+            "integrity": "sha512-qIj0G9wZbMGNLjLmg1PT6v2mE9AH2zlnADJD/2tC6E00hgmhUOfEB6greHPAfLRSufHqROIUTkw6E+M3lH0PTQ==",
+            "dev": true,
+            "license": "Apache-2.0",
+            "engines": {
+                "node": ">= 0.4"
+            }
+        },
+        "node_modules/clsx": {
+            "version": "2.1.1",
+            "resolved": "https://registry.npmjs.org/clsx/-/clsx-2.1.1.tgz",
+            "integrity": "sha512-eYm0QWBtUrBWZWG0d386OGAw16Z995PiOVo2B7bjWSbHedGl5e0ZWaq65kOGgUSNesEIDkB9ISbTg/JK9dhCZA==",
+            "dev": true,
+            "license": "MIT",
+            "engines": {
+                "node": ">=6"
+            }
+        },
+        "node_modules/cobe": {
+            "version": "2.1.0",
+            "resolved": "https://registry.npmjs.org/cobe/-/cobe-2.1.0.tgz",
+            "integrity": "sha512-SeuXUbk4woQiazPQgNlwpDn/s+F3l6J7mSQGgCW10A6U5EiWDsKTdvKqY7fP6v/WJxSZWo0zPBRwNlqbQyLuMg==",
+            "dev": true,
+            "license": "MIT"
+        },
+        "node_modules/cookie": {
+            "version": "2.0.2",
+            "resolved": "https://registry.npmjs.org/cookie/-/cookie-2.0.2.tgz",
+            "integrity": "sha512-SL0cVuEdETEp7pN0FuZb01toc3vnODEfVUCooxG1SJN0yIirh7JMb9X9bvfCFf0vzzbT68RdbKDHYTiWy7a7iw==",
+            "license": "MIT",
+            "engines": {
+                "node": ">=22"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/express"
+            }
+        },
+        "node_modules/detect-libc": {
+            "version": "2.1.2",
+            "resolved": "https://registry.npmjs.org/detect-libc/-/detect-libc-2.1.2.tgz",
+            "integrity": "sha512-Btj2BOOO83o3WyH59e8MgXsxEQVcarkUOpEYrubB0urwnN10yQ364rsiByU11nZlqWYZm05i/of7io4mzihBtQ==",
+            "dev": true,
+            "license": "Apache-2.0",
+            "engines": {
+                "node": ">=8"
+            }
+        },
+        "node_modules/devalue": {
+            "version": "6.0.4",
+            "resolved": "https://registry.npmjs.org/devalue/-/devalue-6.0.4.tgz",
+            "integrity": "sha512-8L3d5HaKt6/wnWKRtwmJu7qrLM6YiGb6mxktIFfgjQzQzIAR5vAZdHioZv/252Pp4SN/xu47oxe7RlwoZzWTTA==",
+            "dev": true,
+            "license": "MIT",
+            "engines": {
+                "node": ">=18"
+            }
+        },
+        "node_modules/enhanced-resolve": {
+            "version": "5.27.2",
+            "resolved": "https://registry.npmjs.org/enhanced-resolve/-/enhanced-resolve-5.27.2.tgz",
+            "integrity": "sha512-Cpp3nuaI7ZdgEsvVP6zzk08uxrfGTSUnDwijv6PZfe8qHjcUYv5X9bJF71WTt5HwOeaeVandf9zACK4jcWroNw==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "graceful-fs": "^4.2.4",
+                "tapable": "^2.3.3"
+            },
+            "engines": {
+                "node": ">=10.13.0"
+            }
+        },
+        "node_modules/esm-env": {
+            "version": "1.2.2",
+            "resolved": "https://registry.npmjs.org/esm-env/-/esm-env-1.2.2.tgz",
+            "integrity": "sha512-Epxrv+Nr/CaL4ZcFGPJIYLWFom+YeV1DqMLHJoEd9SYRxNbaFruBwfEX/kkHUJf55j2+TUbmDcmuilbP1TmXHA==",
+            "dev": true,
+            "license": "MIT"
+        },
+        "node_modules/esrap": {
+            "version": "2.4.2",
+            "resolved": "https://registry.npmjs.org/esrap/-/esrap-2.4.2.tgz",
+            "integrity": "sha512-WpVZsWnSheHBy+fGrO/0duwnbe6ODZH1QyBbjupreSCJGojaBWRncrq+HVeIJ8eHQjEwSJg9hC4yPJyNVOrpqg==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@jridgewell/sourcemap-codec": "^1.4.15"
+            },
+            "peerDependencies": {
+                "@typescript-eslint/types": "^8.2.0"
+            },
+            "peerDependenciesMeta": {
+                "@typescript-eslint/types": {
+                    "optional": true
+                }
+            }
+        },
+        "node_modules/fdir": {
+            "version": "6.5.0",
+            "resolved": "https://registry.npmjs.org/fdir/-/fdir-6.5.0.tgz",
+            "integrity": "sha512-tIbYtZbucOs0BRGqPJkshJUYdL+SDH7dVM8gjy+ERp3WAUjLEFJE+02kanyHtwjWOnwrKYBiwAmM0p4kLJAnXg==",
+            "dev": true,
+            "license": "MIT",
+            "engines": {
+                "node": ">=12.0.0"
+            },
+            "peerDependencies": {
+                "picomatch": "^3 || ^4"
+            },
+            "peerDependenciesMeta": {
+                "picomatch": {
+                    "optional": true
+                }
+            }
+        },
+        "node_modules/fsevents": {
+            "version": "2.3.3",
+            "resolved": "https://registry.npmjs.org/fsevents/-/fsevents-2.3.3.tgz",
+            "integrity": "sha512-5xoDfX+fL7faATnagmWPpbFtwh/R77WmMMqqHGS65C3vvB0YHrgF+B1YmZ3441tMj5n63k0212XNoJwzlhffQw==",
+            "dev": true,
+            "hasInstallScript": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "darwin"
+            ],
+            "engines": {
+                "node": "^8.16.0 || ^10.6.0 || >=11.0.0"
+            }
+        },
+        "node_modules/graceful-fs": {
+            "version": "4.2.12",
+            "resolved": "https://registry.npmjs.org/graceful-fs/-/graceful-fs-4.2.12.tgz",
+            "integrity": "sha512-iuyGF2E4oafQfPsRrG2wtY2ILupMhvtdrhzrxB+0VcjsPpSPttpfYdjnGFGsTi5MaJFjI1jOKHPQ6UTbTj9TAw==",
+            "dev": true,
+            "license": "BlueOak-1.0.0"
+        },
+        "node_modules/is-reference": {
+            "version": "3.0.3",
+            "resolved": "https://registry.npmjs.org/is-reference/-/is-reference-3.0.3.tgz",
+            "integrity": "sha512-ixkJoqQvAP88E6wLydLGGqCJsrFUnqoH6HnaczB8XmDH1oaWU+xxdptvikTgaEhtZ53Ky6YXiBuUI2WXLMCwjw==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@types/estree": "^1.0.6"
+            }
+        },
+        "node_modules/jiti": {
+            "version": "2.7.0",
+            "resolved": "https://registry.npmjs.org/jiti/-/jiti-2.7.0.tgz",
+            "integrity": "sha512-AC/7JofJvZGrrneWNaEnJeOLUx+JlGt7tNa0wZiRPT4MY1wmfKjt2+6O2p2uz2+skll8OZZmJMNqeke7kKbNgQ==",
+            "dev": true,
+            "license": "MIT",
+            "bin": {
+                "jiti": "lib/jiti-cli.mjs"
+            }
+        },
+        "node_modules/laravel-vite-plugin": {
+            "version": "3.2.1",
+            "resolved": "https://registry.npmjs.org/laravel-vite-plugin/-/laravel-vite-plugin-3.2.1.tgz",
+            "integrity": "sha512-VqWn6U4YC1zRYVDlR/hu7JHesXqwj+DsEBSlVAe7al1MlAE5aYslyuyYV7v47DCGLGKJZxfbaZnApsIHdYIBJA==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "picocolors": "^1.0.0",
+                "tinyglobby": "^0.2.12",
+                "vite-plugin-full-reload": "^1.1.0"
+            },
+            "bin": {
+                "clean-orphaned-assets": "bin/clean.js"
+            },
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            },
+            "peerDependencies": {
+                "fontaine": "^0.8.0 || ^1.0.0",
+                "vite": "^8.0.0"
+            },
+            "peerDependenciesMeta": {
+                "fontaine": {
+                    "optional": true
+                }
+            }
+        },
+        "node_modules/lightningcss": {
+            "version": "1.33.0",
+            "resolved": "https://registry.npmjs.org/lightningcss/-/lightningcss-1.33.0.tgz",
+            "integrity": "sha512-WkUDrojuJs0xkgGf2udWxa3yGBRxPtxUkB79i6aCZLRgc7PM8fZe9TosfPDcvEpQZbuFASnHYmRLBLUbmLOIIA==",
+            "dev": true,
+            "license": "MPL-2.0",
+            "dependencies": {
+                "detect-libc": "^2.0.3"
+            },
+            "engines": {
+                "node": ">= 12.0.0"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/parcel"
+            },
+            "optionalDependencies": {
+                "lightningcss-android-arm64": "1.33.0",
+                "lightningcss-darwin-arm64": "1.33.0",
+                "lightningcss-darwin-x64": "1.33.0",
+                "lightningcss-freebsd-x64": "1.33.0",
+                "lightningcss-linux-arm-gnueabihf": "1.33.0",
+                "lightningcss-linux-arm64-gnu": "1.33.0",
+                "lightningcss-linux-arm64-musl": "1.33.0",
+                "lightningcss-linux-x64-gnu": "1.33.0",
+                "lightningcss-linux-x64-musl": "1.33.0",
+                "lightningcss-win32-arm64-msvc": "1.33.0",
+                "lightningcss-win32-x64-msvc": "1.33.0"
+            }
+        },
+        "node_modules/lightningcss-android-arm64": {
+            "version": "1.33.0",
+            "resolved": "https://registry.npmjs.org/lightningcss-android-arm64/-/lightningcss-android-arm64-1.33.0.tgz",
+            "integrity": "sha512-gEpRTalKdosp4Bb8qWtc2iOgE5SeIHlpS1up9bFq2wAyYhl1UdTObYiHe98zEM9SQvSoqQZ1IQD0JNpg3Ml5pg==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "license": "MPL-2.0",
+            "optional": true,
+            "os": [
+                "android"
+            ],
+            "engines": {
+                "node": ">= 12.0.0"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/parcel"
+            }
+        },
+        "node_modules/lightningcss-darwin-arm64": {
+            "version": "1.33.0",
+            "resolved": "https://registry.npmjs.org/lightningcss-darwin-arm64/-/lightningcss-darwin-arm64-1.33.0.tgz",
+            "integrity": "sha512-Sciaz8eenNTKn9b3t7+xr0ipTp9YxKQY4npwQ3mrRuL0BAVHBLyZxofhaKBAVtzmtRZ/zTyo0/to4B1uWG/Djg==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "license": "MPL-2.0",
+            "optional": true,
+            "os": [
+                "darwin"
+            ],
+            "engines": {
+                "node": ">= 12.0.0"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/parcel"
+            }
+        },
+        "node_modules/lightningcss-darwin-x64": {
+            "version": "1.33.0",
+            "resolved": "https://registry.npmjs.org/lightningcss-darwin-x64/-/lightningcss-darwin-x64-1.33.0.tgz",
+            "integrity": "sha512-Z5UPAxzrjlWNNyGy6i65cJzzvgJ5D3T6wMvs+gWpY9d7qRhANrxqAp6LhxIgZhWEw18RfJTGcRxjuLIBr+m8XQ==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "license": "MPL-2.0",
+            "optional": true,
+            "os": [
+                "darwin"
+            ],
+            "engines": {
+                "node": ">= 12.0.0"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/parcel"
+            }
+        },
+        "node_modules/lightningcss-freebsd-x64": {
+            "version": "1.33.0",
+            "resolved": "https://registry.npmjs.org/lightningcss-freebsd-x64/-/lightningcss-freebsd-x64-1.33.0.tgz",
+            "integrity": "sha512-QQM/Ti/hQajJwCY+RiWuCZ9sdtI/XQk7nDK5vC8kkdwixezOlDgvDx7+RT+QjK6FcFT4MpsuoBnHIo/O3StRRg==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "license": "MPL-2.0",
+            "optional": true,
+            "os": [
+                "freebsd"
+            ],
+            "engines": {
+                "node": ">= 12.0.0"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/parcel"
+            }
+        },
+        "node_modules/lightningcss-linux-arm-gnueabihf": {
+            "version": "1.33.0",
+            "resolved": "https://registry.npmjs.org/lightningcss-linux-arm-gnueabihf/-/lightningcss-linux-arm-gnueabihf-1.33.0.tgz",
+            "integrity": "sha512-N7FVBe6iS24MlM6R/4RBTxGhQheZGs7tiQ9U32UtF75NzP5Q7xWPRqLBCKxlRQRk3rY1jCIPLzx7WzOhuUIRLQ==",
+            "cpu": [
+                "arm"
+            ],
+            "dev": true,
+            "license": "MPL-2.0",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": ">= 12.0.0"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/parcel"
+            }
+        },
+        "node_modules/lightningcss-linux-arm64-gnu": {
+            "version": "1.33.0",
+            "resolved": "https://registry.npmjs.org/lightningcss-linux-arm64-gnu/-/lightningcss-linux-arm64-gnu-1.33.0.tgz",
+            "integrity": "sha512-j2v/itmy4HlNxlc6voKXYgBqNi0Ng2LShg4z7GufpEgs05P+2suBVyi9I6YHq5uoVFx9ETin3eCEhLVyXGQnKg==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "libc": [
+                "glibc"
+            ],
+            "license": "MPL-2.0",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": ">= 12.0.0"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/parcel"
+            }
+        },
+        "node_modules/lightningcss-linux-arm64-musl": {
+            "version": "1.33.0",
+            "resolved": "https://registry.npmjs.org/lightningcss-linux-arm64-musl/-/lightningcss-linux-arm64-musl-1.33.0.tgz",
+            "integrity": "sha512-yiO5ROMuYQgXbC60yjZU5CYSFZGKXL0HFATXt9mHJn1+zW55oCtMI9NfcVhYLMFDL7gV7oBPon/EmMMGg2OvtQ==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "libc": [
+                "musl"
+            ],
+            "license": "MPL-2.0",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": ">= 12.0.0"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/parcel"
+            }
+        },
+        "node_modules/lightningcss-linux-x64-gnu": {
+            "version": "1.33.0",
+            "resolved": "https://registry.npmjs.org/lightningcss-linux-x64-gnu/-/lightningcss-linux-x64-gnu-1.33.0.tgz",
+            "integrity": "sha512-ar+Ju7LmcN0Jo4FpL4hpFybwNG9/3A/Br5KW2n2jyODg3MEZXaDYADdemoNS+BDNfMgKvylJLj4S5tyRActuAg==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "libc": [
+                "glibc"
+            ],
+            "license": "MPL-2.0",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": ">= 12.0.0"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/parcel"
+            }
+        },
+        "node_modules/lightningcss-linux-x64-musl": {
+            "version": "1.33.0",
+            "resolved": "https://registry.npmjs.org/lightningcss-linux-x64-musl/-/lightningcss-linux-x64-musl-1.33.0.tgz",
+            "integrity": "sha512-RYiYbkokw0trfKqqzfF55lginwEPrD3OJDfTuJzFs1MK6iFnDenaz1fqLLtX4ITG3OktJQXOeTaw1awrBAlZPw==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "libc": [
+                "musl"
+            ],
+            "license": "MPL-2.0",
+            "optional": true,
+            "os": [
+                "linux"
+            ],
+            "engines": {
+                "node": ">= 12.0.0"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/parcel"
+            }
+        },
+        "node_modules/lightningcss-win32-arm64-msvc": {
+            "version": "1.33.0",
+            "resolved": "https://registry.npmjs.org/lightningcss-win32-arm64-msvc/-/lightningcss-win32-arm64-msvc-1.33.0.tgz",
+            "integrity": "sha512-1K+MPfLSFVpphzpdbfkhlWk6wBrTObBzS2T6db10PNOZgR9GoVsAWzwNyuhUYYbTp23j+4RrncfujZ4uAzXvwA==",
+            "cpu": [
+                "arm64"
+            ],
+            "dev": true,
+            "license": "MPL-2.0",
+            "optional": true,
+            "os": [
+                "win32"
+            ],
+            "engines": {
+                "node": ">= 12.0.0"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/parcel"
+            }
+        },
+        "node_modules/lightningcss-win32-x64-msvc": {
+            "version": "1.33.0",
+            "resolved": "https://registry.npmjs.org/lightningcss-win32-x64-msvc/-/lightningcss-win32-x64-msvc-1.33.0.tgz",
+            "integrity": "sha512-OlEICDx/Xl0FqSp4bry8zFnCvGpig3Gl4gCquvYwHuqJKEC1+n9NgDniFvqHGmMv1ZkqDJrDqKKSykTDX+ehuA==",
+            "cpu": [
+                "x64"
+            ],
+            "dev": true,
+            "license": "MPL-2.0",
+            "optional": true,
+            "os": [
+                "win32"
+            ],
+            "engines": {
+                "node": ">= 12.0.0"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/parcel"
+            }
+        },
+        "node_modules/locate-character": {
+            "version": "3.0.0",
+            "resolved": "https://registry.npmjs.org/locate-character/-/locate-character-3.0.0.tgz",
+            "integrity": "sha512-SW13ws7BjaeJ6p7Q6CO2nchbYEc3X3J6WrmTTDto7yMPqVSZTUyY5Tjbid+Ab8gLnATtygYtiDIJGQRRn2ZOiA==",
+            "dev": true,
+            "license": "MIT"
+        },
+        "node_modules/magic-string": {
+            "version": "1.4.5",
+            "resolved": "https://registry.npmjs.org/magic-string/-/magic-string-1.4.5.tgz",
+            "integrity": "sha512-oLLC2+YvQUfAa+vxoufE/yc1icb87M9iXIRqAoR/2EhE/8cb3SF/+Gi0c2By1B+5Vz2e2vQtUvHiu1+63Znh+w==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@jridgewell/sourcemap-codec": "^1.6.0"
+            }
+        },
+        "node_modules/mini-svg-data-uri": {
+            "version": "1.4.4",
+            "resolved": "https://registry.npmjs.org/mini-svg-data-uri/-/mini-svg-data-uri-1.4.4.tgz",
+            "integrity": "sha512-r9deDe9p5FJUPZAk3A59wGH7Ii9YrjjWw0jmw/liSbHl2CHiyXj6FcDXDu2K3TjVAXqiJdaw3xxwlZZr9E6nHg==",
+            "dev": true,
+            "license": "MIT",
+            "bin": {
+                "mini-svg-data-uri": "cli.js"
+            }
+        },
+        "node_modules/nanoid": {
+            "version": "3.3.20",
+            "resolved": "https://registry.npmjs.org/nanoid/-/nanoid-3.3.20.tgz",
+            "integrity": "sha512-uKdg2G3GNCKQn9byYOpxbGqrT2fGO5KRt5J/8b3pok8rT6qxGWF6hxMyJiEYtAf+FVyYuD9hRaDqX5uPFYJ4ZQ==",
+            "dev": true,
+            "funding": [
+                {
+                    "type": "github",
+                    "url": "https://github.com/sponsors/ai"
+                }
+            ],
+            "license": "MIT",
+            "bin": {
+                "nanoid": "bin/nanoid.cjs"
+            },
+            "engines": {
+                "node": "^10 || ^12 || ^13.7 || ^14 || >=15.0.1"
+            }
+        },
+        "node_modules/napi-windows-process-start-time": {
+            "version": "0.1.0",
+            "resolved": "https://registry.npmjs.org/napi-windows-process-start-time/-/napi-windows-process-start-time-0.1.0.tgz",
+            "integrity": "sha512-zHxhzKsIFu3elch3eFw69WEUGc79DFhbc3nD/WEOzWL/pFFLZRW13EHnuO0c+0YjncE5uCaS9ICHxOBXkb6vPw==",
+            "cpu": [
+                "x64",
+                "arm64"
+            ],
+            "dev": true,
+            "license": "MIT",
+            "optional": true,
+            "os": [
+                "win32"
+            ],
+            "engines": {
+                "node": ">=20"
+            }
+        },
+        "node_modules/node-addon-api": {
+            "version": "7.1.1",
+            "resolved": "https://registry.npmjs.org/node-addon-api/-/node-addon-api-7.1.1.tgz",
+            "integrity": "sha512-5m3bsyrjFWE1xf7nz7YXdN4udnVtXK6/Yfgn5qnahL6bCkf2yKt4k3nuTKAtT4r3IG8JNR2ncsIMdZuAzJjHQQ==",
+            "license": "MIT"
+        },
+        "node_modules/node-pty": {
+            "version": "1.1.0",
+            "resolved": "https://registry.npmjs.org/node-pty/-/node-pty-1.1.0.tgz",
+            "integrity": "sha512-20JqtutY6JPXTUnL0ij1uad7Qe1baT46lyolh2sSENDd4sTzKZ4nmAFkeAARDKwmlLjPx6XKRlwRUxwjOy+lUg==",
+            "hasInstallScript": true,
+            "license": "MIT",
+            "dependencies": {
+                "node-addon-api": "^7.1.0"
+            }
+        },
+        "node_modules/obug": {
+            "version": "3.0.0",
+            "resolved": "https://registry.npmjs.org/obug/-/obug-3.0.0.tgz",
+            "integrity": "sha512-5vvB5+W7ePv+p3uqxi+RcW1XAzLW0/hxt3/4X4Lc4qHudzOhmBiBwOY6DRob4WnanAEGvNcLjF+KNOufrUoEQw==",
+            "dev": true,
+            "funding": [
+                "https://github.com/sponsors/sxzz",
+                "https://opencollective.com/debug"
+            ],
+            "license": "MIT",
+            "engines": {
+                "node": ">=12.20.0"
+            }
+        },
+        "node_modules/picocolors": {
+            "version": "1.1.1",
+            "resolved": "https://registry.npmjs.org/picocolors/-/picocolors-1.1.1.tgz",
+            "integrity": "sha512-xceH2snhtb5M9liqDsmEw56le376mTZkEX/jEb/RxNFyegNul7eNslCXP9FDj/Lcu0X8KEyMceP2ntpaHrDEVA==",
+            "dev": true,
+            "license": "ISC"
+        },
+        "node_modules/picomatch": {
+            "version": "4.0.7",
+            "resolved": "https://registry.npmjs.org/picomatch/-/picomatch-4.0.7.tgz",
+            "integrity": "sha512-qcJu88Q2IWqJsDD529JKMdwGm/dvInW4HvQnRwiH9JtihJvzGOscDtHE3x1pBKeUOTysQ8kVmLnJ2kJu7yhcGA==",
+            "dev": true,
+            "license": "MIT",
+            "engines": {
+                "node": ">=12"
+            },
+            "funding": {
+                "url": "https://github.com/sponsors/jonschlinkert"
+            }
+        },
+        "node_modules/playwright": {
+            "version": "1.65.2",
+            "resolved": "https://registry.npmjs.org/playwright/-/playwright-1.65.2.tgz",
+            "integrity": "sha512-Bfg9lfUnqknFzjWrvz2GMckl656TWYwDHiR+T8MQK1V+Sp1D+ODuxpcsnMQ31BYH+LBiKs6kXRMInesqO8F41w==",
+            "dev": true,
+            "license": "Apache-2.0",
+            "dependencies": {
+                "playwright-core": "1.65.2"
+            },
+            "bin": {
+                "playwright": "cli.js"
+            },
+            "engines": {
+                "node": ">=20"
+            }
+        },
+        "node_modules/playwright-core": {
+            "version": "1.65.2",
+            "resolved": "https://registry.npmjs.org/playwright-core/-/playwright-core-1.65.2.tgz",
+            "integrity": "sha512-aHu9F46Mx5ha9iiB+VLZMUUtex3PBw4am9MHptc0IXaJhz++6YXsH96eEyThwCwMkIUiB8TdZcwXqnb3xKDzmA==",
+            "dev": true,
+            "license": "Apache-2.0",
+            "bin": {
+                "playwright-core": "cli.js"
+            },
+            "engines": {
+                "node": ">=20"
+            }
+        },
+        "node_modules/postcss": {
+            "version": "8.5.34",
+            "resolved": "https://registry.npmjs.org/postcss/-/postcss-8.5.34.tgz",
+            "integrity": "sha512-P1Qzj0XXZjMda74C7qiVnBG90UKNbyNUAOeQRBW8X63RsIMV57gevRqjnkELdwtZ/S2/uQFksJhmwuN8xShLPw==",
+            "dev": true,
+            "funding": [
+                {
+                    "type": "opencollective",
+                    "url": "https://opencollective.com/postcss/"
+                },
+                {
+                    "type": "tidelift",
+                    "url": "https://tidelift.com/funding/github/npm/postcss"
+                },
+                {
+                    "type": "github",
+                    "url": "https://github.com/sponsors/ai"
+                }
+            ],
+            "license": "MIT",
+            "dependencies": {
+                "nanoid": "^3.3.20",
+                "picocolors": "^1.1.1",
+                "source-map-js": "^1.2.4"
+            },
+            "engines": {
+                "node": "^10 || ^12 || >=14"
+            }
+        },
+        "node_modules/postcss-selector-parser": {
+            "version": "7.2.1",
+            "resolved": "https://registry.npmjs.org/postcss-selector-parser/-/postcss-selector-parser-7.2.1.tgz",
+            "integrity": "sha512-GwxlMgTTXwIom+ebC7an3k6RaJDwklRQQnfiXsLPGicu8FYV/k/+1/9YY2OU2+r938H2t4X0TDxoif+HP2rjzQ==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "util-deprecate": "^1.0.2"
+            },
+            "engines": {
+                "node": ">=4"
+            }
+        },
+        "node_modules/prism-react-renderer": {
+            "version": "2.4.1",
+            "resolved": "https://registry.npmjs.org/prism-react-renderer/-/prism-react-renderer-2.4.1.tgz",
+            "integrity": "sha512-ey8Ls/+Di31eqzUxC46h8MksNuGx/n0AAC8uKpwFau4RPDYLuE3EXTp8N8G2vX2N7UC/+IXeNUnlWBGGcAG+Ig==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@types/prismjs": "^1.26.0",
+                "clsx": "^2.0.0"
+            },
+            "peerDependencies": {
+                "react": ">=16.0.0"
+            }
+        },
+        "node_modules/react": {
+            "version": "19.3.1",
+            "resolved": "https://registry.npmjs.org/react/-/react-19.3.1.tgz",
+            "integrity": "sha512-QNhWdt7nrgVWWQG58QuGsAR3jv3Hbe4mb4vz7w2csnHavciZJgda1CPNaldF6eVxv90ud3jUXpKlHL69gO38yw==",
+            "dev": true,
+            "license": "MIT",
+            "peer": true,
+            "engines": {
+                "node": ">=0.10.0"
+            }
+        },
+        "node_modules/rolldown": {
+            "version": "1.3.4",
+            "resolved": "https://registry.npmjs.org/rolldown/-/rolldown-1.3.4.tgz",
+            "integrity": "sha512-p2rq4bfBmF0M6yaR8+A89fbkBQynZI2fxUW4G07eq9kpctAkpo7q5BZ4X4Mo4XZ7HHROu33cX9PeopUFN6u+2Q==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@oxc-project/types": "=0.160.0",
+                "@rolldown/pluginutils": "^1.0.0"
+            },
+            "bin": {
+                "rolldown": "bin/cli.mjs"
+            },
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            },
+            "optionalDependencies": {
+                "@rolldown/binding-android-arm-eabi": "1.3.4",
+                "@rolldown/binding-android-arm64": "1.3.4",
+                "@rolldown/binding-darwin-arm64": "1.3.4",
+                "@rolldown/binding-darwin-x64": "1.3.4",
+                "@rolldown/binding-freebsd-x64": "1.3.4",
+                "@rolldown/binding-linux-arm-gnueabihf": "1.3.4",
+                "@rolldown/binding-linux-arm64-gnu": "1.3.4",
+                "@rolldown/binding-linux-arm64-musl": "1.3.4",
+                "@rolldown/binding-linux-ppc64-gnu": "1.3.4",
+                "@rolldown/binding-linux-s390x-gnu": "1.3.4",
+                "@rolldown/binding-linux-x64-gnu": "1.3.4",
+                "@rolldown/binding-linux-x64-musl": "1.3.4",
+                "@rolldown/binding-openharmony-arm64": "1.3.4",
+                "@rolldown/binding-wasm32-wasi": "1.3.4",
+                "@rolldown/binding-win32-arm64-msvc": "1.3.4",
+                "@rolldown/binding-win32-x64-msvc": "1.3.4"
+            }
+        },
+        "node_modules/source-map-js": {
+            "version": "1.3.0",
+            "resolved": "https://registry.npmjs.org/source-map-js/-/source-map-js-1.3.0.tgz",
+            "integrity": "sha512-pdUVfIWcK0kCgK831ibqkZDcL7I9zljjOu0TQFnA+fiQ6y1CYqYB7RkTOHHO45FGMg5P/Mvk/+4ToQ7gAYAL5Q==",
+            "dev": true,
+            "license": "BSD-3-Clause",
+            "engines": {
+                "node": ">=6.0.0"
+            }
+        },
+        "node_modules/svelte": {
+            "version": "5.60.2",
+            "resolved": "https://registry.npmjs.org/svelte/-/svelte-5.60.2.tgz",
+            "integrity": "sha512-AlsscDbX17QNh1MV4ZO/7a8XpjDrWTDX8Wv3QjHzFATvC7NL+z/PRvu0poBAkVZe8dvpvieGBqcJio7aopkh0A==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@jridgewell/remapping": "^2.3.5",
+                "@jridgewell/sourcemap-codec": "^1.6.0",
+                "@sveltejs/acorn-typescript": "^1.0.13",
+                "@types/estree": "^1.0.9",
+                "acorn": "^8.18.0",
+                "aria-query": "5.3.1",
+                "axobject-query": "^4.1.0",
+                "clsx": "^2.1.1",
+                "devalue": "^6.0.4",
+                "esm-env": "^1.2.1",
+                "esrap": "^2.4.2",
+                "is-reference": "^3.0.3",
+                "locate-character": "^3.0.0",
+                "magic-string": "^0.30.11",
+                "zimmerframe": "^1.1.2"
+            },
+            "engines": {
+                "node": ">=18"
+            }
+        },
+        "node_modules/svelte/node_modules/magic-string": {
+            "version": "0.30.21",
+            "resolved": "https://registry.npmjs.org/magic-string/-/magic-string-0.30.21.tgz",
+            "integrity": "sha512-vd2F4YUyEXKGcLHoq+TEyCjxueSeHnFxyyjNp80yg0XV4vUhnDer/lvvlqM/arB5bXQN5K2/3oinyCRyx8T2CQ==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "@jridgewell/sourcemap-codec": "^1.5.5"
+            }
+        },
+        "node_modules/tailwind-scrollbar": {
+            "version": "4.0.2",
+            "resolved": "https://registry.npmjs.org/tailwind-scrollbar/-/tailwind-scrollbar-4.0.2.tgz",
+            "integrity": "sha512-wAQiIxAPqk0MNTPptVe/xoyWi27y+NRGnTwvn4PQnbvB9kp8QUBiGl/wsfoVBHnQxTmhXJSNt9NHTmcz9EivFA==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "prism-react-renderer": "^2.4.1"
+            },
+            "engines": {
+                "node": ">=12.13.0"
+            },
+            "peerDependencies": {
+                "tailwindcss": "4.x"
+            }
+        },
+        "node_modules/tailwindcss": {
+            "version": "4.3.5",
+            "resolved": "https://registry.npmjs.org/tailwindcss/-/tailwindcss-4.3.5.tgz",
+            "integrity": "sha512-FcQk9BuffmEHJP2G0XmB2SplU1aLTI7j07Kunk+U74Ny+XiWOtzXz9aujFZ/avntw1e2cOv/3PkgzflQ7gX2vQ==",
+            "dev": true,
+            "license": "MIT"
+        },
+        "node_modules/tapable": {
+            "version": "2.3.6",
+            "resolved": "https://registry.npmjs.org/tapable/-/tapable-2.3.6.tgz",
+            "integrity": "sha512-PLvwBVHOkT+I3o03s88ZTNf9xid1+7kS5qGKxIXUsC8iEfpmvRYCzptLiajDcpbS8tVmMUlAFQk9NdgF1UUQWA==",
+            "dev": true,
+            "license": "MIT",
+            "engines": {
+                "node": ">=6"
+            },
+            "funding": {
+                "type": "opencollective",
+                "url": "https://opencollective.com/webpack"
+            }
+        },
+        "node_modules/tinyglobby": {
+            "version": "0.2.17",
+            "resolved": "https://registry.npmjs.org/tinyglobby/-/tinyglobby-0.2.17.tgz",
+            "integrity": "sha512-wXR/dYpcqKmfWpEdZjiKJOwCNFndD0DMnrW/cYjVGttEkBfVgcLFHoNrlj47mjOVic9yyNu65alsgF4NQyTa2g==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "fdir": "^6.5.0",
+                "picomatch": "^4.0.4"
+            },
+            "engines": {
+                "node": ">=12.0.0"
+            },
+            "funding": {
+                "url": "https://github.com/sponsors/SuperchupuDev"
+            }
+        },
+        "node_modules/tw-animate-css": {
+            "version": "1.4.0",
+            "resolved": "https://registry.npmjs.org/tw-animate-css/-/tw-animate-css-1.4.0.tgz",
+            "integrity": "sha512-7bziOlRqH0hJx80h/3mbicLW7o8qLsH5+RaLR2t+OHM3D0JlWGODQKQ4cxbK7WlvmUxpcj6Kgu6EKqjrGFe3QQ==",
+            "dev": true,
+            "license": "MIT",
+            "funding": {
+                "url": "https://github.com/sponsors/Wombosvideo"
+            }
+        },
+        "node_modules/util-deprecate": {
+            "version": "1.0.2",
+            "resolved": "https://registry.npmjs.org/util-deprecate/-/util-deprecate-1.0.2.tgz",
+            "integrity": "sha512-EPD5q1uXyFxJpCrLnCc1nHnq3gOa6DZBocAIiI2TaSCA7VCJ1UJDMagCzIkXNsUYfD1daK//LTEQ8xiIbrHtcw==",
+            "dev": true,
+            "license": "MIT"
+        },
+        "node_modules/vite": {
+            "version": "8.4.1",
+            "resolved": "https://registry.npmjs.org/vite/-/vite-8.4.1.tgz",
+            "integrity": "sha512-2bl8n3+GkKBKQQR8CZC+t+3NvjWCBNh9S0Dbfu7hr7+Jjeg71jcZk7uKF6mo8GZXjIws+Nl6jhvAfHUO320VuQ==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "lightningcss": "^1.33.0",
+                "picomatch": "^4.0.7",
+                "postcss": "^8.5.34",
+                "rolldown": "~1.3.4",
+                "tinyglobby": "^0.2.17"
+            },
+            "bin": {
+                "vite": "bin/vite.js"
+            },
+            "engines": {
+                "node": "^20.19.0 || >=22.12.0"
+            },
+            "funding": {
+                "url": "https://github.com/vitejs/vite?sponsor=1"
+            },
+            "optionalDependencies": {
+                "fsevents": "~2.3.3",
+                "napi-windows-process-start-time": "^0.1.0"
+            },
+            "peerDependencies": {
+                "@types/node": "^20.19.0 || >=22.12.0",
+                "@vitejs/devtools": "^0.7.1 || ^0.8.0",
+                "esbuild": "^0.27.0 || ^0.28.0",
+                "jiti": ">=1.21.0",
+                "less": "^4.0.0",
+                "sass": "^1.70.0",
+                "sass-embedded": "^1.70.0",
+                "stylus": ">=0.54.8",
+                "sugarss": "^5.0.0",
+                "terser": "^5.16.0",
+                "tsx": "^4.8.1",
+                "yaml": "^2.4.2"
+            },
+            "peerDependenciesMeta": {
+                "@types/node": {
+                    "optional": true
+                },
+                "@vitejs/devtools": {
+                    "optional": true
+                },
+                "esbuild": {
+                    "optional": true
+                },
+                "jiti": {
+                    "optional": true
+                },
+                "less": {
+                    "optional": true
+                },
+                "sass": {
+                    "optional": true
+                },
+                "sass-embedded": {
+                    "optional": true
+                },
+                "stylus": {
+                    "optional": true
+                },
+                "sugarss": {
+                    "optional": true
+                },
+                "terser": {
+                    "optional": true
+                },
+                "tsx": {
+                    "optional": true
+                },
+                "yaml": {
+                    "optional": true
+                }
+            }
+        },
+        "node_modules/vite-plugin-full-reload": {
+            "version": "1.2.0",
+            "resolved": "https://registry.npmjs.org/vite-plugin-full-reload/-/vite-plugin-full-reload-1.2.0.tgz",
+            "integrity": "sha512-kz18NW79x0IHbxRSHm0jttP4zoO9P9gXh+n6UTwlNKnviTTEpOlum6oS9SmecrTtSr+muHEn5TUuC75UovQzcA==",
+            "dev": true,
+            "license": "MIT",
+            "dependencies": {
+                "picocolors": "^1.0.0",
+                "picomatch": "^2.3.1"
+            }
+        },
+        "node_modules/vite-plugin-full-reload/node_modules/picomatch": {
+            "version": "2.3.2",
+            "resolved": "https://registry.npmjs.org/picomatch/-/picomatch-2.3.2.tgz",
+            "integrity": "sha512-V7+vQEJ06Z+c5tSye8S+nHUfI51xoXIXjHQ99cQtKUkQqqO1kO/KCJUfZXuB47h/YBlDhah2H3hdUGXn8ie0oA==",
+            "dev": true,
+            "license": "MIT",
+            "engines": {
+                "node": ">=8.6"
+            },
+            "funding": {
+                "url": "https://github.com/sponsors/jonschlinkert"
+            }
+        },
+        "node_modules/vitefu": {
+            "version": "1.1.4",
+            "resolved": "https://registry.npmjs.org/vitefu/-/vitefu-1.1.4.tgz",
+            "integrity": "sha512-qbEIDswfXH3x3IYRMScl/bf1AVW0dn7Z8qkr7g7nohkusfuC7tcFa7t5EoTOz60AunosLM9sDrDjHxsX+Up+CQ==",
+            "dev": true,
+            "license": "MIT",
+            "workspaces": [
+                "tests/deps/*",
+                "tests/projects/*",
+                "tests/projects/workspace/packages/*"
+            ],
+            "peerDependencies": {
+                "vite": "^3.0.0 || ^4.0.0 || ^5.0.0 || ^6.0.0 || ^7.0.0 || ^8.0.0"
+            },
+            "peerDependenciesMeta": {
+                "vite": {
+                    "optional": true
+                }
+            }
+        },
+        "node_modules/ws": {
+            "version": "8.23.1",
+            "resolved": "https://registry.npmjs.org/ws/-/ws-8.23.1.tgz",
+            "integrity": "sha512-1rzWDSN0NOi3tpwgHsQExjWRoKUGtjCkJ2gZRaaRtzhYLboMytOI9pj9PU7yCgY37auqdd4OyLofZDbkeuZmPA==",
+            "license": "MIT",
+            "engines": {
+                "node": ">=10.0.0"
+            },
+            "peerDependencies": {
+                "bufferutil": "^4.0.1",
+                "utf-8-validate": ">=5.0.2"
+            },
+            "peerDependenciesMeta": {
+                "bufferutil": {
+                    "optional": true
+                },
+                "utf-8-validate": {
+                    "optional": true
+                }
+            }
+        },
+        "node_modules/zimmerframe": {
+            "version": "1.1.5",
+            "resolved": "https://registry.npmjs.org/zimmerframe/-/zimmerframe-1.1.5.tgz",
+            "integrity": "sha512-msJxIvYDYcoNL+PJsu+7qmpDWsYmAxTY+2TNYXXF0hzBzBk0BMecOqDOG/EckUoKCuKwObfbugIl8QpqHDXeFA==",
+            "dev": true,
+            "license": "MIT"
+        }
+    }
+}
diff --git a/tests/Feature/ProjectConfig/ChildRecordsWriteTest.php b/tests/Feature/ProjectConfig/ChildRecordsWriteTest.php
index af3d104..7f30edf 100644
--- a/tests/Feature/ProjectConfig/ChildRecordsWriteTest.php
+++ b/tests/Feature/ProjectConfig/ChildRecordsWriteTest.php
@@ -362,6 +362,16 @@ function childAdoptedVariable(Application $app, string $key, string $production,
     'database' => ['postgresql', []],
 ]);
 
+it('rejects containers on a standalone database', function () {
+    $errors = app(AdapterRegistry::class)->for('postgresql')->validate('res', [
+        'type' => 'postgresql',
+        'server' => 'prod-1',
+        'env' => ['X' => ['value' => 'y', 'containers' => ['worker']]],
+    ], $this->ctx);
+
+    expect(array_map(fn ($e) => $e->path, $errors))->toBe(['resources.res.env.X.containers']);
+});
+
 it('writes the IP allowlist, rejects an invalid one, and keeps build secrets on for a new application', function () {
     expect($this->application->fresh()->settings->use_build_secrets)->toBeTrue();
 
diff --git a/tests/Feature/ProjectConfig/ConfigPlannerTest.php b/tests/Feature/ProjectConfig/ConfigPlannerTest.php
index 99a7506..b1c471d 100644
--- a/tests/Feature/ProjectConfig/ConfigPlannerTest.php
+++ b/tests/Feature/ProjectConfig/ConfigPlannerTest.php
@@ -3,6 +3,7 @@
 use App\Models\Application;
 use App\Models\EnvironmentConfigLink;
 use App\Models\EnvironmentVariable;
+use App\Models\IntegrationToken;
 use App\Models\Server;
 use App\Services\ProjectConfig\AdapterRegistry;
 use App\Services\ProjectConfig\ApplyContext;
@@ -234,3 +235,87 @@ function plannerKinds(ConfigPlan $plan): array
 
     expect(array_map(fn ($error) => $error->path, $plan->errors))->toContain('resources.api.secret_manager.0.extra');
 });
+
+it('rejects containers on an application that is not Docker Compose', function () {
+    $plan = plannerPlan(['api' => plannerResource(['env' => ['QUEUE_URL' => ['value' => 'x', 'containers' => ['worker']]]])]);
+
+    expect(array_map(fn ($e) => $e->path, $plan->errors))->toBe(['resources.api.env.QUEUE_URL.containers']);
+});
+
+it('warns about unknown containers of a Docker Compose application with a loaded Compose file', function () {
+    Application::factory()->create([
+        'name' => 'api',
+        'config_key' => 'api',
+        'environment_id' => $this->fx['environment']->id,
+        'destination_id' => $this->fx['destination']->id,
+        'destination_type' => $this->fx['destination']->getMorphClass(),
+        'git_repository' => 'acme/api',
+        'git_branch' => 'main',
+        'build_pack' => 'dockercompose',
+        'docker_compose_raw' => "services:\n  app:\n    image: 'nginx:alpine'\n  worker:\n    image: 'busybox:latest'\n",
+    ]);
+
+    $plan = plannerPlan(['api' => plannerResource([
+        'build' => ['pack' => 'dockercompose'],
+        'env' => ['QUEUE_URL' => ['value' => 'redis://queue:6379', 'containers' => ['wroker']]],
+    ])]);
+
+    expect($plan->errors)->toBe([])
+        ->and($plan->warnings)->toBe(['resources.api.env.QUEUE_URL.containers: "wroker" is not a service in the Compose file. Services: app, worker.']);
+});
+
+it('does not warn about known containers of a Docker Compose application', function () {
+    Application::factory()->create([
+        'name' => 'api',
+        'config_key' => 'api',
+        'environment_id' => $this->fx['environment']->id,
+        'destination_id' => $this->fx['destination']->id,
+        'destination_type' => $this->fx['destination']->getMorphClass(),
+        'git_repository' => 'acme/api',
+        'git_branch' => 'main',
+        'build_pack' => 'dockercompose',
+        'docker_compose_raw' => "services:\n  app:\n    image: 'nginx:alpine'\n  worker:\n    image: 'busybox:latest'\n",
+    ]);
+
+    $plan = plannerPlan(['api' => plannerResource([
+        'build' => ['pack' => 'dockercompose'],
+        'env' => ['QUEUE_URL' => ['value' => 'x', 'containers' => ['worker']]],
+    ])]);
+
+    expect($plan->errors)->toBe([])
+        ->and($plan->warnings)->toBe([]);
+});
+
+it('does not warn about containers of a new Docker Compose application without a loaded Compose file', function () {
+    $plan = plannerPlan(['api' => plannerResource([
+        'build' => ['pack' => 'dockercompose'],
+        'env' => ['QUEUE_URL' => ['value' => 'x', 'containers' => ['wroker']]],
+    ])]);
+
+    expect($plan->errors)->toBe([])
+        ->and($plan->warnings)->toBe([]);
+});
+
+it('rejects wrong and missing secret manager settings for the token provider', function () {
+    IntegrationToken::factory()->create(['team_id' => $this->fx['team']->id, 'provider' => 'infisical', 'name' => 'infisical-prod', 'capabilities' => ['secrets']]);
+
+    $plan = plannerPlan(['api' => plannerResource([
+        'secret_manager' => ['token' => 'infisical-prod', 'settings' => ['project_id' => 'proj', 'secretPath' => '/app']],
+    ])]);
+
+    expect(array_map(fn ($e) => $e->path, $plan->errors))->toBe([
+        'resources.api.secret_manager.settings.secretPath',
+        'resources.api.secret_manager.settings.environment',
+    ])
+        ->and(array_map(fn ($e) => $e->path, $plan->errors))->not->toContain('resources.api.secret_manager.token');
+});
+
+it('accepts complete secret manager settings for the token provider', function () {
+    IntegrationToken::factory()->create(['team_id' => $this->fx['team']->id, 'provider' => 'vault', 'name' => 'vault-prod', 'capabilities' => ['secrets']]);
+
+    $plan = plannerPlan(['api' => plannerResource([
+        'secret_manager' => ['token' => 'vault-prod', 'settings' => ['mount' => 'secret', 'path' => 'apps/api']],
+    ])]);
+
+    expect(array_map(fn ($e) => $e->path, $plan->errors))->toBe([]);
+});
diff --git a/tests/Feature/ProjectConfig/ServiceAdapterTest.php b/tests/Feature/ProjectConfig/ServiceAdapterTest.php
index 6b8e3a9..3cf896b 100644
--- a/tests/Feature/ProjectConfig/ServiceAdapterTest.php
+++ b/tests/Feature/ProjectConfig/ServiceAdapterTest.php
@@ -147,3 +147,24 @@ function serviceApply(array $resources): EnvironmentConfigRevision
 
     expect(array_map(fn ($e) => $e->path, $plan->errors))->toContain('resources.api.env.URL');
 });
+
+it('rejects an env container that is not a service in the Compose file', function () {
+    $plan = servicePlan(['stack' => [
+        'type' => 'service', 'server' => 'prod-1', 'compose' => SERVICE_TEST_COMPOSE,
+        'env' => ['QUEUE_URL' => ['value' => 'redis://queue:6379', 'containers' => ['wroker', 'typo']]],
+    ]]);
+
+    expect(array_map(fn ($e) => $e->path, $plan->errors))->toBe([
+        'resources.stack.env.QUEUE_URL.containers',
+        'resources.stack.env.QUEUE_URL.containers',
+    ]);
+});
+
+it('accepts env containers that are services in the Compose file', function () {
+    $plan = servicePlan(['stack' => [
+        'type' => 'service', 'server' => 'prod-1', 'compose' => SERVICE_TEST_COMPOSE,
+        'env' => ['QUEUE_URL' => ['value' => 'redis://queue:6379', 'containers' => ['worker', 'web']]],
+    ]]);
+
+    expect($plan->errors)->toBe([]);
+});

```

Run the tests with `vendor/bin/pest` (a single file: `vendor/bin/pest path/to/Test.php`). PHP 8.5, Composer, Node and npm are installed and the dependencies are already in place. The tests use an in-memory SQLite database. Nobody is available to answer questions.

Review this change.