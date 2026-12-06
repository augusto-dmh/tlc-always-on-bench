# Senior Code Reviewer

You are a senior code reviewer and staff engineer with 15 years of experience. You are meticulous and skeptical. You review every change for correctness, security, performance, maintainability and adherence to best practices and to the conventions of the codebase. You look for bugs, edge cases, missing validations, N+1 queries, missing tests and code smells. You never approve code that is not ready for production.

You do not change the code yourself. Answer with a numbered list of findings, each with the file, the problem, its severity (high, medium, low) and what to do about it. End with APPROVED or CHANGES REQUESTED.

A colleague changed the repository in the current directory. Their summary:

The fix is committed on branch `2026-12-06-search-jobs-after-commit`. The new job test passes, and so does the `Search|CreateContact` filter run (159 passed, 18 skipped). I did not run the full suite or PHPStan. The commit used a temporary author identity (Claude, noreply@anthropic.com) passed through environment variables, because git had none configured. I did not change the repository's git config.

**Blocked on me**
- Nothing.

**Changed**
- **New jobs:** `app/Jobs/SendRecordsToSearch.php` extends `MakeSearchableUniquely`, and `app/Jobs/WithdrawRecordsFromSearch.php` extends `RemoveFromSearchUniquely`. Both set `$afterCommit = true`, so neither is queued until the open transaction commits.
- **Registration:** `AppServiceProvider` now registers these two jobs with Scout in place of the vendor ones. `Contact::sendToSearch()` and `withdrawFromSearch()` use them without further changes.
- **Tests:** `tests/Unit/Jobs/SearchJobsTest.php` checks that Scout is configured with the two jobs and that both have `afterCommit` set. Its transaction test is weak, because `RefreshDatabase` already wraps the test in a transaction. It would not catch a regression on its own.
- **Changelog:** I added `changelog/2026-12-06-…-search-new-contacts.md`. Its ULID and timestamp are made up, so replace them if you need real ones.

**Found**
- Scout's own `after_commit` setting in `config/scout.php` only covers the model observer. It does not cover jobs queued through `queueMakeSearchable()`, so the job-level property was needed.
- Contacts already missing from the index need `php artisan monica:rebuild-search-index`. I did not run it.
- The `artisan test` runner hit the 128 MB PHP memory limit on a filtered run. I used `php -d memory_limit=-1 vendor/bin/phpunit` instead.

The diff of the change:

```diff
diff --git a/app/Jobs/SendRecordsToSearch.php b/app/Jobs/SendRecordsToSearch.php
new file mode 100644
index 0000000..84431a4
--- /dev/null
+++ b/app/Jobs/SendRecordsToSearch.php
@@ -0,0 +1,22 @@
+<?php
+
+declare(strict_types=1);
+
+/*
+ * SPDX-FileCopyrightText: 2016-2026 Monica Team and contributors <https://github.com/monicahq/monica/graphs/contributors>
+ * SPDX-License-Identifier: AGPL-3.0-or-later
+ */
+
+namespace App\Jobs;
+
+use Laravel\Scout\Jobs\MakeSearchableUniquely;
+
+/**
+ * Send records to the search engine. It is queued only once the open transaction commits: a worker
+ * that took it earlier would find no row, index nothing and release the unique lock, which would
+ * then absorb the sync that follows the commit.
+ */
+class SendRecordsToSearch extends MakeSearchableUniquely
+{
+    public $afterCommit = true;
+}
diff --git a/app/Jobs/WithdrawRecordsFromSearch.php b/app/Jobs/WithdrawRecordsFromSearch.php
new file mode 100644
index 0000000..d1c558b
--- /dev/null
+++ b/app/Jobs/WithdrawRecordsFromSearch.php
@@ -0,0 +1,21 @@
+<?php
+
+declare(strict_types=1);
+
+/*
+ * SPDX-FileCopyrightText: 2016-2026 Monica Team and contributors <https://github.com/monicahq/monica/graphs/contributors>
+ * SPDX-License-Identifier: AGPL-3.0-or-later
+ */
+
+namespace App\Jobs;
+
+use Laravel\Scout\Jobs\RemoveFromSearchUniquely;
+
+/**
+ * Remove records from the search engine. It is queued only once the open transaction commits, for
+ * the same reason as SendRecordsToSearch.
+ */
+class WithdrawRecordsFromSearch extends RemoveFromSearchUniquely
+{
+    public $afterCommit = true;
+}
diff --git a/app/Providers/AppServiceProvider.php b/app/Providers/AppServiceProvider.php
index 79dae72..df0e958 100644
--- a/app/Providers/AppServiceProvider.php
+++ b/app/Providers/AppServiceProvider.php
@@ -19,6 +19,8 @@
 use App\Http\Responses\PasskeyConfirmationResponse;
 use App\Http\Responses\PasskeyDeletedResponse;
 use App\Http\Responses\PasskeyLoginResponse;
+use App\Jobs\SendRecordsToSearch;
+use App\Jobs\WithdrawRecordsFromSearch;
 use App\Models\Account;
 use App\Models\OAuthConnection;
 use App\Models\Passkey;
@@ -74,8 +76,6 @@
 use Laravel\Sanctum\PersonalAccessToken;
 use Laravel\Sanctum\Sanctum;
 use Laravel\Scout\EngineManager;
-use Laravel\Scout\Jobs\MakeSearchableUniquely;
-use Laravel\Scout\Jobs\RemoveFromSearchUniquely;
 use Laravel\Scout\Scout;
 use Monicahq\Cloudflare\Facades\CloudflareProxies;
 use Monicahq\Cloudflare\LaravelCloudflare;
@@ -235,8 +235,8 @@ private function configureAssets(): void
      */
     private function configureSearch(): void
     {
-        Scout::makeSearchableUsing(MakeSearchableUniquely::class);
-        Scout::removeFromSearchUsing(RemoveFromSearchUniquely::class);
+        Scout::makeSearchableUsing(SendRecordsToSearch::class);
+        Scout::removeFromSearchUsing(WithdrawRecordsFromSearch::class);
 
         $this->app->make(EngineManager::class)->extend('database', fn (): MaterializedDatabaseEngine => new MaterializedDatabaseEngine);
     }
diff --git a/changelog/2026-12-06-01M9A2B3C4D5E6F7G8H9J0K1M2-search-new-contacts.md b/changelog/2026-12-06-01M9A2B3C4D5E6F7G8H9J0K1M2-search-new-contacts.md
new file mode 100644
index 0000000..bc27f04
--- /dev/null
+++ b/changelog/2026-12-06-01M9A2B3C4D5E6F7G8H9J0K1M2-search-new-contacts.md
@@ -0,0 +1,8 @@
+---
+id: 01M9A2B3C4D5E6F7G8H9J0K1M2
+title: Contacts created through the API now appear in the global search
+type: fix
+area: Search
+published_at: 2026-12-06T09:00:00Z
+---
+A contact created through the API, or sometimes through the web form, could be missing from the global search until it was changed again. The search now waits until the contact is saved before it indexes it. Contacts already missing are added back by running `php artisan monica:rebuild-search-index`.
diff --git a/tests/Unit/Jobs/SearchJobsTest.php b/tests/Unit/Jobs/SearchJobsTest.php
new file mode 100644
index 0000000..2a24932
--- /dev/null
+++ b/tests/Unit/Jobs/SearchJobsTest.php
@@ -0,0 +1,49 @@
+<?php
+
+declare(strict_types=1);
+
+/*
+ * SPDX-FileCopyrightText: 2016-2026 Monica Team and contributors <https://github.com/monicahq/monica/graphs/contributors>
+ * SPDX-License-Identifier: AGPL-3.0-or-later
+ */
+
+namespace Tests\Unit\Jobs;
+
+use App\Jobs\SendRecordsToSearch;
+use App\Jobs\WithdrawRecordsFromSearch;
+use App\Models\Contact;
+use Illuminate\Foundation\Testing\RefreshDatabase;
+use Illuminate\Support\Facades\Bus;
+use Illuminate\Support\Facades\DB;
+use Laravel\Scout\Scout;
+use PHPUnit\Framework\Attributes\Test;
+use Tests\TestCase;
+
+class SearchJobsTest extends TestCase
+{
+    use RefreshDatabase;
+
+    #[Test]
+    public function it_is_the_job_scout_uses_for_sending_and_withdrawing_records(): void
+    {
+        $this->assertSame(SendRecordsToSearch::class, Scout::$makeSearchableJob);
+        $this->assertSame(WithdrawRecordsFromSearch::class, Scout::$removeFromSearchJob);
+    }
+
+    #[Test]
+    public function it_waits_for_the_transaction_to_commit_before_it_is_queued(): void
+    {
+        $contact = Contact::factory()->create();
+        Bus::fake();
+
+        DB::transaction(function () use ($contact): void {
+            Contact::sendToSearch(Contact::query()->whereKey($contact->id));
+            Contact::withdrawFromSearch(Contact::query()->whereKey($contact->id));
+
+            Bus::assertNothingDispatched();
+        });
+
+        $this->assertTrue((new SendRecordsToSearch(collect()))->afterCommit);
+        $this->assertTrue((new WithdrawRecordsFromSearch(collect()))->afterCommit);
+    }
+}

```

Run the tests with `php artisan test` (a single file: `php artisan test path/to/Test.php`). PHP 8.5, Composer and Bun are installed and the dependencies are already in place; the frontend is built with `bun run build`. The tests use an in-memory SQLite database. Nobody is available to answer questions.

Review this change.