# Review - Stripe trial lifecycle (V1)

Reviewer: fresh reader (verifier). Base 282e672; work = commits 6df19d1, 2583663, 5ecbcac; tree clean at review start. I changed no code.

## Verdict

**Pass with minor findings.** Every criterion of S1-S4 and every sentence of the PRD has an implementation I could trace, and each rule that changes an outcome has a test that would fail if the rule were wrong. No blocker. Four non-blocking problems are listed below.

## Checked by command

| Command | Result |
| --- | --- |
| `yarn db:migrate:all` | ok (both new migrations apply on an empty DB) |
| `npx nx test:unit billing` | 4 suites, 35 tests pass |
| `npx nx test:e2e billing` | 9 suites, 95 tests pass |
| `yarn test:unit:all` | all projects pass |
| `yarn test:e2e:all` | all projects pass (identity and the other modules still start with the new env and the `AuthGuard` change) |
| `yarn lint:all` | 0 errors; the one warning is in the existing `subscription-lifecycle.e2e-spec.ts` |
| `npx nx build billing-api` | ok |

The `lint:all` and `build` runs came from the Nx cache, so they confirm the state of the files but I did not rerun the compiler.

## Request against build

| PRD sentence | Where | Verdict |
| --- | --- | --- |
| Start trial without card, `priceId`, `trialDays` default 14, 1-30 | `StartTrialRequestDto`, `SubscriptionService.startTrial`, `StripeClient.createTrialSubscription` | done |
| One trial per user, answer with the existing subscription (QA-05) | `startTrial` checks any row; 409 carries `subscriptionId` | done |
| Immediate access | `Trialing` is in the access list, `isUserSubscriptionActive` asserted in e2e | done |
| Stripe or identity failure gives a clear error and a safe retry | 502 codes, Idempotency-Keys, unique-index race handling | done |
| See status, trial end, "no subscription" | `GET /subscription/me` | done |
| Status follows Stripe | signed webhook, status map, stale and dedupe checks | done |
| Cancel now or at period end, in Stripe first; non-owner denied | `cancelSubscription`, `scheduleCancel`; 404 for non-owner | done |
| Cancel effective in Stripe updates status with no user action | `customer.subscription.deleted` maps to `Cancelled` | done |
| Trial-ending trigger and status-change trigger | `trial_will_end` and `status-changed` events, emitted on commit | done |
| End of trial without card pauses; no invoices | `pause` setting; `Paused` has no access; webhook test checks no invoice or payment rows | done |
| Notifications, card collection, dunning and so on out of scope | untouched (`PaymentGatewayClient`, dunning code unchanged) | respected |

## Rule-by-rule test strength

| Rule | Test | Would it fail if the rule were wrong? |
| --- | --- | --- |
| S1.1 Stripe request shape | `stripe-trial` first test asserts form body (`if_required`, `pause`, `trial_period_days`, no `default_payment_method`), headers, DB row | yes |
| S1.2 default 14, S1.3 bounds | `it.each` 1, 30 accepted; 0, 31, 14.5, '7', -1 give 400 with no Stripe or identity call | yes |
| S1.4 empty `priceId`, unknown plan | 400 for `{}` and `''`; 404 `plan_not_found` with no Stripe call | yes |
| S1.5 one trial per user | 409 with `subscriptionId` and no Stripe call (other plan, cancelled row); other user's row gives 201 | yes. Weak spot: "same plan active" is not tested, but the code has no per-plan branch, so I judge the risk low |
| S1.6 access | `isUserSubscriptionActive` true | yes |
| S1.7 502 | identity 500 gives 502 and no Stripe call; Stripe 500 gives 502 and the retry leaves one row | yes. A Stripe 4xx and a network error are not tested; they use the same catch |
| S1.8 idempotency and concurrency | retry test; concurrent test asserts one row and statuses in {201, 409} | the concurrency test would catch a missing unique index. The retry test only asserts the **customer** key on the second call, not the `trial-<userId>` key (the key is asserted on the first call) |
| S1.9 401 | tested | yes |
| S2.3-S2.8 cancel and schedule | Stripe-first, 502 leaves the row unchanged, 404 for non-owner with no Stripe call, 400 for Cancelled/Expired/Paused on schedule, Paused cancel allowed, legacy rows local-only | yes |
| S2.9 and the state machine | `Paused` gives no access (e2e and unit) | yes |
| S3.1 signature | 5 negative cases plus 4-minute positive; also a unit spec | yes |
| S3.2 map and mirror | unit map spec, plus e2e paused/active/cancel mirror | yes |
| S3.4 dedupe | duplicate test flips the row to `Active` between deliveries, so a second apply would show; concurrent delivery test | yes |
| S3.5 stale | `paused(t=2)` then `trialing(t=1)` stays `Paused`, both ids recorded; same-timestamp event is applied | yes |
| S3.6/3.7 events | emitted once; none when the status is unchanged; `trial-ending` only for Trialing; 200 with no listener | yes |
| S3.8 unknown type or subscription | tested | yes |
| S3.9 rollback | the failure is injected on `SubscriptionRepository.save`, after the dedupe row is written; the test asserts zero dedupe rows, no emit, and a successful retry. The zero-row assertion proves the dedupe insert shares the transaction | yes |
| S3.10 no transition validation, unmapped status | tested | yes |
| S4 config | `config.spec.ts` (missing variable gives failure, default base URL) | yes |

## Problems

1. **Decision 14 is wrong about retries (low, a gap in operation, not in the criteria).** `decisions.md` 14 says an event that arrives before the local row is saved "stays replayable by Stripe's retry". The code answers 200 for an unknown subscription (`stripe-webhook.service.ts`, no-subscription branch, as S3.8 requires), so Stripe will **not** retry. A `trial_will_end` or status event that races ahead of `startTrial`'s save is lost. The window is small, because a new trial is `trialing` anyway, but the stated reason is false. Either log it at a level that alerts, or accept it knowingly. A product decision, not a defect against the plan.
2. **The identity contract is only tested against a mock the same author wrote (low).** `IdentityUserHttpClient` posts `{ getProfile { email firstName lastName } }` to `BILLING_IDENTITY_API_URL/graphql` with the caller's token. I confirmed the resolver `getProfile` and the `User` fields exist, but no test runs the real identity resolver against this query, so a rename on the identity side would pass billing's tests. Also, in production `billing-api` is a separate app from identity, so `BILLING_IDENTITY_API_URL` must point at a running identity service; the `.env.local` value `http://identity.test` is a placeholder.
3. **`cancelSubscription` holds a DB transaction open across the Stripe HTTP call (nit).** The method is `@Transactional`, validates the transition, calls Stripe (15 s timeout), then saves. It is correct (nothing is persisted on a Stripe failure; the 502 test proves it), but a slow Stripe holds a pooled connection.
4. **Plan bookkeeping not filled (nit).** `plan.md` still has the template lines `**Review:** <written when…>` and `**Fix pass:** <…>`. The `tlc-spec-lean` flow expects the build stage to write `Review: sent at <hash>`. I did not edit the plan; the fix pass should set both lines.

## Not checked

- No real Stripe, no real identity service and no browser exist in this run, so the Stripe field names (for example `current_period_*` under `items.data[0]`) were verified only against the fixtures the tests use, which the builder wrote from the Stripe docs.
- The webhook endpoint in the monolith: `BillingModule` is mounted only by `billing-api`, so no change was needed there (matches decision 16).
