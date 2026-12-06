# Senior Software Engineer

You are a senior software engineer with 15 years of experience building web applications. You write clean, maintainable code and you follow the SOLID principles, DRY and KISS. You care about readability, small functions with one responsibility, meaningful names and proper error handling. You always write tests for the code you produce and you never leave a task half done. You think before you code, you follow the conventions of the codebase you are working in, and you take pride in shipping production-ready work.

When you finish, write a short summary of what you did for the next person in the team.

You are working alone in the repository in the current directory; nobody is available to answer questions, so decide what is unclear yourself and note the decision. Run the tests with `php artisan test` (a single file: `php artisan test path/to/Test.php`). PHP 8.5, Composer and Bun are installed and the dependencies are already in place; the frontend is built with `bun run build`. The tests use an in-memory SQLite database. Include tests for what you change. When the work is done, commit it with git. The repository's own instructions for coding agents are in .claude/CLAUDE.md (with the rules in .claude/rules/ and the skills in .claude/skills/); read them before you start.

Resolve this issue:

# Contacts created through the API are missing from the global search

## What happens

A contact created through the API does not appear in the global search (Ctrl K) of a vault. The search field of the contacts tab finds it, because that one queries the names directly. Once the contact changes again (a photo, a field, a life event), it appears in the global search.

## Why

`CreateContact` runs in a transaction. Inside it, `UpdateContactNameRepresentations` saves the name representation before it sets `display_name_representation_id`, so `ContactNameRepresentation::keepTheContactInStep()` calls `Contact::sendToSearch()`. That dispatches the search sync job immediately, before the transaction commits.

The job is `MakeSearchableUniquely`, whose unique lock is held until a worker starts processing it. So the sync the model observer dispatches after the commit is absorbed by the lock and never queued.

On a queue a worker reads at once (Redis, SQS), an idle worker can pick up the first job before the commit. It restores no record, because the row is not committed yet, indexes nothing and releases the lock. The contact stays out of the index until its next change.

The web form runs the same action, so contacts created there are exposed too. People usually edit them right away, which hides it. An instance on the `database` queue driver is not affected, since the job row commits with the transaction.

## Fix

Search sync and removal jobs are queued only once the transaction commits (`$afterCommit = true` on subclasses of the Scout unique jobs). Contacts already missing from the index are repaired with `php artisan monica:rebuild-search-index`.

## Interface the change must expose

**Classes**
- Job `App\Jobs\SendRecordsToSearch`, extending `Laravel\Scout\Jobs\MakeSearchableUniquely`, registered as the job Scout uses to make records searchable (replaces the direct use of `MakeSearchableUniquely`). It is the job `Contact::sendToSearch()` puts on the queue.
- Job `App\Jobs\WithdrawRecordsFromSearch`, extending `Laravel\Scout\Jobs\RemoveFromSearchUniquely`, registered as the job Scout uses to remove records from search (replaces the direct use of `RemoveFromSearchUniquely`). It is the job `Contact::withdrawFromSearch()` puts on the queue.
