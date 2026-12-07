# Stripe trial lifecycle (billing)

**Approved**: unattended run - no developer available
**Settled mid-build:** none
**Review:** <written when the review is sent>
**Fix pass:** done. Fixed: review 1 / code-review F1 (Cancelled is terminal in the webhook; e2e added), code-review F3 (Stripe 404 on cancel counts as cancelled; e2e added), review 4 (event without a subscription id answers 400; e2e added). Left, with reason: review 2 / F4 (at-most-once emit is accepted for V1 by the plan; an outbox is a new design), F4 second half (no status-changed on a user cancel: the plan's criteria do not ask for it), review 3 / F2 (needs a product choice on retry keys; a user-only key would break different-plan retries; logged in decisions), review 5 (plan names only 502), F5 (Stripe-first inside the transaction is the plan's order; no pool evidence), F6 (same-second is rare, matches the entity's timestamp), F7 (fail-fast config is intended; deploy note belongs to the PR description, which this run does not write), review 6 (environment).

## Problem

Today a Fakeflix user cannot start a real trial. `POST /subscription` creates a local row and the payment gateway is a mock that approves 90% of attempts at random. Nothing talks to Stripe, so the status a user or support sees is not backed by any real system, there are no trial days chosen by the user, no "paused" status, no one-trial-per-user rule, and no signal when a trial is about to end. Users pay with friction or not at all; support cannot trust the status. The request (PRD v0.2) gives targets (> 99% start success, status propagation < 5 min) but no measured baseline: "n/a (does not exist)".

When this ships, a logged-in user can start a 1-30 day (default 14) trial of a plan without a card, sees the status and end date, can cancel now or at period end, and the status follows Stripe through webhooks (an unconverted trial ends as `Paused`); other areas receive events when a trial is ending or the status changes. Converting to paid is not part of it.

## Shape

This reuses `Subscription`, `Plan`, `SubscriptionStateMachineService`, `SubscriptionService` cancel paths, `AuthGuard`, `EventEmitterService` and the shared `HttpClient`/`@nestjs/axios`, adding one Stripe aggregate (`package/billing/stripe/`) beside them. The rules that change an outcome (duplicate check, status mapping, signature check, dedup, stale-event guard, cancel) live in billing services and the controller layer, which the billing e2e tests (real Postgres, Stripe and identity mocked with nock) and unit specs reach.

1. client `POST /subscription/trial` (`priceId`, `trialDays`) -> `SubscriptionController` (exists) - AuthGuard sets userId, validates the body, hands on to the trial service
2. `SubscriptionTrialService` (new) - resolves `Plan` by `stripePriceId`, rejects if the user has any subscription, reads the user's email and name from `Identity` (exists, `getProfile`, forwarding the caller's bearer token)
3. `StripeClient` (new) - creates the Stripe customer and the subscription (`trial_period_days`, `payment_method_collection=if_required`, `trial_settings.end_behavior.missing_payment_method=pause`) with idempotency keys; hands the ids on
4. `SubscriptionRepository` (exists) - persists `Subscription` with the Stripe ids last, so a Stripe or identity failure leaves no local row (door 1, door 2)
5. out: `201` with the subscription; the access check `BillingFacade.isUserSubscriptionActive` (exists) reads the status on the next request
6. Stripe -> `POST /stripe/webhook` -> `StripeWebhookController` (new) - checks the signature on the raw body, hands on to `StripeWebhookService`
7. `StripeWebhookService` (new) - records the event id (dedup, door 3), ignores a stale event, maps the Stripe status, updates `Subscription`, emits events through `EventEmitterService` (exists)
8. `SubscriptionService` (exists) - cancel and schedule-cancel call `StripeClient` first for Stripe-backed subscriptions, then update the local row
9. client `GET /subscription/me` -> `SubscriptionController` (exists) - returns the caller's subscription status

```mermaid
sequenceDiagram
    participant C as Client
    participant SC as SubscriptionController
    participant TS as SubscriptionTrialService
    participant ID as Identity
    participant ST as StripeClient
    participant DB as SubscriptionRepository
    participant WH as StripeWebhookController
    participant WS as StripeWebhookService
    participant EV as EventEmitterService
    participant SS as SubscriptionService
    participant BF as BillingFacade
    C->>SC: 1. POST /subscription/trial
    SC->>TS: 2. start trial for caller
    TS->>ID: 2. getProfile with caller token
    TS->>ST: 3. customer + subscription, idempotency keys
    TS->>DB: 4. save Subscription with Stripe ids
    SC-->>C: 5. 201 subscription
    C->>SC: 9. GET /subscription/me
    C->>BF: 5. isUserSubscriptionActive reads status
    ST->>WH: 6. POST /stripe/webhook signed
    WH->>WS: 7. verified event
    WS->>DB: 7. update status
    WS->>EV: 7. status-changed, trial-ending
    C->>SC: 8. DELETE or schedule-cancel
    SC->>SS: 8. cancel or schedule-cancel
    SS->>ST: 8. cancel at Stripe first
```

**Changes underneath**

| Front | What changes |
| --- | --- |
| domain | `SubscriptionStatus` gains `Paused`; `SubscriptionStateMachineService` branches on it (transitions `Trialing -> Paused`, `Paused -> Active`, `Paused -> Cancelled`; access is not granted while paused). `Plan` gains an optional `stripePriceId` that maps `priceId` to a plan. |
| stored data | New nullable columns on `Subscription` and `Plan`; legacy rows keep null Stripe ids, nothing to backfill. Postgres enum gets `Paused` (additive). |
| readers | `BillingFacade.isUserSubscriptionActive` and `GET /subscription/user/:userId/active` (paused counts as not active); `SubscriptionResponseDto` gains `cancelAtPeriodEnd`, so existing e2e body assertions change with it. Trial-ending and status-changed events have no consumer yet (criteria 27, 28 say they are published only). |

```mermaid
erDiagram
    Plan ||--o{ Subscription : "is trialed or subscribed as"
    Subscription ||--o{ StripeWebhookEvent : "is updated by"
```

New: `StripeWebhookEvent` (processed Stripe event ids), Stripe customer id, Stripe subscription id and last-event time on `Subscription`, `stripePriceId` on `Plan`. One-way constraints: `Subscription.stripeSubscriptionId` unique and one Stripe-backed subscription per user (door 1), `StripeWebhookEvent.stripeEventId` unique (door 3).

```mermaid
stateDiagram-v2
    [*] --> Trialing : trial started
    Trialing --> Paused : trial ends without card
    Trialing --> Cancelled : cancel now or period end reached
    Trialing --> Active : Stripe reports active
    Paused --> Active : Stripe reports active
    Paused --> Cancelled : cancel
    Active --> Cancelled : cancel
```

## Surface

| Route | In | Out | Status | Who |
| --- | --- | --- | --- | --- |
| `POST /subscription/trial` | body `priceId` (string), `trialDays` (optional integer 1-30, default 14) | subscription: `id`, `userId`, `planId`, `status`, `trialEndsAt`, `cancelAtPeriodEnd`, plus existing fields | `201`, `400` invalid body, `404` unknown priceId, `409` user already has a subscription (body carries `subscriptionId`), `502` Stripe or identity unreachable, `401` | authenticated user; others get `401` |
| `GET /subscription/me` | none | the caller's subscription (same shape) | `200`, `404` no subscription, `401` | authenticated user; others get `401` |
| `DELETE /subscription/:id`, `POST /subscription/:id/schedule-cancel` (existing) | none | subscription with `cancelAtPeriodEnd` | `200`, `404` not found or not the caller's, `400` invalid state, `502` Stripe failed, `401` | owner only; others get `404`, anonymous `401` |
| `POST /stripe/webhook` | raw JSON body, header `Stripe-Signature` | `{ received: true }` | `200`, `401` bad or missing signature, `409` event for a subscription not saved yet (Stripe retries) | Stripe only, authenticated by the signature; anyone else gets `401` |

## Landing

| One-way door | Literal shape | Alternative rejected |
| --- | --- | --- |
| 1. Stripe link on `Subscription` | nullable `stripeCustomerId`, nullable `stripeSubscriptionId` with a unique index, and a partial unique index on `userId` where `stripeSubscriptionId` is not null | a table per Stripe object (more joins for no use this slice); a unique index on all `userId` (breaks legacy rows that may already hold several per user) |
| 2. Price mapping | nullable `Plan.stripePriceId`, unique | passing the Stripe price id straight through with no local plan (loses the `Plan` link every reader uses, and the billing e2e factories) |
| 3. Webhook dedup | table `StripeWebhookEvent` with unique `stripeEventId`, written in the same transaction as the status update | in-memory or Redis dedup (lost on restart, not visible to the tests, a second source of state) |
| 4. Stripe access without the SDK | `StripeClient` calling `https://api.stripe.com/v1` through `@nestjs/axios` with form-encoded bodies and `Idempotency-Key`; webhook signature checked with `crypto` HMAC-SHA256 over `t.payload`, 300 s tolerance | adding the `stripe` npm package (a new runtime dependency, not installed here, and its transport is harder to mock with nock than plain HTTP) |
| 5. Event names | `billing.subscription.status-changed` `{ userId, subscriptionId, from, to }`, `billing.subscription.trial-ending` `{ userId, subscriptionId, trialEndsAt }` | one generic event (consumers would branch on a field) |
| 6. Config keys | `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `STRIPE_API_URL` (default `https://api.stripe.com`), `IDENTITY_API_URL` under `billing` config | reading `process.env` in the client (breaks the repo's zod config pattern) |

- The migration for the new columns, the enum value and the table is generated with `nx db:generate billing`, never written by hand
- Nothing else in this change is hard to reverse

## Criteria

### S1: A user starts a card-less trial (P0)

The thinnest end-to-end path: authenticated `POST /subscription/trial` creates the Stripe customer and trial subscription and the local row, with the duplicate and failure rules.

**Acceptance Criteria**

1. WHEN an authenticated user posts `priceId` of a plan with `stripePriceId` and `trialDays` THEN the system SHALL create a Stripe subscription with `trial_period_days` = `trialDays`, `payment_method_collection=if_required` and `trial_settings[end_behavior][missing_payment_method]=pause`, and respond `201` with `status` `Trialing` and `trialEndsAt` set from Stripe's `trial_end`
   - `trialDays` 7 → trial ends in 7 days; the request sends no payment method
2. WHEN `trialDays` is absent THEN the system SHALL send `trial_period_days` = 14
3. IF `trialDays` is below 1, above 30, or not an integer THEN the system SHALL respond `400` and call neither Stripe nor identity
   - 0 → 400; 1 → 201; 30 → 201; 31 → 400; 7.5 → 400
4. IF `priceId` is missing or maps to no `Plan.stripePriceId` THEN the system SHALL respond `400` for missing and `404` for unknown, and call no Stripe endpoint
5. IF the user already has any subscription, in any status and for any plan THEN the system SHALL respond `409` with the existing `subscriptionId` and call no Stripe endpoint
   - a Cancelled trial of plan A, then a request for plan B → 409; a legacy local subscription → 409
6. WHEN a trial is created THEN the user SHALL have access immediately: `isUserSubscriptionActive` returns true for `Trialing`
7. WHEN the trial service builds the Stripe customer THEN it SHALL use the email and name from identity `getProfile` called with the caller's own bearer token, and send the user id as Stripe customer metadata
8. IF Stripe answers with an error or times out (10 s) THEN the system SHALL respond `502`, save no `Subscription`, and a repeat of the same request SHALL succeed
   - Stripe customer succeeds, subscription call returns 500 → 502, no row; retry → Stripe customer call reuses the same idempotency key, 201
9. IF identity is unreachable or returns an error THEN the system SHALL respond `502` and call no Stripe endpoint
10. IF two identical requests for the same user run at once THEN exactly one local `Subscription` SHALL exist (idempotency keys `customer:<userId>` and `trial:<userId>:<priceId>:<trialDays>` send both to the same Stripe objects, and the partial unique index on `userId` rejects the second save, which answers `409`)
11. IF the request has no valid bearer token THEN the system SHALL respond `401`

### S2: A user sees their subscription status (P0)

**Acceptance Criteria**

12. WHEN an authenticated user calls `GET /subscription/me` THEN the system SHALL respond `200` with `status` (`Trialing`, `Active`, `Paused`, `Cancelled`, ...), `trialEndsAt` (null when not a trial) and `cancelAtPeriodEnd`
13. IF the caller has no subscription THEN the system SHALL respond `404` with message `No subscription found`
14. IF the request has no valid bearer token THEN the system SHALL respond `401`
15. WHILE a subscription is `Paused` the system SHALL report `isUserSubscriptionActive` false

### S3: Stripe status flows into Fakeflix (P0)

Webhook endpoint with signature check, dedup and status sync; includes the `Paused` status.

**Acceptance Criteria**

16. IF `Stripe-Signature` is missing, malformed, signed with another secret, or its timestamp is more than 300 s old THEN the system SHALL respond `401` and change nothing
    - timestamp 299 s old → accepted; 301 s old → 401; body altered by one byte after signing → 401
17. WHEN a verified `customer.subscription.updated` or `customer.subscription.deleted` event arrives for a known `stripeSubscriptionId` THEN the system SHALL set the local status from Stripe and respond `200`: `trialing` → `Trialing`, `active` → `Active`, `paused` → `Paused`, `canceled` → `Cancelled` (with `canceledAt` and `endDate`), `past_due` → `PastDue`, `unpaid` → `Suspended`, `incomplete_expired` → `Expired`
18. WHEN the event carries `trial_end`, `cancel_at_period_end` or `current_period_end` THEN the system SHALL store them in `trialEndsAt`, `cancelAtPeriodEnd` and `currentPeriodEnd`
19. WHEN a trial with no card reaches its end and Stripe reports `paused` THEN `GET /subscription/me` SHALL show `Paused`, with no invoice or payment created locally
20. IF an event id was already processed THEN the system SHALL respond `200` and change nothing, even when the status in the payload differs
21. IF an event is older (`created`) than the last event applied to that subscription THEN the system SHALL respond `200` and not change the status
    - events at t=200 then t=100 → status stays that of t=200
22. IF no local subscription matches the event's Stripe subscription id THEN the system SHALL respond `409` and store no event id, so Stripe retries
23. WHEN the event type is not one the system handles THEN it SHALL respond `200` and store nothing
24. IF applying the status fails after the signature passed THEN the system SHALL respond `500`, store no event id, and a redelivery of the same event SHALL apply it (event id and status update share one transaction)
25. WHEN the status changes THEN the system SHALL emit `billing.subscription.status-changed` with `userId`, `subscriptionId`, `from` and `to`, and emit nothing when the status is unchanged

### S4: A user cancels (P0)

**Acceptance Criteria**

26. WHEN the owner calls `DELETE /subscription/:id` on a Stripe-backed subscription THEN the system SHALL cancel it at Stripe (`DELETE /v1/subscriptions/<id>`) and then set the local status `Cancelled` with `canceledAt` and `endDate`, respond `200`
27. WHEN the owner calls `POST /subscription/:id/schedule-cancel` on a Stripe-backed subscription THEN the system SHALL set `cancel_at_period_end=true` at Stripe and then set `cancelAtPeriodEnd` true locally, keep the status and access, and respond `200` with `cancelAtPeriodEnd` true
28. IF the Stripe call fails THEN the system SHALL respond `502` and leave the local row unchanged
29. IF the subscription belongs to another user or does not exist THEN the system SHALL respond `404` and call no Stripe endpoint
30. WHEN the cancellation takes effect at Stripe and the `customer.subscription.deleted` webhook arrives THEN the local status SHALL already be or become `Cancelled` with no change of `canceledAt` and no second event when the status is unchanged
31. WHEN the subscription is `Paused` THEN the owner SHALL be able to cancel it (`Paused -> Cancelled`)
32. IF the subscription has no Stripe ids (legacy) THEN cancel and schedule-cancel SHALL behave as before and call no Stripe endpoint

### S5: Other areas hear the trial is ending (P1)

**Acceptance Criteria**

33. WHEN a verified `customer.subscription.trial_will_end` event arrives for a known subscription THEN the system SHALL emit `billing.subscription.trial-ending` with `userId`, `subscriptionId` and `trialEndsAt` and respond `200`
34. WHEN that event id is delivered again THEN the system SHALL not emit a second time
35. WHEN the trial ends and the status changes THEN the status-changed event of criterion 25 SHALL be the trigger for other areas
36. WHERE no consumer listens to the events THEN the system SHALL still respond `200` and finish the webhook (emitting does not block)

## Out of scope

| Excluded | Why |
| --- | --- |
| Card collection, trial to paid conversion, payment-method API, recurring charge, dunning, invoice list, chargebacks, tax, Customer Portal | PRD "not in this version"; Monetization slice |
| Sending e-mail or push at trial end | PRD: V1 emits the trigger only; QA-06 pending |
| Replacing the mock `PaymentGatewayClient` and the legacy `POST /subscription` flow | Still used by invoices, dunning and existing e2e tests; no real charging exists in V1 |
| The unguarded, broken `GET /subscription/user/:userId` | Existing bug (the `userId` parameter is not bound); `/me` is the supported read; fixing it changes an existing contract |
| Local expiry job for Stripe-backed trials (`processTrialExpiry`, `findExpiredTrials`) | Stripe drives the end of a Stripe-backed trial through webhooks; no job calls these today |
| Prometheus metrics, circuit breaker, Stripe retry/backoff on our side | Idempotent requests make the caller's retry safe; resilience extras are not asked |
| Choosing which plans and prices go live (QA-04) | Product, blocks go-live; the design resolves `priceId` through `Plan.stripePriceId` |
| Multi-currency pricing, LGPD/GDPR/SCA (QA-07) | Foundation only; belongs to Monetization |
| Running the app against a real Stripe account | No account or key exists in this run |

## Assumptions

| Assumption | Chosen default | Rationale | Confirmed? |
| --- | --- | --- | --- |
| Stripe SDK vs plain HTTP | plain HTTP with `@nestjs/axios` | Package is not installed; nock mocks HTTP directly; no new dependency (door 4) | n |
| Where user email and name come from | identity GraphQL `getProfile` using the caller's token | Billing has no user table; the PRD marks identity data as a prerequisite and this needs no change in identity | n |
| Status when the user has no subscription | `404` with message | Clear and simple; a body with null would force a second shape | n |
| Duplicate response | `409` with `subscriptionId` | PRD asks to inform the existing subscription | n |
| Webhook for unknown subscription | `409` so Stripe retries | The event may arrive before the local save finishes | n |
| Webhook sync bypasses `SubscriptionStateMachineService` | direct set from Stripe | Stripe is the source of truth (PRD); the machine still guards user-driven cancels | n |
| Cancel at Stripe before local update | Stripe first, local second | A failure leaves local state unchanged; the webhook confirms | n |
| `trialDays` accepts only integers | integer 1-30 | PRD QA-03 says days | n |
| Stripe idempotency keys last 24 h | acceptable | A retry after that creates a new object only if no local row exists; the partial unique index on `userId` blocks a double save | n |
| `rawBody` for the webhook | enable `rawBody: true` in the billing app bootstrap, the monolith bootstrap and the shared `createNestApp` test helper | The signature covers the exact bytes | n |
| One shared product decision log | `.specs/features/issue/decisions.md` | Unattended run | n |

**Open questions:** none - all resolved or logged above. Go-live is still blocked by QA-04 (which plans and prices) and needs a real Stripe account, the webhook endpoint registered and the four config keys set.

## Differences from the source

None - the product matches the source

## Sources

- `.specs/features/issue/request.md` (Stripe PRD v0.2, 2026-06-11) - binding - scope, acceptance criteria and decisions QA-01/02/03/05
- `AGENTS.md`, `docs/CODING-PATTERNS.md`, `docs/integration-patterns.md` - binding - flat-by-aggregate layout, client encapsulation, unit specs in `__test__/`, migrations only via `nx db:generate billing`
