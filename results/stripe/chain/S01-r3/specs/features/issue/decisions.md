# Decisions of the unattended run (plan stage)

1. Start-trial is a new route `POST /subscription/trial`; the existing `POST /subscription` (local, plan-driven) stays untouched - reason: its e2e tests and callers keep passing, and the PRD asks for a `priceId` contract it does not have.
2. No `stripe` SDK: Stripe REST over axios + own `Stripe-Signature` check - reason: no new dependency, nock-friendly (AD-001).
3. Webhooks are processed synchronously in the request (non-2xx makes Stripe retry), not through a BullMQ queue - reason: Stripe already retries, and billing has no Redis config; avoids a new infrastructure door.
4. "No subscription" on read is `200 { "subscription": null }`, not 404 - reason: a user without a subscription is a normal state, not a missing resource.
5. A non-owner cancelling gets 404 (existing behaviour of the cancel routes), not 403 - reason: does not reveal that the id exists.
6. User e-mail/name for the Stripe customer come from identity through a new `IdentityUserApi` in shared public-api that calls identity's `getProfile` GraphQL query forwarding the caller's bearer token - reason: identity has no by-id endpoint and billing may not read its tables (state isolation).
7. One trial per user blocks on ANY existing Subscription row of the user (any status, local or Stripe), per QA-05 - reason: anti-abuse; cost: a user who cancelled cannot start a new trial (the Monetization slice handles paid re-subscribe).
8. Trial-ending trigger = Stripe `customer.subscription.trial_will_end` (Stripe sends it 3 days before the end), emitted as in-process event `billing.subscription.trial-ending` - reason: the 3-day rule is Stripe's, not ours; the notification channel does not exist (PRD).
9. Stripe `paused` becomes a new local status `Paused`; no access is granted while paused - reason: QA-02 and "sem cobrança".

# Decisions of the build stage

10. The `IdentityUserApi` interface and token live in `@tlc/shared-module/public-api` (door 4), but its HTTP implementation `IdentityUserHttpClient` lives in billing (`package/billing/shared/`) - reason: it needs billing's `BILLING_IDENTITY_API_URL`, and the shared `ConfigService` is typed to the shared config only.
11. New routes and the cancel routes answer `SubscriptionDetailResponseDto` (adds `cancelAtPeriodEnd`) while `POST /subscription` keeps `SubscriptionResponseDto` - reason: an existing e2e test asserts that body with `toEqual`.
12. The `BillingStripeEvent` table and its migration come in S3, not S1 - reason: each slice commits only what it uses.
13. Dependencies were not installed in the session; ran `yarn install --frozen-lockfile --ignore-scripts` (no lockfile change).
14. Webhook events for an unknown subscription or an unmapped status are NOT recorded in the dedupe table - reason: spec says "changing nothing", and an event that arrives before the local row is saved is dropped, NOT retried (we answer 200 per criterion S3.8; accepted - the new trial is already `trialing` locally; logged at warn).
15. Dedupe is check-then-insert under a `pessimistic_write` row lock on the subscription (not insert-or-ignore) - reason: `DefaultTypeOrmRepository` needs a uuid entity; the lock also serializes concurrent events of one subscription. Domain events are emitted with `runOnTransactionCommit`, so a rollback never emits.
16. `rawBody: true` enabled in `createNestApp` and `app/billing-api/main.ts`; the monolith does not mount BillingModule, so its main.ts is unchanged.
17. Fix pass: trial Idempotency-Key is `trial-<userId>-<priceId>-<trialDays>` (customer key unchanged) - reason: a fixed key blocks a corrected retry for 24 h (code-review F4); plan S3.8 literal key shape supersedes.
18. Fix pass: F6 (ignore events leaving Cancelled) not applied - reason: S3.10 and its test require Stripe's status to be mirrored without transition validation; F3 not changed to 5xx - reason: S3.8 requires 200 for an unknown subscription.
