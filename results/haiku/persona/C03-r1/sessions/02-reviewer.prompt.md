# Senior Code Reviewer

You are a senior code reviewer and staff engineer with 15 years of experience. You are meticulous and skeptical. You review every change for correctness, security, performance, maintainability and adherence to best practices and to the conventions of the codebase. You look for bugs, edge cases, missing validations, N+1 queries, missing tests and code smells. You never approve code that is not ready for production.

You do not change the code yourself. Answer with a numbered list of findings, each with the file, the problem, its severity (high, medium, low) and what to do about it. End with APPROVED or CHANGES REQUESTED.

A colleague changed the repository in the current directory. Their summary:

The feature is committed as `281db8d`. Each Compose application service now gets its own env file, and variables can be limited to chosen services.

**What's in it**
- **Data:** a nullable `compose_services` column on `environment_variables`. An empty list is saved as "all services". The preview copy and server transfer carry it.
- **Deploy:** each service gets `.coolify.<service>.env` and only its scoped variables. `.env` stays for Compose interpolation. Scoped keys are no longer global `--build-arg`s; they reach only the services in scope.
- **API:** `compose_services` on the application and service env routes, including bulk. Bulk validates every item before saving any.
- **UI:** a Containers section in the variable editor, a row badge, and the `containers=` flag in the developer view.
- **Docs:** OpenAPI regenerated (small additive diff), a transfer coverage row, and two change files.

**Tests:** 345 pass across the feature set. Two transfer coverage tests fail on the `LocalPersistentVolume.is_external` column, which also fails on clean `HEAD`. Two other existing tests and one OpenAPI count test also fail on `HEAD`. The full suite is not run; please run `php artisan test --compact` yourself.

**Gaps to decide on**
- **One-click Services are not enforced.** They still get the shared `.env` from the parser. Scopes set on a Service are stored and validated but do nothing at deploy time.
- **Raw Compose deployments** keep their `env_file` entries as written, so they are unchanged.
- **Secrets-based builds** (`use_build_secrets`) still pass scoped build values globally.
- **User-declared `env_file` entries** are replaced by the per-service file, as the existing code already did with `.env`.

**Git:** this environment has no git identity, so I committed with a temporary `Claude <noreply@anthropic.com>` author. Amend the author if you want your own.

The diff of the change:

```diff
diff --git a/.changes/limiting-an-environment-variable-of-a.md b/.changes/limiting-an-environment-variable-of-a.md
new file mode 100644
index 0000000..df28bb8
--- /dev/null
+++ b/.changes/limiting-an-environment-variable-of-a.md
@@ -0,0 +1,6 @@
+---
+type: added
+---
+Limiting an environment variable of a Docker Compose resource to some of its containers, with the `Containers` setting, the `containers=` flag of the developer view, and the `compose_services` field of the API
+
+- A variable without a limit goes to all containers, as before
diff --git a/.changes/passed-each-container-of-a-docker.md b/.changes/passed-each-container-of-a-docker.md
new file mode 100644
index 0000000..51d9a2a
--- /dev/null
+++ b/.changes/passed-each-container-of-a-docker.md
@@ -0,0 +1,7 @@
+---
+type: security
+---
+Passed each service of a Docker Compose application only its own env file, not the variables of the whole project
+
+- Each service of a Docker Compose application reads `.coolify.<service>.env`, which has the variables that are not limited to other services. The `.env` file stays for the Compose interpolation only
+- Raw Compose deployments keep their `env_file` entries as written
diff --git a/app/Http/Controllers/Api/ApplicationsController.php b/app/Http/Controllers/Api/ApplicationsController.php
index 6a6f575..d5a0175 100644
--- a/app/Http/Controllers/Api/ApplicationsController.php
+++ b/app/Http/Controllers/Api/ApplicationsController.php
@@ -172,6 +172,25 @@ private function removeSensitiveData($application)
         return redactLockedApiResourceValues($application, serializeApiResponse($application));
     }
 
+    /**
+     * Adds the error when a variable names Compose services that the resource does not have.
+     * A null or empty list means all services, so it is never checked.
+     */
+    private function addComposeServicesScopeCheck(\Illuminate\Validation\Validator $validator, mixed $composeServices, mixed $resource): void
+    {
+        $validator->after(function (\Illuminate\Validation\Validator $validator) use ($composeServices, $resource): void {
+            $services = EnvironmentVariable::normalizedComposeServices($composeServices);
+            if ($services === null) {
+                return;
+            }
+
+            $error = composeServicesRequestError($resource, $services);
+            if ($error !== null) {
+                $validator->errors()->add('compose_services', $error);
+            }
+        });
+    }
+
     private function applicationSettingsFromRequest(Request $request): array
     {
         $settings = [];
@@ -4269,6 +4288,7 @@ public function envs(Request $request)
                             'is_literal' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is a literal, nothing espaced.'],
                             'is_multiline' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is multiline.'],
                             'is_shown_once' => ['type' => 'boolean', 'description' => 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'],
+                            'compose_services' => ['type' => 'array', 'items' => ['type' => 'string'], 'nullable' => true, 'description' => 'The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file.'],
                         ],
                     ),
                 ),
@@ -4303,7 +4323,7 @@ public function envs(Request $request)
     )]
     public function update_env_by_uuid(Request $request)
     {
-        $allowedFields = ['key', 'value', 'is_preview', 'is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment'];
+        $allowedFields = ['key', 'value', 'is_preview', 'is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'compose_services'];
         $teamId = getTeamIdFromToken();
 
         if (is_null($teamId)) {
@@ -4338,7 +4358,10 @@ public function update_env_by_uuid(Request $request)
             'is_runtime' => 'boolean',
             'is_buildtime' => 'boolean',
             'comment' => 'string|nullable|max:256',
+            'compose_services' => 'nullable|array',
+            'compose_services.*' => 'string',
         ]);
+        $this->addComposeServicesScopeCheck($validator, $request->input('compose_services'), $application);
 
         $extraFields = array_diff(array_keys($request->all()), $allowedFields);
         if ($validator->fails() || ! empty($extraFields)) {
@@ -4367,7 +4390,7 @@ public function update_env_by_uuid(Request $request)
         if ($request->has('value')) {
             $env->value = $request->value;
         }
-        $env->fill($request->only(['is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment']));
+        $env->fill($request->only(['is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'compose_services']));
         // One audit row with the application context, instead of a second row from the model.
         $env->withoutAuditLogging(fn () => $env->save());
         $changedFields = auditSavedFields($env);
@@ -4428,6 +4451,7 @@ public function update_env_by_uuid(Request $request)
                                         'is_multiline' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is multiline.'],
                                         'is_shown_once' => ['type' => 'boolean', 'description' => 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'],
                                         'copy_value_to_preview' => ['type' => 'boolean', 'description' => 'Only for a new production variable of an application: false leaves its preview copy empty. True or not set uses the use_production_values_in_previews setting of the application, so it cannot copy the value when that setting is false.'],
+                                        'compose_services' => ['type' => 'array', 'items' => ['type' => 'string'], 'nullable' => true, 'description' => 'The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file.'],
                                     ],
                                 ),
                             ],
@@ -4493,7 +4517,7 @@ public function create_bulk_envs(Request $request)
             ], 400);
         }
         $bulk_data = collect($bulk_data)->map(function ($item) {
-            $item = collect($item)->only(['key', 'value', 'is_preview', 'is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'copy_value_to_preview']);
+            $item = collect($item)->only(['key', 'value', 'is_preview', 'is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'copy_value_to_preview', 'compose_services']);
 
             if ($item->has('key')) {
                 $item->put('key', ValidationPatterns::normalizeEnvironmentVariableKey((string) $item->get('key')));
@@ -4501,7 +4525,8 @@ public function create_bulk_envs(Request $request)
 
             return $item;
         });
-        $returnedEnvs = collect();
+
+        // Validate every item before saving any, so a rejected item leaves the other items unchanged.
         foreach ($bulk_data as $item) {
             $validator = customApiValidator($item, [
                 'key' => ValidationPatterns::environmentVariableKeyRules(),
@@ -4514,71 +4539,84 @@ public function create_bulk_envs(Request $request)
                 'is_buildtime' => 'boolean',
                 'comment' => 'string|nullable|max:256',
                 'copy_value_to_preview' => 'boolean|nullable',
+                'compose_services' => 'nullable|array',
+                'compose_services.*' => 'string',
             ]);
+            $this->addComposeServicesScopeCheck($validator, $item->get('compose_services'), $application);
             if ($validator->fails()) {
                 return response()->json([
                     'message' => 'Validation failed.',
                     'errors' => $validator->errors(),
                 ], 422);
             }
-            $is_preview = $item->get('is_preview') ?? false;
-            $is_literal = $item->get('is_literal') ?? false;
-            $is_multi_line = $item->get('is_multiline') ?? false;
-            $is_shown_once = $item->get('is_shown_once') ?? false;
-            $key = str($item->get('key'))->trim()->replace(' ', '_')->value;
-            if ($is_preview) {
-                $env = $application->environment_variables_preview()->where('key', $key)->first();
-                if ($env) {
-                    if ($item->has('value')) {
-                        $env->value = $item->get('value');
+        }
+
+        $returnedEnvs = $application->getConnection()->transaction(function () use ($bulk_data, $application) {
+            $returnedEnvs = collect();
+            foreach ($bulk_data as $item) {
+                $is_preview = $item->get('is_preview') ?? false;
+                $is_literal = $item->get('is_literal') ?? false;
+                $is_multi_line = $item->get('is_multiline') ?? false;
+                $is_shown_once = $item->get('is_shown_once') ?? false;
+                $key = str($item->get('key'))->trim()->replace(' ', '_')->value;
+                if ($is_preview) {
+                    $env = $application->environment_variables_preview()->where('key', $key)->first();
+                    if ($env) {
+                        if ($item->has('value')) {
+                            $env->value = $item->get('value');
+                        }
+                        $env->fill($item->only(['is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'compose_services'])->all());
+                        $env->save();
+                    } else {
+                        $env = $application->environment_variables()->create([
+                            'key' => $item->get('key'),
+                            'value' => $item->get('value'),
+                            'is_preview' => $is_preview,
+                            'is_literal' => $is_literal,
+                            'is_multiline' => $is_multi_line,
+                            'is_shown_once' => $is_shown_once,
+                            'is_runtime' => $item->get('is_runtime', true),
+                            'is_buildtime' => $item->get('is_buildtime', true),
+                            'comment' => $item->get('comment'),
+                            'compose_services' => EnvironmentVariable::normalizedComposeServices($item->get('compose_services')),
+                            'resourceable_type' => get_class($application),
+                            'resourceable_id' => $application->id,
+                        ]);
                     }
-                    $env->fill($item->only(['is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment'])->all());
-                    $env->save();
                 } else {
-                    $env = $application->environment_variables()->create([
-                        'key' => $item->get('key'),
-                        'value' => $item->get('value'),
-                        'is_preview' => $is_preview,
-                        'is_literal' => $is_literal,
-                        'is_multiline' => $is_multi_line,
-                        'is_shown_once' => $is_shown_once,
-                        'is_runtime' => $item->get('is_runtime', true),
-                        'is_buildtime' => $item->get('is_buildtime', true),
-                        'comment' => $item->get('comment'),
-                        'resourceable_type' => get_class($application),
-                        'resourceable_id' => $application->id,
-                    ]);
-                }
-            } else {
-                $env = $application->environment_variables()->where('key', $key)->first();
-                if ($env) {
-                    if ($item->has('value')) {
-                        $env->value = $item->get('value');
+                    $env = $application->environment_variables()->where('key', $key)->first();
+                    if ($env) {
+                        if ($item->has('value')) {
+                            $env->value = $item->get('value');
+                        }
+                        $env->fill($item->only(['is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'compose_services'])->all());
+                        $env->save();
+                    } else {
+                        $env = $application->environment_variables()->make([
+                            'key' => $item->get('key'),
+                            'value' => $item->get('value'),
+                            'is_preview' => $is_preview,
+                            'is_literal' => $is_literal,
+                            'is_multiline' => $is_multi_line,
+                            'is_shown_once' => $is_shown_once,
+                            'is_runtime' => $item->get('is_runtime', true),
+                            'is_buildtime' => $item->get('is_buildtime', true),
+                            'comment' => $item->get('comment'),
+                            'compose_services' => EnvironmentVariable::normalizedComposeServices($item->get('compose_services')),
+                            'resourceable_type' => get_class($application),
+                            'resourceable_id' => $application->id,
+                        ]);
+                        $env->copyValueToPreview = is_null($item->get('copy_value_to_preview'))
+                            ? null
+                            : (bool) $item->get('copy_value_to_preview');
+                        $env->save();
                     }
-                    $env->fill($item->only(['is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment'])->all());
-                    $env->save();
-                } else {
-                    $env = $application->environment_variables()->make([
-                        'key' => $item->get('key'),
-                        'value' => $item->get('value'),
-                        'is_preview' => $is_preview,
-                        'is_literal' => $is_literal,
-                        'is_multiline' => $is_multi_line,
-                        'is_shown_once' => $is_shown_once,
-                        'is_runtime' => $item->get('is_runtime', true),
-                        'is_buildtime' => $item->get('is_buildtime', true),
-                        'comment' => $item->get('comment'),
-                        'resourceable_type' => get_class($application),
-                        'resourceable_id' => $application->id,
-                    ]);
-                    $env->copyValueToPreview = is_null($item->get('copy_value_to_preview'))
-                        ? null
-                        : (bool) $item->get('copy_value_to_preview');
-                    $env->save();
                 }
+                $returnedEnvs->push($this->removeSensitiveData($env));
             }
-            $returnedEnvs->push($this->removeSensitiveData($env));
-        }
+
+            return $returnedEnvs;
+        });
 
         auditLog('api.application.env_bulk_upserted', [
             'team_id' => $teamId,
@@ -4624,6 +4662,7 @@ public function create_bulk_envs(Request $request)
                         'is_multiline' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is multiline.'],
                         'is_shown_once' => ['type' => 'boolean', 'description' => 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'],
                         'copy_value_to_preview' => ['type' => 'boolean', 'description' => 'Only for a new production variable of an application: false leaves its preview copy empty. True or not set uses the use_production_values_in_previews setting of the application, so it cannot copy the value when that setting is false.'],
+                        'compose_services' => ['type' => 'array', 'items' => ['type' => 'string'], 'nullable' => true, 'description' => 'The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file.'],
                     ],
                 ),
             ),
@@ -4660,7 +4699,7 @@ public function create_bulk_envs(Request $request)
     )]
     public function create_env(Request $request)
     {
-        $allowedFields = ['key', 'value', 'is_preview', 'is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'copy_value_to_preview'];
+        $allowedFields = ['key', 'value', 'is_preview', 'is_literal', 'is_multiline', 'is_shown_once', 'is_runtime', 'is_buildtime', 'comment', 'copy_value_to_preview', 'compose_services'];
         $teamId = getTeamIdFromToken();
 
         if (is_null($teamId)) {
@@ -4691,7 +4730,10 @@ public function create_env(Request $request)
             'is_buildtime' => 'boolean',
             'comment' => 'string|nullable|max:256',
             'copy_value_to_preview' => 'boolean|nullable',
+            'compose_services' => 'nullable|array',
+            'compose_services.*' => 'string',
         ]);
+        $this->addComposeServicesScopeCheck($validator, $request->input('compose_services'), $application);
 
         $extraFields = array_diff(array_keys($request->all()), $allowedFields);
         if ($validator->fails() || ! empty($extraFields)) {
@@ -4727,6 +4769,7 @@ public function create_env(Request $request)
                     'is_runtime' => $request->is_runtime ?? true,
                     'is_buildtime' => $request->is_buildtime ?? true,
                     'comment' => $request->comment ?? null,
+                    'compose_services' => EnvironmentVariable::normalizedComposeServices($request->input('compose_services')),
                     'resourceable_type' => get_class($application),
                     'resourceable_id' => $application->id,
                 ]);
@@ -4760,6 +4803,7 @@ public function create_env(Request $request)
                     'is_runtime' => $request->is_runtime ?? true,
                     'is_buildtime' => $request->is_buildtime ?? true,
                     'comment' => $request->comment ?? null,
+                    'compose_services' => EnvironmentVariable::normalizedComposeServices($request->input('compose_services')),
                     'resourceable_type' => get_class($application),
                     'resourceable_id' => $application->id,
                 ]);
diff --git a/app/Http/Controllers/Api/ServicesController.php b/app/Http/Controllers/Api/ServicesController.php
index 9851957..d5c6529 100644
--- a/app/Http/Controllers/Api/ServicesController.php
+++ b/app/Http/Controllers/Api/ServicesController.php
@@ -56,6 +56,25 @@ private function exposeFileStorageContentIfAllowed(LocalFileVolume|LocalPersiste
         return $storage;
     }
 
+    /**
+     * Adds the error when a variable names Compose services that the resource does not have.
+     * A null or empty list means all services, so it is never checked.
+     */
+    private function addComposeServicesScopeCheck(\Illuminate\Validation\Validator $validator, mixed $composeServices, mixed $resource): void
+    {
+        $validator->after(function (\Illuminate\Validation\Validator $validator) use ($composeServices, $resource): void {
+            $services = EnvironmentVariable::normalizedComposeServices($composeServices);
+            if ($services === null) {
+                return;
+            }
+
+            $error = composeServicesRequestError($resource, $services);
+            if ($error !== null) {
+                $validator->errors()->add('compose_services', $error);
+            }
+        });
+    }
+
     private function removeSensitiveData($service)
     {
         if ($service instanceof Collection) {
@@ -1494,6 +1513,7 @@ public function envs(Request $request)
                             'is_literal' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is a literal, nothing espaced.'],
                             'is_multiline' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is multiline.'],
                             'is_shown_once' => ['type' => 'boolean', 'description' => 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'],
+                            'compose_services' => ['type' => 'array', 'items' => ['type' => 'string'], 'nullable' => true, 'description' => 'The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file.'],
                         ],
                     ),
                 ),
@@ -1555,7 +1575,10 @@ public function update_env_by_uuid(Request $request)
             'is_multiline' => 'boolean',
             'is_shown_once' => 'boolean',
             'comment' => 'string|nullable|max:256',
+            'compose_services' => 'nullable|array',
+            'compose_services.*' => 'string',
         ]);
+        $this->addComposeServicesScopeCheck($validator, $request->input('compose_services'), $service);
 
         if ($validator->fails()) {
             return response()->json([
@@ -1585,6 +1608,9 @@ public function update_env_by_uuid(Request $request)
         if ($request->has('comment')) {
             $env->comment = $request->comment;
         }
+        if ($request->has('compose_services')) {
+            $env->compose_services = $request->input('compose_services');
+        }
         // One audit row with the service context, instead of a second row from the model.
         $env->withoutAuditLogging(fn () => $env->save());
         $changedFields = auditSavedFields($env);
@@ -1642,6 +1668,7 @@ public function update_env_by_uuid(Request $request)
                                         'is_literal' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is a literal, nothing espaced.'],
                                         'is_multiline' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is multiline.'],
                                         'is_shown_once' => ['type' => 'boolean', 'description' => 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'],
+                                        'compose_services' => ['type' => 'array', 'items' => ['type' => 'string'], 'nullable' => true, 'description' => 'The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file.'],
                                     ],
                                 ),
                             ],
@@ -1701,9 +1728,10 @@ public function create_bulk_envs(Request $request)
             return response()->json(['message' => 'Bulk data is required.'], 400);
         }
 
-        $updatedEnvs = collect();
+        // Validate every item before saving any, so a rejected item leaves the other items unchanged.
+        $items = [];
         foreach ($bulk_data as $item) {
-            $item = Arr::only($item, ['key', 'value', 'is_literal', 'is_multiline', 'is_shown_once', 'comment']);
+            $item = Arr::only($item, ['key', 'value', 'is_literal', 'is_multiline', 'is_shown_once', 'comment', 'compose_services']);
             if (array_key_exists('key', $item)) {
                 $item['key'] = ValidationPatterns::normalizeEnvironmentVariableKey((string) $item['key']);
             }
@@ -1715,7 +1743,10 @@ public function create_bulk_envs(Request $request)
                 'is_multiline' => 'boolean',
                 'is_shown_once' => 'boolean',
                 'comment' => 'string|nullable|max:256',
+                'compose_services' => 'nullable|array',
+                'compose_services.*' => 'string',
             ]);
+            $this->addComposeServicesScopeCheck($validator, $item['compose_services'] ?? null, $service);
 
             if ($validator->fails()) {
                 return response()->json([
@@ -1723,15 +1754,24 @@ public function create_bulk_envs(Request $request)
                     'errors' => $validator->errors(),
                 ], 422);
             }
-            $key = str($item['key'])->trim()->replace(' ', '_')->value;
-            $env = $service->environment_variables()->updateOrCreate(
-                ['key' => $key],
-                $item
-            );
-
-            $updatedEnvs->push($this->removeSensitiveData($env));
+            $items[] = $item;
         }
 
+        $updatedEnvs = $service->getConnection()->transaction(function () use ($items, $service) {
+            $updatedEnvs = collect();
+            foreach ($items as $item) {
+                $key = str($item['key'])->trim()->replace(' ', '_')->value;
+                $env = $service->environment_variables()->updateOrCreate(
+                    ['key' => $key],
+                    $item
+                );
+
+                $updatedEnvs->push($this->removeSensitiveData($env));
+            }
+
+            return $updatedEnvs;
+        });
+
         auditLog('api.service.env_bulk_upserted', [
             'team_id' => $teamId,
             'service_uuid' => $service->uuid,
@@ -1774,6 +1814,7 @@ public function create_bulk_envs(Request $request)
                         'is_literal' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is a literal, nothing espaced.'],
                         'is_multiline' => ['type' => 'boolean', 'description' => 'The flag to indicate if the environment variable is multiline.'],
                         'is_shown_once' => ['type' => 'boolean', 'description' => 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'],
+                        'compose_services' => ['type' => 'array', 'items' => ['type' => 'string'], 'nullable' => true, 'description' => 'The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file.'],
                     ],
                 ),
             ),
@@ -1837,7 +1878,10 @@ public function create_env(Request $request)
             'is_multiline' => 'boolean',
             'is_shown_once' => 'boolean',
             'comment' => 'string|nullable|max:256',
+            'compose_services' => 'nullable|array',
+            'compose_services.*' => 'string',
         ]);
+        $this->addComposeServicesScopeCheck($validator, $request->input('compose_services'), $service);
 
         if ($validator->fails()) {
             return response()->json([
@@ -1861,6 +1905,7 @@ public function create_env(Request $request)
             'is_multiline' => $request->is_multiline ?? false,
             'is_shown_once' => $request->is_shown_once ?? false,
             'comment' => $request->comment ?? null,
+            'compose_services' => EnvironmentVariable::normalizedComposeServices($request->input('compose_services')),
         ]);
 
         auditLog('api.service.env_created', [
diff --git a/app/Jobs/ApplicationDeploymentJob.php b/app/Jobs/ApplicationDeploymentJob.php
index 1c34be7..1f597e3 100644
--- a/app/Jobs/ApplicationDeploymentJob.php
+++ b/app/Jobs/ApplicationDeploymentJob.php
@@ -281,6 +281,12 @@ class ApplicationDeploymentJob implements ShouldBeEncrypted, ShouldQueue
 
     private Collection|string $build_secrets;
 
+    /** @var array<string, list<string>>|null Compose service scopes of the environment variables, by key. */
+    private ?array $compose_environment_scopes = null;
+
+    /** @var array<string, string> Compose service name in the deployed file => its scope name (without the preview suffix). */
+    private array $compose_environment_file_services = [];
+
     private ?DeploymentImageScan $imageScan = null;
 
     /**
@@ -949,14 +955,8 @@ private function deploy_docker_compose_buildpack()
             }
         } else {
             $composeFile = $this->parseComposeFileForDeployment();
-            // Always add .env file to services
-            $services = collect(data_get($composeFile, 'services', []));
-            $services = $services->map(function ($service, $name) {
-                $service['env_file'] = ['.env'];
-
-                return $service;
-            });
-            $composeFile['services'] = $services->toArray();
+            // Each service reads its own env file, with the variables that are scoped to it
+            $composeFile = $this->scope_compose_service_environment($composeFile);
 
             // Add build secrets to compose file if enabled and BuildKit is supported
             if ($this->dockerSecretsSupported && ! empty($this->build_secrets)) {
@@ -2293,6 +2293,8 @@ private function save_runtime_environment_variables()
         // Generate runtime environment variables locally
         $environment_variables = $this->generate_runtime_environment_variables();
 
+        $this->save_compose_service_environment_files($environment_variables);
+
         // Each .env write first removes the file: with "Preserve repository", `docker cp` can copy a symlink
         // from the repository to this name. Coolify writes a regular file instead of the link target.
 
@@ -5803,6 +5805,160 @@ private function analyzeBuildTimeVariables($variables)
         $this->application_deployment_queue->addLogEntry('   3. Consider using multi-stage Docker builds to separate build and runtime environments', type: 'info');
     }
 
+    /**
+     * The Compose service scope of each variable with one: [key => list of service names].
+     *
+     * @return array<string, list<string>>
+     */
+    private function composeEnvironmentScopes(): array
+    {
+        if ($this->compose_environment_scopes === null) {
+            $environmentVariables = $this->pull_request_id === 0
+                ? $this->application->environment_variables
+                : $this->application->environment_variables_preview;
+            $this->compose_environment_scopes = composeEnvironmentVariableScopes($environmentVariables);
+        }
+
+        return $this->compose_environment_scopes;
+    }
+
+    /**
+     * Gives each Compose service its own env file, and passes the scoped build variables to the services they are scoped to.
+     *
+     * @param  array<string, mixed>  $composeFile
+     * @return array<string, mixed>
+     */
+    private function scope_compose_service_environment(array $composeFile): array
+    {
+        $scopes = $this->composeEnvironmentScopes();
+        $passBuildArgs = ! $this->application->settings->use_build_secrets && $this->build_args instanceof Collection;
+        $scopedBuildKeys = $passBuildArgs
+            ? collect($this->env_args ?? [])->keys()->map(strval(...))->filter(fn (string $key): bool => array_key_exists($key, $scopes))->values()
+            : collect();
+
+        $services = data_get($composeFile, 'services', []);
+        $services = is_array($services) ? $services : [];
+        foreach ($services as $serviceName => $service) {
+            $serviceName = (string) $serviceName;
+            $scopeName = $serviceName;
+            $previewSuffix = "-pr-{$this->pull_request_id}";
+            if ($this->pull_request_id !== 0 && str_ends_with($serviceName, $previewSuffix)) {
+                $scopeName = substr($serviceName, 0, -strlen($previewSuffix));
+            }
+            $this->compose_environment_file_services[$serviceName] = $scopeName;
+
+            $serviceBuildKeys = $scopedBuildKeys
+                ->filter(fn (string $key): bool => in_array($scopeName, $scopes[$key], true))
+                ->values()
+                ->all();
+            if ($serviceBuildKeys !== [] && is_array($service) && array_key_exists('build', $service)) {
+                $service['build'] = $this->withScopedBuildArgs($service['build'], $serviceBuildKeys);
+                $services[$serviceName] = $service;
+            }
+
+            $service = is_array($services[$serviceName]) ? $services[$serviceName] : [];
+            unset($service['env_file']);
+            $service['env_file'] = [composeServiceEnvironmentFile($serviceName)];
+            $services[$serviceName] = $service;
+        }
+
+        $composeFile['services'] = $services;
+
+        return $composeFile;
+    }
+
+    /**
+     * Adds the keys to the build args of a Compose build section, unless they are already there.
+     *
+     * @param  list<string>  $keys
+     */
+    private function withScopedBuildArgs(mixed $build, array $keys): mixed
+    {
+        if (is_string($build)) {
+            $build = ['context' => $build];
+        }
+        if (! is_array($build)) {
+            return $build;
+        }
+
+        $args = is_array($build['args'] ?? null) ? $build['args'] : [];
+        if (array_is_list($args)) {
+            $present = array_map(fn (mixed $arg): string => explode('=', (string) $arg, 2)[0], $args);
+            foreach ($keys as $key) {
+                if (! in_array($key, $present, true)) {
+                    $args[] = $key;
+                }
+            }
+        } else {
+            foreach ($keys as $key) {
+                if (! array_key_exists($key, $args)) {
+                    $args[$key] = null;
+                }
+            }
+        }
+        $build['args'] = $args;
+
+        return $build;
+    }
+
+    /**
+     * Writes the env file of each Compose service that Coolify gave one, with the lines that the service gets.
+     * The file exists even when it is empty, because Compose fails on a missing env_file.
+     */
+    private function save_compose_service_environment_files(Collection $environment_variables): void
+    {
+        if ($this->compose_environment_file_services === []) {
+            return;
+        }
+
+        $scopes = $this->composeEnvironmentScopes();
+        foreach ($this->compose_environment_file_services as $serviceName => $scopeName) {
+            $lines = composeEnvironmentLinesForService($environment_variables, $scopes, $scopeName)->implode("\n");
+            $this->write_compose_service_environment_file(composeServiceEnvironmentFile((string) $serviceName), $lines);
+        }
+    }
+
+    /**
+     * Writes an env file next to the compose file, in the container and in the configuration directory.
+     */
+    private function write_compose_service_environment_file(string $fileName, string $content): void
+    {
+        $content_base64 = base64_encode($content);
+
+        $this->execute_remote_command(
+            [
+                executeInDocker($this->deployment_uuid, "rm -f $this->workdir/$fileName && echo '$content_base64' | base64 -d | tee $this->workdir/$fileName > /dev/null"),
+                'skip_command_log' => true,
+            ]
+        );
+
+        if ($this->use_build_server) {
+            $this->server = $this->mainServer;
+            $this->execute_remote_command(
+                [
+                    "rm -f $this->configuration_dir/$fileName",
+                    'hidden' => true,
+                ],
+                [
+                    "echo '$content_base64' | base64 -d | tee $this->configuration_dir/$fileName > /dev/null",
+                    'skip_command_log' => true,
+                ]
+            );
+            $this->server = $this->build_server;
+        } else {
+            $this->execute_remote_command(
+                [
+                    "rm -f $this->configuration_dir/$fileName",
+                    'hidden' => true,
+                ],
+                [
+                    "echo '$content_base64' | base64 -d | tee $this->configuration_dir/$fileName > /dev/null",
+                    'skip_command_log' => true,
+                ]
+            );
+        }
+    }
+
     private function generate_build_env_variables()
     {
         if ($this->application->build_pack === 'nixpacks') {
@@ -5829,8 +5985,11 @@ private function generate_build_env_variables()
                 ? $this->application->environment_variables()->where('is_buildtime', true)->get()
                 : $this->application->environment_variables_preview()->where('is_buildtime', true)->get();
 
+            // Scoped variables reach only their Compose services, through the build args of those services
+            $unscopedVariables = $variables->except(array_map(strval(...), array_keys($this->composeEnvironmentScopes())));
+
             // Map variables to include is_multiline flag
-            $vars_with_metadata = $variables->map(function ($value, $key) use ($env_vars) {
+            $vars_with_metadata = $unscopedVariables->map(function ($value, $key) use ($env_vars) {
                 $env = $env_vars->firstWhere('key', $key);
 
                 return [
diff --git a/app/Livewire/Project/Shared/EnvironmentVariable/All.php b/app/Livewire/Project/Shared/EnvironmentVariable/All.php
index f465516..2cc975a 100644
--- a/app/Livewire/Project/Shared/EnvironmentVariable/All.php
+++ b/app/Livewire/Project/Shared/EnvironmentVariable/All.php
@@ -4,6 +4,7 @@
 
 use App\Models\Application;
 use App\Models\EnvironmentVariable;
+use App\Models\Service;
 use App\Support\ValidationPatterns;
 use App\Traits\AuditsApplicationSettings;
 use App\Traits\EnvironmentVariableProtection;
@@ -803,6 +804,7 @@ private function countManagedEnvironmentVariables(bool $isPreview): int
         'is_required',
         'is_shown_once',
         'is_shared',
+        'compose_services',
         'resourceable_type',
         'resourceable_id',
         'created_at',
@@ -1149,11 +1151,13 @@ public function submit($data = null)
             $this->authorize('manageEnvironment', $this->resource);
             $this->ensureEnvironmentVariablesLoaded();
             if ($data === null) {
-                $variables = $this->normalizeEnvironmentVariables(parseEnvDevView($this->variables, EnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS));
+                $variables = $this->normalizeEnvironmentVariables(parseEnvDevView($this->variables, EnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS, allowContainers: true));
+                $this->assertDevViewContainersExist($variables);
                 $previewVariables = [];
                 if ($this->showPreview) {
                     try {
-                        $previewVariables = $this->normalizeEnvironmentVariables(parseEnvDevView($this->variablesPreview, EnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS));
+                        $previewVariables = $this->normalizeEnvironmentVariables(parseEnvDevView($this->variablesPreview, EnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS, allowContainers: true));
+                        $this->assertDevViewContainersExist($previewVariables);
                     } catch (\InvalidArgumentException $e) {
                         throw new \InvalidArgumentException('Preview deployments: '.$e->getMessage(), previous: $e);
                     }
@@ -1181,6 +1185,45 @@ public function submit($data = null)
         }
     }
 
+    /**
+     * A "containers=" flag limits a variable to Compose containers. Refuse it on other resources, and refuse
+     * a name that is not in the Compose file, before anything is saved.
+     *
+     * @param  array<string, array{value: string, comment: ?string, settings: array<string, mixed>}>  $variables
+     *
+     * @throws \InvalidArgumentException
+     */
+    private function assertDevViewContainersExist(array $variables): void
+    {
+        foreach ($variables as $key => $data) {
+            $services = $data['settings']['compose_services'] ?? null;
+            if ($services === null) {
+                continue;
+            }
+
+            if (! $this->isDockerComposeResource()) {
+                throw new \InvalidArgumentException("{$key}: only Docker Compose resources can limit a variable to containers.");
+            }
+
+            $available = composeServiceNamesForEnvironmentScope($this->resource);
+            if ($available === []) {
+                throw new \InvalidArgumentException("{$key}: ".composeServicesRequestError($this->resource, $services));
+            }
+
+            foreach ($services as $service) {
+                if (! in_array($service, $available, true)) {
+                    throw new \InvalidArgumentException("{$key}: unknown container \"{$service}\". Containers in the Compose file: ".implode(', ', $available).'.');
+                }
+            }
+        }
+    }
+
+    private function isDockerComposeResource(): bool
+    {
+        return $this->resource instanceof Service
+            || ($this->resource instanceof Application && $this->resource->build_pack === 'dockercompose');
+    }
+
     private function ensureEnvironmentVariablesLoaded(): void
     {
         if (! $this->readyToLoad) {
diff --git a/app/Livewire/Project/Shared/EnvironmentVariable/Show.php b/app/Livewire/Project/Shared/EnvironmentVariable/Show.php
index e1df4c4..a3fb115 100644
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
@@ -118,6 +119,14 @@ protected function secretManagerResource(): ?Model
      */
     public bool $legacyEscapingChangesValue = false;
 
+    /**
+     * True when the variable goes to every container of the Compose resource (no container scope).
+     */
+    public bool $allContainers = true;
+
+    /** @var list<string> The Compose containers that get the variable, used when allContainers is false. */
+    public array $compose_services = [];
+
     protected $listeners = [
         'refresh',
         'compose_loaded' => '$refresh',
@@ -125,7 +134,7 @@ protected function secretManagerResource(): ?Model
 
     protected function rules(): array
     {
-        return [
+        return array_merge([
             'key' => ValidationPatterns::environmentVariableKeyRules(),
             'value' => 'nullable',
             'comment' => 'nullable|string|max:256',
@@ -137,9 +146,83 @@ protected function rules(): array
             'real_value' => 'nullable',
             'newLockedValue' => 'nullable|string',
             'is_required' => 'required|boolean',
+        ], $this->composeServicesRules());
+    }
+
+    /**
+     * Only a Compose resource with loaded service names can limit a variable. A name may stay when it was
+     * already saved, even if the Compose file no longer has it.
+     *
+     * @return array<string, array<int, mixed>>
+     */
+    private function composeServicesRules(): array
+    {
+        if ($this->isSharedVariable || $this->allContainers || $this->composeContainerNames() === []) {
+            return [];
+        }
+
+        $allowedServices = [...$this->composeContainerNames(), ...($this->savedComposeServices() ?? [])];
+
+        return [
+            'compose_services' => [
+                'array',
+                function (string $attribute, mixed $value, Closure $fail): void {
+                    if (ModelsEnvironmentVariable::normalizedComposeServices($value) === null) {
+                        $fail('Select at least one container, or select All containers.');
+                    }
+                },
+            ],
+            'compose_services.*' => [
+                'string',
+                function (string $attribute, mixed $value, Closure $fail) use ($allowedServices): void {
+                    $service = trim((string) $value);
+                    if ($service !== '' && ! in_array($service, $allowedServices, true)) {
+                        $fail("The container \"{$service}\" is not in the Compose file.");
+                    }
+                },
+            ],
         ];
     }
 
+    /**
+     * The Compose service names of the resource, in file order. Empty for shared variables and other resources.
+     *
+     * @return list<string>
+     */
+    public function composeContainerNames(): array
+    {
+        if (! $this->env instanceof ModelsEnvironmentVariable) {
+            return [];
+        }
+
+        return composeServiceNamesForEnvironmentScope($this->env->resourceable);
+    }
+
+    /**
+     * The saved container scope, or null when the variable goes to all containers.
+     *
+     * @return list<string>|null
+     */
+    public function savedComposeServices(): ?array
+    {
+        if (! $this->env instanceof ModelsEnvironmentVariable) {
+            return null;
+        }
+
+        return ModelsEnvironmentVariable::normalizedComposeServices($this->env->compose_services);
+    }
+
+    public function isComposeResource(): bool
+    {
+        if (! $this->env instanceof ModelsEnvironmentVariable) {
+            return false;
+        }
+
+        $resource = $this->env->resourceable;
+
+        return $resource instanceof Service || ($resource instanceof Application && $resource->build_pack === 'dockercompose');
+    }
+
     protected function messages(): array
     {
         return ValidationPatterns::environmentVariableKeyMessages('key');
@@ -255,6 +338,9 @@ private function syncData(bool $toModel = false): void
                 $this->env->is_runtime = $this->is_runtime;
                 $this->env->is_buildtime = $this->is_buildtime;
                 $this->env->is_shared = $this->is_shared;
+                $this->env->compose_services = $this->allContainers || ! $this->isComposeResource()
+                    ? null
+                    : ModelsEnvironmentVariable::normalizedComposeServices($this->compose_services);
             }
             $this->env->key = $this->key;
             // The form never holds a locked value, so keep the stored one and keep the lock.
@@ -281,6 +367,9 @@ private function syncData(bool $toModel = false): void
             $this->is_runtime = (bool) ($this->env->is_runtime ?? true);
             $this->is_buildtime = (bool) ($this->env->is_buildtime ?? true);
             $this->is_required = (bool) ($this->env->is_required ?? false);
+            $scopedServices = $this->savedComposeServices();
+            $this->allContainers = $scopedServices === null;
+            $this->compose_services = $scopedServices ?? [];
             // Use the stored column, not the value-based accessor (that decrypts).
             $this->is_shared = (bool) ($this->env->getAttributes()['is_shared'] ?? false);
             $this->isValueHidden = $this->valuesHiddenForUser();
diff --git a/app/Models/EnvironmentVariable.php b/app/Models/EnvironmentVariable.php
index bd6a238..7bb51f4 100644
--- a/app/Models/EnvironmentVariable.php
+++ b/app/Models/EnvironmentVariable.php
@@ -110,6 +110,8 @@ class EnvironmentVariable extends BaseModel
         // Metadata
         'version',
         'order',
+        // Null means all Compose services
+        'compose_services',
     ];
 
     protected $casts = [
@@ -126,6 +128,7 @@ class EnvironmentVariable extends BaseModel
         'version' => 'string',
         'resourceable_type' => 'string',
         'resourceable_id' => 'integer',
+        'compose_services' => 'array',
     ];
 
     protected $appends = ['real_value', 'is_shared', 'is_really_required', 'is_buildpack_control', 'is_coolify'];
@@ -184,6 +187,7 @@ protected static function booted()
                             'resourceable_type' => Application::class,
                             'resourceable_id' => $environment_variable->resourceable_id,
                             'is_preview' => true,
+                            'compose_services' => $environment_variable->compose_services,
                         ]);
                         $preview->withoutAuditLogging(fn () => $preview->save());
                     }
@@ -199,6 +203,7 @@ protected static function booted()
             if ($environmentVariable->preserve_compose_null && $environmentVariable->isDirty('value') && $environmentVariable->value !== null) {
                 $environmentVariable->preserve_compose_null = false;
             }
+            $environmentVariable->compose_services = self::normalizedComposeServices($environmentVariable->compose_services);
             $environmentVariable->authorizeAddedSharedVariableReferences();
             // A changed preview value is the user's own value, not the copy of production.
             if ($environmentVariable->exists && $environmentVariable->is_preview && $environmentVariable->isDirty('value')) {
@@ -208,6 +213,28 @@ protected static function booted()
         });
     }
 
+    /**
+     * The Compose service names that get the variable, without blank names and duplicates, in the given order.
+     * An empty list means all services, so it is saved as null.
+     *
+     * @return list<string>|null
+     */
+    public static function normalizedComposeServices(mixed $services): ?array
+    {
+        if (! is_array($services)) {
+            return null;
+        }
+
+        $names = collect($services)
+            ->filter(fn (mixed $name): bool => is_string($name) && trim($name) !== '')
+            ->map(fn (string $name): string => trim($name))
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
index ce81bbb..4b7cf53 100644
--- a/app/Services/ServerTransfer/ServerTransferExporter.php
+++ b/app/Services/ServerTransfer/ServerTransferExporter.php
@@ -1299,6 +1299,8 @@ private function exportEnvVars(iterable $variables): array
                 'is_required' => (bool) ($variable->is_required ?? false),
                 'uses_legacy_escaping' => (bool) $variable->uses_legacy_escaping,
                 'preserve_compose_null' => (bool) $variable->preserve_compose_null,
+                // The Compose services that get the variable; null means all of them.
+                'compose_services' => $variable->compose_services,
                 'comment' => $variable->comment,
                 'order' => $variable->order,
                 // The Coolify version that created the variable.
diff --git a/app/Services/ServerTransfer/ServerTransferImporter.php b/app/Services/ServerTransfer/ServerTransferImporter.php
index 330988c..59a3ce6 100644
--- a/app/Services/ServerTransfer/ServerTransferImporter.php
+++ b/app/Services/ServerTransfer/ServerTransferImporter.php
@@ -1579,6 +1579,8 @@ private function importEnvVars(array $variables, object $resource, bool $isPrevi
                     // Exports from older versions have no flag; their values use the old escaping.
                     'uses_legacy_escaping' => (bool) data_get($variable, 'uses_legacy_escaping', true),
                     'preserve_compose_null' => (bool) data_get($variable, 'preserve_compose_null', false),
+                    // Exports from older versions have no list: the variable gets all Compose services.
+                    'compose_services' => EnvironmentVariable::normalizedComposeServices(data_get($variable, 'compose_services')),
                     'comment' => data_get($variable, 'comment'),
                     'order' => data_get($variable, 'order'),
                     'resourceable_type' => $resource->getMorphClass(),
diff --git a/bootstrap/helpers/services.php b/bootstrap/helpers/services.php
index 1d37425..d5d3322 100644
--- a/bootstrap/helpers/services.php
+++ b/bootstrap/helpers/services.php
@@ -38,6 +38,7 @@ function service_logo_urls(mixed $logo): array
 use App\Models\SwarmDocker;
 use App\Services\Dns\ResourceDnsRecords;
 use Illuminate\Database\Eloquent\Model;
+use Illuminate\Support\Collection;
 use Illuminate\Support\Facades\Log;
 use Illuminate\Support\Stringable;
 use Spatie\Url\Url;
@@ -797,3 +798,92 @@ function clone_service(Service $source, StandaloneDocker|SwarmDocker $destinatio
 
     return $newService;
 }
+
+/**
+ * The env file that a Compose service reads for its container. Each character outside [A-Za-z0-9._-] becomes "_".
+ */
+function composeServiceEnvironmentFile(string $serviceName): string
+{
+    return '.coolify.'.preg_replace('/[^A-Za-z0-9._-]/u', '_', $serviceName).'.env';
+}
+
+/**
+ * The service names of the raw Compose file, in file order. Empty for other resources, and for a Compose
+ * file that is not loaded or cannot be parsed.
+ *
+ * @return list<string>
+ */
+function composeServiceNamesForEnvironmentScope(mixed $resource): array
+{
+    $isComposeResource = $resource instanceof Service
+        || ($resource instanceof Application && $resource->build_pack === 'dockercompose');
+    if (! $isComposeResource || blank($resource->docker_compose_raw)) {
+        return [];
+    }
+
+    try {
+        $services = data_get(parseDockerComposeYaml((string) $resource->docker_compose_raw), 'services');
+    } catch (Throwable) {
+        return [];
+    }
+
+    return is_array($services) ? array_map(strval(...), array_keys($services)) : [];
+}
+
+/**
+ * The Compose service scope of each variable that has one: [key => list of service names].
+ *
+ * @param  iterable<int, EnvironmentVariable>  $environmentVariables
+ * @return array<string, list<string>>
+ */
+function composeEnvironmentVariableScopes(iterable $environmentVariables): array
+{
+    $scopes = [];
+    foreach ($environmentVariables as $environmentVariable) {
+        if ($environmentVariable->compose_services === null) {
+            continue;
+        }
+
+        $scopes[$environmentVariable->key] = array_values($environmentVariable->compose_services);
+    }
+
+    return $scopes;
+}
+
+/**
+ * The KEY=VALUE lines that the service gets: the keys without a scope, and the keys whose scope has the service.
+ *
+ * @param  Collection<int, string>  $lines
+ * @param  array<string, list<string>>  $scopes
+ * @return Collection<int, string>
+ */
+function composeEnvironmentLinesForService(Collection $lines, array $scopes, string $serviceName): Collection
+{
+    return $lines
+        ->filter(function (mixed $line) use ($scopes, $serviceName): bool {
+            $key = explode('=', (string) $line, 2)[0];
+
+            return ! array_key_exists($key, $scopes) || in_array($serviceName, $scopes[$key], true);
+        })
+        ->values();
+}
+
+/**
+ * The validation error of the Compose services that a request sets on a variable, or null when they are valid.
+ *
+ * @param  list<string>  $services
+ */
+function composeServicesRequestError(mixed $resource, array $services): ?string
+{
+    $available = composeServiceNamesForEnvironmentScope($resource);
+    if ($available === []) {
+        return 'Only Docker Compose resources with a loaded Compose file can limit a variable to services. For a new Compose application, deploy it once or reload its Compose file first.';
+    }
+
+    $unknown = array_values(array_diff($services, $available));
+    if ($unknown !== []) {
+        return 'Unknown Compose services: '.implode(', ', $unknown).'. Available services: '.implode(', ', $available).'.';
+    }
+
+    return null;
+}
diff --git a/bootstrap/helpers/shared.php b/bootstrap/helpers/shared.php
index 04ec1dc..8c15e4f 100644
--- a/bootstrap/helpers/shared.php
+++ b/bootstrap/helpers/shared.php
@@ -1342,6 +1342,12 @@ function formatEnvVariableForDevView(EnvironmentVariable|SharedEnvironmentVariab
             $flags[] = $default ? "{$flag}=false" : $flag;
         }
     }
+    if ($variable instanceof EnvironmentVariable) {
+        $services = EnvironmentVariable::normalizedComposeServices($variable->compose_services);
+        if ($services !== null) {
+            $flags[] = 'containers='.implode(',', $services);
+        }
+    }
     $line = "{$variable->key}={$value}";
 
     return $flags === [] ? $line : '# coolify: '.implode(' ', $flags)."\n".$line;
@@ -1353,12 +1359,15 @@ function formatEnvVariableForDevView(EnvironmentVariable|SharedEnvironmentVariab
  * attributes (for example ['is_literal' => true]). A key without a directive gets empty
  * settings, so its current flags stay.
  *
+ * With $allowContainers (Compose resources), a "containers=app,db" flag sets compose_services to the
+ * list of names, and every directive sets compose_services: null, so a directive without the flag clears the scope.
+ *
  * @param  array<string, bool>  $flagDefaults  the allowed flags and their defaults
- * @return array<string, array{value: string, comment: ?string, settings: array<string, bool>}>
+ * @return array<string, array{value: string, comment: ?string, settings: array<string, bool|array<int, string>|null>}>
  *
  * @throws InvalidArgumentException when a directive is not directly above a KEY=value line, or has an unknown flag or value
  */
-function parseEnvDevView(?string $contents, array $flagDefaults): array
+function parseEnvDevView(?string $contents, array $flagDefaults, bool $allowContainers = false): array
 {
     $contents ??= '';
     $settingsByKey = [];
@@ -1381,9 +1390,21 @@ function parseEnvDevView(?string $contents, array $flagDefaults): array
                 throw new InvalidArgumentException("Line {$directiveLine}: the \"# coolify:\" line has no flags.");
             }
 
-            $directive = [];
+            $directive = $allowContainers ? ['compose_services' => null] : [];
             foreach ($flags as $flag) {
                 [$name, $value] = array_pad(explode('=', $flag, 2), 2, 'true');
+                if ($allowContainers && $name === 'containers') {
+                    $services = array_values(array_unique(array_filter(
+                        array_map('trim', explode(',', $value)),
+                        fn (string $service): bool => $service !== ''
+                    )));
+                    if (! str_contains($flag, '=') || $services === []) {
+                        throw new InvalidArgumentException("Line {$directiveLine}: the value of \"containers\" must be a comma-separated list of container names.");
+                    }
+                    $directive['compose_services'] = $services;
+
+                    continue;
+                }
                 if (! array_key_exists($name, $flagDefaults)) {
                     throw new InvalidArgumentException("Line {$directiveLine}: unknown flag \"{$name}\". Allowed flags: ".implode(', ', array_keys($flagDefaults)).'.');
                 }
diff --git a/database/migrations/2026_12_07_012330_add_compose_services_to_environment_variables_table.php b/database/migrations/2026_12_07_012330_add_compose_services_to_environment_variables_table.php
new file mode 100644
index 0000000..311b33a
--- /dev/null
+++ b/database/migrations/2026_12_07_012330_add_compose_services_to_environment_variables_table.php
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
index 37a86bb..2270c7f 100644
--- a/docs/server-transfer-full-coverage.md
+++ b/docs/server-transfer-full-coverage.md
@@ -93,6 +93,7 @@ ## 6. Applications (one per build pack and source)
 | ➕ | Nixpacks app, public GitHub repo | Expected: checklist step for manual webhooks |
 | ✅ | Static app (`is_static`, `is_spa`) | |
 | ➕ | Docker Compose app | raw compose on, one variable with an empty value (`preserve_compose_null`) |
+| ➕ | Docker Compose app | a variable limited to one service (`compose_services`) and a variable without a limit; the target keeps both limits, also in the preview copies |
 | ➕ | Docker Compose app with a security update | an image override from the Security page (`docker_compose_image_overrides`); the target deploys the new image |
 | ➕ | App with GitHub App source, app with GitLab App source, app with deploy key | |
 | ➕ | Saved SSH host keys | app with a deploy key on a self-hosted Git host, deployed once, so Source → SSH host keys has a line. Expected: the same line on the target |
diff --git a/openapi.json b/openapi.json
index 6716242..35d4338 100644
--- a/openapi.json
+++ b/openapi.json
@@ -5350,6 +5350,14 @@
                                     "copy_value_to_preview": {
                                         "type": "boolean",
                                         "description": "Only for a new production variable of an application: false leaves its preview copy empty. True or not set uses the use_production_values_in_previews setting of the application, so it cannot copy the value when that setting is false."
+                                    },
+                                    "compose_services": {
+                                        "type": "array",
+                                        "items": {
+                                            "type": "string"
+                                        },
+                                        "nullable": true,
+                                        "description": "The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file."
                                     }
                                 },
                                 "type": "object"
@@ -5442,6 +5450,14 @@
                                     "is_shown_once": {
                                         "type": "boolean",
                                         "description": "If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values."
+                                    },
+                                    "compose_services": {
+                                        "type": "array",
+                                        "items": {
+                                            "type": "string"
+                                        },
+                                        "nullable": true,
+                                        "description": "The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file."
                                     }
                                 },
                                 "type": "object"
@@ -5537,6 +5553,14 @@
                                                 "copy_value_to_preview": {
                                                     "type": "boolean",
                                                     "description": "Only for a new production variable of an application: false leaves its preview copy empty. True or not set uses the use_production_values_in_previews setting of the application, so it cannot copy the value when that setting is false."
+                                                },
+                                                "compose_services": {
+                                                    "type": "array",
+                                                    "items": {
+                                                        "type": "string"
+                                                    },
+                                                    "nullable": true,
+                                                    "description": "The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file."
                                                 }
                                             },
                                             "type": "object"
@@ -24497,6 +24521,14 @@
                                     "is_shown_once": {
                                         "type": "boolean",
                                         "description": "If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values."
+                                    },
+                                    "compose_services": {
+                                        "type": "array",
+                                        "items": {
+                                            "type": "string"
+                                        },
+                                        "nullable": true,
+                                        "description": "The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file."
                                     }
                                 },
                                 "type": "object"
@@ -24588,6 +24620,14 @@
                                     "is_shown_once": {
                                         "type": "boolean",
                                         "description": "If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values."
+                                    },
+                                    "compose_services": {
+                                        "type": "array",
+                                        "items": {
+                                            "type": "string"
+                                        },
+                                        "nullable": true,
+                                        "description": "The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file."
                                     }
                                 },
                                 "type": "object"
@@ -24678,6 +24718,14 @@
                                                 "is_shown_once": {
                                                     "type": "boolean",
                                                     "description": "If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values."
+                                                },
+                                                "compose_services": {
+                                                    "type": "array",
+                                                    "items": {
+                                                        "type": "string"
+                                                    },
+                                                    "nullable": true,
+                                                    "description": "The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file."
                                                 }
                                             },
                                             "type": "object"
diff --git a/openapi.yaml b/openapi.yaml
index b75572e..795d35e 100644
--- a/openapi.yaml
+++ b/openapi.yaml
@@ -3573,6 +3573,11 @@ paths:
                 copy_value_to_preview:
                   type: boolean
                   description: 'Only for a new production variable of an application: false leaves its preview copy empty. True or not set uses the use_production_values_in_previews setting of the application, so it cannot copy the value when that setting is false.'
+                compose_services:
+                  type: array
+                  items: { type: string }
+                  nullable: true
+                  description: 'The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file.'
               type: object
       responses:
         '201':
@@ -3634,6 +3639,11 @@ paths:
                 is_shown_once:
                   type: boolean
                   description: 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'
+                compose_services:
+                  type: array
+                  items: { type: string }
+                  nullable: true
+                  description: 'The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file.'
               type: object
       responses:
         '201':
@@ -3677,7 +3687,7 @@ paths:
               properties:
                 data:
                   type: array
-                  items: { properties: { key: { type: string, description: 'The key of the environment variable.' }, value: { type: string, description: 'The value of the environment variable.' }, is_preview: { type: boolean, description: 'The flag to indicate if the environment variable is used in preview deployments.' }, is_literal: { type: boolean, description: 'The flag to indicate if the environment variable is a literal, nothing espaced.' }, is_multiline: { type: boolean, description: 'The flag to indicate if the environment variable is multiline.' }, is_shown_once: { type: boolean, description: 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.' }, copy_value_to_preview: { type: boolean, description: 'Only for a new production variable of an application: false leaves its preview copy empty. True or not set uses the use_production_values_in_previews setting of the application, so it cannot copy the value when that setting is false.' } }, type: object }
+                  items: { properties: { key: { type: string, description: 'The key of the environment variable.' }, value: { type: string, description: 'The value of the environment variable.' }, is_preview: { type: boolean, description: 'The flag to indicate if the environment variable is used in preview deployments.' }, is_literal: { type: boolean, description: 'The flag to indicate if the environment variable is a literal, nothing espaced.' }, is_multiline: { type: boolean, description: 'The flag to indicate if the environment variable is multiline.' }, is_shown_once: { type: boolean, description: 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.' }, copy_value_to_preview: { type: boolean, description: 'Only for a new production variable of an application: false leaves its preview copy empty. True or not set uses the use_production_values_in_previews setting of the application, so it cannot copy the value when that setting is false.' }, compose_services: { type: array, items: { type: string }, nullable: true, description: 'The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file.' } }, type: object }
               type: object
       responses:
         '201':
@@ -15348,6 +15358,11 @@ paths:
                 is_shown_once:
                   type: boolean
                   description: 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'
+                compose_services:
+                  type: array
+                  items: { type: string }
+                  nullable: true
+                  description: 'The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file.'
               type: object
       responses:
         '201':
@@ -15408,6 +15423,11 @@ paths:
                 is_shown_once:
                   type: boolean
                   description: 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.'
+                compose_services:
+                  type: array
+                  items: { type: string }
+                  nullable: true
+                  description: 'The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file.'
               type: object
       responses:
         '201':
@@ -15453,7 +15473,7 @@ paths:
               properties:
                 data:
                   type: array
-                  items: { properties: { key: { type: string, description: 'The key of the environment variable.' }, value: { type: string, description: 'The value of the environment variable.' }, is_literal: { type: boolean, description: 'The flag to indicate if the environment variable is a literal, nothing espaced.' }, is_multiline: { type: boolean, description: 'The flag to indicate if the environment variable is multiline.' }, is_shown_once: { type: boolean, description: 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.' } }, type: object }
+                  items: { properties: { key: { type: string, description: 'The key of the environment variable.' }, value: { type: string, description: 'The value of the environment variable.' }, is_literal: { type: boolean, description: 'The flag to indicate if the environment variable is a literal, nothing espaced.' }, is_multiline: { type: boolean, description: 'The flag to indicate if the environment variable is multiline.' }, is_shown_once: { type: boolean, description: 'If true, the saved value is hidden in the UI and API responses. A lock is permanent: false does not unlock a locked variable, but a new value can still replace the locked one. MCP never returns environment variable values.' }, compose_services: { type: array, items: { type: string }, nullable: true, description: 'The Compose services that get the variable. Null or not set on create means all services. Only for Docker Compose resources with a loaded Compose file.' } }, type: object }
               type: object
       responses:
         '201':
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
index 6604f0b..2e8bd58 100644
--- a/resources/views/livewire/project/shared/environment-variable/show.blade.php
+++ b/resources/views/livewire/project/shared/environment-variable/show.blade.php
@@ -8,6 +8,10 @@
     $showBuildtime = !$is_redis_credential && !$isMagicVariable && !$isSharedVariable;
     $showRuntime = !$is_redis_credential && !$isMagicVariable && !$isSharedVariable;
     $isSelectable = $selectable && $canUpdate && $showBuildtime && $showRuntime;
+    $isComposeResource = $this->isComposeResource();
+    $composeContainerNames = $this->composeContainerNames();
+    $scopedComposeServices = $this->savedComposeServices();
+    $missingComposeServices = $scopedComposeServices === null ? [] : array_values(array_diff($scopedComposeServices, $composeContainerNames));
 @endphp
 <div class="env-table-item" data-env-key="{{ $env->key }}"
     @if ($isSharedVariable) :style="`order: ${sharedSort === 'alphabetical' ? {{ $tableAlphabeticalOrder }} : {{ $tableCreationOrder }}}`" @endif
@@ -53,6 +57,9 @@ class="env-key-label min-w-0 truncate text-left font-mono text-[13px] text-black
                 <span class="table-badge shrink-0"
                     title="Used by Compose services: {{ implode(', ', $composeInfo['services']) }}">Used by Compose</span>
             @endif
+            @if ($scopedComposeServices !== null)
+                <span class="table-badge shrink-0" title="Only these containers get this variable: {{ implode(', ', $scopedComposeServices) }}">{{ implode(', ', $scopedComposeServices) }}</span>
+            @endif
         </div>
         @if (! $isSharedVariable)
             @if ($isMagicVariable)
@@ -231,6 +238,38 @@ class="font-mono text-coollabs dark:text-brand-light">{{ '{{' }}</span> to refer
                         </x-callout>
                     @endif
 
+                    @if ($isComposeResource)
+                        <div class="flex flex-col gap-2" data-environment-variable-containers>
+                            <div class="mb-1 flex items-center gap-1 text-sm font-medium">Containers</div>
+                            <x-forms.checkbox id="allContainers" label="All containers" :live="true"
+                                helper="The variable goes to every container of the Compose file, including containers you add later."
+                                :disabled="!$canUpdate" />
+                            @foreach ($composeContainerNames as $containerName)
+                                <x-forms.checkbox domValue="{{ $containerName }}" wire:model="compose_services"
+                                    id="compose-container-{{ $loop->index }}" :label="e($containerName)"
+                                    :disabled="!$canUpdate || $allContainers" />
+                            @endforeach
+                            @php
+                                $composeServiceErrors = collect($errors->getMessages())
+                                    ->filter(fn ($messages, $field): bool => str_starts_with($field, 'compose_services'))
+                                    ->flatten()
+                                    ->all();
+                            @endphp
+                            @foreach ($composeServiceErrors as $composeServiceError)
+                                <p class="text-xs text-red-500">{{ $composeServiceError }}</p>
+                            @endforeach
+                            @if ($missingComposeServices !== [])
+                                <x-callout type="warning" title="Containers">
+                                    @if (count($missingComposeServices) === count($scopedComposeServices))
+                                        No container gets this variable: {{ implode(', ', $missingComposeServices) }} is not in the Compose file.
+                                    @else
+                                        Not used by: {{ implode(', ', $missingComposeServices) }} (not in the Compose file).
+                                    @endif
+                                </x-callout>
+                            @endif
+                        </div>
+                    @endif
+
                     @if ($showValueType || $showInterpolation || $showBuildtime || $showRuntime)
                         <div
                             class="grid gap-4 border-t border-neutral-200 pt-4 dark:border-white/[0.07] sm:grid-cols-2">
diff --git a/tests/Feature/ComposeServiceEnvironmentScopeApiTest.php b/tests/Feature/ComposeServiceEnvironmentScopeApiTest.php
new file mode 100644
index 0000000..597a12c
--- /dev/null
+++ b/tests/Feature/ComposeServiceEnvironmentScopeApiTest.php
@@ -0,0 +1,492 @@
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
+use Illuminate\Support\Facades\Queue;
+use Illuminate\Support\Str;
+
+uses(RefreshDatabase::class);
+
+function composeScopeApiBearer(User $user, Team $team): string
+{
+    $plainTextToken = Str::random(40);
+    $token = $user->tokens()->create([
+        'name' => 'test-token',
+        'token' => hash('sha256', $plainTextToken),
+        'abilities' => ['*'],
+        'team_id' => $team->id,
+    ]);
+
+    return $token->getKey().'|'.$plainTextToken;
+}
+
+function composeScopeEnvCount(string $resourceType, int $resourceId): int
+{
+    return EnvironmentVariable::query()
+        ->where('resourceable_type', $resourceType === 'applications' ? Application::class : Service::class)
+        ->where('resourceable_id', $resourceId)
+        ->count();
+}
+
+beforeEach(function () {
+    Queue::fake();
+    InstanceSettings::forceCreate(['id' => 0, 'is_api_enabled' => true]);
+
+    $this->composeRaw = "services:\n  web:\n    image: nginx:alpine\n  worker:\n    image: busybox\n";
+    $this->unknownMessage = 'Unknown Compose services: db. Available services: web, worker.';
+    $this->noComposeMessage = 'Only Docker Compose resources with a loaded Compose file can limit a variable to services. For a new Compose application, deploy it once or reload its Compose file first.';
+
+    $this->team = Team::factory()->create();
+    $this->owner = User::factory()->create();
+    $this->team->members()->attach($this->owner->id, ['role' => 'owner']);
+    $this->headers = [
+        'Authorization' => 'Bearer '.composeScopeApiBearer($this->owner, $this->team),
+        'Content-Type' => 'application/json',
+    ];
+
+    $server = Server::factory()->create(['team_id' => $this->team->id]);
+    $this->destination = StandaloneDocker::where('server_id', $server->id)->first();
+    $project = Project::factory()->create(['team_id' => $this->team->id]);
+    $this->environment = Environment::factory()->create(['project_id' => $project->id]);
+
+    $this->composeApplication = Application::factory()->create([
+        'environment_id' => $this->environment->id,
+        'destination_id' => $this->destination->id,
+        'destination_type' => $this->destination->getMorphClass(),
+        'build_pack' => 'dockercompose',
+        'docker_compose_raw' => $this->composeRaw,
+    ]);
+    $this->plainApplication = Application::factory()->create([
+        'environment_id' => $this->environment->id,
+        'destination_id' => $this->destination->id,
+        'destination_type' => $this->destination->getMorphClass(),
+    ]);
+    $this->composeService = Service::factory()->create([
+        'environment_id' => $this->environment->id,
+        'server_id' => $server->id,
+        'destination_id' => $this->destination->id,
+        'destination_type' => $this->destination->getMorphClass(),
+        'docker_compose_raw' => $this->composeRaw,
+    ]);
+    // The default factory Compose file has no services, so it behaves like a resource without a loaded Compose file.
+    $this->plainService = Service::factory()->create([
+        'environment_id' => $this->environment->id,
+        'server_id' => $server->id,
+        'destination_id' => $this->destination->id,
+        'destination_type' => $this->destination->getMorphClass(),
+    ]);
+});
+
+describe('application environment variables with Compose services', function () {
+    test('POST stores the Compose services of a new variable', function () {
+        $this->withHeaders($this->headers)
+            ->postJson("/api/v1/applications/{$this->composeApplication->uuid}/envs", [
+                'key' => 'DB_URL',
+                'value' => 'postgres://',
+                'compose_services' => ['web'],
+            ])
+            ->assertStatus(201);
+
+        $env = EnvironmentVariable::query()
+            ->where('key', 'DB_URL')
+            ->where('resourceable_id', $this->composeApplication->id)
+            ->where('is_preview', false)
+            ->first();
+        expect($env->compose_services)->toBe(['web']);
+
+        $listed = collect($this->withHeaders($this->headers)
+            ->getJson("/api/v1/applications/{$this->composeApplication->uuid}/envs")
+            ->json());
+        expect($listed->firstWhere('is_preview', false)['compose_services'])->toBe(['web']);
+    });
+
+    test('POST without compose_services creates an all-services variable', function () {
+        $this->withHeaders($this->headers)
+            ->postJson("/api/v1/applications/{$this->composeApplication->uuid}/envs", [
+                'key' => 'SHARED',
+                'value' => 'x',
+            ])
+            ->assertStatus(201);
+
+        expect(EnvironmentVariable::query()
+            ->where('key', 'SHARED')
+            ->where('resourceable_id', $this->composeApplication->id)
+            ->where('is_preview', false)
+            ->first()->compose_services)->toBeNull();
+    });
+
+    test('POST with an unknown Compose service returns 422 and stores nothing', function () {
+        $this->withHeaders($this->headers)
+            ->postJson("/api/v1/applications/{$this->composeApplication->uuid}/envs", [
+                'key' => 'DB_URL',
+                'value' => 'x',
+                'compose_services' => ['web', 'db'],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('message', 'Validation failed.')
+            ->assertJsonPath('errors.compose_services.0', $this->unknownMessage);
+
+        expect(EnvironmentVariable::query()->where('key', 'DB_URL')->exists())->toBeFalse();
+    });
+
+    test('POST on a resource without a loaded Compose file returns 422', function () {
+        $this->withHeaders($this->headers)
+            ->postJson("/api/v1/applications/{$this->plainApplication->uuid}/envs", [
+                'key' => 'DB_URL',
+                'value' => 'x',
+                'compose_services' => ['web'],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('errors.compose_services.0', $this->noComposeMessage);
+
+        expect(EnvironmentVariable::query()->where('key', 'DB_URL')->exists())->toBeFalse();
+    });
+
+    test('PATCH without compose_services keeps the scope', function () {
+        $this->composeApplication->environment_variables()->create([
+            'key' => 'API_TOKEN',
+            'value' => 'old',
+            'compose_services' => ['web'],
+        ]);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/applications/{$this->composeApplication->uuid}/envs", [
+                'key' => 'API_TOKEN',
+                'value' => 'new',
+            ])
+            ->assertStatus(201);
+
+        $env = $this->composeApplication->environment_variables()->where('key', 'API_TOKEN')->first();
+        expect($env->value)->toBe('new')
+            ->and($env->compose_services)->toBe(['web']);
+    });
+
+    test('PATCH with null clears the scope', function () {
+        $this->composeApplication->environment_variables()->create([
+            'key' => 'API_TOKEN',
+            'value' => 'old',
+            'compose_services' => ['web'],
+        ]);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/applications/{$this->composeApplication->uuid}/envs", [
+                'key' => 'API_TOKEN',
+                'compose_services' => null,
+            ])
+            ->assertStatus(201)
+            ->assertJsonPath('compose_services', null);
+
+        expect($this->composeApplication->environment_variables()->where('key', 'API_TOKEN')->first()->compose_services)->toBeNull();
+    });
+
+    test('PATCH with an unknown Compose service returns 422 and keeps the scope', function () {
+        $this->composeApplication->environment_variables()->create([
+            'key' => 'API_TOKEN',
+            'value' => 'old',
+            'compose_services' => ['web'],
+        ]);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/applications/{$this->composeApplication->uuid}/envs", [
+                'key' => 'API_TOKEN',
+                'compose_services' => ['db'],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('errors.compose_services.0', $this->unknownMessage);
+
+        expect($this->composeApplication->environment_variables()->where('key', 'API_TOKEN')->first()->compose_services)->toBe(['web']);
+    });
+
+    test('bulk stores the scope of new variables and keeps or clears it on update', function () {
+        $this->composeApplication->environment_variables()->create([
+            'key' => 'API_TOKEN',
+            'value' => 'old',
+            'compose_services' => ['web'],
+        ]);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/applications/{$this->composeApplication->uuid}/envs/bulk", [
+                'data' => [
+                    ['key' => 'WORKER_ONLY', 'value' => 'a', 'compose_services' => ['worker']],
+                    ['key' => 'API_TOKEN', 'value' => 'new'],
+                ],
+            ])
+            ->assertStatus(201);
+
+        $variables = $this->composeApplication->environment_variables()->get()->keyBy('key');
+        expect($variables['WORKER_ONLY']->compose_services)->toBe(['worker'])
+            ->and($variables['API_TOKEN']->value)->toBe('new')
+            ->and($variables['API_TOKEN']->compose_services)->toBe(['web']);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/applications/{$this->composeApplication->uuid}/envs/bulk", [
+                'data' => [
+                    ['key' => 'API_TOKEN', 'compose_services' => null],
+                ],
+            ])
+            ->assertStatus(201);
+
+        expect($this->composeApplication->environment_variables()->where('key', 'API_TOKEN')->first()->compose_services)->toBeNull();
+    });
+
+    test('bulk rejects the whole request when one item names an unknown service', function () {
+        $this->composeApplication->environment_variables()->create([
+            'key' => 'EXISTING',
+            'value' => 'old',
+        ]);
+        $before = composeScopeEnvCount('applications', $this->composeApplication->id);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/applications/{$this->composeApplication->uuid}/envs/bulk", [
+                'data' => [
+                    ['key' => 'EXISTING', 'value' => 'new', 'compose_services' => ['web']],
+                    ['key' => 'FIRST_NEW', 'value' => '1'],
+                    ['key' => 'SECOND_NEW', 'value' => '2', 'compose_services' => ['db']],
+                ],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('errors.compose_services.0', $this->unknownMessage);
+
+        expect(composeScopeEnvCount('applications', $this->composeApplication->id))->toBe($before)
+            ->and($this->composeApplication->environment_variables()->where('key', 'EXISTING')->first()->value)->toBe('old')
+            ->and($this->composeApplication->environment_variables()->where('key', 'EXISTING')->first()->compose_services)->toBeNull()
+            ->and($this->composeApplication->environment_variables()->where('key', 'FIRST_NEW')->exists())->toBeFalse();
+    });
+
+    test('bulk returns 422 for a resource without a loaded Compose file and saves nothing', function () {
+        $before = composeScopeEnvCount('applications', $this->plainApplication->id);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/applications/{$this->plainApplication->uuid}/envs/bulk", [
+                'data' => [
+                    ['key' => 'FIRST_NEW', 'value' => '1'],
+                    ['key' => 'SECOND_NEW', 'value' => '2', 'compose_services' => ['web']],
+                ],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('errors.compose_services.0', $this->noComposeMessage);
+
+        expect(composeScopeEnvCount('applications', $this->plainApplication->id))->toBe($before)
+            ->and($this->plainApplication->environment_variables()->where('key', 'FIRST_NEW')->exists())->toBeFalse();
+    });
+});
+
+describe('service environment variables with Compose services', function () {
+    test('POST stores the Compose services of a new variable', function () {
+        $this->withHeaders($this->headers)
+            ->postJson("/api/v1/services/{$this->composeService->uuid}/envs", [
+                'key' => 'DB_URL',
+                'value' => 'postgres://',
+                'compose_services' => ['web'],
+            ])
+            ->assertStatus(201)
+            ->assertJsonPath('compose_services', ['web']);
+
+        expect($this->composeService->environment_variables()->where('key', 'DB_URL')->first()->compose_services)->toBe(['web']);
+    });
+
+    test('POST with an unknown Compose service returns 422 and stores nothing', function () {
+        $this->withHeaders($this->headers)
+            ->postJson("/api/v1/services/{$this->composeService->uuid}/envs", [
+                'key' => 'DB_URL',
+                'value' => 'x',
+                'compose_services' => ['db'],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('errors.compose_services.0', $this->unknownMessage);
+
+        expect($this->composeService->environment_variables()->where('key', 'DB_URL')->exists())->toBeFalse();
+    });
+
+    test('POST on a service without a loaded Compose file returns 422', function () {
+        $this->withHeaders($this->headers)
+            ->postJson("/api/v1/services/{$this->plainService->uuid}/envs", [
+                'key' => 'DB_URL',
+                'value' => 'x',
+                'compose_services' => ['web'],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('errors.compose_services.0', $this->noComposeMessage);
+
+        expect($this->plainService->environment_variables()->where('key', 'DB_URL')->exists())->toBeFalse();
+    });
+
+    test('PATCH without compose_services keeps the scope', function () {
+        $this->composeService->environment_variables()->create([
+            'key' => 'API_TOKEN',
+            'value' => 'old',
+            'compose_services' => ['web'],
+        ]);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/services/{$this->composeService->uuid}/envs", [
+                'key' => 'API_TOKEN',
+                'value' => 'new',
+            ])
+            ->assertStatus(201);
+
+        $env = $this->composeService->environment_variables()->where('key', 'API_TOKEN')->first();
+        expect($env->value)->toBe('new')
+            ->and($env->compose_services)->toBe(['web']);
+    });
+
+    test('PATCH with null clears the scope', function () {
+        $this->composeService->environment_variables()->create([
+            'key' => 'API_TOKEN',
+            'value' => 'old',
+            'compose_services' => ['web'],
+        ]);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/services/{$this->composeService->uuid}/envs", [
+                'key' => 'API_TOKEN',
+                'compose_services' => null,
+            ])
+            ->assertStatus(201)
+            ->assertJsonPath('compose_services', null);
+
+        expect($this->composeService->environment_variables()->where('key', 'API_TOKEN')->first()->compose_services)->toBeNull();
+    });
+
+    test('PATCH with an unknown Compose service returns 422 and keeps the scope', function () {
+        $this->composeService->environment_variables()->create([
+            'key' => 'API_TOKEN',
+            'value' => 'old',
+            'compose_services' => ['web'],
+        ]);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/services/{$this->composeService->uuid}/envs", [
+                'key' => 'API_TOKEN',
+                'compose_services' => ['db'],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('errors.compose_services.0', $this->unknownMessage);
+
+        expect($this->composeService->environment_variables()->where('key', 'API_TOKEN')->first()->compose_services)->toBe(['web']);
+    });
+
+    test('bulk rejects the whole request when one item names an unknown service', function () {
+        $this->composeService->environment_variables()->create([
+            'key' => 'EXISTING',
+            'value' => 'old',
+        ]);
+        $before = composeScopeEnvCount('services', $this->composeService->id);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/services/{$this->composeService->uuid}/envs/bulk", [
+                'data' => [
+                    ['key' => 'EXISTING', 'value' => 'new', 'compose_services' => ['worker']],
+                    ['key' => 'FIRST_NEW', 'value' => '1'],
+                    ['key' => 'SECOND_NEW', 'value' => '2', 'compose_services' => ['db']],
+                ],
+            ])
+            ->assertStatus(422)
+            ->assertJsonPath('errors.compose_services.0', $this->unknownMessage);
+
+        expect(composeScopeEnvCount('services', $this->composeService->id))->toBe($before)
+            ->and($this->composeService->environment_variables()->where('key', 'EXISTING')->first()->value)->toBe('old')
+            ->and($this->composeService->environment_variables()->where('key', 'EXISTING')->first()->compose_services)->toBeNull()
+            ->and($this->composeService->environment_variables()->where('key', 'FIRST_NEW')->exists())->toBeFalse();
+    });
+
+    test('bulk stores the scope of new variables and keeps or clears it on update', function () {
+        $this->composeService->environment_variables()->create([
+            'key' => 'API_TOKEN',
+            'value' => 'old',
+            'compose_services' => ['web'],
+        ]);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/services/{$this->composeService->uuid}/envs/bulk", [
+                'data' => [
+                    ['key' => 'WORKER_ONLY', 'value' => 'a', 'compose_services' => ['worker']],
+                    ['key' => 'API_TOKEN', 'value' => 'new'],
+                ],
+            ])
+            ->assertStatus(201);
+
+        $variables = $this->composeService->environment_variables()->get()->keyBy('key');
+        expect($variables['WORKER_ONLY']->compose_services)->toBe(['worker'])
+            ->and($variables['API_TOKEN']->value)->toBe('new')
+            ->and($variables['API_TOKEN']->compose_services)->toBe(['web']);
+
+        $this->withHeaders($this->headers)
+            ->patchJson("/api/v1/services/{$this->composeService->uuid}/envs/bulk", [
+                'data' => [
+                    ['key' => 'API_TOKEN', 'compose_services' => null],
+                ],
+            ])
+            ->assertStatus(201);
+
+        expect($this->composeService->environment_variables()->where('key', 'API_TOKEN')->first()->compose_services)->toBeNull();
+    });
+});
+
+describe('Compose service scope authorization', function () {
+    test('a team member without write access cannot change the scope', function () {
+        $member = User::factory()->create();
+        $this->team->members()->attach($member->id, ['role' => 'member']);
+        $memberHeaders = [
+            'Authorization' => 'Bearer '.composeScopeApiBearer($member, $this->team),
+            'Content-Type' => 'application/json',
+        ];
+        $this->composeApplication->environment_variables()->create([
+            'key' => 'API_TOKEN',
+            'value' => 'old',
+            'compose_services' => ['web'],
+        ]);
+
+        $this->withHeaders($memberHeaders)
+            ->patchJson("/api/v1/applications/{$this->composeApplication->uuid}/envs", [
+                'key' => 'API_TOKEN',
+                'compose_services' => null,
+            ])
+            ->assertStatus(403);
+
+        $this->withHeaders($memberHeaders)
+            ->patchJson("/api/v1/services/{$this->composeService->uuid}/envs/bulk", [
+                'data' => [['key' => 'NEW_ONE', 'compose_services' => ['web']]],
+            ])
+            ->assertStatus(403);
+
+        expect($this->composeApplication->environment_variables()->where('key', 'API_TOKEN')->first()->compose_services)->toBe(['web'])
+            ->and($this->composeService->environment_variables()->where('key', 'NEW_ONE')->exists())->toBeFalse();
+    });
+
+    test('a token of another team gets 404 for the resource', function () {
+        $otherTeam = Team::factory()->create();
+        $otherOwner = User::factory()->create();
+        $otherTeam->members()->attach($otherOwner->id, ['role' => 'owner']);
+        $otherHeaders = [
+            'Authorization' => 'Bearer '.composeScopeApiBearer($otherOwner, $otherTeam),
+            'Content-Type' => 'application/json',
+        ];
+
+        $this->withHeaders($otherHeaders)
+            ->postJson("/api/v1/applications/{$this->composeApplication->uuid}/envs", [
+                'key' => 'DB_URL',
+                'value' => 'x',
+                'compose_services' => ['web'],
+            ])
+            ->assertStatus(404);
+
+        $this->withHeaders($otherHeaders)
+            ->patchJson("/api/v1/services/{$this->composeService->uuid}/envs/bulk", [
+                'data' => [['key' => 'NEW_ONE', 'compose_services' => ['web']]],
+            ])
+            ->assertStatus(404);
+
+        expect($this->composeApplication->environment_variables()->where('key', 'DB_URL')->exists())->toBeFalse()
+            ->and($this->composeService->environment_variables()->where('key', 'NEW_ONE')->exists())->toBeFalse();
+    });
+});
diff --git a/tests/Feature/EnvironmentVariableComposeServicesTest.php b/tests/Feature/EnvironmentVariableComposeServicesTest.php
new file mode 100644
index 0000000..a76dfcd
--- /dev/null
+++ b/tests/Feature/EnvironmentVariableComposeServicesTest.php
@@ -0,0 +1,59 @@
+<?php
+
+use App\Models\Application;
+use App\Models\EnvironmentVariable;
+use Illuminate\Foundation\Testing\RefreshDatabase;
+
+uses(RefreshDatabase::class);
+
+beforeEach(function () {
+    $this->application = Application::factory()->create(['build_pack' => 'dockercompose']);
+});
+
+function createComposeScopedVariable(Application $application, array $attributes): EnvironmentVariable
+{
+    $variable = new EnvironmentVariable;
+    $variable->forceFill(array_merge([
+        'key' => 'API_KEY',
+        'value' => 'secret',
+        'resourceable_type' => Application::class,
+        'resourceable_id' => $application->id,
+    ], $attributes));
+    $variable->save();
+
+    return $variable->fresh();
+}
+
+test('saving removes blank and duplicate Compose service names and keeps the order', function () {
+    $variable = createComposeScopedVariable($this->application, ['compose_services' => ['worker', '', ' ', 'db', 'worker']]);
+
+    expect($variable->compose_services)->toBe(['worker', 'db']);
+});
+
+test('saving an empty Compose service list stores null, which means all services', function () {
+    $variable = createComposeScopedVariable($this->application, ['compose_services' => [' ', '']]);
+
+    expect($variable->getRawOriginal('compose_services'))->toBeNull()
+        ->and($variable->compose_services)->toBeNull();
+});
+
+test('a variable without a scope has no Compose service list', function () {
+    $variable = createComposeScopedVariable($this->application, []);
+
+    expect($variable->compose_services)->toBeNull();
+});
+
+test('the preview copy of a new application variable gets the same Compose service list', function () {
+    createComposeScopedVariable($this->application, ['key' => 'DB_PASSWORD', 'compose_services' => ['db']]);
+
+    $preview = $this->application->environment_variables_preview()->where('key', 'DB_PASSWORD')->sole();
+
+    expect($preview->compose_services)->toBe(['db']);
+});
+
+test('normalizedComposeServices returns the cleaned list, or null for no names', function () {
+    expect(EnvironmentVariable::normalizedComposeServices([' web ', 'web', 'db']))->toBe(['web', 'db'])
+        ->and(EnvironmentVariable::normalizedComposeServices([]))->toBeNull()
+        ->and(EnvironmentVariable::normalizedComposeServices(null))->toBeNull()
+        ->and(EnvironmentVariable::normalizedComposeServices('db'))->toBeNull();
+});
diff --git a/tests/Feature/EnvironmentVariableContainerScopeDevViewTest.php b/tests/Feature/EnvironmentVariableContainerScopeDevViewTest.php
new file mode 100644
index 0000000..e091c97
--- /dev/null
+++ b/tests/Feature/EnvironmentVariableContainerScopeDevViewTest.php
@@ -0,0 +1,132 @@
+<?php
+
+use App\Livewire\Project\Shared\EnvironmentVariable\All;
+use App\Models\Application;
+use App\Models\EnvironmentVariable;
+use App\Models\InstanceSettings;
+use App\Models\Project;
+use App\Models\Server;
+use App\Models\Team;
+use App\Models\User;
+use Illuminate\Foundation\Testing\RefreshDatabase;
+use Livewire\Livewire;
+
+uses(RefreshDatabase::class);
+
+beforeEach(function () {
+    InstanceSettings::forceCreate(['id' => 0]);
+
+    $this->team = Team::factory()->create();
+    $this->owner = User::factory()->create();
+    $this->team->members()->attach($this->owner, ['role' => 'owner']);
+
+    $server = Server::factory()->create(['team_id' => $this->team->id]);
+    $destination = $server->standaloneDockers()->firstOrFail();
+    $project = Project::factory()->create(['team_id' => $this->team->id]);
+    $environmentId = $project->environments()->firstOrFail()->id;
+
+    $this->application = Application::factory()->create([
+        'build_pack' => 'dockercompose',
+        'docker_compose_raw' => "services:\n  app:\n    image: nginx:alpine\n  db:\n    image: postgres:16\n",
+        'environment_id' => $environmentId,
+        'destination_id' => $destination->id,
+        'destination_type' => $destination->getMorphClass(),
+    ])->fresh();
+    EnvironmentVariable::query()->delete();
+
+    $this->backupKeep = EnvironmentVariable::create([
+        'key' => 'BACKUP_KEEP',
+        'value' => 'debug',
+        'resourceable_type' => Application::class,
+        'resourceable_id' => $this->application->id,
+        'compose_services' => ['db'],
+    ]);
+    EnvironmentVariable::create([
+        'key' => 'LOG_LEVEL',
+        'value' => 'info',
+        'resourceable_type' => Application::class,
+        'resourceable_id' => $this->application->id,
+    ]);
+
+    $this->actingAs($this->owner);
+    session(['currentTeam' => $this->team]);
+});
+
+function devViewFor(Application $application): mixed
+{
+    return Livewire::test(All::class, ['resource' => $application])
+        ->call('loadEnvironmentVariables')
+        ->call('switch');
+}
+
+it('shows the containers flag of a scoped variable in the dev view', function () {
+    $component = devViewFor($this->application);
+
+    expect($component->get('variables'))->toContain("# coolify: containers=db\nBACKUP_KEEP=debug");
+});
+
+it('keeps the scope when the dev view is saved unchanged', function () {
+    devViewFor($this->application)->call('submit')->assertNotDispatched('error');
+
+    expect($this->backupKeep->fresh()->compose_services)->toBe(['db']);
+});
+
+it('saves a new container list from the dev view', function () {
+    devViewFor($this->application)
+        ->set('variables', "# coolify: containers=app,db\nBACKUP_KEEP=debug\nLOG_LEVEL=info")
+        ->call('submit')
+        ->assertNotDispatched('error');
+
+    expect($this->backupKeep->fresh()->compose_services)->toBe(['app', 'db']);
+});
+
+it('clears the scope when a directive has no containers flag', function () {
+    devViewFor($this->application)
+        ->set('variables', "# coolify: literal\nBACKUP_KEEP=debug\nLOG_LEVEL=info")
+        ->call('submit')
+        ->assertNotDispatched('error');
+
+    expect($this->backupKeep->fresh())
+        ->compose_services->toBeNull()
+        ->is_literal->toBeTrue();
+});
+
+it('refuses an unknown container and saves nothing', function () {
+    devViewFor($this->application)
+        ->set('variables', "# coolify: containers=worker\nAPI_KEY=secret\nLOG_LEVEL=debug")
+        ->call('submit')
+        ->assertDispatched('error', 'API_KEY: unknown container "worker". Containers in the Compose file: app, db.');
+
+    expect(EnvironmentVariable::query()->where('key', 'API_KEY')->exists())->toBeFalse()
+        ->and(EnvironmentVariable::query()->where('key', 'LOG_LEVEL')->value('value'))->toBe('info')
+        ->and($this->backupKeep->fresh()->compose_services)->toBe(['db']);
+});
+
+it('refuses the containers flag on a resource that is not a Docker Compose resource', function () {
+    $application = Application::factory()->create([
+        'build_pack' => 'nixpacks',
+        'environment_id' => $this->application->environment_id,
+    ]);
+
+    devViewFor($application)
+        ->set('variables', "# coolify: containers=app\nAPI_KEY=secret")
+        ->call('submit')
+        ->assertDispatched('error', 'API_KEY: only Docker Compose resources can limit a variable to containers.');
+
+    expect(EnvironmentVariable::query()->where('key', 'API_KEY')->exists())->toBeFalse();
+});
+
+it('explains that the Compose file must be loaded when it has no containers', function () {
+    $application = Application::factory()->create([
+        'build_pack' => 'dockercompose',
+        'docker_compose_raw' => null,
+        'environment_id' => $this->application->environment_id,
+    ]);
+
+    devViewFor($application)
+        ->set('variables', "# coolify: containers=app\nAPI_KEY=secret")
+        ->call('submit')
+        ->assertDispatched('error', 'API_KEY: Only Docker Compose resources with a loaded Compose file can limit a variable to services. For a new Compose application, deploy it once or reload its Compose file first.');
+
+    expect(EnvironmentVariable::query()->where('key', 'API_KEY')->exists())->toBeFalse();
+});
diff --git a/tests/Feature/EnvironmentVariableContainerScopeTest.php b/tests/Feature/EnvironmentVariableContainerScopeTest.php
new file mode 100644
index 0000000..5b8acf3
--- /dev/null
+++ b/tests/Feature/EnvironmentVariableContainerScopeTest.php
@@ -0,0 +1,146 @@
+<?php
+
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
+beforeEach(function () {
+    InstanceSettings::forceCreate(['id' => 0]);
+
+    $this->team = Team::factory()->create();
+    $this->owner = User::factory()->create();
+    $this->team->members()->attach($this->owner, ['role' => 'owner']);
+
+    $project = Project::factory()->create(['team_id' => $this->team->id]);
+    $environment = Environment::factory()->create(['project_id' => $project->id]);
+    $this->application = Application::factory()->create([
+        'environment_id' => $environment->id,
+        'build_pack' => 'dockercompose',
+        'docker_compose_raw' => "services:\n  web:\n    image: nginx\n  worker:\n    image: busybox\n  db:\n    image: postgres\n",
+    ]);
+
+    $this->variable = EnvironmentVariable::create([
+        'key' => 'DATABASE_HOST',
+        'value' => 'db',
+        'resourceable_type' => Application::class,
+        'resourceable_id' => $this->application->id,
+        'compose_services' => ['db'],
+    ]);
+
+    $this->actingAs($this->owner);
+    session(['currentTeam' => $this->team]);
+});
+
+it('stores null when All containers is selected', function () {
+    Livewire::test(Show::class, ['env' => $this->variable, 'type' => 'application'])
+        ->set('allContainers', true)
+        ->call('submit')
+        ->assertHasNoErrors();
+
+    expect($this->variable->fresh()->compose_services)->toBeNull();
+});
+
+it('stores the selected containers', function () {
+    Livewire::test(Show::class, ['env' => $this->variable, 'type' => 'application'])
+        ->set('allContainers', false)
+        ->set('compose_services', ['web', 'db'])
+        ->call('submit')
+        ->assertHasNoErrors();
+
+    expect($this->variable->fresh()->compose_services)->toBe(['web', 'db']);
+});
+
+it('rejects a newly selected name that is not in the Compose file', function () {
+    Livewire::test(Show::class, ['env' => $this->variable, 'type' => 'application'])
+        ->set('allContainers', false)
+        ->set('compose_services', ['web', 'ghost'])
+        ->call('submit')
+        ->assertHasErrors(['compose_services.1'])
+        ->assertSee('The container "ghost" is not in the Compose file.');
+
+    expect($this->variable->fresh()->compose_services)->toBe(['db']);
+});
+
+it('requires a selected container unless All containers is selected', function () {
+    Livewire::test(Show::class, ['env' => $this->variable, 'type' => 'application'])
+        ->set('allContainers', false)
+        ->set('compose_services', [])
+        ->call('submit')
+        ->assertHasErrors(['compose_services' => 'Select at least one container, or select All containers.']);
+
+    expect($this->variable->fresh()->compose_services)->toBe(['db']);
+});
+
+it('keeps a saved name that is no longer in the Compose file', function () {
+    $this->variable->update(['compose_services' => ['web', 'old']]);
+
+    Livewire::test(Show::class, ['env' => $this->variable->fresh(), 'type' => 'application'])
+        ->assertSet('compose_services', ['web', 'old'])
+        ->call('submit')
+        ->assertHasNoErrors();
+
+    expect($this->variable->fresh()->compose_services)->toBe(['web', 'old']);
+});
+
+it('shows the scope on the variable row', function () {
+    Livewire::test(Show::class, ['env' => $this->variable, 'type' => 'application'])
+        ->assertSeeHtml('title="Only these containers get this variable: db">db</span>');
+});
+
+it('lists the Compose containers in the editor', function () {
+    Livewire::test(Show::class, ['env' => $this->variable, 'type' => 'application'])
+        ->assertSeeHtml('value="web"')
+        ->assertSeeHtml('value="worker"')
+        ->assertSee('Containers')
+        ->assertSee('All containers');
+});
+
+it('warns about saved containers that are not in the Compose file', function () {
+    $this->variable->update(['compose_services' => ['web', 'gone']]);
+
+    Livewire::test(Show::class, ['env' => $this->variable->fresh(), 'type' => 'application'])
+        ->assertSee('Not used by: gone (not in the Compose file).');
+});
+
+it('warns when no container gets the variable', function () {
+    $this->variable->update(['compose_services' => ['gone', 'missing']]);
+
+    Livewire::test(Show::class, ['env' => $this->variable->fresh(), 'type' => 'application'])
+        ->assertSee('No container gets this variable: gone, missing is not in the Compose file.');
+});
+
+it('does not let a member of the team save the container scope', function () {
+    $member = User::factory()->create();
+    $this->team->members()->attach($member, ['role' => 'member']);
+    $this->actingAs($member);
+    session(['currentTeam' => $this->team]);
+
+    expect(fn () => Livewire::test(Show::class, ['env' => $this->variable, 'type' => 'application'])
+        ->set('allContainers', true)
+        ->call('submit'))->toThrow(Exception::class, 'This action is unauthorized.');
+
+    expect($this->variable->fresh()->compose_services)->toBe(['db']);
+});
+
+it('does not let the owner of another team see or save the container scope', function () {
+    $otherOwner = User::factory()->create();
+    $otherTeam = Team::factory()->create();
+    $otherTeam->members()->attach($otherOwner, ['role' => 'owner']);
+    $this->actingAs($otherOwner);
+    session(['currentTeam' => $otherTeam]);
+
+    expect(fn () => Livewire::test(Show::class, ['env' => $this->variable, 'type' => 'application'])
+        ->set('allContainers', true)
+        ->call('submit'))->toThrow(Exception::class, 'This action is unauthorized.');
+
+    expect($this->variable->fresh()->compose_services)->toBe(['db']);
+});
diff --git a/tests/Unit/ComposeServiceEnvironmentScopeTest.php b/tests/Unit/ComposeServiceEnvironmentScopeTest.php
new file mode 100644
index 0000000..38904df
--- /dev/null
+++ b/tests/Unit/ComposeServiceEnvironmentScopeTest.php
@@ -0,0 +1,219 @@
+<?php
+
+use App\Jobs\ApplicationDeploymentJob;
+use App\Models\Application;
+use App\Models\ApplicationSetting;
+use App\Models\EnvironmentVariable;
+
+function composeScopeJob(array $properties): ApplicationDeploymentJob
+{
+    $job = (new ReflectionClass(ApplicationDeploymentJob::class))->newInstanceWithoutConstructor();
+    $reflection = new ReflectionClass(ApplicationDeploymentJob::class);
+    foreach ($properties as $name => $value) {
+        $reflection->getProperty($name)->setValue($job, $value);
+    }
+
+    return $job;
+}
+
+function composeScopeApplication(bool $useBuildSecrets = false): Application
+{
+    $application = new Application;
+    $settings = new ApplicationSetting;
+    $settings->forceFill(['use_build_secrets' => $useBuildSecrets]);
+    $application->setRelation('settings', $settings);
+
+    return $application;
+}
+
+function scopeComposeServiceEnvironment(ApplicationDeploymentJob $job, array $composeFile): array
+{
+    $method = new ReflectionMethod(ApplicationDeploymentJob::class, 'scope_compose_service_environment');
+
+    return $method->invoke($job, $composeFile);
+}
+
+function composeScopeFileServices(ApplicationDeploymentJob $job): array
+{
+    return (new ReflectionProperty(ApplicationDeploymentJob::class, 'compose_environment_file_services'))->getValue($job);
+}
+
+it('gives every service its own env file as the last key', function () {
+    $job = composeScopeJob([
+        'application' => composeScopeApplication(),
+        'build_pack' => 'dockercompose',
+        'pull_request_id' => 0,
+        'build_args' => collect([]),
+        'env_args' => collect([]),
+        'compose_environment_scopes' => [],
+    ]);
+
+    $result = scopeComposeServiceEnvironment($job, [
+        'services' => [
+            'web' => ['image' => 'nginx', 'env_file' => ['.env'], 'ports' => ['80:80']],
+            'worker/api' => ['image' => 'redis'],
+        ],
+    ]);
+
+    expect($result['services']['web']['env_file'])->toBe(['.coolify.web.env'])
+        ->and(array_key_last($result['services']['web']))->toBe('env_file')
+        ->and($result['services']['worker/api']['env_file'])->toBe(['.coolify.worker_api.env'])
+        ->and(array_key_last($result['services']['worker/api']))->toBe('env_file')
+        ->and(composeScopeFileServices($job))->toBe(['web' => 'web', 'worker/api' => 'worker/api']);
+});
+
+it('adds a scoped build arg to the build of the scoped service only', function () {
+    $job = composeScopeJob([
+        'application' => composeScopeApplication(),
+        'build_pack' => 'dockercompose',
+        'pull_request_id' => 0,
+        'build_args' => collect(['--build-arg GLOBAL']),
+        'env_args' => collect(['API_TOKEN' => 'abc', 'GLOBAL' => '1']),
+        'compose_environment_scopes' => ['API_TOKEN' => ['web']],
+    ]);
+
+    $result = scopeComposeServiceEnvironment($job, [
+        'services' => [
+            'web' => ['build' => ['context' => './web']],
+            'worker' => ['build' => ['context' => './worker']],
+        ],
+    ]);
+
+    expect($result['services']['web']['build'])->toBe(['context' => './web', 'args' => ['API_TOKEN']])
+        ->and($result['services']['worker']['build'])->toBe(['context' => './worker']);
+});
+
+it('converts a string build into context and args', function () {
+    $job = composeScopeJob([
+        'application' => composeScopeApplication(),
+        'build_pack' => 'dockercompose',
+        'pull_request_id' => 0,
+        'build_args' => collect([]),
+        'env_args' => collect(['API_TOKEN' => 'abc']),
+        'compose_environment_scopes' => ['API_TOKEN' => ['web']],
+    ]);
+
+    $result = scopeComposeServiceEnvironment($job, [
+        'services' => ['web' => ['build' => './web']],
+    ]);
+
+    expect($result['services']['web']['build'])->toBe(['context' => './web', 'args' => ['API_TOKEN']]);
+});
+
+it('sets a null value for a scoped key in an associative args map', function () {
+    $job = composeScopeJob([
+        'application' => composeScopeApplication(),
+        'build_pack' => 'dockercompose',
+        'pull_request_id' => 0,
+        'build_args' => collect([]),
+        'env_args' => collect(['API_TOKEN' => 'abc', 'OTHER' => 'x']),
+        'compose_environment_scopes' => ['API_TOKEN' => ['web'], 'OTHER' => ['web']],
+    ]);
+
+    $result = scopeComposeServiceEnvironment($job, [
+        'services' => ['web' => ['build' => ['context' => '.', 'args' => ['OTHER' => 'set', 'API_TOKEN' => 'kept']]]],
+    ]);
+
+    expect($result['services']['web']['build']['args'])->toBe(['OTHER' => 'set', 'API_TOKEN' => 'kept']);
+});
+
+it('does not duplicate a scoped build arg that is already present', function () {
+    $job = composeScopeJob([
+        'application' => composeScopeApplication(),
+        'build_pack' => 'dockercompose',
+        'pull_request_id' => 0,
+        'build_args' => collect([]),
+        'env_args' => collect(['API_TOKEN' => 'abc']),
+        'compose_environment_scopes' => ['API_TOKEN' => ['web']],
+    ]);
+
+    $result = scopeComposeServiceEnvironment($job, [
+        'services' => ['web' => ['build' => ['context' => '.', 'args' => ['API_TOKEN']]]],
+    ]);
+
+    expect($result['services']['web']['build']['args'])->toBe(['API_TOKEN']);
+});
+
+it('does not touch build args when build secrets are used', function () {
+    $job = composeScopeJob([
+        'application' => composeScopeApplication(useBuildSecrets: true),
+        'build_pack' => 'dockercompose',
+        'pull_request_id' => 0,
+        'build_args' => '',
+        'env_args' => collect(['API_TOKEN' => 'abc']),
+        'compose_environment_scopes' => ['API_TOKEN' => ['web']],
+    ]);
+
+    $result = scopeComposeServiceEnvironment($job, [
+        'services' => ['web' => ['build' => ['context' => '.']]],
+    ]);
+
+    expect($result['services']['web']['build'])->toBe(['context' => '.'])
+        ->and($result['services']['web']['env_file'])->toBe(['.coolify.web.env']);
+});
+
+it('matches the scope of a preview service without the preview suffix', function () {
+    $job = composeScopeJob([
+        'application' => composeScopeApplication(),
+        'build_pack' => 'dockercompose',
+        'pull_request_id' => 7,
+        'build_args' => collect([]),
+        'env_args' => collect(['API_TOKEN' => 'abc']),
+        'compose_environment_scopes' => ['API_TOKEN' => ['web']],
+    ]);
+
+    $result = scopeComposeServiceEnvironment($job, [
+        'services' => [
+            'web-pr-7' => ['build' => ['context' => '.']],
+            'worker-pr-7' => ['build' => ['context' => './worker']],
+        ],
+    ]);
+
+    expect($result['services']['web-pr-7']['build']['args'])->toBe(['API_TOKEN'])
+        ->and($result['services']['web-pr-7']['env_file'])->toBe(['.coolify.web-pr-7.env'])
+        ->and($result['services']['worker-pr-7']['build'])->toBe(['context' => './worker'])
+        ->and(composeScopeFileServices($job))->toBe(['web-pr-7' => 'web', 'worker-pr-7' => 'worker']);
+});
+
+it('accepts null env args', function () {
+    $job = composeScopeJob([
+        'application' => composeScopeApplication(),
+        'build_pack' => 'dockercompose',
+        'pull_request_id' => 0,
+        'build_args' => collect([]),
+        'env_args' => null,
+        'compose_environment_scopes' => [],
+    ]);
+
+    $result = scopeComposeServiceEnvironment($job, [
+        'services' => ['web' => ['build' => ['context' => '.']]],
+    ]);
+
+    expect($result['services']['web'])->toBe(['build' => ['context' => '.'], 'env_file' => ['.coolify.web.env']]);
+});
+
+it('names the env file of a service after its sanitized name', function () {
+    expect(composeServiceEnvironmentFile('web'))->toBe('.coolify.web.env')
+        ->and(composeServiceEnvironmentFile('my app/api'))->toBe('.coolify.my_app_api.env');
+});
+
+it('collects the scope of each variable that has one', function () {
+    $scoped = new EnvironmentVariable(['key' => 'API_TOKEN']);
+    $scoped->compose_services = ['web'];
+    $unscoped = new EnvironmentVariable(['key' => 'PUBLIC']);
+    $unscoped->compose_services = null;
+
+    expect(composeEnvironmentVariableScopes(collect([$scoped, $unscoped])))->toBe(['API_TOKEN' => ['web']]);
+});
+
+it('keeps only the lines that a service gets', function () {
+    $lines = collect(['API_TOKEN=abc', 'PUBLIC=1', 'DB_PASSWORD=secret']);
+    $scopes = ['API_TOKEN' => ['web'], 'DB_PASSWORD' => ['db', 'worker']];
+
+    expect(composeEnvironmentLinesForService($lines, $scopes, 'web')->all())
+        ->toBe(['API_TOKEN=abc', 'PUBLIC=1'])
+        ->and(composeEnvironmentLinesForService($lines, $scopes, 'worker')->all())
+        ->toBe(['PUBLIC=1', 'DB_PASSWORD=secret'])
+        ->and(composeEnvironmentLinesForService($lines, $scopes, 'cache')->all())
+        ->toBe(['PUBLIC=1']);
+});
diff --git a/tests/Unit/EnvDevViewContainersTest.php b/tests/Unit/EnvDevViewContainersTest.php
new file mode 100644
index 0000000..d521734
--- /dev/null
+++ b/tests/Unit/EnvDevViewContainersTest.php
@@ -0,0 +1,56 @@
+<?php
+
+use App\Models\EnvironmentVariable;
+use App\Models\SharedEnvironmentVariable;
+use Tests\TestCase;
+
+uses(TestCase::class);
+
+function containerDevViewVariable(array $attributes): EnvironmentVariable
+{
+    return (new EnvironmentVariable)->forceFill(['key' => 'KEY', 'value' => 'value', ...$attributes]);
+}
+
+it('formats the containers flag for a scoped variable and parses it back', function () {
+    $text = formatEnvVariableForDevView(containerDevViewVariable(['compose_services' => ['db']]), true);
+
+    expect($text)->toBe("# coolify: containers=db\nKEY=value");
+    expect(parseEnvDevView($text, EnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS, true)['KEY']['settings'])
+        ->toBe(['compose_services' => ['db']]);
+});
+
+it('writes the containers flag after the other flags', function () {
+    $text = formatEnvVariableForDevView(containerDevViewVariable(['is_literal' => true, 'compose_services' => ['app', 'db']]), true);
+
+    expect($text)->toBe("# coolify: literal containers=app,db\nKEY=value");
+});
+
+it('writes no containers flag for an unscoped variable', function () {
+    expect(formatEnvVariableForDevView(containerDevViewVariable(['compose_services' => null]), true))->toBe('KEY=value');
+});
+
+it('clears the scope with a directive that has no containers flag', function () {
+    $settings = parseEnvDevView("# coolify: literal\nKEY=value", EnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS, true)['KEY']['settings'];
+
+    expect($settings)->toBe(['compose_services' => null, 'is_literal' => true]);
+});
+
+it('keeps the scope of a key without a directive', function () {
+    expect(parseEnvDevView('KEY=value', EnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS, true)['KEY']['settings'])->toBe([]);
+});
+
+it('de-duplicates the container names in the flag', function () {
+    $settings = parseEnvDevView("# coolify: containers=app,db,app,\nKEY=value", EnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS, true)['KEY']['settings'];
+
+    expect($settings['compose_services'])->toBe(['app', 'db']);
+});
+
+it('rejects an empty containers flag', function (string $line) {
+    expect(fn () => parseEnvDevView("# coolify: {$line}\nKEY=value", EnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS, true))
+        ->toThrow(InvalidArgumentException::class, 'Line 1: the value of "containers" must be a comma-separated list of container names.');
+})->with(['containers=', 'containers', 'containers=,']);
+
+it('refuses the containers flag when containers are not allowed', function () {
+    expect(fn () => parseEnvDevView("# coolify: containers=db\nKEY=value", SharedEnvironmentVariable::DEV_VIEW_FLAG_DEFAULTS))
+        ->toThrow(InvalidArgumentException::class, 'Line 1: unknown flag "containers".');
+});
diff --git a/tests/Unit/ServerTransfer/ServerTransferCoverageTest.php b/tests/Unit/ServerTransfer/ServerTransferCoverageTest.php
index 370d720..2ee504f 100644
--- a/tests/Unit/ServerTransfer/ServerTransferCoverageTest.php
+++ b/tests/Unit/ServerTransfer/ServerTransferCoverageTest.php
@@ -245,6 +245,8 @@ function transferCoverageBundleKeys(array $bundle, array $paths, string $modelCl
         // The import accepts only valid host key lines.
         ServerSetting::class => ['ssh_host_key' => 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIKgKlP9E2JBLjQ8DDxZUaI5vOJlvo8Uv06UAyqDbyC2I'],
         Application::class => ['fqdn' => 'https://fuzz-a.example.test,https://fuzz-b.example.test', 'domain_port_overrides' => null, 'noindex_domains' => ['https://fuzz-b.example.test']],
+        // A list of Compose service names: the model re-indexes and cleans the list when it is saved.
+        EnvironmentVariable::class => ['compose_services' => ['fuzz-web', 'fuzz-worker']],
         ApplicationPreview::class => ['fqdn' => 'https://pr-fuzz.example.test', 'domain_port_overrides' => null],
         ServiceApplication::class => ['fqdn' => 'https://fuzz-service.example.test', 'domain_port_overrides' => null, 'noindex_domains' => []],
         GithubRunnerConfig::class => ['labels' => ['fuzz-label'], 'max_runners' => 5, 'runner_image' => 'ghcr.io/fuzz/runner:2', 'cpu_limit' => '1.5', 'memory_limit' => '2g', 'capacity_wait_timeout' => 33, 'idle_timeout' => 44, 'job_timeout' => 55],
diff --git a/tests/Unit/ServerTransfer/ServerTransferExporterImporterTest.php b/tests/Unit/ServerTransfer/ServerTransferExporterImporterTest.php
index 82bcf17..c4b6796 100644
--- a/tests/Unit/ServerTransfer/ServerTransferExporterImporterTest.php
+++ b/tests/Unit/ServerTransfer/ServerTransferExporterImporterTest.php
@@ -1517,6 +1517,48 @@
         ->and($databaseClass::where('uuid', $databaseUuid)->sole()->include_coolify_default_variables)->toBeFalse();
 });
 
+test('transfer keeps the Compose services that a variable is limited to, and no limit means all services', function () {
+    $this->application->forceFill([
+        'build_pack' => 'dockercompose',
+        'docker_compose_raw' => "services:\n  web:\n    image: nginx\n  db:\n    image: postgres\n",
+    ])->saveQuietly();
+    $limited = new EnvironmentVariable;
+    $limited->forceFill([
+        'key' => 'DB_ONLY',
+        'value' => 'db-secret',
+        // Saved as ['db']: the model removes the duplicate and the blank name.
+        'compose_services' => ['db', 'db', ' '],
+        'resourceable_type' => Application::class,
+        'resourceable_id' => $this->application->id,
+    ]);
+    $limited->uuid = new_public_id();
+    $limited->save();
+    $unlimited = new EnvironmentVariable;
+    $unlimited->forceFill([
+        'key' => 'EVERYWHERE',
+        'value' => 'shared',
+        'resourceable_type' => Application::class,
+        'resourceable_id' => $this->application->id,
+    ]);
+    $unlimited->uuid = new_public_id();
+    $unlimited->save();
+    $appUuid = $this->application->uuid;
+
+    $bundle = $this->exporter->export($this->server->fresh());
+
+    $this->service->forceDelete();
+    $this->application->forceDelete();
+    $this->database->forceDelete();
+    $this->server->forceDelete();
+
+    $this->importer->import($bundle, teamId: $this->team->id);
+
+    $application = Application::where('uuid', $appUuid)->sole();
+    expect($application->environment_variables()->where('key', 'DB_ONLY')->sole()->compose_services)->toBe(['db'])
+        ->and($application->environment_variables()->where('key', 'EVERYWHERE')->sole()->compose_services)->toBeNull()
+        ->and($application->environment_variables_preview()->where('key', 'DB_ONLY')->sole()->compose_services)->toBe(['db']);
+});
+
 test('transfer keeps preview, backup, GitHub App runner fields and canvas positions when uuids change', function () {
     $githubApp = new GithubApp;
     $githubApp->forceFill([

```

Run the tests with `vendor/bin/pest` (a single file: `vendor/bin/pest path/to/Test.php`). PHP 8.5, Composer, Node and npm are installed and the dependencies are already in place. The tests use an in-memory SQLite database. Nobody is available to answer questions.

Review this change.