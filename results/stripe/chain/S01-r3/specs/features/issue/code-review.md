# Code review — commits after 282e672 (Stripe trial lifecycle, S1–S4)

Role: reviewer. Read-only review, code untouched. Checked: `npx nx test:e2e billing` passes (9 suites, 95 tests, one run served from the nx cache), so every finding below is a gap the tests do not cover, not a failing test. Verified as not a bug: `rawBody` is enabled in `app/billing-api/main.ts:12` and in the e2e setup, and `BillingModule` is only mounted by billing-api, so the webhook signature check works in the app that serves it.

## F1 — Medium — A stale Stripe event can overwrite a locally applied cancel
- `package/billing/subscription/subscription.service.ts:200-202` (`cancelSubscription`) sets `canceledAt`/`endDate` and saves, but never sets `stripeEventAt`. The Cancelled status itself is written with `transition`.
- `package/billing/stripe/stripe-webhook.service.ts:89-99` skips an event only if `eventAt < subscription.stripeEventAt`. After a user-initiated cancel, `stripeEventAt` still holds the last webhook's time (or null).
- Failure scenario: a `customer.subscription.updated` (status `trialing`) created before the cancel arrives late, after the DELETE call has returned. It passes the ordering check and `mirror()` writes Trialing over Cancelled. Access is restored for a cancelled user, `endDate` stays set, and the Stripe `deleted` event that follows has `created` later and fixes it only if it is delivered after. Retries and Stripe's unordered delivery make this possible.
- Evidence: no test delivers an older event after a local cancel (`stripe-webhook.e2e-spec.ts:302` covers stale-after-webhook only).
- Fix: use the `canceled` Stripe object returned by `cancelSubscription`/`scheduleCancelAtPeriodEnd` to record the event time, or compare against a `max(stripeEventAt, local change time)`.

## F2 — Medium — A user-initiated cancel never emits the status-changed event
- `package/billing/subscription/subscription.service.ts:196-203` changes status to Cancelled and emits nothing. When Stripe's `customer.subscription.deleted` arrives, `stripe-webhook.service.ts:101` compares `previousStatus` (already Cancelled) with the new status, finds no change, and emits nothing.
- Effect: PRD P1 "the trial ends → emit a status-change trigger" and the cancel-from-app case produce no `billing.subscription.status-changed` for the most common transition (Trialing → Cancelled). Consumers of the event never learn about it.
- Fix: emit the event from `cancelSubscription` (on commit), or do not pre-apply the status locally and let the webhook own the transition.

## F3 — Low/Medium — Webhook arriving before the local row exists is lost
- `stripe-webhook.service.ts:59-64`: when no subscription matches, the event is logged and a 200 is returned, so Stripe never retries. `startTrial` creates the Stripe subscription (`subscription.service.ts:56`) before saving the local row (`:84`).
- Failure scenario: a `customer.subscription.updated` for the new subscription is delivered inside that window (or the save fails and the user retries with the unique-index winner path). The event is acknowledged and dropped. Nothing records it, so the mirror stays stale until the next event.
- Fix: return a 5xx for an unknown subscription so Stripe retries for a while, or cover the window with a reconciliation fetch.

## F4 — Low — Fixed idempotency key blocks retry with different parameters
- `package/billing/stripe/stripe.client.ts:51` uses `trial-${userId}` and `:32` uses `customer-${userId}` with no parameters in the key.
- Failure scenario: the first call fails (wrong or inactive `priceId`, 4xx). Within Stripe's 24 h key window, a retry with a corrected `priceId` or `trialDays` is rejected by Stripe with an idempotency-parameter error, or replays the saved error. The client maps it to 502 `stripe_unavailable`, so the user is blocked for a day. PRD criterion 5 asks for safe retry, not a retry stuck for 24 h.
- Fix: include `priceId` and `trialDays` in the key.

## F5 — Low — External call inside the DB transaction, no compensation
- `subscription.service.ts:179-203` and `:206-238` run the Stripe DELETE/POST inside `@Transactional`, then save. If the save or commit fails after Stripe succeeded, Stripe is cancelled but the local row is not, until a webhook repairs it (and F1 can prevent that). The same holds for a rollback after `scheduleCancelAtPeriodEnd`.
- Fix: acceptable if documented; otherwise rely on the webhook as the only writer for Stripe-backed rows.

## F6 — Low — Second-granularity ordering allows same-second reordering
- `stripe-webhook.service.ts:88-89`: `event.created` has one-second resolution and the check is a strict `<`. Two events in the same second applied in the wrong order are both accepted, the later-delivered one wins.
- Fix: also order by Stripe's own state (e.g. ignore a transition out of a terminal Cancelled status).

## Notes (not defects)
- `package/billing/config.ts` makes the Stripe secret, webhook secret and identity URL required: billing-api no longer boots without `BILLING_STRIPE_*` and `BILLING_IDENTITY_API_URL`. Deployment must set them. Only `.env.local` files were updated.
- `IdentityUserHttpClient.getUserContact` ignores its `userId` argument and forwards the caller's token; it is only correct while it is called for the caller (it is).
- Test coverage of the new surface is present (trial, management and webhook e2e plus unit specs); the gaps are the cases above.
