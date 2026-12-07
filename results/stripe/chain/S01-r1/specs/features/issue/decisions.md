# Decisions of the unattended run

1. Stripe is reached over plain HTTP (`@nestjs/axios`) with form bodies, idempotency keys and a hand-checked webhook signature, not the `stripe` npm package: it is not installed and nock mocks plain HTTP directly.
2. User email and name come from identity's `getProfile` GraphQL query using the caller's bearer token: billing has no user table and identity needs no change.
3. A user with no subscription gets `404` on `GET /subscription/me`: simplest clear answer.
4. A duplicate trial answers `409` with the existing `subscriptionId`; the rule covers any subscription of the user in any status (QA-05).
5. Webhook sync sets the status straight from Stripe, bypassing the state machine, because Stripe is the source of truth; user-driven cancels still go through the machine.
6. An event for a subscription not saved yet answers `409` so Stripe retries.
7. A bad or missing webhook signature answers `401`.
8. `SubscriptionResponseDto` gains `cancelAtPeriodEnd`; existing e2e body assertions are updated with it.
9. `rawBody: true` is enabled in the billing-api and monolith bootstraps and in the shared `createNestApp` test helper.
10. Legacy `POST /subscription`, the mock payment gateway and the broken `GET /subscription/user/:userId` are left untouched.
11. The monolith does not import `BillingModule` (only `billing-api` does), so the monolith bootstrap and `.env.local` are not changed; `rawBody` and the Stripe keys go to `billing-api`, the root `.env.local` (tests) and the `createNestApp` helper only.

12. Fix pass: finding F2 / review 3 (idempotency keys) is left as is: keying the trial on the user only would change the retry contract of criterion 5, a product choice; recommended follow-up is to look up the customer's Stripe subscriptions before creating.
