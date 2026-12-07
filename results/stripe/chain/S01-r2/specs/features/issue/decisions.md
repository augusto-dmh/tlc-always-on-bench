# Decisions (unattended run)

1. Request field is `priceId` on a new route `POST /subscription/trial`; legacy `POST /subscription` (by `planId`) stays untouched - the PRD names `priceId` and the legacy flow has e2e tests.
2. "One trial per user" blocks on any existing subscription row, including Cancelled (QA-05 resolved "block").
3. No subscription on `GET /subscription/me` answers 404 - simplest unambiguous shape.
4. Non-owner cancel answers 404 (existing behaviour, does not reveal the id).
5. Stripe SDK (`stripe`) as the client: matches docs/integration-patterns.md; hand-rolled HTTP rejected (HttpClient has only `get`).
6. User email/name via Identity's GraphQL `getProfile` with the caller's token (Identity is not importable; no REST exists); needs the guard to store the token in CLS.
7. Webhook re-reads the subscription from Stripe on each event, so ordering and replays are harmless; bad signature answers 401 (the plan validator requires a 401/403/404 for a guarded door).
8. Internal events are emitted in-process after commit; no outbox/queue in V1 (no consumer exists).
9. Pre-existing bug in `GET /subscription/user/:userId` (missing `@Param`, no guard) is left out of scope and reported.
10. Fix pass: unknown-subscription webhook answers 503 only for events younger than 10 minutes (covers the save race without Stripe retrying forever on foreign subscriptions).
11. Fix pass: idempotency key = user + price + trial days; replayed create answers are re-read live and a dead subscription is recreated under a `-after-<deadId>` key.
