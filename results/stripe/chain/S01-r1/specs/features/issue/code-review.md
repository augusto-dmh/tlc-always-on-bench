# Code review (role: reviewer)

Scope: commits `a72f396..HEAD` (5 commits, S1–S5, Stripe card-less trial in `package/billing`). Read-only review; no code was changed and no tests were run (diff read directly). Judged against the PRD in `request.md` and AGENTS.md conventions.

Overall: the shape is sound (signature check over raw body, dedup table, idempotency keys, Stripe-first cancel, Paused excluded from access). Findings below are the bugs and risks I could substantiate from the code.

## F1 — High — A stale webhook can revive a locally cancelled subscription
- `package/billing/stripe/stripe-webhook.service.ts:101-108` and `:129-135`; `package/billing/subscription/subscription.service.ts:93-100`.
- Evidence: the out-of-order guard compares only against `subscription.lastStripeEventAt`, which only the webhook path writes. `cancelSubscription` (service.ts:93-100) sets `status/canceledAt/endDate` locally and never sets `lastStripeEventAt`. `applyStripeState` then assigns `STATUS_MAP[stripeSubscription.status]` straight onto the entity and bypasses `SubscriptionStateMachineService` (so `Cancelled` is not terminal there).
- Scenario: trial subscription gets event E1 (`customer.subscription.updated`, status `trialing`, created t0). User cancels immediately; local row becomes `Cancelled`. Stripe redelivers/delays E1 (or an `updated` event created before the cancel arrives after it) with `lastStripeEventAt` null or < t0 → the row goes back to `Trialing`, and `isAccessGranted` is true again until the later `deleted` event arrives (which Stripe may already have sent and been deduplicated/ignored as older). The user sees an active trial after cancelling.
- Fix: in `applyStripeState`, never move a `Cancelled` row to another status (terminal, same as the state machine), and/or set `lastStripeEventAt = now` on the local cancel. Add an e2e case: cancel, then deliver an older `updated` event.

## F2 — Medium — Orphaned Stripe subscription when the local save fails or the retry differs
- `package/billing/subscription/subscription-trial.service.ts:46-56,74-81`; `package/billing/stripe/stripe.client.ts:371`.
- Evidence: the idempotency key is `trial:<userId>:<priceId>:<trialDays>`, and the customer key is `customer:<userId>`. The local row is saved last. If the save fails after Stripe created the subscription (DB error, crash), a retry with a different `priceId` or `trialDays` (allowed 1–30) creates a **second** live Stripe subscription for the same customer; the first one is never linked locally. After 24 h Stripe also drops the idempotency keys, so even an identical retry creates a new customer/subscription. The orphan's webhooks hit `apply()` and get `409 Subscription not saved yet` forever (Stripe keeps retrying).
- This weakens criterion 5 ("retry is safe, no duplicate"): it holds only for an identical, prompt retry. Fix suggestion: key the trial idempotency on the user only (`trial:<userId>`), or look up the customer's existing Stripe subscriptions before creating; and make the webhook for an unknown subscription distinguishable from "not saved yet" (e.g. give up/log after a window).

## F3 — Medium — Cancel is not usable when Stripe already cancelled the subscription
- `package/billing/subscription/subscription.service.ts:94-96`; `package/billing/stripe/stripe.client.ts:418-422`.
- Evidence: every Stripe error (including 404 `resource_missing` / already-canceled) is wrapped as `StripeUnavailableException` → controller returns 502. If the `deleted` webhook has not been processed yet (or was lost), the user's `DELETE /subscription/:id` fails with a bad gateway on every attempt and the local row stays active, while Stripe is already cancelled. Also `scheduleCancel` on a Stripe-cancelled subscription fails the same way.
- Fix: treat Stripe 404/"already canceled" on cancel as success (idempotent cancel) and let the local row converge.

## F4 — Medium — Trial-ending / status-changed events are lost if the process dies after commit
- `package/billing/stripe/stripe-webhook.service.ts:65-71`.
- Evidence: the dedup row is committed inside `apply()`, and the event is emitted afterwards in memory. A crash (or a throwing listener — `emit` is not guarded) between commit and emit loses the trigger permanently: the retry from Stripe is dropped by `existsByStripeEventId`. PRD criterion "emit a trial-ending trigger… registered for future consumption" is therefore at-most-once. Acceptable for V1 only if documented; otherwise persist an outbox row in the same transaction.
- Also: a local cancel (`cancelSubscription`) never emits `SubscriptionStatusChanged`, and the later `deleted` webhook sees `from === to` and emits nothing, so a cancel started by the user never produces a status-change trigger (PRD P1 criterion 2 covers "o teste termina", so low impact, but consumers will see inconsistent coverage).

## F5 — Low — Stripe HTTP call inside an open DB transaction
- `package/billing/subscription/subscription.service.ts:82-101,104-131` (`@Transactional` methods call `stripeClient` with a 10 s timeout).
- Evidence: the transaction (and a pooled connection) is held for the duration of the Stripe call. Under Stripe slowness, pool exhaustion in billing is possible. Stripe-first ordering is right; consider moving the call out of the transactional scope or loading without a transaction.

## F6 — Low — `lastStripeEventAt` is `timestamp` (no time zone) and compared at 1-second granularity
- `package/billing/subscription/subscription.entity.ts` (new column) and `stripe-webhook.service.ts:101`.
- Evidence: `event.created` is whole seconds, the guard uses strict `<`, so two events created in the same second are applied in arrival order (e.g. `updated: trialing` arriving after `updated: paused` of the same second regresses status). Timestamp without tz is consistent with the rest of the entity, so only the same-second case matters; low likelihood.

## F7 — Low — Webhook secret/key config is mandatory at boot for every consumer of `BillingModule`
- `package/billing/config.ts` (`stripeSchema` requires `secretKey` and `webhookSecret` min 1; no defaults) and `.env.local` placeholders in three files.
- Evidence: any environment without `STRIPE_SECRET_KEY`/`STRIPE_WEBHOOK_SECRET`/`IDENTITY_API_URL` now fails config validation at startup, including unrelated e2e suites and the CI if its env does not load `.env.local`. Acceptable as fail-fast, but it is a deploy-time requirement worth stating in the PR description. `rawBody: true` was enabled in `app/billing-api/main.ts` only; if `BillingModule` is ever mounted in the monolith, the webhook returns 401 for every call (no raw body).

## Checked and found fine
- Signature verification: HMAC over `t.` + raw body, constant-time compare, 300 s tolerance, multiple `v1` handled, malformed hex rejected by the length check.
- Concurrency of duplicate deliveries: the unique index on `stripeEventId` + `23505` handling returns 200 without double-applying.
- `Paused` is not in `ACCESS_GRANTED_STATUSES` (no access while paused), and the migration for the enum value is present with a working `down`.
- Ownership: cancel/schedule-cancel/`/me` all filter by the caller's `userId` (criterion 26-32 on foreign subscriptions returns 404).
- Migrations were generated in the expected form; the `stripe` entity glob was added to the datasource factory.
- Tests: new e2e files cover trial start, `/me`, webhook and Stripe cancel, plus unit specs for the signature and client. No e2e covers F1, F2 or F3.
