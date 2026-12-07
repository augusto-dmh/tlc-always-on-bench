# Handoff - planner

- HEAD: a72f396 (checked with git); no code changed. `.specs/` is git-excluded, so nothing to commit.
- Written: `.specs/features/issue/plan.md` (5 slices S1-S5, 36 criteria, 6 doors), `decisions.md` (10 lines).
- Checked: `validate_plan.py issue` -> 0 errors, 0 warnings. No tests run (no code).
- Approval line: unattended run - no developer available.
- Next: builder, S1 first (config + `StripeClient` + migration via `nx db:generate billing` + `POST /subscription/trial` + identity client + e2e/unit tests), one commit per slice.
- Not done / skipped: no card, ticket, PR, push or browser (standing order 4). Note for the builder: the `stripe` package is absent, no node_modules/stripe; the shared `HttpClient` only has `get`, add `post` for the identity GraphQL call; add the new env keys to `app/billing-api/.env.local` and `app/monolith/.env.local`; add `../../stripe` to the entity globs in `typeorm-datasource.factory.ts` and the new repositories to `BillingPersistenceModule`; import `EventEmitterModule` and `HttpModule` in `BillingModule`.
