# Project state

## Decisions

| ID | Decision | Rationale | Status | Date |
| --- | --- | --- | --- | --- |
| AD-001 | Stripe is called over its REST API through a billing-owned client (axios, form-encoded), with no `stripe` SDK dependency | the SDK is not in `yarn.lock`, no real key exists in the unattended run, and nock mocks plain HTTP; the client stays the only place that knows Stripe URLs | active | 2026-12-07 |
| AD-002 | Stripe is the source of truth for subscription status; webhooks overwrite local status without going through the state machine, and a stale event (older than the last one applied) is ignored | PRD "Stripe como fonte da verdade"; Stripe retries make order and duplicates routine | active | 2026-12-07 |
| AD-003 | Stripe webhook deliveries are deduplicated by Stripe event id, in the same transaction as the state change | a replay must not emit a second domain event | active | 2026-12-07 |
