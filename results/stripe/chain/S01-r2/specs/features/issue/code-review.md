# Code review: Stripe card-less trial (commits after 8607b09)

Role: reviewer. Scope: bugs and regressions. Read-only; no code changed.

Gates run on HEAD afa0385: `yarn db:migrate:all` OK, `npx nx test:unit billing` pass, `npx nx test:e2e billing` pass (9 suites, 83 tests), `yarn lint:all` pass. The cdv scripts (`verify-anchors.sh`, review directory) were not used: this unattended run asks for one findings file.

Risk: medium. One real bug that gives free access, and a few lost-event and retry gaps.

## B1. High: the fixed idempotency key makes a retry after compensation save a cancelled subscription as Trialing

`package/billing/stripe/stripe.client.ts:55` uses `trial-subscription-${userId}` as the idempotency key. Stripe keeps keys for 24 hours and replays the original response for the same key.

Scenario:
1. `startTrial` creates the Stripe subscription.
2. The local save fails (for example a DB error), so `compensate` (`subscription.service.ts:110`, `:123`) cancels it in Stripe. This is the path AC9 describes.
3. The user retries within 24 hours. `createTrialSubscription` sends the same key, and Stripe replays the first response: the old subscription id, status `trialing`, now cancelled in Stripe.
4. `subscription.service.ts:92` maps that to `Trialing` and saves it. The user gets a local trial for a dead Stripe subscription.
5. The `customer.subscription.deleted` webhook from step 2 was ignored as unknown (see M1), and no further webhook will arrive.
6. The user keeps access (`Trialing` is in `ACCESS_GRANTED_STATUSES`) until `trialEndsAt`, and the local status is never corrected.

Related, same cause: if the first attempt failed after Stripe created the subscription and the retry has a different `trialDays` or `priceId`, Stripe rejects the call as an idempotency parameter mismatch. `call()` turns that into a 502 for 24 hours. The AC5 retry-safety promise only holds for identical retries.

Evidence: the e2e tests nock Stripe and never simulate the replay, so the tests cannot see this.

Fix: derive the key from the user and the request, and handle the compensation case. For example, make the key include a per-attempt value that is stable only within one HTTP request, or, after the idempotent replay, check that the returned status is not `canceled`. Alternatively, retrieve the live subscription before saving. Add a test where the replayed snapshot is `canceled`.

## M1. Medium: events that arrive before the local row exists are dropped and never retried

`package/billing/stripe/stripe-webhook.service.ts:68-73` returns `none` for an unknown subscription and answers 200 without recording the event. The webhook can arrive before `startTrial` saves the row. Stripe sends `customer.subscription.created` immediately, and for a trial of 3 days or less it sends `customer.subscription.trial_will_end` right at creation. Because the answer is 200, Stripe will not redeliver, so the P1 "3 days left" trigger (AC 1) is lost for short trials.

Also, after compensation (B1) the `deleted` event is lost the same way.

Fix: answer 5xx for an unknown subscription when the event is recent, so Stripe retries. Alternatively, record the event as pending and replay it after the save. Add a test.

## M2. Medium: Stripe API call inside the webhook DB transaction

`stripe-webhook.service.ts:51` and `:77`. `process()` is `@Transactional`, and `retrieveSubscription` (up to 3 network attempts because of `maxNetworkRetries: 2`) runs while the transaction holds a pooled connection. `subscription.service.ts:56` states the opposite design rule for `startTrial` ("no database transaction stays open while Stripe is called"). A slow Stripe response under webhook bursts can exhaust the pool.

Fix: retrieve the Stripe snapshot before opening the transaction, then do the dedupe check and the writes inside it.

## L1. Low: `mapStripeStatus` can throw after Stripe has created the subscription, with no compensation

`subscription.service.ts:92` runs outside the `try` that triggers `compensate` (`:104`). An unmapped status (a future Stripe status) throws a plain `Error` and leaves a live Stripe subscription with no local row. The webhook path has the same throw at `stripe-webhook.service.ts:78`, which becomes a 500 loop on every Stripe retry.

Fix: move the mapping inside the try, or fall back to a safe status and log.

## L2. Low: cancelling when Stripe is already cancelled returns 502 until the webhook lands

`subscription.service.ts` `cancelSubscription` calls Stripe cancel, which fails for an already-cancelled subscription. If the local row is still `Trialing` because the webhook is late, the user gets a 502. Fix: treat Stripe's "resource missing / already canceled" as success and then save locally.

## L3. Low: new required config breaks startup of any environment that lacks it

`package/billing/config.ts` makes `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET` and `IDENTITY_API_URL` mandatory. Only the `.env.local` files were updated. Deploy configuration and any `.env.example` or compose files are not touched by the diff. This is not a code bug, but it needs listing in the rollout.

## L4. Low: unrelated `subscription.controller.ts` handlers still log with `console.error`

`subscription.controller.ts:51` (the new `rethrowKnown`) adds another `console.error` of the raw error object. The repository has a Logger convention (`stripe.client.ts` uses `Logger`). Use the Nest `Logger`.

## Checked and fine

- Webhook signature: raw body is enabled (`app/billing-api/main.ts:12`, `test-e2e.setup.ts`), the route is outside the AuthGuard, and a bad signature gives 401.
- Dedup: unique `eventId` plus a transactional check. Out-of-order delivery is handled by reading Stripe's current state.
- Authorisation: lookups use `{ id, userId }`, so another user's subscription gives 404.
- Migrations were generated, with a partial unique index for one Stripe trial per user (QA-05). The down migration mirrors the up migration.
- Tests cover the criteria listed in the specs. The new tests are in the same commits as the behavior.

Not done: no real Stripe or Identity call (none exists in this run).
