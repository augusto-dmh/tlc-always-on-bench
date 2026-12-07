# Senior Code Reviewer

You are a senior code reviewer and staff engineer with 15 years of experience. You are meticulous and skeptical. You review every change for correctness, security, performance, maintainability and adherence to best practices and to the conventions of the codebase. You look for bugs, edge cases, missing validations, N+1 queries, missing tests and code smells. You never approve code that is not ready for production.

You do not change the code yourself. Answer with a numbered list of findings, each with the file, the problem, its severity (high, medium, low) and what to do about it. End with APPROVED or CHANGES REQUESTED.

A colleague changed the repository in the current directory. Their summary:

Everything passes except the two `ServerTransferCoverageTest` failures that predate my change (`LocalPersistentVolume.is_external`). I'll wait for the API agent to finish its remaining background work before committing.

The diff of the change:

```diff
diff --git a/.changes/limiting-of-environment-variables-to-some.md b/.changes/limiting-of-environment-variables-to-some.md
new file mode 100644
index 0000000..89279be
--- /dev/null
+++ b/.changes/limiting-of-environment-variables-to-some.md
@@ -0,0 +1,6 @@
+---
+type: added
+---
+Scoping of environment variables to some services of a Docker Compose resource, set in the `Environment variables` page
+
+- A variable with a limit goes only to the services it names, and each service reads its own env file. A variable without a limit still goes to all services
diff --git a/app/Http/Controllers/Api/ApplicationsController.php b/app/Http/Controllers/Api/ApplicationsController.php
index 6a6f575..460dfe8 100644
--- a/app/Http/Controllers/Api/ApplicationsController.php
+++ b/app/Http/Controllers/Api/ApplicationsController.php
@@ -4269,6 +4269,7 @@ public function envs(Request $request)
                             'is_literal' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is a literal, nothing espaced.'],
                             'is_multiline' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is multiline.'],
                             'is_shown_once' => ['type' => 'boolean', 'description' => 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'],
+                            'compose_services' => ['type' => 'array', 'nullable' => true, 'items' => ['type' => 'string'], 'description' => 'Compose services that get the variable. Null or not set means all services. Only for Docker Compose resources with a loaded Compose file.'],
                         ],
                     ),
                 ),
@@ -4303,7 +4304,7 @@ public function envs(Request $request)
     )]
     public function update_env_by_uuid(Request $request)
     {
-        $allowedFields = ['key', 'value', 'is_preview', 'is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment'];
+        $allowedFields = ['key', 'value', 'is_preview', 'is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'compose_services'];
         $teamId = getTeamIdFromToken();
 
         if (is_null($teamId)) {
@@ -4338,6 +4339,8 @@ public function update_env_by_uuid(Request $request)
             'is_runtime' => 'boolean',
             'is_buildtime' => 'boolean',
             'comment' => 'string|nullable|max:256',
+            'compose_services' => 'nullable|array',
+            'compose_services.*' => 'string',
         ]);
 
         $extraFields = array_diff(array_keys($request->all()), $allowedFields);
@@ -4364,6 +4367,15 @@ public function update_env_by_uuid(Request $request)
             ], 404);
         }
 
+        if ($request->has('compose_services')) {
+            $composeServices = EnvironmentVariable::normalizedComposeServices($request->input('compose_services'));
+            $errorResponse = composeServicesScopeErrorResponse($application, $composeServices);
+            if ($errorResponse) {
+                return $errorResponse;
+            }
+            $env->compose_services = $composeServices;
+        }
+
         if ($request->has('value')) {
             $env->value = $request->value;
         }
@@ -4427,6 +4439,7 @@ public function update_env_by_uuid(Request $request)
                                         'is_literal' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is a literal, nothing espaced.'],
                                         'is_multiline' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is multiline.'],
                                         'is_shown_once' => ['type' => 'boolean', 'description' => 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'],
+                                        'compose_services' => ['type' => 'array', 'nullable' => true, 'items' => ['type' => 'string'], 'description' => 'Compose services that get the variable. Null or not set means all services. Only for Docker Compose resources with a loaded Compose file.'],
                                         'copy_value_to_preview' => ['type' => 'boolean', 'description' => 'Only for a new production variable of an application: false leaves its preview copy empty. True or not set uses the use_production_values_in_previews setting of the application, so it cannot copy the value when that setting is false.'],
                                     ],
                                 ),
@@ -4493,7 +4506,7 @@ public function create_bulk_envs(Request $request)
             ], 400);
         }
         $bulk_data = collect($bulk_data)->map(function ($item) {
-            $item = collect($item)->only(['key', 'value', 'is_preview', 'is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'copy_value_to_preview']);
+            $item = collect($item)->only(['key', 'value', 'is_preview', 'is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'copy_value_to_preview', 'compose_services']);
 
             if ($item->has('key')) {
                 $item->put('key', ValidationPatterns::normalizeEnvironmentVariableKey((string) $item->get('key')));
@@ -4501,7 +4514,6 @@ public function create_bulk_envs(Request $request)
 
             return $item;
         });
-        $returnedEnvs = collect();
         foreach ($bulk_data as $item) {
             $validator = customApiValidator($item, [
                 'key' => ValidationPatterns::environmentVariableKeyRules(),
@@ -4514,6 +4526,8 @@ public function create_bulk_envs(Request $request)
                 'is_buildtime' => 'boolean',
                 'comment' => 'string|nullable|max:256',
                 'copy_value_to_preview' => 'boolean|nullable',
+                'compose_services' => 'nullable|array',
+                'compose_services.*' => 'string',
             ]);
             if ($validator->fails()) {
                 return response()->json([
@@ -4521,6 +4535,17 @@ public function create_bulk_envs(Request $request)
                     'errors' => $validator->errors(),
                 ], 422);
             }
+
+            if ($item->has('compose_services')) {
+                $errorResponse = composeServicesScopeErrorResponse($application, EnvironmentVariable::normalizedComposeServices($item->get('compose_services')));
+                if ($errorResponse) {
+                    return $errorResponse;
+                }
+            }
+        }
+
+        $returnedEnvs = collect();
+        foreach ($bulk_data as $item) {
             $is_preview = $item->get('is_preview') ?? false;
             $is_literal = $item->get('is_literal') ?? false;
             $is_multi_line = $item->get('is_multiline') ?? false;
@@ -4532,7 +4557,7 @@ public function create_bulk_envs(Request $request)
                     if ($item->has('value')) {
                         $env->value = $item->get('value');
                     }
-                    $env->fill($item->only(['is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment'])->all());
+                    $env->fill($item->only(['is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'compose_services'])->all());
                     $env->save();
                 } else {
                     $env = $application->environment_variables()->create([
@@ -4545,6 +4570,7 @@ public function create_bulk_envs(Request $request)
                         'is_runtime' => $item->get('is_runtime', true),
                         'is_buildtime' => $item->get('is_buildtime', true),
                         'comment' => $item->get('comment'),
+                        'compose_services' => EnvironmentVariable::normalizedComposeServices($item->get('compose_services')),
                         'resourceable_type' => get_class($application),
                         'resourceable_id' => $application->id,
                     ]);
@@ -4555,7 +4581,7 @@ public function create_bulk_envs(Request $request)
                     if ($item->has('value')) {
                         $env->value = $item->get('value');
                     }
-                    $env->fill($item->only(['is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment'])->all());
+                    $env->fill($item->only(['is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'compose_services'])->all());
                     $env->save();
                 } else {
                     $env = $application->environment_variables()->make([
@@ -4568,6 +4594,7 @@ public function create_bulk_envs(Request $request)
                         'is_runtime' => $item->get('is_runtime', true),
                         'is_buildtime' => $item->get('is_buildtime', true),
                         'comment' => $item->get('comment'),
+                        'compose_services' => EnvironmentVariable::normalizedComposeServices($item->get('compose_services')),
                         'resourceable_type' => get_class($application),
                         'resourceable_id' => $application->id,
                     ]);
@@ -4623,6 +4650,7 @@ public function create_bulk_envs(Request $request)
                         'is_literal' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is a literal, nothing espaced.'],
                         'is_multiline' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is multiline.'],
                         'is_shown_once' => ['type' => 'boolean', 'description' => 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'],
+                        'compose_services' => ['type' => 'array', 'nullable' => true, 'items' => ['type' => 'string'], 'description' => 'Compose services that get the variable. Null or not set means all services. Only for Docker Compose resources with a loaded Compose file.'],
                         'copy_value_to_preview' => ['type' => 'boolean', 'description' => 'Only for a new production variable of an application: false leaves its preview copy empty. True or not set uses the use_production_values_in_previews setting of the application, so it cannot copy the value when that setting is false.'],
                     ],
                 ),
@@ -4660,7 +4688,7 @@ public function create_bulk_envs(Request $request)
     )]
     public function create_env(Request $request)
     {
-        $allowedFields = ['key', 'value', 'is_preview', 'is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'copy_value_to_preview'];
+        $allowedFields = ['key', 'value', 'is_preview', 'is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'copy_value_to_preview', 'compose_services'];
         $teamId = getTeamIdFromToken();
 
         if (is_null($teamId)) {
@@ -4691,6 +4719,8 @@ public function create_env(Request $request)
             'is_buildtime' => 'boolean',
             'comment' => 'string|nullable|max:256',
             'copy_value_to_preview' => 'boolean|nullable',
+            'compose_services' => 'nullable|array',
+            'compose_services.*' => 'string',
         ]);
 
         $extraFields = array_diff(array_keys($request->all()), $allowedFields);
@@ -4707,6 +4737,12 @@ public function create_env(Request $request)
                 'errors' => $errors,
             ], 422);
         }
+        $composeServices = EnvironmentVariable::normalizedComposeServices($request->input('compose_services'));
+        $errorResponse = composeServicesScopeErrorResponse($application, $composeServices);
+        if ($errorResponse) {
+            return $errorResponse;
+        }
+
         $is_preview = $request->is_preview ?? false;
         $key = str($request->key)->trim()->replace(' ', '_')->value;
 
@@ -4727,6 +4763,7 @@ public function create_env(Request $request)
                     'is_runtime' => $request->is_runtime ?? true,
                     'is_buildtime' => $request->is_buildtime ?? true,
                     'comment' => $request->comment ?? null,
+                    'compose_services' => $composeServices,
                     'resourceable_type' => get_class($application),
                     'resourceable_id' => $application->id,
                 ]);
@@ -4760,6 +4797,7 @@ public function create_env(Request $request)
                     'is_runtime' => $request->is_runtime ?? true,
                     'is_buildtime' => $request->is_buildtime ?? true,
                     'comment' => $request->comment ?? null,
+                    'compose_services' => $composeServices,
                     'resourceable_type' => get_class($application),
                     'resourceable_id' => $application->id,
                 ]);
diff --git a/app/Http/Controllers/Api/ServicesController.php b/app/Http/Controllers/Api/ServicesController.php
index 9851957..cbdf01f 100644
--- a/app/Http/Controllers/Api/ServicesController.php
+++ b/app/Http/Controllers/Api/ServicesController.php
@@ -1494,6 +1494,7 @@ public function envs(Request $request)
                             'is_literal' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is a literal, nothing espaced.'],
                             'is_multiline' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is multiline.'],
                             'is_shown_once' => ['type' => 'boolean', 'description' => 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'],
+                            'compose_services' => ['type' => 'array', 'nullable' => true, 'items' => ['type' => 'string'], 'description' => 'Compose services that get the variable. Null or not set means all services. Only for Docker Compose resources with a loaded Compose file.'],
                         ],
                     ),
                 ),
@@ -1555,6 +1556,8 @@ public function update_env_by_uuid(Request $request)
             'is_multiline' => 'boolean',
             'is_shown_once' => 'boolean',
             'comment' => 'string|nullable|max:256',
+            'compose_services' => 'nullable|array',
+            'compose_services.*' => 'string',
         ]);
 
         if ($validator->fails()) {
@@ -1570,6 +1573,15 @@ public function update_env_by_uuid(Request $request)
             return response()->json(['message' => 'Environment variable not found.'], 404);
         }
 
+        if ($request->has('compose_services')) {
+            $composeServices = EnvironmentVariable::normalizedComposeServices($request->input('compose_services'));
+            $errorResponse = composeServicesScopeErrorResponse($service, $composeServices);
+            if ($errorResponse) {
+                return $errorResponse;
+            }
+            $env->compose_services = $composeServices;
+        }
+
         if ($request->has('value')) {
             $env->value = $request->value;
         }
@@ -1642,6 +1654,7 @@ public function update_env_by_uuid(Request $request)
                                         'is_literal' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is a literal, nothing espaced.'],
                                         'is_multiline' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is multiline.'],
                                         'is_shown_once' => ['type' => 'boolean', 'description' => 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'],
+                                        'compose_services' => ['type' => 'array', 'nullable' => true, 'items' => ['type' => 'string'], 'description' => 'Compose services that get the variable. Null or not set means all services. Only for Docker Compose resources with a loaded Compose file.'],
                                     ],
                                 ),
                             ],
@@ -1701,9 +1714,9 @@ public function create_bulk_envs(Request $request)
             return response()->json(['message' => 'Bulk data is required.'], 400);
         }
 
-        $updatedEnvs = collect();
+        $items = [];
         foreach ($bulk_data as $item) {
-            $item = Arr::only($item, ['key', 'value', 'is_literal', 'is_multiline', 'is_shown_once', 'comment']);
+            $item = Arr::only($item, ['key', 'value', 'is_literal', 'is_multiline', 'is_shown_once', 'comment', 'compose_services']);
             if (array_key_exists('key', $item)) {
                 $item['key'] = ValidationPatterns::normalizeEnvironmentVariableKey((string) $item['key']);
             }
@@ -1715,6 +1728,8 @@ public function create_bulk_envs(Request $request)
                 'is_multiline' => 'boolean',
                 'is_shown_once' => 'boolean',
                 'comment' => 'string|nullable|max:256',
+                'compose_services' => 'nullable|array',
+                'compose_services.*' => 'string',
             ]);
 
             if ($validator->fails()) {
@@ -1723,6 +1738,19 @@ public function create_bulk_envs(Request $request)
                     'errors' => $validator->errors(),
                 ], 422);
             }
+
+            if (array_key_exists('compose_services', $item)) {
+                $errorResponse = composeServicesScopeErrorResponse($service, EnvironmentVariable::normalizedComposeServices($item['compose_services']));
+                if ($errorResponse) {
+                    return $errorResponse;
+                }
+            }
+
+            $items[] = $item;
+        }
+
+        $updatedEnvs = collect();
+        foreach ($items as $item) {
             $key = str($item['key'])->trim()->replace(' ', '_')->value;
             $env = $service->environment_variables()->updateOrCreate(
                 ['key' => $key],
@@ -1774,6 +1802,7 @@ public function create_bulk_envs(Request $request)
                         'is_literal' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is a literal, nothing espaced.'],
                         'is_multiline' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is multiline.'],
                         'is_shown_once' => ['type' => 'boolean', 'description' => 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'],
+                        'compose_services' => ['type' => 'array', 'nullable' => true, 'items' => ['type' => 'string'], 'description' => 'Compose services that get the variable. Null or not set means all services. Only for Docker Compose resources with a loaded Compose file.'],
                     ],
                 ),
             ),
@@ -1837,6 +1866,8 @@ public function create_env(Request $request)
             'is_multiline' => 'boolean',
             'is_shown_once' => 'boolean',
             'comment' => 'string|nullable|max:256',
+            'compose_services' => 'nullable|array',
+            'compose_services.*' => 'string',
         ]);
 
         if ($validator->fails()) {
@@ -1846,6 +1877,12 @@ public function create_env(Request $request)
             ], 422);
         }
 
+        $composeServices = EnvironmentVariable::normalizedComposeServices($request->input('compose_services'));
+        $errorResponse = composeServicesScopeErrorResponse($service, $composeServices);
+        if ($errorResponse) {
+            return $errorResponse;
+        }
+
         $key = str($request->key)->trim()->replace(' ', '_')->value;
         $existingEnv = $service->environment_variables()->where('key', $key)->first();
         if ($existingEnv) {
@@ -1861,6 +1898,7 @@ public function create_env(Request $request)
             'is_multiline' => $request->is_multiline ?? false,
             'is_shown_once' => $request->is_shown_once ?? false,
             'comment' => $request->comment ?? null,
+            'compose_services' => $composeServices,
         ]);
 
         auditLog('api.service.env_created', [
diff --git a/app/Jobs/ApplicationDeploymentJob.php b/app/Jobs/ApplicationDeploymentJob.php
index 1c34be7..725a8b0 100644
--- a/app/Jobs/ApplicationDeploymentJob.php
+++ b/app/Jobs/ApplicationDeploymentJob.php
@@ -209,6 +209,13 @@ class ApplicationDeploymentJob implements ShouldBeEncrypted, ShouldQueue
 
     private $env_args;
 
+    /**
+     * The Compose services that each variable key is limited to; null until the first use of the deployment.
+     *
+     * @var array<string, array<int, string>>|null
+     */
+    private ?array $compose_environment_scopes = null;
+
     /** @var array<string, string>|null */
     private ?array $remote_secrets_cache = null;
 
@@ -948,15 +955,7 @@ private function deploy_docker_compose_buildpack()
                 $this->application_deployment_queue->addLogEntry('Build secrets are configured. Ensure your docker-compose file includes build.secrets configuration for services that need them.');
             }
         } else {
-            $composeFile = $this->parseComposeFileForDeployment();
-            // Always add .env file to services
-            $services = collect(data_get($composeFile, 'services', []));
-            $services = $services->map(function ($service, $name) {
-                $service['env_file'] = ['.env'];
-
-                return $service;
-            });
-            $composeFile['services'] = $services->toArray();
+            $composeFile = collect($this->scope_compose_service_environment($this->parseComposeFileForDeployment()->all()));
 
             // Add build secrets to compose file if enabled and BuildKit is supported
             if ($this->dockerSecretsSupported && ! empty($this->build_secrets)) {
@@ -2285,6 +2284,147 @@ private function shouldOmitBlankComposeEnvironmentVariable(EnvironmentVariable $
         );
     }
 
+    /**
+     * Gives each Compose service its own env file (see composeServiceEnvironmentFile()) instead of the shared .env.
+     * With build arguments on the command line, a service also gets its scoped variables as build args.
+     *
+     * @param  array<string, mixed>  $composeFile
+     * @return array<string, mixed>
+     */
+    private function scope_compose_service_environment(array $composeFile): array
+    {
+        $scopes = $this->composeEnvironmentScopes();
+        $buildArgsOnCommandLine = ! $this->application->settings->use_build_secrets && $this->build_args instanceof Collection;
+        $services = [];
+
+        foreach (data_get($composeFile, 'services') ?? [] as $name => $service) {
+            $service['env_file'] = [composeServiceEnvironmentFile((string) $name)];
+
+            if ($buildArgsOnCommandLine && isset($service['build'])) {
+                $scopedBuildArgs = $this->scopedBuildArgKeys((string) $name, $scopes);
+                if ($scopedBuildArgs !== []) {
+                    $service['build'] = $this->withBuildArgs($service['build'], $scopedBuildArgs);
+                }
+            }
+
+            $services[$name] = $service;
+        }
+
+        $composeFile['services'] = $services;
+
+        return $composeFile;
+    }
+
+    /**
+     * The keys of the build arguments that the service gets, because their variable is limited to it.
+     *
+     * @param  array<string, array<int, string>>  $scopes
+     * @return array<int, string>
+     */
+    private function scopedBuildArgKeys(string $serviceName, array $scopes): array
+    {
+        // A preview service has the suffix of its pull request, which the variable scopes do not have.
+        $scopeName = $this->pull_request_id !== 0
+            ? Str::replaceEnd("-pr-{$this->pull_request_id}", '', $serviceName)
+            : $serviceName;
+
+        return collect($this->env_args ?? [])
+            ->keys()
+            ->filter(fn ($key): bool => in_array($scopeName, $scopes[(string) $key] ?? [], true))
+            ->map(fn ($key): string => (string) $key)
+            ->values()
+            ->all();
+    }
+
+    /**
+     * Adds bare KEY build args (the value comes from the environment of the build) that the build does not have yet.
+     *
+     * @param  string|array<string, mixed>  $build
+     * @param  array<int, string>  $keys
+     * @return array<string, mixed>
+     */
+    private function withBuildArgs(string|array $build, array $keys): array
+    {
+        $build = is_string($build) ? ['context' => $build] : $build;
+        $args = $build['args'] ?? [];
+
+        if (array_is_list($args)) {
+            $presentNames = collect($args)->map(fn ($arg): string => Str::before((string) $arg, '='))->all();
+            foreach ($keys as $key) {
+                if (! in_array($key, $presentNames, true)) {
+                    $args[] = $key;
+                }
+            }
+        } else {
+            foreach ($keys as $key) {
+                $args[$key] ??= null;
+            }
+        }
+
+        $build['args'] = $args;
+
+        return $build;
+    }
+
+    /**
+     * The Compose services that each variable is limited to, for the variables of this deployment.
+     *
+     * @return array<string, array<int, string>>
+     */
+    private function composeEnvironmentScopes(): array
+    {
+        return $this->compose_environment_scopes ??= composeEnvironmentVariableScopes(
+            $this->pull_request_id === 0
+                ? $this->application->environment_variables()->get()
+                : $this->application->environment_variables_preview()->get()
+        );
+    }
+
+    /**
+     * Writes the env file of each Compose service with the runtime variables that the service gets.
+     *
+     * @param  Collection<int, string>  $environmentVariables  KEY=VALUE entries of the runtime .env file.
+     */
+    private function save_compose_service_environment_files(Collection $environmentVariables): void
+    {
+        if ($this->build_pack !== 'dockercompose' || $this->application->settings->is_raw_compose_deployment_enabled) {
+            return;
+        }
+
+        $scopes = $this->composeEnvironmentScopes();
+        $writes = collect(composeServiceNamesForEnvironmentScope($this->application))
+            ->mapWithKeys(function (string $serviceName) use ($environmentVariables, $scopes): array {
+                // The file name matches the env_file of the service in the deployed Compose file.
+                $fileName = composeServiceEnvironmentFile(
+                    $this->pull_request_id !== 0 ? "{$serviceName}-pr-{$this->pull_request_id}" : $serviceName
+                );
+                $content = composeEnvironmentLinesForService($environmentVariables, $scopes, $serviceName)->implode("\n");
+
+                return [$fileName => base64_encode($content)];
+            });
+
+        if ($writes->isEmpty()) {
+            return;
+        }
+
+        $workdirCommand = $writes->map(fn (string $content, string $fileName): string => "rm -f {$this->workdir}/{$fileName} && echo '{$content}' | base64 -d | tee {$this->workdir}/{$fileName} > /dev/null")
+            ->implode(' && ');
+        $this->execute_remote_command([
+            executeInDocker($this->deployment_uuid, $workdirCommand),
+            'skip_command_log' => true,
+        ]);
+
+        $configurationCommand = $writes->map(fn (string $content, string $fileName): string => "rm -f {$this->configuration_dir}/{$fileName} && echo '{$content}' | base64 -d | tee {$this->configuration_dir}/{$fileName} > /dev/null")
+            ->implode(' && ');
+        if ($this->use_build_server) {
+            $this->server = $this->mainServer;
+            $this->execute_remote_command(['command' => $configurationCommand, 'skip_command_log' => true]);
+            $this->server = $this->build_server;
+        } else {
+            $this->execute_remote_command(['command' => $configurationCommand, 'skip_command_log' => true]);
+        }
+    }
+
     private function save_runtime_environment_variables()
     {
         // This method saves the .env file with ALL runtime variables
@@ -2292,6 +2432,7 @@ private function save_runtime_environment_variables()
 
         // Generate runtime environment variables locally
         $environment_variables = $this->generate_runtime_environment_variables();
+        $this->save_compose_service_environment_files($environment_variables);
 
         // Each .env write first removes the file: with "Preserve repository", `docker cp` can copy a symlink
         // from the repository to this name. Coolify writes a regular file instead of the link target.
diff --git a/app/Livewire/Project/Shared/EnvironmentVariable/All.php b/app/Livewire/Project/Shared/EnvironmentVariable/All.php
index f465516..cd31231 100644
--- a/app/Livewire/Project/Shared/EnvironmentVariable/All.php
+++ b/app/Livewire/Project/Shared/EnvironmentVariable/All.php
@@ -803,6 +803,7 @@ private function countManagedEnvironmentVariables(bool $isPreview): int
         'is_required',
         'is_shown_once',
         'is_shared',
+        'compose_services',
         'resourceable_type',
         'resourceable_id',
         'created_at',
@@ -1111,7 +1112,7 @@ private function formatEnvironmentVariables($variables)
 
         return $variables
             ->reject(fn ($item): bool => $this->isProtectedEnvironmentVariable($item->key))
-            ->map(fn ($item) => $this->composeDefaultHint($item).formatEnvVariableForDevView($item, $canViewValues))
+            ->map(fn ($item) => $this->composeDefaultHint($item).formatEnvVariableForDevView($item, $canViewValues, $this->isComposeResource()))
             ->join("\n");
     }
 
@@ -1149,11 +1150,14 @@ public function submit($data = null)
             $this->authorize('manageEnvironment', $this->resource);
             $this->ensureEnvironmentVariablesLoaded();
             if ($data === null) {
-                $variables = $this->normalizeEnvironmentVariables(parseEnvDevView($this->variables, EnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS));
+                $flagDefaults = $this->devViewFlagDefaults();
+                $variables = $this->normalizeEnvironmentVariables(parseEnvDevView($this->variables, $flagDefaults));
+                $this->assertComposeContainersExist($variables, isPreview: false);
                 $previewVariables = [];
                 if ($this->showPreview) {
                     try {
-                        $previewVariables = $this->normalizeEnvironmentVariables(parseEnvDevView($this->variablesPreview, EnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS));
+                        $previewVariables = $this->normalizeEnvironmentVariables(parseEnvDevView($this->variablesPreview, $flagDefaults));
+                        $this->assertComposeContainersExist($previewVariables, isPreview: true);
                     } catch (\InvalidArgumentException $e) {
                         throw new \InvalidArgumentException('Preview deployments: '.$e->getMessage(), previous: $e);
                     }
@@ -1181,6 +1185,58 @@ public function submit($data = null)
         }
     }
 
+    private function isComposeResource(): bool
+    {
+        return $this->resource->type() === 'service' || $this->resource->build_pack === 'dockercompose';
+    }
+
+    /**
+     * The "# coolify:" flags of the developer view. The containers flag is only for a Compose resource.
+     *
+     * @return array<string, bool|null>
+     */
+    private function devViewFlagDefaults(): array
+    {
+        return EnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS + ($this->isComposeResource() ? ['containers' => null] : []);
+    }
+
+    /**
+     * A name that is not in the Compose file is refused, unless the variable already has it: then it stays,
+     * so that saving the view does not fail on a name that was in the file before.
+     *
+     * @param  array<string, array{value: string, comment: ?string, settings: array<string, mixed>}>  $variables
+     *
+     * @throws \InvalidArgumentException
+     */
+    private function assertComposeContainersExist(array $variables, bool $isPreview): void
+    {
+        if (! $this->isComposeResource()) {
+            return;
+        }
+
+        $serviceNames = composeServiceNamesForEnvironmentScope($this->resource);
+        $method = $isPreview ? 'environment_variables_preview' : 'environment_variables';
+
+        foreach ($variables as $key => $data) {
+            $requestedNames = $data['settings']['compose_services'] ?? [];
+            if ($requestedNames === []) {
+                continue;
+            }
+
+            $storedNames = $this->resource->$method()->where('key', $key)->get()
+                ->flatMap(fn (EnvironmentVariable $environmentVariable): array => $environmentVariable->compose_services ?? [])
+                ->all();
+
+            foreach ($requestedNames as $name) {
+                if (! in_array($name, $serviceNames, true) && ! in_array($name, $storedNames, true)) {
+                    $available = $serviceNames === [] ? 'none' : implode(', ', $serviceNames);
+
+                    throw new \InvalidArgumentException("{$key}: unknown container \"{$name}\". Containers in the Compose file: {$available}.");
+                }
+            }
+        }
+    }
+
     private function ensureEnvironmentVariablesLoaded(): void
     {
         if (! $this->readyToLoad) {
diff --git a/app/Livewire/Project/Shared/EnvironmentVariable/Show.php b/app/Livewire/Project/Shared/EnvironmentVariable/Show.php
index e1df4c4..3f6d6c7 100644
--- a/app/Livewire/Project/Shared/EnvironmentVariable/Show.php
+++ b/app/Livewire/Project/Shared/EnvironmentVariable/Show.php
@@ -15,6 +15,7 @@
 use App\Traits\EnvironmentVariableAnalyzer;
 use App\Traits\EnvironmentVariableProtection;
 use App\Traits\HasSecretManagerAutocomplete;
+use Closure;
 use Illuminate\Auth\Access\AuthorizationException;
 use Illuminate\Database\Eloquent\Model;
 use Illuminate\Foundation\Auth\Access\AuthorizesRequests;
@@ -88,6 +89,12 @@ protected function secretManagerResource(): ?Model
 
     public bool $is_required = false;
 
+    /** Every Compose service gets the variable. False when it is limited to the services in compose_services. */
+    public bool $allContainers = true;
+
+    /** @var array<int, string> The Compose services that get the variable, used when allContainers is false. */
+    public array $compose_services = [];
+
     public bool $is_really_required = false;
 
     public bool $is_redis_credential = false;
@@ -137,12 +144,73 @@ protected function rules(): array
             'real_value' => 'nullable',
             'newLockedValue' => 'nullable|string',
             'is_required' => 'required|boolean',
+            ...$this->composeServiceRules(),
         ];
     }
 
     protected function messages(): array
     {
-        return ValidationPatterns::environmentVariableKeyMessages('key');
+        return [
+            ...ValidationPatterns::environmentVariableKeyMessages('key'),
+            'compose_services.required' => 'Select at least one container, or select All containers.',
+        ];
+    }
+
+    /**
+     * Only a variable of a Compose resource can be limited to services. A saved name that is no longer in the
+     * Compose file stays valid, so that saving keeps it.
+     *
+     * @return array<string, array<int, mixed>>
+     */
+    private function composeServiceRules(): array
+    {
+        if (! $this->isComposeScoped) {
+            return [];
+        }
+
+        if ($this->allContainers) {
+            return ['compose_services' => ['nullable', 'array']];
+        }
+
+        $allowedNames = array_values(array_unique([...$this->composeServiceNames, ...($this->storedComposeServices ?? [])]));
+
+        return [
+            'compose_services' => ['required', 'array'],
+            'compose_services.*' => ['string', function (string $attribute, mixed $value, Closure $fail) use ($allowedNames): void {
+                if (! in_array($value, $allowedNames, true)) {
+                    $fail("The container \"{$value}\" is not in the Compose file.");
+                }
+            }],
+        ];
+    }
+
+    /**
+     * Whether the variable belongs to a Compose resource, so that it can be limited to its services.
+     */
+    #[Computed]
+    public function isComposeScoped(): bool
+    {
+        if ($this->isSharedVariable || ! $this->env instanceof ModelsEnvironmentVariable) {
+            return false;
+        }
+
+        $resource = $this->resource;
+
+        return $resource instanceof Service || ($resource instanceof Application && $resource->build_pack === 'dockercompose');
+    }
+
+    /** @return array<int, string> The service names of the Compose file, in file order. */
+    #[Computed]
+    public function composeServiceNames(): array
+    {
+        return $this->isComposeScoped ? composeServiceNamesForEnvironmentScope($this->resource) : [];
+    }
+
+    /** The services that the variable is limited to as stored, or null for all containers. */
+    #[Computed]
+    public function storedComposeServices(): ?array
+    {
+        return $this->env instanceof ModelsEnvironmentVariable ? $this->env->compose_services : null;
     }
 
     public function mount()
@@ -255,6 +323,7 @@ private function syncData(bool $toModel = false): void
                 $this->env->is_runtime = $this->is_runtime;
                 $this->env->is_buildtime = $this->is_buildtime;
                 $this->env->is_shared = $this->is_shared;
+                $this->env->compose_services = $this->composeServicesToSave();
             }
             $this->env->key = $this->key;
             // The form never holds a locked value, so keep the stored one and keep the lock.
@@ -270,6 +339,7 @@ private function syncData(bool $toModel = false): void
             $this->env->save();
             $this->newLockedValue = null;
             $this->valuesLoaded = true;
+            unset($this->storedComposeServices);
         } else {
             // Table metadata only — never decrypt here. Values load via loadValues().
             $this->env->setAppends([]);
@@ -283,6 +353,10 @@ private function syncData(bool $toModel = false): void
             $this->is_required = (bool) ($this->env->is_required ?? false);
             // Use the stored column, not the value-based accessor (that decrypts).
             $this->is_shared = (bool) ($this->env->getAttributes()['is_shared'] ?? false);
+            if ($this->env instanceof ModelsEnvironmentVariable) {
+                $this->allContainers = $this->env->compose_services === null;
+                $this->compose_services = $this->env->compose_services ?? [];
+            }
             $this->isValueHidden = $this->valuesHiddenForUser();
 
             if ($this->valuesLoaded) {
@@ -297,6 +371,16 @@ private function syncData(bool $toModel = false): void
         }
     }
 
+    /** @return array<int, string>|null The services to save, or null for all containers. */
+    private function composeServicesToSave(): ?array
+    {
+        if (! $this->isComposeScoped || $this->allContainers) {
+            return null;
+        }
+
+        return $this->compose_services;
+    }
+
     private function hydrateValueFields(): void
     {
         $this->value = $this->env->value;
diff --git a/app/Models/EnvironmentVariable.php b/app/Models/EnvironmentVariable.php
index bd6a238..eb72ded 100644
--- a/app/Models/EnvironmentVariable.php
+++ b/app/Models/EnvironmentVariable.php
@@ -110,6 +110,9 @@ class EnvironmentVariable extends BaseModel
         // Metadata
         'version',
         'order',
+
+        // Null: all Compose services get the variable
+        'compose_services',
     ];
 
     protected $casts = [
@@ -126,6 +129,7 @@ class EnvironmentVariable extends BaseModel
         'version' => 'string',
         'resourceable_type' => 'string',
         'resourceable_id' => 'integer',
+        'compose_services' => 'array',
     ];
 
     protected $appends = ['real_value', 'is_shared', 'is_really_required', 'is_buildpack_control', 'is_coolify'];
@@ -181,6 +185,7 @@ protected static function booted()
                             'is_required' => $environment_variable->is_required ?? false,
                             'is_shown_once' => $environment_variable->is_shown_once ?? false,
                             'comment' => $environment_variable->comment,
+                            'compose_services' => $environment_variable->compose_services,
                             'resourceable_type' => Application::class,
                             'resourceable_id' => $environment_variable->resourceable_id,
                             'is_preview' => true,
@@ -199,6 +204,7 @@ protected static function booted()
             if ($environmentVariable->preserve_compose_null && $environmentVariable->isDirty('value') && $environmentVariable->value !== null) {
                 $environmentVariable->preserve_compose_null = false;
             }
+            $environmentVariable->compose_services = self::normalizedComposeServices($environmentVariable->compose_services);
             $environmentVariable->authorizeAddedSharedVariableReferences();
             // A changed preview value is the user's own value, not the copy of production.
             if ($environmentVariable->exists && $environmentVariable->is_preview && $environmentVariable->isDirty('value')) {
@@ -208,6 +214,24 @@ protected static function booted()
         });
     }
 
+    /**
+     * The Compose service names of a variable without blank names or duplicates. An empty list means all services (null).
+     *
+     * @param  array<int, mixed>|null  $services
+     * @return array<int, string>|null
+     */
+    public static function normalizedComposeServices(?array $services): ?array
+    {
+        $names = collect($services ?? [])
+            ->map(fn (mixed $name): string => trim((string) $name))
+            ->filter(fn (string $name): bool => filled($name))
+            ->unique()
+            ->values()
+            ->all();
+
+        return $names === [] ? null : $names;
+    }
+
     public function isGeneratedMagicVariable(): bool
     {
         return str_starts_with($this->key, 'SERVICE_')
diff --git a/app/Services/ServerTransfer/ServerTransferExporter.php b/app/Services/ServerTransfer/ServerTransferExporter.php
index ce81bbb..f66523b 100644
--- a/app/Services/ServerTransfer/ServerTransferExporter.php
+++ b/app/Services/ServerTransfer/ServerTransferExporter.php
@@ -1301,6 +1301,8 @@ private function exportEnvVars(iterable $variables): array
                 'preserve_compose_null' => (bool) $variable->preserve_compose_null,
                 'comment' => $variable->comment,
                 'order' => $variable->order,
+                // Null: all Compose services get the variable.
+                'compose_services' => $variable->compose_services,
                 // The Coolify version that created the variable.
                 'version' => $variable->version,
             ];
diff --git a/app/Services/ServerTransfer/ServerTransferImporter.php b/app/Services/ServerTransfer/ServerTransferImporter.php
index 330988c..8d1d2c4 100644
--- a/app/Services/ServerTransfer/ServerTransferImporter.php
+++ b/app/Services/ServerTransfer/ServerTransferImporter.php
@@ -1581,6 +1581,11 @@ private function importEnvVars(array $variables, object $resource, bool $isPrevi
                     'preserve_compose_null' => (bool) data_get($variable, 'preserve_compose_null', false),
                     'comment' => data_get($variable, 'comment'),
                     'order' => data_get($variable, 'order'),
+                    // Bundles from older versions have no key: the variable goes to all services. The save runs
+                    // without model events, so the list is normalized here.
+                    'compose_services' => EnvironmentVariable::normalizedComposeServices(
+                        is_array(data_get($variable, 'compose_services')) ? data_get($variable, 'compose_services') : null
+                    ),
                     'resourceable_type' => $resource->getMorphClass(),
                     'resourceable_id' => $resource->id,
                 ]);
diff --git a/bootstrap/helpers/api.php b/bootstrap/helpers/api.php
index 615d90b..fe45ad0 100644
--- a/bootstrap/helpers/api.php
+++ b/bootstrap/helpers/api.php
@@ -570,3 +570,41 @@ function removeUnnecessaryFieldsFromRequest(Request $request)
     $request->offsetUnset('docker_compose_raw');
     $request->offsetUnset('tags');
 }
+
+/**
+ * The message that refuses a variable's Compose services for a resource, or null when they are allowed.
+ *
+ * @param  array<int, string>|null  $composeServices  Normalized service names; null means all services.
+ */
+function composeServicesScopeError(mixed $resource, ?array $composeServices): ?string
+{
+    if ($composeServices === null) {
+        return null;
+    }
+
+    $availableServices = composeServiceNamesForEnvironmentScope($resource);
+    if ($availableServices === []) {
+        return 'Only Docker Compose resources with a loaded Compose file can limit a variable to services. For a new Compose application, deploy it once or reload its Compose file first.';
+    }
+
+    $unknownServices = array_values(array_diff($composeServices, $availableServices));
+    if ($unknownServices === []) {
+        return null;
+    }
+
+    return 'Unknown Compose services: '.implode(', ', $unknownServices).'. Available services: '.implode(', ', $availableServices).'.';
+}
+
+/**
+ * The 422 response that refuses a variable's Compose services for a resource, or null when they are allowed.
+ *
+ * @param  array<int, string>|null  $composeServices  Normalized service names; null means all services.
+ */
+function composeServicesScopeErrorResponse(mixed $resource, ?array $composeServices): ?JsonResponse
+{
+    $error = composeServicesScopeError($resource, $composeServices);
+
+    return $error === null
+        ? null
+        : response()->json(['message' => 'Validation failed.', 'errors' => ['compose_services' => [$error]]], 422);
+}
diff --git a/bootstrap/helpers/docker.php b/bootstrap/helpers/docker.php
index 44bee28..23f4295 100644
--- a/bootstrap/helpers/docker.php
+++ b/bootstrap/helpers/docker.php
@@ -2369,3 +2369,115 @@ function railpackBuilderHelperCommand(string $buildxMetadataVolume, string $help
 
     return "docker run --rm -v {$buildxMetadataVolume}:/root/.docker/buildx -v /var/run/docker.sock:/var/run/docker.sock {$helperImage} bash -c '{$script}' 2>/dev/null || true";
 }
+
+/**
+ * The env file that a Compose service gets: `.coolify.<name>.env`, where each character of the name outside
+ * `[A-Za-z0-9._-]` becomes `_`.
+ */
+function composeServiceEnvironmentFile(string $serviceName): string
+{
+    return '.coolify.'.preg_replace('/[^A-Za-z0-9._-]/u', '_', $serviceName).'.env';
+}
+
+/**
+ * The service names of the Compose file of a resource, in file order. Only a Service and a dockercompose
+ * Application have services to limit variables to; any other resource has none.
+ *
+ * @return array<int, string>
+ */
+function composeServiceNamesForEnvironmentScope(mixed $resource): array
+{
+    $hasComposeServices = $resource instanceof Service
+        || ($resource instanceof Application && $resource->build_pack === 'dockercompose');
+    if (! $hasComposeServices || blank($resource->docker_compose_raw)) {
+        return [];
+    }
+
+    try {
+        $services = data_get(parseDockerComposeYaml($resource->docker_compose_raw), 'services');
+    } catch (Throwable) {
+        return [];
+    }
+
+    return is_array($services) ? array_map(strval(...), array_keys($services)) : [];
+}
+
+/**
+ * The Compose services that each variable is limited to, as [key => service names]. A variable without
+ * a limit (null) goes to all services and has no entry.
+ *
+ * @param  iterable<int, EnvironmentVariable>  $environmentVariables
+ * @return array<string, array<int, string>>
+ */
+function composeEnvironmentVariableScopes(iterable $environmentVariables): array
+{
+    $scopes = [];
+    foreach ($environmentVariables as $environmentVariable) {
+        if ($environmentVariable->compose_services !== null) {
+            $scopes[$environmentVariable->key] = array_values($environmentVariable->compose_services);
+        }
+    }
+
+    return $scopes;
+}
+
+/**
+ * The KEY=VALUE entries of an env file for one Compose service: the entries whose key has no scope, or a
+ * scope that contains the service. A double-quoted value can span several lines, and its continuation
+ * lines stay with their entry.
+ *
+ * @param  Collection<int, string>  $lines  KEY=VALUE entries in the order of the env file.
+ * @param  array<string, array<int, string>>  $scopes
+ * @return Collection<int, string>
+ */
+function composeEnvironmentLinesForService(Collection $lines, array $scopes, string $serviceName): Collection
+{
+    return composeEnvironmentEntries($lines)
+        ->filter(function (string $entry) use ($scopes, $serviceName): bool {
+            $key = Str::before($entry, '=');
+
+            return ! array_key_exists($key, $scopes) || in_array($serviceName, $scopes[$key], true);
+        })
+        ->values();
+}
+
+/**
+ * Joins the lines that belong to one entry: a line is a continuation while the entry has an open double quote.
+ *
+ * @param  Collection<int, string>  $lines
+ * @return Collection<int, string>
+ */
+function composeEnvironmentEntries(Collection $lines): Collection
+{
+    $entries = collect();
+    $current = null;
+    foreach ($lines as $line) {
+        if ($current !== null && composeEnvironmentEntryHasOpenQuote($current)) {
+            $current .= "\n".$line;
+
+            continue;
+        }
+        if ($current !== null) {
+            $entries->push($current);
+        }
+        $current = (string) $line;
+    }
+    if ($current !== null) {
+        $entries->push($current);
+    }
+
+    return $entries;
+}
+
+function composeEnvironmentEntryHasOpenQuote(string $entry): bool
+{
+    $separator = strpos($entry, '=');
+    if ($separator === false || ! str_starts_with(substr($entry, $separator), '="')) {
+        return false;
+    }
+
+    // Escaped characters (\" and \\) do not close the value.
+    $body = preg_replace('/\\\\./s', '', substr($entry, $separator + 2));
+
+    return ! str_contains($body, '"');
+}
diff --git a/bootstrap/helpers/shared.php b/bootstrap/helpers/shared.php
index 04ec1dc..6c491bf 100644
--- a/bootstrap/helpers/shared.php
+++ b/bootstrap/helpers/shared.php
@@ -1320,7 +1320,7 @@ function formatEnvValueForDevView(?string $value): ?string
  * line above it when a flag is not its default. A variable that the view cannot edit gets a
  * placeholder line and no directive.
  */
-function formatEnvVariableForDevView(EnvironmentVariable|SharedEnvironmentVariable $variable, bool $canViewValue): string
+function formatEnvVariableForDevView(EnvironmentVariable|SharedEnvironmentVariable $variable, bool $canViewValue, bool $withContainers = false): string
 {
     if (! $canViewValue) {
         return "{$variable->key}=(Hidden, only admins can view)";
@@ -1342,6 +1342,9 @@ function formatEnvVariableForDevView(EnvironmentVariable|SharedEnvironmentVariab
             $flags[] = $default ? "{$flag}=false" : $flag;
         }
     }
+    if ($withContainers && $variable instanceof EnvironmentVariable && $variable->compose_services !== null) {
+        $flags[] = 'containers='.implode(',', $variable->compose_services);
+    }
     $line = "{$variable->key}={$value}";
 
     return $flags === [] ? $line : '# coolify: '.implode(' ', $flags)."\n".$line;
@@ -1360,6 +1363,9 @@ function formatEnvVariableForDevView(EnvironmentVariable|SharedEnvironmentVariab
  */
 function parseEnvDevView(?string $contents, array $flagDefaults): array
 {
+    // "containers" is allowed only for a Compose resource, and a line without it clears the scope of its key.
+    $hasContainersFlag = array_key_exists('containers', $flagDefaults);
+
     $contents ??= '';
     $settingsByKey = [];
     $directive = null;
@@ -1372,6 +1378,9 @@ function parseEnvDevView(?string $contents, array $flagDefaults): array
         }
 
         if ($isKeyLine) {
+            if ($directive !== null && $hasContainersFlag) {
+                $directive += ['compose_services' => null];
+            }
             $settingsByKey[substr($line, 0, strpos($line, '='))] = $directive ?? [];
             $directive = null;
         } elseif (str_starts_with($line, '# coolify:')) {
@@ -1387,6 +1396,15 @@ function parseEnvDevView(?string $contents, array $flagDefaults): array
                 if (! array_key_exists($name, $flagDefaults)) {
                     throw new InvalidArgumentException("Line {$directiveLine}: unknown flag \"{$name}\". Allowed flags: ".implode(', ', array_keys($flagDefaults)).'.');
                 }
+                if ($name === 'containers') {
+                    $names = array_values(array_filter(explode(',', $value), fn (string $name): bool => $name !== ''));
+                    if (! str_contains($flag, '=') || $names === []) {
+                        throw new InvalidArgumentException("Line {$directiveLine}: the \"containers\" flag needs container names, for example containers=app,db.");
+                    }
+                    $directive['compose_services'] = $names;
+
+                    continue;
+                }
                 if ($value !== 'true' && $value !== 'false') {
                     throw new InvalidArgumentException("Line {$directiveLine}: the value of \"{$name}\" must be true or false.");
                 }
diff --git a/database/migrations/2026_12_07_120000_add_compose_services_to_environment_variables_table.php b/database/migrations/2026_12_07_120000_add_compose_services_to_environment_variables_table.php
new file mode 100644
index 0000000..311b33a
--- /dev/null
+++ b/database/migrations/2026_12_07_120000_add_compose_services_to_environment_variables_table.php
@@ -0,0 +1,25 @@
+<?php
+
+use Illuminate\Database\Migrations\Migration;
+use Illuminate\Database\Schema\Blueprint;
+use Illuminate\Support\Facades\Schema;
+
+return new class extends Migration
+{
+    /**
+     * The Compose services that get the variable. Null means all services.
+     */
+    public function up(): void
+    {
+        Schema::table('environment_variables', function (Blueprint $table) {
+            $table->json('compose_services')->nullable();
+        });
+    }
+
+    public function down(): void
+    {
+        Schema::table('environment_variables', function (Blueprint $table) {
+            $table->dropColumn('compose_services');
+        });
+    }
+};
diff --git a/docs/server-transfer-full-coverage.md b/docs/server-transfer-full-coverage.md
index 37a86bb..228a84f 100644
--- a/docs/server-transfer-full-coverage.md
+++ b/docs/server-transfer-full-coverage.md
@@ -102,7 +102,7 @@ ## 6. Applications (one per build pack and source)
 | ➕ | Advanced | custom labels, custom docker run options, pre/post deployment command + container, manual webhook secrets |
 | ✅ | Maintenance | maintenance mode on + custom maintenance page |
 | ✅ | All application settings that are not the default | git submodules, LFS, shallow clone, auto deploy off, force HTTPS, debug, preview deployments on, PR deployments public, log drain, GPU (driver, count, device IDs, options), include timestamps, swarm-only worker nodes, build server, consistent container name, gzip off, strip prefix off, connect to Docker network, custom internal name, container label escape off, env sorting, read-only labels, preserve repository, disable build cache, use build secrets, stop grace period 30, rolling update drain time 12, inject build args off, include source commit, Docker images to keep 5, custom container name prefix, redact env values in logs, Coolify default variables off, use production values in previews off, Traefik certificate resolver, auto-cancel queued webhook deployments off, auto-cancel building webhook deployments on |
-| ✅ | Environment variables | normal, multiline, literal, shown once, build time only, runtime only, required, with comment, preview-only, and references to `{{team.*}}`, `{{project.*}}`, `{{environment.*}}`, `{{server.*}}` |
+| ✅ | Environment variables | normal, multiline, literal, shown once, build time only, runtime only, required, with comment, preview-only, limited to some Compose services (`containers=` in the developer view), and references to `{{team.*}}`, `{{project.*}}`, `{{environment.*}}`, `{{server.*}}` |
 | ✅ | Persistent volume | the seed has one; add a host-path bind mount and preview suffix on |
 | ✅ | File mount + directory mount | content, chown, chmod |
 | ✅ | Volume backup | on the persistent volume: S3 on, stop during backup, all retention values, timeout, missing-backup days |
diff --git a/resources/views/components/forms/checkbox.blade.php b/resources/views/components/forms/checkbox.blade.php
index 863eed8..862d2e5 100644
--- a/resources/views/components/forms/checkbox.blade.php
+++ b/resources/views/components/forms/checkbox.blade.php
@@ -41,7 +41,7 @@ class="flex min-w-0 grow items-center gap-1.5 break-words text-[12px] text-neutr
             @else
                 @if ($domValue)
                     <input type="checkbox" @disabled($disabled) {{ $attributes->class([$defaultClass]) }}
-                        value={{ $domValue }} id="{{ $htmlId }}" @if ($checked) checked @endif />
+                        value="{{ $domValue }}" id="{{ $htmlId }}" @if ($checked) checked @endif />
                 @else
                     <input type="checkbox" @disabled($disabled) {{ $attributes->class([$defaultClass]) }}
                         @if ($live) wire:model.live={{ $value ?? $modelBinding }} @else wire:model={{ $value ?? $modelBinding }} @endif
diff --git a/resources/views/livewire/project/shared/environment-variable/show.blade.php b/resources/views/livewire/project/shared/environment-variable/show.blade.php
index 6604f0b..832b0fe 100644
--- a/resources/views/livewire/project/shared/environment-variable/show.blade.php
+++ b/resources/views/livewire/project/shared/environment-variable/show.blade.php
@@ -53,6 +53,9 @@ class="env-key-label min-w-0 truncate text-left font-mono text-[13px] text-black
                 <span class="table-badge shrink-0"
                     title="Used by Compose services: {{ implode(', ', $composeInfo['services']) }}">Used by Compose</span>
             @endif
+            @if (!$isSharedVariable && $this->isComposeScoped && $this->storedComposeServices !== null)
+                <span class="table-badge shrink-0" title="Only these containers get this variable: {{ implode(', ', $this->storedComposeServices) }}">{{ implode(', ', $this->storedComposeServices) }}</span>
+            @endif
         </div>
         @if (! $isSharedVariable)
             @if ($isMagicVariable)
@@ -214,6 +217,38 @@ class="font-mono text-coollabs dark:text-brand-light">{{ '{{' }}</span> to refer
                     @if ($is_shared)
                         <x-forms.input disabled type="password" id="real_value" label="Resolved value" />
                     @endif
+                    @if ($this->isComposeScoped)
+                        @php
+                            $savedComposeServices = $this->storedComposeServices ?? [];
+                            $missingComposeServices = array_values(array_diff($savedComposeServices, $this->composeServiceNames));
+                        @endphp
+                        <div class="flex flex-col gap-2" data-compose-services>
+                            <span class="text-sm font-medium">Containers</span>
+                            <x-forms.checkbox id="allContainers" label="All containers" :live="true" :disabled="!$canUpdate" />
+                            @if (!$allContainers)
+                                <div class="flex flex-col gap-1 pl-1">
+                                    @foreach ($this->composeServiceNames as $serviceName)
+                                        <div wire:key="env-compose-service-{{ $env->id }}-{{ $serviceName }}">
+                                            <x-forms.checkbox id="compose-service-{{ $serviceName }}" :domValue="$serviceName"
+                                                :label="e($serviceName)" wire:model="compose_services" fullWidth :disabled="!$canUpdate" />
+                                        </div>
+                                    @endforeach
+                                </div>
+                            @endif
+                            @error('compose_services')
+                                <span class="text-red-500 label-text-alt">{{ $message }}</span>
+                            @enderror
+                            @if ($missingComposeServices !== [] && count($missingComposeServices) === count($savedComposeServices))
+                                <x-callout type="warning" title="Containers">
+                                    No container gets this variable: {{ implode(', ', $missingComposeServices) }} {{ count($missingComposeServices) === 1 ? 'is' : 'are' }} not in the Compose file.
+                                </x-callout>
+                            @elseif ($missingComposeServices !== [])
+                                <x-callout type="warning" title="Containers">
+                                    Not used by: {{ implode(', ', $missingComposeServices) }} (not in the Compose file).
+                                </x-callout>
+                            @endif
+                        </div>
+                    @endif
                     @if ($composeInfo)
                         <x-callout type="info" title="Used by Docker Compose">
                             Used by: {{ implode(', ', $composeInfo['services']) }}.
diff --git a/tests/Feature/Api/EnvironmentVariableComposeServicesApiTest.php b/tests/Feature/Api/EnvironmentVariableComposeServicesApiTest.php
new file mode 100644
index 0000000..59a91b2
--- /dev/null
+++ b/tests/Feature/Api/EnvironmentVariableComposeServicesApiTest.php
@@ -0,0 +1,261 @@
+<?php
+
+use App\Models\Application;
+use App\Models\Environment;
+use App\Models\EnvironmentVariable;
+use App\Models\InstanceSettings;
+use App\Models\Project;
+use App\Models\Server;
+use App\Models\Service;
+use App\Models\StandaloneDocker;
+use App\Models\Team;
+use App\Models\User;
+use Illuminate\Foundation\Testing\RefreshDatabase;
+
+uses(RefreshDatabase::class);
+
+const COMPOSE_SERVICES_TWO_SERVICES = "services:\n  web:\n    image: nginx\n  worker:\n    image: busybox\n";
+
+const COMPOSE_SERVICES_NOT_COMPOSE_MESSAGE = 'Only Docker Compose resources with a loaded Compose file can limit a variable to services. For a new Compose application, deploy it once or reload its Compose file first.';
+
+beforeEach(function () {
+    InstanceSettings::forceCreate(['id' => 0]);
+
+    $this->team = Team::factory()->create();
+    $this->user = User::factory()->create();
+    $this->team->members()->attach($this->user->id, ['role' => 'owner']);
+    session(['currentTeam' => $this->team]);
+    $this->bearerToken = $this->user->createToken('test-token', ['*'])->plainTextToken;
+
+    $server = Server::factory()->create(['team_id' => $this->team->id]);
+    $this->destination = StandaloneDocker::where('server_id', $server->id)->first();
+    $project = Project::factory()->create(['team_id' => $this->team->id]);
+    $this->environment = Environment::factory()->create(['project_id' => $project->id]);
+});
+
+function composeServicesApplication(object $test, string $buildPack = 'dockercompose', ?string $compose = COMPOSE_SERVICES_TWO_SERVICES): Application
+{
+    return Application::factory()->create([
+        'environment_id' => $test->environment->id,
+        'destination_id' => $test->destination->id,
+        'destination_type' => $test->destination->getMorphClass(),
+        'build_pack' => $buildPack,
+        'docker_compose_raw' => $compose,
+    ]);
+}
+
+function apiHeaders(object $test): array
+{
+    return [
+        'Authorization' => 'Bearer '.$test->bearerToken,
+        'Content-Type' => 'application/json',
+    ];
+}
+
+function applicationEnv(Application $application, string $key): ?EnvironmentVariable
+{
+    return EnvironmentVariable::where('key', $key)
+        ->where('resourceable_type', Application::class)
+        ->where('resourceable_id', $application->id)
+        ->where('is_preview', false)
+        ->first();
+}
+
+describe('application env compose_services', function () {
+    test('creates a variable limited to some Compose services', function () {
+        $application = composeServicesApplication($this);
+
+        $this->withHeaders(apiHeaders($this))
+            ->postJson("/api/v1/applications/{$application->uuid}/envs", [
+                'key' => 'DB_PASSWORD',
+                'value' => 'secret',
+                'compose_services' => ['web'],
+            ])
+            ->assertStatus(201);
+
+        expect(applicationEnv($application, 'DB_PASSWORD')->compose_services)->toBe(['web']);
+    });
+
+    test('returns compose_services in the variable JSON', function () {
+        $application = composeServicesApplication($this);
+
+        $this->withHeaders(apiHeaders($this))
+            ->postJson("/api/v1/applications/{$application->uuid}/envs", [
+                'key' => 'API_KEY',
+                'value' => 'x',
+                'compose_services' => ['worker', 'web'],
+            ])
+            ->assertStatus(201);
+
+        $this->withHeaders(apiHeaders($this))
+            ->patchJson("/api/v1/applications/{$application->uuid}/envs", [
+                'key' => 'API_KEY',
+                'comment' => 'kept',
+            ])
+            ->assertStatus(201)
+            ->assertJsonPath('compose_services', ['worker', 'web']);
+    });
+
+    test('a PATCH without compose_services keeps the scope', function () {
+        $application = composeServicesApplication($this);
+        EnvironmentVariable::create([
+            'key' => 'DB_HOST',
+            'value' => 'db',
+            'compose_services' => ['web'],
+            'resourceable_type' => Application::class,
+            'resourceable_id' => $application->id,
+        ]);
+
+        $this->withHeaders(apiHeaders($this))
+            ->patchJson("/api/v1/applications/{$application->uuid}/envs", [
+                'key' => 'DB_HOST',
+                'value' => 'db2',
+            ])
+            ->assertStatus(201);
+
+        expect(applicationEnv($application, 'DB_HOST')->compose_services)->toBe(['web']);
+    });
+
+    test('a PATCH with null clears the scope', function () {
+        $application = composeServicesApplication($this);
+        EnvironmentVariable::create([
+            'key' => 'DB_HOST',
+            'value' => 'db',
+            'compose_services' => ['web'],
+            'resourceable_type' => Application::class,
+            'resourceable_id' => $application->id,
+        ]);
+
+        $this->withHeaders(apiHeaders($this))
+            ->patchJson("/api/v1/applications/{$application->uuid}/envs", [
+                'key' => 'DB_HOST',
+                'compose_services' => null,
+            ])
+            ->assertStatus(201)
+            ->assertJsonPath('compose_services', null);
+
+        expect(applicationEnv($application, 'DB_HOST')->compose_services)->toBeNull();
+    });
+
+    test('refuses unknown Compose services with the names of the Compose file', function () {
+        $application = composeServicesApplication($this);
+
+        $this->withHeaders(apiHeaders($this))
+            ->postJson("/api/v1/applications/{$application->uuid}/envs", [
+                'key' => 'DB_PASSWORD',
+                'value' => 'secret',
+                'compose_services' => ['db'],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('errors.compose_services.0', 'Unknown Compose services: db. Available services: web, worker.');
+
+        expect(applicationEnv($application, 'DB_PASSWORD'))->toBeNull();
+    });
+
+    test('refuses a scope on an application without a Compose file', function () {
+        $application = composeServicesApplication($this, buildPack: 'nixpacks', compose: null);
+
+        $this->withHeaders(apiHeaders($this))
+            ->postJson("/api/v1/applications/{$application->uuid}/envs", [
+                'key' => 'DB_PASSWORD',
+                'value' => 'secret',
+                'compose_services' => ['web'],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('errors.compose_services.0', COMPOSE_SERVICES_NOT_COMPOSE_MESSAGE);
+
+        expect(applicationEnv($application, 'DB_PASSWORD'))->toBeNull();
+    });
+
+    test('a rejected bulk request changes no variable', function () {
+        $application = composeServicesApplication($this);
+
+        $this->withHeaders(apiHeaders($this))
+            ->patchJson("/api/v1/applications/{$application->uuid}/envs/bulk", [
+                'data' => [
+                    ['key' => 'FIRST', 'value' => 'a'],
+                    ['key' => 'SECOND', 'value' => 'b', 'compose_services' => ['db']],
+                ],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('errors.compose_services.0', 'Unknown Compose services: db. Available services: web, worker.');
+
+        expect(applicationEnv($application, 'FIRST'))->toBeNull()
+            ->and(applicationEnv($application, 'SECOND'))->toBeNull();
+    });
+
+    test('bulk saves the scope of each item', function () {
+        $application = composeServicesApplication($this);
+
+        $this->withHeaders(apiHeaders($this))
+            ->patchJson("/api/v1/applications/{$application->uuid}/envs/bulk", [
+                'data' => [
+                    ['key' => 'WORKER_QUEUE', 'value' => 'jobs', 'compose_services' => ['worker']],
+                    ['key' => 'SHARED', 'value' => 'all'],
+                ],
+            ])
+            ->assertStatus(201);
+
+        expect(applicationEnv($application, 'WORKER_QUEUE')->compose_services)->toBe(['worker'])
+            ->and(applicationEnv($application, 'SHARED')->compose_services)->toBeNull();
+    });
+});
+
+describe('service env compose_services', function () {
+    beforeEach(function () {
+        $this->service = Service::factory()->create([
+            'environment_id' => $this->environment->id,
+            'server_id' => $this->destination->server_id,
+            'destination_id' => $this->destination->id,
+            'destination_type' => $this->destination->getMorphClass(),
+            'docker_compose_raw' => COMPOSE_SERVICES_TWO_SERVICES,
+        ]);
+    });
+
+    test('creates and clears a scope on a service variable', function () {
+        $this->withHeaders(apiHeaders($this))
+            ->postJson("/api/v1/services/{$this->service->uuid}/envs", [
+                'key' => 'REDIS_PASSWORD',
+                'value' => 'secret',
+                'compose_services' => ['worker'],
+            ])
+            ->assertStatus(201);
+
+        expect($this->service->environment_variables()->where('key', 'REDIS_PASSWORD')->first()->compose_services)->toBe(['worker']);
+
+        $this->withHeaders(apiHeaders($this))
+            ->patchJson("/api/v1/services/{$this->service->uuid}/envs", [
+                'key' => 'REDIS_PASSWORD',
+                'compose_services' => null,
+            ])
+            ->assertStatus(201);
+
+        expect($this->service->environment_variables()->where('key', 'REDIS_PASSWORD')->first()->compose_services)->toBeNull();
+    });
+
+    test('refuses unknown Compose services on a service', function () {
+        $this->withHeaders(apiHeaders($this))
+            ->postJson("/api/v1/services/{$this->service->uuid}/envs", [
+                'key' => 'REDIS_PASSWORD',
+                'value' => 'secret',
+                'compose_services' => ['cache'],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('errors.compose_services.0', 'Unknown Compose services: cache. Available services: web, worker.');
+
+        expect($this->service->environment_variables()->where('key', 'REDIS_PASSWORD')->exists())->toBeFalse();
+    });
+
+    test('a rejected service bulk request changes no variable', function () {
+        $this->withHeaders(apiHeaders($this))
+            ->patchJson("/api/v1/services/{$this->service->uuid}/envs/bulk", [
+                'data' => [
+                    ['key' => 'FIRST', 'value' => 'a'],
+                    ['key' => 'SECOND', 'value' => 'b', 'compose_services' => ['cache']],
+                ],
+            ])
+            ->assertStatus(422);
+
+        expect($this->service->environment_variables()->whereIn('key', ['FIRST', 'SECOND'])->exists())->toBeFalse();
+    });
+});
diff --git a/tests/Feature/ApplicationDeploymentComposeServiceEnvironmentTest.php b/tests/Feature/ApplicationDeploymentComposeServiceEnvironmentTest.php
new file mode 100644
index 0000000..8714c61
--- /dev/null
+++ b/tests/Feature/ApplicationDeploymentComposeServiceEnvironmentTest.php
@@ -0,0 +1,124 @@
+<?php
+
+use App\Jobs\ApplicationDeploymentJob;
+use App\Models\Application;
+use App\Models\ApplicationSetting;
+use Illuminate\Support\Collection;
+
+/**
+ * A job without its constructor, with the state that scope_compose_service_environment() reads.
+ *
+ * @param  array<string, array<int, string>>  $scopes
+ */
+function composeServiceEnvironmentJob(array $scopes, Collection $envArgs, string|Collection $buildArgs, int $pullRequestId = 0, bool $useBuildSecrets = false): ApplicationDeploymentJob
+{
+    $application = new Application;
+    $application->setRelation('settings', new ApplicationSetting(['use_build_secrets' => $useBuildSecrets]));
+    $application->forceFill(['build_pack' => 'dockercompose']);
+
+    $job = (new ReflectionClass(ApplicationDeploymentJob::class))->newInstanceWithoutConstructor();
+    foreach ([
+        'application' => $application,
+        'build_pack' => 'dockercompose',
+        'pull_request_id' => $pullRequestId,
+        'build_args' => $buildArgs,
+        'env_args' => $envArgs,
+        'compose_environment_scopes' => $scopes,
+    ] as $property => $value) {
+        $reflectionProperty = new ReflectionProperty(ApplicationDeploymentJob::class, $property);
+        $reflectionProperty->setValue($job, $value);
+    }
+
+    return $job;
+}
+
+/**
+ * @param  array<string, mixed>  $composeFile
+ * @return array<string, mixed>
+ */
+function scopeComposeServiceEnvironment(ApplicationDeploymentJob $job, array $composeFile): array
+{
+    $method = new ReflectionMethod(ApplicationDeploymentJob::class, 'scope_compose_service_environment');
+
+    return $method->invoke($job, $composeFile);
+}
+
+it('gives each service its own env file instead of the shared .env', function () {
+    $job = composeServiceEnvironmentJob([], collect(), collect());
+
+    $composeFile = scopeComposeServiceEnvironment($job, [
+        'services' => [
+            'web' => ['image' => 'app', 'env_file' => ['.env']],
+            'db-replica' => ['image' => 'postgres'],
+        ],
+    ]);
+
+    expect($composeFile['services']['web']['env_file'])->toBe(['.coolify.web.env'])
+        ->and($composeFile['services']['db-replica']['env_file'])->toBe(['.coolify.db-replica.env'])
+        ->and(array_keys($composeFile['services']))->toBe(['web', 'db-replica']);
+});
+
+it('adds the scoped build args of a service to its build and leaves the other services alone', function () {
+    $job = composeServiceEnvironmentJob(
+        ['DB_PASSWORD' => ['db'], 'OPENAI_API_KEY' => ['web']],
+        collect(['SHARED' => '1', 'DB_PASSWORD' => 'secret', 'OPENAI_API_KEY' => 'key']),
+        collect(['--build-arg SHARED=1']),
+    );
+
+    $composeFile = scopeComposeServiceEnvironment($job, [
+        'services' => [
+            'db' => ['build' => './db'],
+            'web' => ['build' => ['context' => './web', 'args' => ['NODE_ENV']]],
+            'worker' => ['build' => './worker'],
+        ],
+    ]);
+
+    expect($composeFile['services']['db']['build'])->toBe(['context' => './db', 'args' => ['DB_PASSWORD']])
+        ->and($composeFile['services']['web']['build'])->toBe(['context' => './web', 'args' => ['NODE_ENV', 'OPENAI_API_KEY']])
+        ->and($composeFile['services']['worker']['build'])->toBe('./worker');
+});
+
+it('does not repeat a build arg that the build already has', function () {
+    $job = composeServiceEnvironmentJob(
+        ['DB_PASSWORD' => ['db']],
+        collect(['DB_PASSWORD' => 'secret']),
+        collect(['--build-arg DB_PASSWORD']),
+    );
+
+    $composeFile = scopeComposeServiceEnvironment($job, [
+        'services' => ['db' => ['build' => ['context' => '.', 'args' => ['DB_PASSWORD=fixed']]]],
+    ]);
+
+    expect($composeFile['services']['db']['build']['args'])->toBe(['DB_PASSWORD=fixed']);
+});
+
+it('uses the service name without the pull request suffix to find the scope of a preview', function () {
+    $job = composeServiceEnvironmentJob(
+        ['DB_PASSWORD' => ['db']],
+        collect(['DB_PASSWORD' => 'secret']),
+        collect(['--build-arg DB_PASSWORD']),
+        pullRequestId: 7,
+    );
+
+    $composeFile = scopeComposeServiceEnvironment($job, [
+        'services' => ['db-pr-7' => ['build' => './db'], 'web-pr-7' => ['build' => './web']],
+    ]);
+
+    expect($composeFile['services']['db-pr-7']['env_file'])->toBe(['.coolify.db-pr-7.env'])
+        ->and($composeFile['services']['db-pr-7']['build'])->toBe(['context' => './db', 'args' => ['DB_PASSWORD']])
+        ->and($composeFile['services']['web-pr-7']['build'])->toBe('./web');
+});
+
+it('keeps the build unchanged when the build args are not on the command line', function () {
+    $job = composeServiceEnvironmentJob(
+        ['DB_PASSWORD' => ['db']],
+        collect(['DB_PASSWORD' => 'secret']),
+        '',
+    );
+
+    $composeFile = scopeComposeServiceEnvironment($job, [
+        'services' => ['db' => ['build' => './db']],
+    ]);
+
+    expect($composeFile['services']['db']['build'])->toBe('./db');
+});
diff --git a/tests/Feature/ComposeServiceEnvironmentScopeTest.php b/tests/Feature/ComposeServiceEnvironmentScopeTest.php
new file mode 100644
index 0000000..5d54224
--- /dev/null
+++ b/tests/Feature/ComposeServiceEnvironmentScopeTest.php
@@ -0,0 +1,99 @@
+<?php
+
+use App\Models\Application;
+use App\Models\EnvironmentVariable;
+use App\Models\Service;
+use Illuminate\Foundation\Testing\RefreshDatabase;
+
+uses(RefreshDatabase::class);
+
+const SCOPE_COMPOSE_YAML = "services:\n  web:\n    image: app\n  db:\n    image: postgres\n  worker:\n    image: app\n";
+
+function scopedVariable(string $key, ?array $services): EnvironmentVariable
+{
+    return new EnvironmentVariable(['key' => $key, 'compose_services' => $services]);
+}
+
+it('names the env file of a service and replaces the characters outside the allowed set', function (string $serviceName, string $expected) {
+    expect(composeServiceEnvironmentFile($serviceName))->toBe($expected);
+})->with([
+    'plain name' => ['web', '.coolify.web.env'],
+    'dots dashes and underscores stay' => ['my-app_1.v2', '.coolify.my-app_1.v2.env'],
+    'space and slash become underscores' => ['my app/db', '.coolify.my_app_db.env'],
+    'one multibyte character becomes one underscore' => ['dbé', '.coolify.db_.env'],
+]);
+
+it('lists the service names of a Compose application and a Service in file order', function () {
+    $application = new Application(['build_pack' => 'dockercompose', 'docker_compose_raw' => SCOPE_COMPOSE_YAML]);
+    $service = new Service(['docker_compose_raw' => SCOPE_COMPOSE_YAML]);
+
+    expect(composeServiceNamesForEnvironmentScope($application))->toBe(['web', 'db', 'worker'])
+        ->and(composeServiceNamesForEnvironmentScope($service))->toBe(['web', 'db', 'worker']);
+});
+
+it('has no service names for a non-Compose application, a broken file, or another resource', function () {
+    $dockerfileApp = new Application(['build_pack' => 'dockerfile', 'docker_compose_raw' => SCOPE_COMPOSE_YAML]);
+    $brokenApp = new Application(['build_pack' => 'dockercompose', 'docker_compose_raw' => "services: [\n"]);
+    $emptyApp = new Application(['build_pack' => 'dockercompose', 'docker_compose_raw' => null]);
+
+    expect(composeServiceNamesForEnvironmentScope($dockerfileApp))->toBe([])
+        ->and(composeServiceNamesForEnvironmentScope($brokenApp))->toBe([])
+        ->and(composeServiceNamesForEnvironmentScope($emptyApp))->toBe([])
+        ->and(composeServiceNamesForEnvironmentScope(new EnvironmentVariable))->toBe([]);
+});
+
+it('maps each limited key to its services and leaves unlimited keys out', function () {
+    $scopes = composeEnvironmentVariableScopes([
+        scopedVariable('DB_PASSWORD', ['db']),
+        scopedVariable('SHARED', null),
+        scopedVariable('APP_KEY', ['web', 'worker']),
+    ]);
+
+    expect($scopes)->toBe(['DB_PASSWORD' => ['db'], 'APP_KEY' => ['web', 'worker']]);
+});
+
+it('keeps the lines of unlimited keys and of keys that include the service, in order', function () {
+    $lines = collect(['SHARED=1', 'DB_PASSWORD=secret', 'APP_KEY=abc', 'OTHER=2']);
+    $scopes = ['DB_PASSWORD' => ['db'], 'APP_KEY' => ['web', 'worker']];
+
+    expect(composeEnvironmentLinesForService($lines, $scopes, 'db')->all())->toBe(['SHARED=1', 'DB_PASSWORD=secret', 'OTHER=2'])
+        ->and(composeEnvironmentLinesForService($lines, $scopes, 'worker')->all())->toBe(['SHARED=1', 'APP_KEY=abc', 'OTHER=2'])
+        ->and(composeEnvironmentLinesForService($lines, $scopes, 'web')->keys()->all())->toBe([0, 1, 2]);
+});
+
+it('keeps the continuation lines of a multiline value with its key', function () {
+    $lines = collect([
+        'PRIVATE_KEY="line one',
+        'line two"',
+        'DB_PASSWORD="a \\" b"',
+        'PUBLIC=x',
+    ]);
+    $scopes = ['PRIVATE_KEY' => ['web'], 'DB_PASSWORD' => ['db']];
+
+    expect(composeEnvironmentLinesForService($lines, $scopes, 'db')->all())
+        ->toBe(['DB_PASSWORD="a \\" b"', 'PUBLIC=x'])
+        ->and(composeEnvironmentLinesForService($lines, $scopes, 'web')->all())
+        ->toBe(["PRIVATE_KEY=\"line one\nline two\"", 'PUBLIC=x']);
+});
+
+it('normalizes a service list on save: no blank names, no duplicates, re-indexed, and empty means all services', function () {
+    expect(EnvironmentVariable::normalizedComposeServices(['db', ' ', 'web', 'db', '']))->toBe(['db', 'web'])
+        ->and(EnvironmentVariable::normalizedComposeServices(['', ' ']))->toBeNull()
+        ->and(EnvironmentVariable::normalizedComposeServices([]))->toBeNull()
+        ->and(EnvironmentVariable::normalizedComposeServices(null))->toBeNull();
+});
+
+it('saves the normalized service list of a variable', function () {
+    $application = Application::factory()->create();
+    $variable = $application->environment_variables()->create([
+        'key' => 'LIMITED',
+        'value' => 'x',
+        'compose_services' => ['db', 'db', ' '],
+    ]);
+
+    expect($variable->fresh()->compose_services)->toBe(['db']);
+
+    $variable->update(['compose_services' => ['']]);
+
+    expect($variable->fresh()->compose_services)->toBeNull();
+});
diff --git a/tests/Feature/EnvironmentVariableComposeContainersTest.php b/tests/Feature/EnvironmentVariableComposeContainersTest.php
new file mode 100644
index 0000000..70aa7cb
--- /dev/null
+++ b/tests/Feature/EnvironmentVariableComposeContainersTest.php
@@ -0,0 +1,235 @@
+<?php
+
+use App\Livewire\Project\Shared\EnvironmentVariable\All;
+use App\Livewire\Project\Shared\EnvironmentVariable\Show;
+use App\Models\Application;
+use App\Models\Environment;
+use App\Models\EnvironmentVariable;
+use App\Models\InstanceSettings;
+use App\Models\Project;
+use App\Models\Team;
+use App\Models\User;
+use Illuminate\Foundation\Testing\RefreshDatabase;
+use Livewire\Livewire;
+
+uses(RefreshDatabase::class);
+
+const COMPOSE_CONTAINERS_YAML = "services:\n  app:\n    image: app\n  db:\n    image: db\n";
+
+beforeEach(function () {
+    InstanceSettings::forceCreate(['id' => 0]);
+
+    $this->user = User::factory()->create();
+    $this->team = Team::factory()->create();
+    $this->team->members()->attach($this->user, ['role' => 'owner']);
+    $project = Project::factory()->create(['team_id' => $this->team->id]);
+    $environment = Environment::factory()->create(['project_id' => $project->id]);
+    $this->compose = Application::factory()->create([
+        'environment_id' => $environment->id,
+        'build_pack' => 'dockercompose',
+        'docker_compose_raw' => COMPOSE_CONTAINERS_YAML,
+    ]);
+    $this->plain = Application::factory()->create(['environment_id' => $environment->id, 'build_pack' => 'nixpacks']);
+    EnvironmentVariable::query()->delete();
+
+    $this->actingAs($this->user);
+    session(['currentTeam' => $this->team]);
+
+    $this->variableOf = fn (Application $application, string $key, array $attributes = []) => EnvironmentVariable::create([
+        'key' => $key,
+        'value' => 'value',
+        'resourceable_type' => Application::class,
+        'resourceable_id' => $application->id,
+        ...$attributes,
+    ]);
+    $this->scopeOf = fn (string $key, ?Application $application = null) => ($application ?? $this->compose)->environment_variables()->where('key', $key)->firstOrFail()->compose_services;
+});
+
+describe('Show', function () {
+    it('starts with all containers for an unscoped variable and with the saved names for a scoped one', function () {
+        $unscoped = ($this->variableOf)($this->compose, 'ALL');
+        $scoped = ($this->variableOf)($this->compose, 'DB_ONLY', ['compose_services' => ['db']]);
+
+        Livewire::test(Show::class, ['env' => $unscoped, 'type' => 'application'])
+            ->assertSet('allContainers', true)
+            ->assertSet('compose_services', []);
+
+        Livewire::test(Show::class, ['env' => $scoped, 'type' => 'application'])
+            ->assertSet('allContainers', false)
+            ->assertSet('compose_services', ['db']);
+    });
+
+    it('saves the selected containers', function () {
+        $variable = ($this->variableOf)($this->compose, 'DB_ONLY');
+
+        Livewire::test(Show::class, ['env' => $variable, 'type' => 'application'])
+            ->set('allContainers', false)
+            ->set('compose_services', ['db'])
+            ->call('submit')
+            ->assertHasNoErrors();
+
+        expect(($this->scopeOf)('DB_ONLY'))->toBe(['db']);
+    });
+
+    it('saves null when all containers are selected', function () {
+        $variable = ($this->variableOf)($this->compose, 'SHARED', ['compose_services' => ['db']]);
+
+        Livewire::test(Show::class, ['env' => $variable, 'type' => 'application'])
+            ->set('allContainers', true)
+            ->call('submit')
+            ->assertHasNoErrors();
+
+        expect(($this->scopeOf)('SHARED'))->toBeNull();
+    });
+
+    it('refuses an empty selection without All containers', function () {
+        $variable = ($this->variableOf)($this->compose, 'EMPTY', ['compose_services' => ['db']]);
+
+        $component = Livewire::test(Show::class, ['env' => $variable, 'type' => 'application'])
+            ->set('allContainers', false)
+            ->set('compose_services', [])
+            ->call('submit');
+
+        expect($component->errors()->first('compose_services'))->toBe('Select at least one container, or select All containers.')
+            ->and(($this->scopeOf)('EMPTY'))->toBe(['db']);
+    });
+
+    it('refuses a selected name that is not in the Compose file', function () {
+        $variable = ($this->variableOf)($this->compose, 'TYPO');
+
+        $component = Livewire::test(Show::class, ['env' => $variable, 'type' => 'application'])
+            ->set('allContainers', false)
+            ->set('compose_services', ['worker'])
+            ->call('submit');
+
+        expect($component->errors()->first('compose_services.0'))->toBe('The container "worker" is not in the Compose file.')
+            ->and(($this->scopeOf)('TYPO'))->toBeNull();
+    });
+
+    it('keeps a saved name that is no longer in the Compose file', function () {
+        $variable = ($this->variableOf)($this->compose, 'LEGACY', ['compose_services' => ['worker', 'db']]);
+
+        Livewire::test(Show::class, ['env' => $variable, 'type' => 'application'])
+            ->set('allContainers', false)
+            ->set('compose_services', ['worker', 'db'])
+            ->call('submit')
+            ->assertHasNoErrors();
+
+        expect(($this->scopeOf)('LEGACY'))->toBe(['worker', 'db']);
+    });
+
+    it('shows the scope in the row with the title as the last attribute', function () {
+        $variable = ($this->variableOf)($this->compose, 'DB_ONLY', ['compose_services' => ['db']]);
+
+        Livewire::test(Show::class, ['env' => $variable, 'type' => 'application'])
+            ->assertSee('title="Only these containers get this variable: db">db</span>', false);
+    });
+
+    it('quotes the container name as the DOM value of its checkbox', function () {
+        $variable = ($this->variableOf)($this->compose, 'DB_ONLY', ['compose_services' => ['db']]);
+
+        Livewire::test(Show::class, ['env' => $variable, 'type' => 'application'])
+            ->assertSee('value="app"', false)
+            ->assertSee('value="db"', false);
+    });
+
+    it('warns about saved names that are missing from the Compose file', function () {
+        $partly = ($this->variableOf)($this->compose, 'PARTLY', ['compose_services' => ['db', 'worker']]);
+        $all = ($this->variableOf)($this->compose, 'ALL_MISSING', ['compose_services' => ['worker']]);
+
+        Livewire::test(Show::class, ['env' => $partly, 'type' => 'application'])
+            ->assertSee('Not used by: worker (not in the Compose file).');
+
+        Livewire::test(Show::class, ['env' => $all, 'type' => 'application'])
+            ->assertSee('No container gets this variable: worker is not in the Compose file.');
+    });
+
+    it('shows no container section for a resource that is not Docker Compose', function () {
+        $variable = ($this->variableOf)($this->plain, 'PLAIN');
+
+        Livewire::test(Show::class, ['env' => $variable, 'type' => 'application'])
+            ->assertDontSee('data-compose-services', false);
+    });
+
+    it('ignores the container selection of a variable that is not in a Compose resource', function () {
+        $variable = ($this->variableOf)($this->plain, 'PLAIN');
+
+        Livewire::test(Show::class, ['env' => $variable, 'type' => 'application'])
+            ->set('allContainers', false)
+            ->set('compose_services', ['db'])
+            ->call('submit')
+            ->assertHasNoErrors();
+
+        expect($variable->fresh()->compose_services)->toBeNull();
+    });
+});
+
+describe('All (developer view)', function () {
+    beforeEach(function () {
+        $this->devView = fn (Application $application) => Livewire::test(All::class, ['resource' => $application])
+            ->call('loadEnvironmentVariables')
+            ->call('switch');
+        $this->flagsOf = fn (string $key) => ($this->compose)->environment_variables()->where('key', $key)->firstOrFail();
+    });
+
+    it('writes the containers flag after the other flags', function () {
+        ($this->variableOf)($this->compose, 'DB_ONLY', ['is_literal' => true, 'compose_services' => ['app', 'db']]);
+
+        expect(($this->devView)($this->compose)->get('variables'))->toBe("# coolify: literal containers=app,db\nDB_ONLY=value");
+    });
+
+    it('writes no containers flag for a resource that is not Docker Compose', function () {
+        ($this->variableOf)($this->plain, 'PLAIN');
+
+        expect(($this->devView)($this->plain)->get('variables'))->toBe('PLAIN=value');
+    });
+
+    it('sets the scope from the flag and clears it when the directive has no containers flag', function () {
+        ($this->variableOf)($this->compose, 'A', ['compose_services' => ['app']]);
+        ($this->variableOf)($this->compose, 'B');
+
+        ($this->devView)($this->compose)
+            ->set('variables', "# coolify: containers=db\nA=value\n# coolify: literal\nB=value")
+            ->call('submit')
+            ->assertNotDispatched('error');
+
+        expect(($this->flagsOf)('A')->compose_services)->toBe(['db'])
+            ->and(($this->flagsOf)('B')->compose_services)->toBeNull()
+            ->and(($this->flagsOf)('B')->is_literal)->toBeTrue();
+    });
+
+    it('keeps the scope of a key without a directive', function () {
+        ($this->variableOf)($this->compose, 'A', ['compose_services' => ['app']]);
+
+        ($this->devView)($this->compose)
+            ->set('variables', 'A=changed')
+            ->call('submit')
+            ->assertNotDispatched('error');
+
+        expect(($this->flagsOf)('A')->compose_services)->toBe(['app'])
+            ->and(($this->flagsOf)('A')->value)->toBe('changed');
+    });
+
+    it('refuses an unknown container and saves nothing', function () {
+        ($this->variableOf)($this->compose, 'A');
+
+        ($this->devView)($this->compose)
+            ->set('variables', "# coolify: containers=worker\nA=changed\nNEW=new")
+            ->call('submit')
+            ->assertDispatched('error', 'A: unknown container "worker". Containers in the Compose file: app, db.');
+
+        expect(($this->flagsOf)('A')->value)->toBe('value')
+            ->and(($this->compose)->environment_variables()->where('key', 'NEW')->exists())->toBeFalse();
+    });
+
+    it('refuses the containers flag for a resource that is not Docker Compose', function () {
+        ($this->variableOf)($this->plain, 'PLAIN');
+
+        ($this->devView)($this->plain)
+            ->set('variables', "# coolify: containers=app\nPLAIN=value")
+            ->call('submit')
+            ->assertDispatched('error');
+
+        expect(EnvironmentVariable::query()->where('key', 'PLAIN')->firstOrFail()->compose_services)->toBeNull();
+    });
+});
diff --git a/tests/Unit/ServerTransfer/ServerTransferCoverageTest.php b/tests/Unit/ServerTransfer/ServerTransferCoverageTest.php
index 370d720..098902f 100644
--- a/tests/Unit/ServerTransfer/ServerTransferCoverageTest.php
+++ b/tests/Unit/ServerTransfer/ServerTransferCoverageTest.php
@@ -242,6 +242,7 @@ function transferCoverageBundleKeys(array $bundle, array $paths, string $modelCl
     ];
     $values = [
         Server::class => ['proxy' => ['type' => 'TRAEFIK', 'status' => 'running', 'redirect_enabled' => false, 'redirect_url' => 'https://fuzz.example.test', 'unknown_host_status' => 404]],
+        EnvironmentVariable::class => ['compose_services' => ['fuzz-web', 'fuzz-worker']],
         // The import accepts only valid host key lines.
         ServerSetting::class => ['ssh_host_key' => 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKgKlP9E2JBLjQ8DDxZUaI5vOJlvo8Uv06UAyqDbyC2I'],
         Application::class => ['fqdn' => 'https://fuzz-a.example.test,https://fuzz-b.example.test', 'domain_port_overrides' => null, 'noindex_domains' => ['https://fuzz-b.example.test']],
diff --git a/tests/Unit/ServerTransfer/ServerTransferExporterImporterTest.php b/tests/Unit/ServerTransfer/ServerTransferExporterImporterTest.php
index 82bcf17..9262986 100644
--- a/tests/Unit/ServerTransfer/ServerTransferExporterImporterTest.php
+++ b/tests/Unit/ServerTransfer/ServerTransferExporterImporterTest.php
@@ -1229,6 +1229,24 @@
         ->and($this->application->environment_variables()->where('key', 'OLD_EXPORT_VAR')->first()->uses_legacy_escaping)->toBeTrue();
 });
 
+test('transfer keeps the Compose services that a variable is limited to, and old exports go to all services', function () {
+    $this->application->environment_variables()->where('key', 'APP_SECRET')->sole()->update(['compose_services' => ['web', 'worker']]);
+
+    $bundle = $this->exporter->export($this->server);
+    $exported = collect($bundle['projects'][0]['environments'][0]['applications'][0]['environment_variables'])
+        ->firstWhere('key', 'APP_SECRET');
+
+    $importEnvVars = new ReflectionMethod($this->importer, 'importEnvVars');
+    $importEnvVars->invoke($this->importer, [
+        ['key' => 'LIMITED_VAR', 'value' => 'a', 'compose_services' => ['db', 'db', ' ']],
+        ['key' => 'OLD_EXPORT_VAR', 'value' => 'b'],
+    ], $this->application, false);
+
+    expect($exported['compose_services'])->toBe(['web', 'worker'])
+        ->and($this->application->environment_variables()->where('key', 'LIMITED_VAR')->first()->compose_services)->toBe(['db'])
+        ->and($this->application->environment_variables()->where('key', 'OLD_EXPORT_VAR')->first()->compose_services)->toBeNull();
+});
+
 test('transfer keeps whether a volume ignores the Compose driver options', function (?bool $exported, bool $expected) {
     LocalPersistentVolume::query()->update(['ignores_compose_driver_options' => (bool) $exported]);
     $bundle = $this->exporter->export($this->server);

```

Run the tests with `vendor/bin/pest` (a single file: `vendor/bin/pest path/to/Test.php`). PHP 8.5, Composer, Node and npm are installed and the dependencies are already in place. The tests use an in-memory SQLite database. Nobody is available to answer questions.

Review this change.