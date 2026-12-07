# Stripe integration - trial lifecycle (V1)

**Approved**: unattended run - no developer available
**Settled mid-build:** none
**Review:** sent at 5ecbcac - pass with minor findings (review.md, code-review.md)
**Fix pass:** done - cancel now stamps stripeEventAt and emits status-changed (F1, F2); trial idempotency key includes priceId and trialDays (F4, plan S3.8 key shape updated); dropped-event log made explicit, decision 14 corrected (F3); transaction-with-Stripe-call documented (F5); F6 not applied (contradicts S3.10).

## Problem

Today a user cannot subscribe to Fakeflix for real. `PaymentGatewayClient` is a mock that approves 90% of payments at random, and `POST /subscription` creates a purely local row. Anyone evaluating the product has no way to try it without a commitment, the status a user or support sees is whatever our own table says (nothing reconciles it with a payment provider), and the team maintains a simulator that never reaches production. The PRD gives no measured baseline ("n/a (não existe)" for every metric).

When this ships, a logged-in user can start a 1-30 day (default 14) free trial of a plan with no card, sees `Trialing` and the end date, gets access immediately, can cancel now or at period end, and the status they see follows Stripe within minutes (trial end without a card pauses the subscription). Other modules receive events when a trial is about to end and when a status changes.

## Shape

Reuses the existing `Subscription`/`Plan` entities, `SubscriptionService`, state machine, `AuthGuard`, `EventEmitterService` and the nock-based e2e style instead of a new aggregate; every rule that changes an outcome (duplicate check, status mapping, stale-event check, dedupe, cancel) lives in billing services run by billing e2e tests, with the pure parts (signature check, status map, transitions) also unit-tested.

1. `POST /subscription/trial {priceId, trialDays?}` -> `SubscriptionController` (exists) - AuthGuard gives `userId`; delegates to `SubscriptionService`.
2. `SubscriptionService` (exists) - rejects if the user has any Subscription row (QA-05); resolves `Plan` by `stripePriceId`; asks `IdentityUserApi` (door 4) for the user's e-mail/name.
3. `StripeClient` (new, billing) - creates the Customer and the Subscription (`trial_period_days`, `payment_method_collection=if_required`, `trial_settings[end_behavior][missing_payment_method]=pause`) with Idempotency-Keys derived from the user id; maps Stripe errors to a billing exception.
4. `SubscriptionService` - persists `Subscription` (`Trialing`, `trialEndsAt`, Stripe ids; door 1) and returns it.
5. Stripe -> `POST /billing/stripe/webhook` -> `StripeWebhookController` (new) - verifies `Stripe-Signature` over the raw body, then `StripeWebhookService` (new) inserts `StripeWebhookEvent` (door 2) and applies the event in one transaction: ignores stale events, maps Stripe status to `SubscriptionStatus`, writes the subscription, and emits `billing.subscription.trial-ending` / `billing.subscription.status-changed` through `EventEmitterService` (exists).
6. `GET /subscription/me`, `DELETE /subscription/:id`, `POST /subscription/:id/schedule-cancel` -> `SubscriptionController` (exists) - reads the caller's subscription; cancel/schedule call `StripeClient` first and persist locally only on success.

```mermaid
sequenceDiagram
    participant U as User
    participant C as SubscriptionController
    participant S as SubscriptionService
    participant I as IdentityUserApi
    participant K as StripeClient
    participant H as StripeWebhookController
    participant W as StripeWebhookService
    participant E as EventEmitterService
    U->>C: 1. POST /subscription/trial
    C->>S: startTrial(userId, priceId, trialDays)
    S->>I: 2. getUserContact(userId)
    S->>K: 3. create customer + subscription
    K-->>S: stripe ids, trial_end
    S-->>U: 4. 201 Trialing + trialEndsAt
    K->>H: 5. webhook (signed) - status / trial_will_end
    H->>W: 5. verified event
    W->>S: 5. apply status (Subscription row)
    W->>E: 5. emit trial-ending / status-changed
    U->>C: 6. GET /subscription/me, DELETE, schedule-cancel
    C->>K: 6. cancel in Stripe, then persist
```

**Changes underneath**

| Front | What changes |
| --- | --- |
| domain | `SubscriptionStatus` gains `Paused`. `SubscriptionStateMachineService` branches on it today: add Trialing→Paused, Paused→Active, Paused→Cancelled; `Paused` is NOT in `ACCESS_GRANTED_STATUSES`, `BILLING_OPERATION_ALLOWED_STATUSES` or `USAGE_RECORD_ALLOWED_STATUSES`. Readers of `isUserSubscriptionActive` (identity sign-in via `BillingFacade`/HTTP) therefore refuse a paused user. |
| domain | `scheduleCancel` rejects `Paused` like it rejects `Cancelled`/`Expired`. `processTrialExpiry` (local-only path) refuses a Stripe-backed subscription - Stripe decides. |
| stored data | Nothing to backfill: the new columns are nullable and legacy rows stay local-only (`stripeSubscriptionId` null); the enum gains a value (migration generated with `nx db:generate billing`). |
| readers | `GET /subscription/me`, `isUserSubscriptionActive`, identity sign-in, and the two new domain events. |

```mermaid
erDiagram
    Plan ||--o{ Subscription : "priced by stripePriceId"
    Subscription ||--o{ StripeWebhookEvent : "changed by"
```

New: `Plan.stripePriceId`, `Subscription.stripeCustomerId` / `stripeSubscriptionId` / `stripeEventAt`, and the `StripeWebhookEvent` table (`BillingStripeEvent`). One-way constraints: `StripeWebhookEvent.id` is the Stripe event id (door 2); `Subscription.stripeSubscriptionId` unique and one Stripe-backed subscription per user (door 1).

```mermaid
stateDiagram-v2
    [*] --> Trialing : POST /subscription/trial
    Trialing --> Paused : trial ended, no card (Stripe paused)
    Trialing --> Cancelled : cancel / customer.subscription.deleted
    Trialing --> Active : Stripe active (Monetization slice)
    Paused --> Active : Stripe resumed (Monetization slice)
    Paused --> Cancelled : cancel
```

## Surface

| Route | In | Out | Status | Who |
| --- | --- | --- | --- | --- |
| `POST /subscription/trial` | body `priceId` (string, required), `trialDays` (int 1-30, optional, default 14) | `SubscriptionResponseDto` + `cancelAtPeriodEnd`, `trialEndsAt` | 201; 400 invalid body; 404 `plan_not_found`; 409 `trial_already_used` (body carries `subscriptionId`); 502 `stripe_unavailable` / `user_lookup_unavailable` | logged-in user; others 401 |
| `GET /subscription/me` | - | `{ subscription }` (the DTO, or null) | 200; 401 no token | logged-in user; others 401 |
| `DELETE /subscription/:id` | - | `SubscriptionResponseDto` | 200; 400 invalid transition; 404 not found / not yours; 502 `stripe_unavailable` | owner; others 401 / 404 |
| `POST /subscription/:id/schedule-cancel` | - | `SubscriptionResponseDto` (`cancelAtPeriodEnd: true`) | 200; 400; 404; 502 | owner; others 401 / 404 |
| `POST /billing/stripe/webhook` | raw JSON body, header `Stripe-Signature` | `{ received: true }` | 200 (also duplicate or ignored events); 401 `invalid_signature`; 500 on processing failure so Stripe retries | Stripe only (HMAC-SHA256, 5 min tolerance); anyone else 401 |

Error bodies keep Nest's shape `{ statusCode, message, error }` plus `code` for the coded errors above.

## Landing

| One-way door | Literal shape | Alternative rejected |
| --- | --- | --- |
| 1. Subscription ↔ Stripe link | `stripeCustomerId varchar null`, `stripeSubscriptionId varchar null` UNIQUE, `stripeEventAt timestamp null`; partial unique index on `userId WHERE "stripeSubscriptionId" IS NOT NULL` | unique on `userId` alone - the table is populated and legacy users may have several rows |
| 2. Webhook dedupe table | `BillingStripeEvent(id varchar PK = Stripe event id, type varchar, processedAt timestamp)`, insert in the same transaction as the state change | in-memory/Redis dedupe - lost on restart and not atomic with the write |
| 3. Plan ↔ price | `Plan.stripePriceId varchar null UNIQUE` | price id on Subscription only - plan resolution would have no key (QA-04 stays open: which prices exist is Product's, resolved by data, not code) |
| 4. Identity contract | `IdentityUserApi.getUserContact(userId): Promise<{ email: string; name: string }>` in `@tlc/shared-module/public-api`, HTTP implementation calling identity's `getProfile` with the caller's token (AuthGuard also stores the raw token in CLS as `accessToken`) | billing reading the `User` table - breaks state isolation |
| 5. Domain events | `billing.subscription.trial-ending` `{ userId, subscriptionId, trialEndsAt }` and `billing.subscription.status-changed` `{ userId, subscriptionId, previousStatus, status }`, typed contracts exported from the billing package | untyped event names - consumers would bind to unreviewed shapes |

- No `stripe` SDK dependency (AD-001); no new queue.
- Never create the migration by hand: `nx db:generate billing`, then `nx db:migrate billing`.

## Criteria

### S1: Start a free trial without a card (P0)

A logged-in user posts a `priceId` and gets a Stripe-backed `Trialing` subscription with an end date, immediately granting access.

**Acceptance Criteria**

1. WHEN a logged-in user posts `/subscription/trial` with a known `priceId` THEN the system SHALL create a Stripe Customer and Subscription with `payment_method_collection=if_required`, `trial_settings[end_behavior][missing_payment_method]=pause` and `trial_period_days`, persist `Trialing` with `trialEndsAt` and the Stripe ids, and answer 201 with `status: "Trialing"` and `trialEndsAt`
   - body without a card or payment method → 201; Stripe request carries no `default_payment_method`
2. WHEN `trialDays` is omitted THEN the system SHALL send `trial_period_days=14`
3. IF `trialDays` is outside 1-30 or not an integer THEN the system SHALL answer 400 and call nothing
   - 0 → 400; 1 → 201; 30 → 201; 31 → 400; 14.5 → 400
4. IF `priceId` is missing/empty THEN the system SHALL answer 400; IF no Plan has that `stripePriceId` THEN 404 `plan_not_found` and no Stripe call
5. IF the user already has any Subscription row (any status, any plan, local or Stripe) THEN the system SHALL answer 409 `trial_already_used` with the existing `subscriptionId` and make no Stripe call
   - same plan active → 409; other plan cancelled → 409; other user's subscription → 201
6. WHEN the trial is created THEN `isUserSubscriptionActive(userId)` SHALL be true
7. IF Stripe fails (5xx, network error, 4xx) THEN the system SHALL answer 502 `stripe_unavailable` and persist nothing; IF identity cannot return the user THEN 502 `user_lookup_unavailable` and no Stripe call
8. WHEN the same request is retried after a Stripe or local-save failure THEN the system SHALL reuse the same Stripe Idempotency-Keys (`customer-<userId>`, `trial-<userId>-<priceId>-<trialDays>`) so Stripe returns the same objects and exactly one local row results
   - two concurrent posts → one 201, the other 201 with the same subscription id or 409; never two rows (door 1 unique index is the mechanism)
9. IF a request has no or an invalid bearer token THEN the system SHALL answer 401

### S2: See my subscription and cancel it (P0)

The user sees status and trial end, and cancels now or at period end against Stripe.

**Acceptance Criteria**

1. WHEN a logged-in user calls `GET /subscription/me` THEN the system SHALL answer 200 with `{ subscription }` carrying `status` (`Trialing`, `Active`, `Paused`, `Cancelled`, …), `trialEndsAt` and `cancelAtPeriodEnd`
2. WHEN the user has no subscription THEN the system SHALL answer 200 `{ "subscription": null }`
3. WHEN the owner calls `DELETE /subscription/:id` on a Stripe-backed subscription THEN the system SHALL call Stripe `DELETE /v1/subscriptions/<id>` and, on success, persist `Cancelled` with `canceledAt` and answer 200
4. WHEN the owner calls `POST /subscription/:id/schedule-cancel` on a Stripe-backed subscription THEN the system SHALL call Stripe update with `cancel_at_period_end=true`, persist `cancelAtPeriodEnd=true`, keep status and access, and answer 200
   - Trialing with scheduled cancel → still `Trialing`, `isUserSubscriptionActive` true
5. IF Stripe rejects or is unreachable on cancel or schedule-cancel THEN the system SHALL answer 502 `stripe_unavailable` and leave the local row unchanged
6. IF the subscription belongs to another user or does not exist THEN the system SHALL answer 404 and call nothing in Stripe
7. IF the subscription is `Cancelled`, `Expired` or `Paused` and the caller schedules cancel, or is already `Cancelled` and the caller cancels THEN the system SHALL answer 400 and call nothing in Stripe
   - cancelling a `Paused` subscription → 200 (allowed transition)
8. WHEN a subscription has no `stripeSubscriptionId` (legacy local row) THEN cancel and schedule-cancel SHALL keep today's local-only behaviour
9. WHILE the status is `Paused` the system SHALL answer `isUserSubscriptionActive` false

### S3: Stay in sync with Stripe and emit triggers (P0/P1)

Verified, deduplicated, ordered webhooks drive status and emit events.

**Acceptance Criteria**

1. IF the `Stripe-Signature` header is missing, malformed, signed with another secret, over a modified body, or older than 5 minutes THEN the system SHALL answer 401 `invalid_signature` and change nothing
2. WHEN a valid `customer.subscription.updated` or `customer.subscription.deleted` arrives for a known `stripeSubscriptionId` THEN the system SHALL set the local status by this map and store `stripeEventAt = event.created`: `trialing`→Trialing, `active`→Active, `paused`→Paused, `canceled`→Cancelled, `past_due`→PastDue, `unpaid`→Suspended, `incomplete_expired`→Expired, `incomplete`→Inactive; and mirror `cancel_at_period_end`, `trial_end`, `canceled_at`
   - trial ends without card: `trialing`→`paused` event → local `Paused`, `isUserSubscriptionActive` false, no invoice or payment rows created
3. WHEN a Stripe-backed subscription is cancelled in Stripe (event only, no local call) THEN the local status SHALL become `Cancelled` with no user action
4. WHEN an event whose id was already processed arrives again THEN the system SHALL answer 200, change nothing and emit nothing
5. IF an event's `created` is older than the subscription's `stripeEventAt` THEN the system SHALL answer 200, record the event id and not change the status
   - events delivered `paused`(t=2) then `trialing`(t=1) → stays `Paused`
6. WHEN the applied status differs from the previous one THEN the system SHALL emit `billing.subscription.status-changed` once with `{ userId, subscriptionId, previousStatus, status }`; an update that does not change the status emits nothing
7. WHEN `customer.subscription.trial_will_end` arrives for a Trialing subscription THEN the system SHALL emit `billing.subscription.trial-ending` once with `{ userId, subscriptionId, trialEndsAt }` and not change the status; with no listener registered the request still answers 200
8. IF the event type is unknown, or the Stripe subscription id matches no local row THEN the system SHALL answer 200 and log it, changing nothing
9. IF applying an event throws THEN the system SHALL answer 500, roll back (no dedupe row, no status change) so Stripe's retry processes it again
10. WHEN the status changes through a webhook THEN the stored status SHALL NOT be validated against the transition table (Stripe is the truth), but an unmapped Stripe status SHALL be logged and ignored with 200

### S4: Configuration and wiring (P0, closes with S1)

Billing needs keys and an identity URL without breaking other modules.

**Acceptance Criteria**

1. The system SHALL read `BILLING_STRIPE_SECRET_KEY`, `BILLING_STRIPE_WEBHOOK_SECRET`, `BILLING_STRIPE_BASE_URL` (default: Stripe's public API host) and `BILLING_IDENTITY_API_URL` through billing's zod config, and never log the key, the signature or the webhook secret
2. IF a required Stripe variable is missing THEN startup SHALL fail with `ConfigException`
3. The test `.env.local` files (root, `app/billing-api`, `app/monolith`) SHALL carry fake values so every existing suite still starts

## Out of scope

| Excluded | Why |
| --- | --- |
| Card collection, trial→paid conversion, resume of a paused subscription by adding a card | Monetization slice (PRD) |
| Payment methods API, recurring charges, dunning, invoices for users | PRD out of scope; `PaymentGatewayClient` and the dunning code stay untouched |
| Sending the "trial ending" notification | PRD: V1 only emits the event; the channel does not exist (QA-06) |
| Seeding/admin of Plans and their `stripePriceId` | QA-04 pending with Product; rows are inserted by data/migration outside this change |
| Multi-currency pricing logic | Foundation only: currency lives in the Stripe price |
| Stripe Customer Portal, tax, disputes | PRD |
| Replacing `POST /subscription` | Kept as is (decisions.md 1); its removal is a later decision |
| Reconciliation cron against Stripe | Webhooks are the PRD mechanism |

## Assumptions

| Assumption | Chosen default | Rationale | Confirmed? |
| --- | --- | --- | --- |
| Start-trial route | new `POST /subscription/trial` | existing route and tests untouched | n |
| Stripe client | raw REST over axios, no SDK | AD-001 | n |
| Webhook processing | synchronous, Stripe retries on non-2xx | decisions.md 3 | n |
| No subscription on read | 200 `{ subscription: null }` | decisions.md 4 | n |
| Non-owner cancel | 404 | decisions.md 5 | n |
| Identity data | `IdentityUserApi` forwarding caller token | decisions.md 6 | n |
| One trial per user | any Subscription row blocks | decisions.md 7 | n |
| 3-day warning | Stripe `trial_will_end`; trials shorter than 3 days get it at creation, as Stripe does | decisions.md 8 | n |
| Customer orphan after a failure past Stripe's 24h idempotency window | accepted; Customer carries `metadata.userId` so it can be found | cheap, rare | n |
| Paused status | new `Paused` enum value | decisions.md 9 | n |

**Open questions:** none blocking. QA-04 (which prices launch) `blocks go-live`, not the build; QA-06 and QA-07 are outside V1.

## Differences from the source

None - the PRD is the request, not a visual capture; each of its sentences lands on a criterion above or an Out of scope row.

## Sources

- `.specs/features/issue/request.md` (PRD v0.2, 11/06/2026) - binding - scope, EARS stories, resolved QA-01/02/03/05
- `docs/CODING-PATTERNS.md`, `docs/integration-patterns.md` (client encapsulation, webhook signature check, no secrets in logs)

## Build notes (not criteria)

- Gates per slice: `npx nx test:unit billing`, `yarn db:migrate:all` then `yarn test:e2e billing`, `nx lint:check billing`, `nx build billing-api`.
- e2e: nock the Stripe base URL and the identity URL; sign webhooks in the test with the configured secret; add `StripeWebhookEvent` to `Tables` and its folder to the datasource entity globs; `createNestApp` must enable `rawBody` (and `app/billing-api/main.ts` / the monolith the same).
- Unit specs go in `package/billing/<aggregate>/__test__/*.spec.ts` (signature verifier, status map, state machine transitions).
- Shared `HttpClient` has only `get`; the Stripe client may use `HttpService` directly and keeps all URLs, auth and error mapping to itself.
