# Review - Stripe V1 trial lifecycle

Reviewer: fresh reader (verifier). Scope: commits after 8607b09 (57d8314, 4288d86, afa0385); the tree was clean. No code changed.

## Verdict

**Mostly correct, with 2 real defects and 3 test gaps. Every criterion S1-S4 has an implementation and a test.** There is no blocker for the unattended V1. Findings 1 and 2 break rules the request states ("retry safely", "events for later consumption"), so I would fix them before go-live.

Checked by command:
- `yarn db:migrate:all` applied both migrations.
- `npx nx test:e2e billing` passed: 9 suites, 83 tests. Nx served the result from cache, so the run was not fresh.
- I read the migrations and the diffs of the service, controller, client, webhook service, DTO, entity, state machine, config, guard, HttpClient and public-api.
- I ran no mutation probes, because I may not edit code. "Would fail if wrong" below comes from reading each assertion.

## Problems

### 1. Retry after a compensated save failure returns a cancelled subscription as a new trial (S1.7/S1.9, PRD P0-5) - important
The builder noted it in the handoff, but nothing handles it. `startTrial` cancels the Stripe subscription (`compensate`) and fails with 500. A retry by the same user within Stripe's 24h idempotency window reuses `trial-subscription-<userId>`. Stripe replays the first response, so `stripeSubscription.status` is the replayed one. In the code (`subscription.service.ts` `startTrial`), `mapStripeStatus` then gives a row whose status is `Cancelled` or `Trialing` with a dead Stripe id, and the answer is 201. The PRD says a failed attempt must be repeatable "safely, without duplication". Here the retry succeeds with a subscription that is not live, and the user is then blocked by the one-trial rule (409 forever).
- Evidence: the AC9 test (`stripe-trial.e2e-spec.ts` "cancels the Stripe subscription and leaves no row when saving fails") never retries. The AC8 retry test covers only the Stripe 5xx path, where nothing was created.
- Suggested fix: derive the key from user and attempt (e.g. suffix with the plan/attempt), or refuse to persist a snapshot that is not `trialing` and recreate it.

### 2. Webhook for a not-yet-saved subscription is dropped for good, so `trial-ending` is lost for short trials (S4.4 vs S4.9) - important
`StripeWebhookService.process` returns `none` with 200 when the Stripe id is not in the database, and it does not record the event id. Stripe sends `customer.subscription.created` and, for trials of 3 days or less, `trial_will_end` at creation, while `startTrial` is still between the Stripe call and the `save`. The row does not exist yet, so the webhook gets 200 and Stripe never redelivers. For a trial of 3 days or less, the S4.9 event is then never emitted; the plan says explicitly "the system emits then".
- Evidence: the S4.4 test ("unknown Stripe subscription") asserts 200 and no write, which is the behaviour that causes the loss. No test delivers the event around the save.
- Suggested fix: answer 5xx for an unknown subscription so Stripe retries for a while, or have `startTrial` emit/check after the save.

### 3. Test gaps (a wrong rule would still pass) - nit
- **S1.11** (the secret key never appears in logs or responses) has no test. `grep sk_test` finds only the test key used for signing in the webhook spec.
- **S1.1**: the Identity call is mocked without checking that the caller's `Authorization: Bearer` header is forwarded (door 3). If `UserContactClient` dropped the header, every test would still pass.
- **S4.1**: the status table always delivers `customer.subscription.updated`. `created` is not tested at all (`deleted` and `paused` are, in other tests). Removing `created` from `SYNC_EVENT_TYPES` would pass the suite.
- **S4.7** (out of order): both mocked retrieves return `canceled`, so the test cannot tell "re-read Stripe" from "map the event type". It holds only because the event payload has no status. It is weak, not wrong.
- **S1.10**: `BillingFacade.isUserSubscriptionActive` is not tested for `Trialing`; only the HTTP route is. They share `isAccessGranted`, so the risk is low.
- **S4.4** "and log it" is not asserted.

### 4. Minor behaviour notes - nit
- A retry with a different `trialDays` or `priceId` within 24h reuses the same idempotency key with different parameters. Stripe rejects that, and the user gets 502 until the window ends. The plan chose these keys, so I record it only.
- `trial_will_end` also writes the synced state but never emits `status-changed` if the status changed in that same sync. It is a corner case.
- `yarn.lock` lost about 69 lines of unrelated entries (typescript-eslint 8.8.0 packages, `comment-json`, `eslint-plugin-project-structure`, `jsonschema`, `ts-api-utils`). None of them is in `package.json`, so they were orphan entries and not a break. `yarn install --frozen-lockfile` could not be tried offline, so lockfile consistency is unverified. It is churn beyond adding `stripe`.
- Prettier reformatted whole functions in the state machine, service and controller, which makes the diff noisy. There is no behaviour change that I found.
- The `rawBody: true` option was added to billing-api only. The monolith does not import `BillingModule`, so it is not needed there.
- `GET /subscription/user/:userId` was left unfixed as the plan decided (decision 9).

## Rule by rule: would the test fail if the rule were wrong?

| Rule | Test | Verdict |
| --- | --- | --- |
| S1.1 customer and subscription bodies, 201, trialEndsAt = trial_end | stripe-trial "starts a 7 day trial" | Yes. It checks the form bodies, `trial_period_days`, `missing_payment_method=pause`, no `default_payment_method`, the row and the date. The auth header is not checked (gap 3). |
| S1.2 default 14 | "sends trial_period_days=14" | Yes |
| S1.3 bounds 0/31/7.5/abc, 1/30 | it.each both sides | Yes. It also asserts Identity and Stripe were not called. |
| S1.4 409 for any row, no Stripe call | cancelled-trial test plus a different user gets 201 | Yes for `Cancelled`. Other statuses use the same code path. |
| S1.5 unknown price 404 | test | Yes |
| S1.6 401 | no header and bad token | Yes |
| S1.7 idempotency keys and unique index | key-header test and concurrent-winner test | Yes for the keys and the index. The replay case is broken (finding 1). |
| S1.8 502, no row, retry works | Identity 500, and Stripe 500 then retry | Yes |
| S1.9 compensation | test with a duplicate `stripeSubscriptionId` | Yes, but the log message is not checked and there is no retry (finding 1) |
| S1.10 / S2.5 active true/false | route tests | Yes |
| S1.11 secret not in logs/responses | none | No test (finding 3) |
| S2.1-S2.4 | `/me` tests | Yes |
| S3.1-S3.6 | management suite | Yes. It checks no Stripe call for a non-owner, an unchanged row on 502, and legacy rows with no call. |
| S4.1 mapping | 8-way it.each plus a fields test | Yes, except the `created` type (finding 3) |
| S4.2 signature missing, wrong, other secret, stale | 3 cases | Yes |
| S4.3 dedup | duplicate delivery | Yes. A second Stripe call would hit no nock and return 500. |
| S4.4 unknown subscription or type | 2 tests | Passes, but see finding 2 |
| S4.5 500 then redelivery | test | Yes |
| S4.6 Paused | test | Yes. It also checks that no invoice or payment exists. |
| S4.7 | test | Weak (finding 3) |
| S4.8 emit only on change | test | Yes. It checks the exact payload and a single emit. |
| S4.9 trial-ending | test | Yes for the payload; the short-trial timing is not covered (finding 2) |
| S4.10 / S4.11 | tests | Yes |
| S4.12 state machine | unit spec | Yes. It covers the 3 allowed transitions, the `Paused -> Trialing` rejection, and no access, billing or usage for Paused. |

## Coverage of the request
- All P0 and P1 stories are implemented: trial without a card, status, cancel (now or at the end of the period), the trial-ending trigger and the pause at trial end.
- QA-01, 02, 03 and 05 are respected (1-30 days with default 14, pause, one trial per user).
- Out of scope was respected: no card collection or charging.
- QA-04 (real `priceId` values) stays open, as the plan says.
