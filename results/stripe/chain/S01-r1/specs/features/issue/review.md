# Review - Stripe trial lifecycle

Reviewer: verifier (fresh reader). Base a72f396, HEAD 727cfae, tree clean before and after (I changed no code and made no commit).

## Verdict

**Pass, with two minor findings and some nits.** All 36 criteria are implemented, and the five commits match the slices S1-S5. I found no criterion that is unmet.

Checked by command:
- `yarn db:migrate:all`, then `npx nx test:e2e billing`: 10 suites, 80 tests pass. Nx read this from its cache, so the result was not recomputed in this session.
- `npx nx test:unit billing`: pass, also from cache.
- `npx nx lint:check billing`: 0 errors, 2 warnings.
- I did not run `build`, identity, or the other packages.
- I tried to check the tests by mutating the code in a throwaway copy of the repo. The copy's jest could not load the `pg` driver (`DriverPackageNotInstalledError`, although `pg` loads in plain node), so no mutation ran. The test-strength verdicts below come from reading each test against the code, not from a failing run.

## Request and plan against the code

- **Start a trial (P0).** `SubscriptionTrialService` and `POST /subscription/trial`.
  - A plan is resolved by `stripePriceId`. `trialDays` is validated 1-30 and an integer, and defaults to 14.
  - The Stripe body carries `payment_method_collection=if_required` and `trial_settings[end_behavior][missing_payment_method]=pause`.
  - The duplicate check covers any subscription of the user, in any status.
  - Customer and subscription are created with idempotency keys, and the local row is saved last, so a failure leaves nothing behind.
  - A unique-violation on save is turned into 409. The partial unique index on `userId` exists in the entity and the migration.
- **See the status (P0).** `GET /subscription/me` returns 404 with `No subscription found`. `Paused` is not in the access-granted statuses.
- **Webhook sync (P0).**
  - The signature is HMAC-SHA256 over `t.rawBody`, with a 300 s tolerance and `timingSafeEqual`.
  - Event id and status update share one `@Transactional`. A stale event is ignored. An unknown subscription answers 409. The status map matches criterion 17.
  - Events are emitted after commit.
- **Cancel (P0).** Stripe is called first, then the local row is changed. A Stripe failure gives 502 and an unchanged row. Legacy rows with no Stripe ids behave as before.
- **Trial ending (P1).** `customer.subscription.trial_will_end` emits `billing.subscription.trial-ending` once per event id.
- **Migrations.** There are 3 and they look generated (typeorm naming and `down` methods). The enum conversion is additive.
- **Deviation 11.** The monolith bootstrap and `.env.local` are untouched because the monolith does not import `BillingModule` (`grep` in `app/` finds it only in `billing-api`). The plan asked for `rawBody` there, so this is a real departure, but it is logged and correct.

## Do the tests fail if the rule is wrong?

By reading, with no mutation run:

| Rule | Test | Would it fail if the rule were wrong? |
| --- | --- | --- |
| Criteria 1, 2 (Stripe body, default 14) | `subscription-trial` 126, 170 | Yes. It asserts the form fields, including the nested `end_behavior` and the idempotency-key header. |
| Criterion 3 (trialDays bounds) | `subscription-trial` 196-208, table | Yes. Covers 0, 31, 7.5 and `'7'`, and asserts identity was not called. |
| Criterion 5 (any subscription is 409) | 225, 243 | Yes. Covers a cancelled trial of another plan and a legacy row. |
| Criteria 8, 10 (502 and retry, concurrency) | 257, 307 | Yes. The retry matches the same idempotency header. The concurrency test needs exactly one 201 and one 409 and one row, so it fails without the unique index or the 409 mapping. |
| Criteria 9, 4, 29 (no Stripe call) | various | Yes. `nock.disableNetConnect` makes any unexpected Stripe call fail the test. |
| Criterion 16 (signature) | spec 21-48 and e2e 118-160 | Yes. Covers 299 s and 301 s, an altered byte, another secret, and a malformed or missing header. |
| Criterion 17 (status map) | `it.each` over all 7 statuses | Yes. |
| Criteria 20, 21, 22, 23 | 237, 257, 278, 227 | Yes. The stale test applies t=200 then t=100 and expects the t=200 status. |
| Criterion 24 (rollback and redelivery) | 288 | Yes. It fails `save` once, then checks no event row and no status change, then a redelivery applies. |
| Criteria 25, 33, 34, 36 (events) | 314-390 | Yes. |
| Criteria 26-28, 31, 32 | cancel spec 100-250 | Yes. The 502 case is an `it.each` over both routes. |
| Criterion 30 | cancel spec 205 | Yes. It checks `canceledAt` is kept and no second event is emitted. |

I found no rule whose test would still pass with the rule wrong.

## Findings

1. **Minor, correctness: a late `updated` event can undo a local cancel.**
   - `stripe-webhook.service.ts:96-99` skips a stale event only when `lastStripeEventAt` is set.
   - `SubscriptionService.cancelSubscription` does not set `lastStripeEventAt`, so after a local cancel the guard is off.
   - An `updated` event created before the cancel, and delivered after it, would move `Cancelled` back to `Trialing` or `Active`. The webhook deliberately bypasses the state machine, where `Cancelled` is terminal.
   - Evidence: no test covers an `updated` event after a local cancel. The only post-cancel test (cancel spec 205) sends `deleted`.
   - Suggested fix: set `lastStripeEventAt` on the local cancel, or never leave `Cancelled` from the webhook.

2. **Minor, reliability: a status-changed or trial-ending event can be lost for good.**
   - Events are emitted after the commit (`stripe-webhook.service.ts:60-66`).
   - If the process dies between the commit and the emit, the redelivery is dropped as already processed, so the event is never published.
   - The plan only asks for "published, no consumer yet", so this is acceptable for V1.
   - It is worth a line in the docs, because the PRD's success metric is "~0 divergence".

3. **Nit: a fixed customer idempotency key.**
   - `customer:<userId>` is fixed, and Stripe keeps keys for 24 h.
   - If the profile email or name changes between a failed attempt and its retry, Stripe answers with an idempotency parameter error. That becomes a 502 on every retry until the key expires.
   - If Stripe created the subscription but the request timed out, a retry with a different `trialDays` uses a different key and can leave an orphan trial at Stripe. Its webhooks would answer 409 forever.
   - The plan lists the 24 h assumption, but not these cases.

4. **Nit: a malformed event body with a valid signature can give 500.** `event.data.object.id` is read with no check (`stripe-webhook.service.ts:78`). Only a validly signed payload can reach it, so this is low risk.

5. **Nit: every Stripe error becomes `StripeUnavailableException` and so a 502.** A Stripe 4xx such as a bad price id looks the same as an outage. This matches the plan, which only names 502. Support cannot tell the two apart.

6. **Environment, not a defect.**
   - `identity` unit and e2e were not run here. The builder reported them red because `bcrypt` is missing (not checked here).
   - I did not run `nx build`, and `lint:all` was not run across all packages.
   - Go-live still needs a real Stripe account, the webhook registered, the four config keys set, and QA-04.
