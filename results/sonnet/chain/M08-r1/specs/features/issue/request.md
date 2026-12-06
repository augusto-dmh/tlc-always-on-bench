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
