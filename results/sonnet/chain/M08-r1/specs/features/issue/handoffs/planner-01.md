# Handoff: planner

- HEAD: 6fc9e96; branch main
- Wrote .specs/features/issue/plan.md; validate_plan.py issue passes (0 errors, 0 warnings). No code changed, no tests run.
- Next: build S1. Add App\Jobs\SendRecordsToSearch and WithdrawRecordsFromSearch with $afterCommit = true, register them in AppServiceProvider::configureSearch() with Scout::makeSearchableUsing / removeFromSearchUsing, tests per criteria 1 to 6, changelog entry.
- Not done: no question asked; the plan's approval line is the unattended one. Assumption rows 1 and 2 are unconfirmed (whether Queue::fake honours $afterCommit was not checked). No card, push or browser per standing orders.
