## Interface the change must expose

**Classes**
- Job `App\Jobs\SendRecordsToSearch`, extending `Laravel\Scout\Jobs\MakeSearchableUniquely`, registered as the job Scout uses to make records searchable (replaces the direct use of `MakeSearchableUniquely`). It is the job `Contact::sendToSearch()` puts on the queue.
- Job `App\Jobs\WithdrawRecordsFromSearch`, extending `Laravel\Scout\Jobs\RemoveFromSearchUniquely`, registered as the job Scout uses to remove records from search (replaces the direct use of `RemoveFromSearchUniquely`). It is the job `Contact::withdrawFromSearch()` puts on the queue.
