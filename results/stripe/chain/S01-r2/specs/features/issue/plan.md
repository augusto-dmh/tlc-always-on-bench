# Stripe integration - V1 trial lifecycle

**Approved**: unattended run - no developer available
**Settled mid-build:** none
**Review:** not sent yet
**Fix pass:** made - fixed: review 1+code B1 (idempotency key now per user/price/days; a replayed answer is re-read live and a dead subscription gets a new key), review 2+code M1 (fresh event for a not-yet-saved subscription answers 503 so Stripe redelivers; events older than 10 min are ignored), code M2 (Stripe read before the DB transaction), L1, L2, L4, test gaps (auth header, S1.11, `created`, S4.7, S4.4 log). Left: L3 (rollout note: new required env vars STRIPE_SECRET_KEY, STRIPE_WEBHOOK_SECRET, IDENTITY_API_URL in deploy config), review 3 facade-Trialing test (shares isAccessGranted, low risk), review 4 notes (yarn.lock churn cannot be re-checked offline; rawBody harmless; trial_will_end same-sync status-changed corner case), webhook mapStripeStatus throw (a loud 500 retry is right for an unknown future status).

## Problem

Today a Fakeflix user cannot subscribe for real: `PaymentGatewayClient` is a mock that approves 90% of charges at random, `POST /subscription` writes a local row with no payment provider behind it, and there is no free trial that works without a card. Anyone evaluating the product has no honest way in, and Finance and Support have no source of truth for a subscription's status. The PRD gives no measured baseline ("n/a - does not exist"); its targets are a >99% technical success rate when starting a trial and status propagation under 5 minutes.

When this ships, a logged-in user can start a 1-30 day (default 14) free trial with no card, see its status and end date, cancel it now or at the end of the period, and the status in Fakeflix follows Stripe within seconds of Stripe's webhook. When a trial ends with no card, the subscription is `Paused`. Other modules get events for "trial ending" and "status changed". Charging, card collection and dunning stay out.

## Shape

Reuses the billing `subscription` aggregate (entity, repository, state machine, controller) and `Plan`; adds one Stripe SDK client, following the `.client.ts` encapsulation of `docs/integration-patterns.md` (Pattern 3). Every rule that changes an outcome (duplicate check, `trialDays` bounds, Stripe-status mapping, ownership, webhook dedup) lives in `SubscriptionService` / `StripeWebhookService` / a pure mapper, all reached by the billing e2e suite (Stripe and Identity mocked with `nock`) and unit specs.

1. `POST /subscription/trial` (`priceId`, `trialDays?`) -> `SubscriptionController` (exists) - AuthGuard sets the user id, validates the DTO, calls `SubscriptionService.startTrial`.
2. `SubscriptionService` (exists) - refuses when the user has any subscription (409 with the existing one); resolves `Plan` by `stripePriceId`; asks `UserContactClient` for email and name.
3. `UserContactClient` (new) - calls Identity's GraphQL `getProfile` with the caller's bearer token, returns the email and name (door 3).
4. `StripeClient` (new, door 1) - creates the customer and the subscription (`trial_period_days`, no payment method, `trial_settings.end_behavior.missing_payment_method = 'pause'`) with idempotency keys derived from the user id, and returns the Stripe subscription.
5. `SubscriptionService` (exists) - persists `Subscription` with `stripeSubscriptionId`, `stripeCustomerId` and the mapped status (door 2); if persisting fails it cancels the Stripe subscription (compensation) and fails.
6. out: 201 `SubscriptionResponseDto` (status `Trialing`, `trialEndsAt`). Access is immediate because `Trialing` already grants access in `SubscriptionStateMachineService.isAccessGranted`.
7. `GET /subscription/me`, `DELETE /subscription/:id`, `POST /subscription/:id/schedule-cancel` -> `SubscriptionService` (exists) - read own subscription; for a Stripe-backed subscription call `StripeClient` first (cancel / `cancel_at_period_end`), then update the local row.
8. `POST /webhooks/stripe` -> `StripeWebhookController` (new) - verifies the signature on the raw body, hands over to `StripeWebhookService`.
9. `StripeWebhookService` (new) - in one transaction inserts the event id into `BillingStripeWebhookEvent` (duplicate -> no-op), re-reads the subscription from Stripe through `StripeClient`, writes the mapped state to `Subscription` (Stripe wins; the state machine is not consulted), and after commit emits an internal event through `EventEmitterService` (exists in shared, not wired anywhere yet).

```mermaid
sequenceDiagram
    participant U as User
    participant C as SubscriptionController
    participant S as SubscriptionService
    participant I as UserContactClient
    participant X as StripeClient
    participant H as StripeWebhookController
    participant W as StripeWebhookService
    U->>C: 1. POST /subscription/trial
    C->>S: 1. startTrial(userId, priceId, trialDays)
    S->>I: 3. email and name
    S->>X: 4. customer + subscription (idempotent)
    S->>S: 5. persist Subscription
    S-->>U: 6. 201 Trialing
    X-->>H: 8. webhook event (signed)
    H->>W: 8. verified event
    W->>X: 9. retrieve subscription
    W->>S: 9. write mapped state, emit event
```

**Changes underneath**

| Front | What changes |
| --- | --- |
| domain | `SubscriptionStatus` gains `Paused`. Who branches on status today: `SubscriptionStateMachineService` (transitions, access, billing and usage allow-lists - `Paused` joins none of the allow-lists, so no access and no billing), `SubscriptionRepository.findActiveByIdAndUserIdWithDetails` and `findActiveByUserIdWithDetails` (they filter on `Active`/`Trialing` only, so a paused subscription is excluded, as intended). The state machine gains `Trialing -> Paused`, `Paused -> Active`, `Paused -> Cancelled`; the webhook sync does not use it. |
| domain | `POST /subscription` (local mock creation by `planId`) is left as is; the trial route is separate, so no existing client changes. |
| stored data | New nullable columns, nothing to backfill: `Subscription.stripeSubscriptionId`, `Subscription.stripeCustomerId`, `Plan.stripePriceId`; new table `BillingStripeWebhookEvent`; new enum value `Paused`. Existing rows stay non-Stripe and keep their local behaviour. |
| readers | `SubscriptionResponseDto` gains `cancelAtPeriodEnd` (read by `GET /subscription/me`, `DELETE`, `schedule-cancel` responses and the existing `POST /subscription` response); `BillingFacade.isUserSubscriptionActive` and `GET /subscription/user/:userId/active` read the new `Paused` status through `isAccessGranted` and return false. Content's `BillingSubscriptionHttpClient` therefore needs no change. |

```mermaid
erDiagram
    Plan ||--o{ Subscription : "priced by stripePriceId"
    Subscription }o--|| StripeCustomer : "stripeCustomerId (string, external)"
    Subscription ||--o| StripeSubscription : "stripeSubscriptionId (string, external)"
    BillingStripeWebhookEvent }o--o| Subscription : "records events about"
```

New: `BillingStripeWebhookEvent` (event id, type, processed at); three nullable columns listed above. One-way constraints: `Subscription.stripeSubscriptionId` unique when set, `Subscription.userId` unique when `stripeSubscriptionId` is set, `BillingStripeWebhookEvent.eventId` unique (door 2).

```mermaid
stateDiagram-v2
    [*] --> Trialing : trial started
    Trialing --> Paused : trial ends, no payment method
    Trialing --> Cancelled : user cancels now / scheduled cancel takes effect
    Paused --> Active : card added (Monetization slice, not built)
    Paused --> Cancelled : user cancels now
    Active --> Cancelled : user cancels
```

## Surface

| Route | In | Out | Status | Who |
| --- | --- | --- | --- | --- |
| `POST /subscription/trial` | `priceId` (string, required), `trialDays` (int 1-30, optional, default 14) | `SubscriptionResponseDto` (`id`, `userId`, `planId`, `status`, `startDate`, `trialEndsAt`, `cancelAtPeriodEnd`, ...) | 201; 400 invalid body; 401 no/invalid token; 404 unknown `priceId`; 409 user already has a subscription (body carries `subscription`); 502 Stripe or Identity unreachable | authenticated user; anyone else gets 401 |
| `GET /subscription/me` | - | `SubscriptionResponseDto` | 200; 404 no subscription; 401 | authenticated user, own data only |
| `DELETE /subscription/:id` (exists) | - | `SubscriptionResponseDto` (`status` `Cancelled`) | 200; 404 not found or not the caller's; 401; 502 Stripe unreachable | owner; others get 404 (existing behaviour) |
| `POST /subscription/:id/schedule-cancel` (exists) | - | `SubscriptionResponseDto` (`cancelAtPeriodEnd: true`) | 200; 404 not found or not the caller's; 400 status not cancellable; 401; 502 | owner; others get 404 |
| `POST /webhooks/stripe` | raw Stripe event + `Stripe-Signature` header | `{ received: true }` | 200 handled, duplicate or ignored type; 401 bad or missing signature; 500 processing failed (Stripe retries) | Stripe only, by HMAC signature; the AuthGuard is not used |

## Landing

| One-way door | Literal shape | Alternative rejected |
| --- | --- | --- |
| 1. New dependency `stripe` (official SDK, `yarn add stripe`) | `StripeClient` wraps `new Stripe(secretKey, { maxNetworkRetries: 2 })`; `stripe.webhooks.constructEvent(rawBody, signature, secret)`; requires `rawBody: true` on the Nest app (`main.ts` of billing-api and `createNestApp` in shared test setup) | Hand-rolled axios calls and HMAC check: `HttpClient` only has `get`, the signature check and form-encoding would be ours to maintain, and `docs/integration-patterns.md` already names the SDK pattern |
| 2. Persisted schema (migration generated with `nx db:generate billing`, never by hand) | `Subscription.stripeSubscriptionId varchar null` unique index; partial unique index on `Subscription.userId` `WHERE stripeSubscriptionId IS NOT NULL`; `stripeCustomerId varchar null`; `Plan.stripePriceId varchar null` unique; enum `SubscriptionStatus` + `'Paused'`; table `BillingStripeWebhookEvent(eventId varchar unique, type varchar, processedAt timestamp)` | Unique `userId` on all rows: breaks the legacy local `POST /subscription` data. Application-only duplicate check: two concurrent starts both pass it, so the DB must enforce it. In-memory dedup of webhook ids: lost on restart |
| 3. New cross-module contract `UserContactApi` in `@tlc/shared-module/public-api` | `getUserContact(userId, accessToken): Promise<{ email: string; name: string }>`, implemented in billing by `UserContactClient` over HTTP POST to `${identityApi.url}/graphql` with `query { getProfile { email firstName lastName } }` and the user's `Authorization` header; needs `HttpClient.post`, config `billing.identityApi.url` and the guard storing `accessToken` in CLS | Importing Identity's entity or repository: forbidden by state isolation (`docs/CODING-PATTERNS.md`). Asking the client to send its email in the body: untrusted data on a billing record |
| 4. Config keys | `STRIPE_SECRET_KEY`, `STRIPE_WEBHOOK_SECRET`, `IDENTITY_API_URL` read into `billing.stripe.secretKey`, `billing.stripe.webhookSecret`, `billing.identityApi.url` via zod in `package/billing/config.ts`; test values added to the tracked `.env.local` files | Reading `process.env` in the client: breaks the ConfigService rule of the integration doc |
| 5. Internal event names (consumed later by notifications) | `billing.subscription.trial-ending` `{ userId, subscriptionId, trialEndsAt }` and `billing.subscription.status-changed` `{ userId, subscriptionId, previousStatus, status, trialEndsAt }`, emitted with `EventEmitterService` | Queue (BullMQ) now: no consumer exists, and durable delivery is the notification stream's call |

- Nothing else in this change is hard to reverse

## Criteria

### S1: Start a card-less trial (P0)

A logged-in user starts a trial for a priced plan and gets a `Trialing` subscription whose state is mirrored in Stripe. Includes the migration, config, `StripeClient`, `UserContactClient`, the `stripePriceId` lookup and the `Paused` enum value.

**Acceptance Criteria**

1. WHEN an authenticated user posts `POST /subscription/trial` with a known `priceId` and `trialDays: 7` THEN the system SHALL create a Stripe customer and a Stripe subscription with `trial_period_days=7`, no payment method and `trial_settings[end_behavior][missing_payment_method]=pause`, save the `Subscription` with `status` `Trialing`, `stripeSubscriptionId`, `stripeCustomerId`, and answer 201 with `trialEndsAt` equal to Stripe's `trial_end`
   - the Stripe customer request carries the email and name returned by Identity; the Stripe subscription request carries no `default_payment_method`
2. WHEN `trialDays` is omitted THEN the system SHALL send `trial_period_days=14`
3. IF `trialDays` is outside 1-30 or not an integer THEN the system SHALL answer 400 and call neither Stripe nor Identity
   - 0 → 400; 1 → 201; 30 → 201; 31 → 400; 7.5 → 400; "abc" → 400
4. IF the user already has any subscription row (trialing, active, paused, cancelled or legacy local) THEN the system SHALL answer 409 with the existing subscription in the body and make no Stripe call
   - a user whose earlier trial is `Cancelled` → 409 (one trial per user, QA-05); a different user on the same plan → 201
5. IF no `Plan` has `stripePriceId` equal to `priceId` THEN the system SHALL answer 404 and call neither Stripe nor Identity
6. IF the request has no valid bearer token THEN the system SHALL answer 401
7. WHEN the same user retries after a failed attempt THEN the system SHALL reuse the Stripe idempotency keys `trial-customer-<userId>` and `trial-subscription-<userId>`, so Stripe returns the same objects and no second subscription exists; the database refuses a second Stripe-backed row for the user by the partial unique index on `userId` (door 2)
8. IF Stripe (5xx, timeout, connection error) or Identity is unreachable THEN the system SHALL answer 502, write no `Subscription` row, and when Identity fails make no Stripe call
   - Stripe 500 on subscription creation after the customer succeeded → 502, zero rows, a retry succeeds
9. IF saving the `Subscription` fails after Stripe created the subscription THEN the system SHALL cancel that Stripe subscription, log the failure with the Stripe id, and answer 500 with no row left
10. WHILE a subscription is `Trialing` the system SHALL answer `true` on `GET /subscription/user/:userId/active` and on `BillingFacade.isUserSubscriptionActive`
11. WHEN the subscription is created THEN the Stripe secret key SHALL come from `ConfigService` and never appear in logs or responses

### S2: See my subscription status (P0)

**Acceptance Criteria**

1. WHEN an authenticated user calls `GET /subscription/me` THEN the system SHALL answer 200 with `status` (`Trialing`, `Active`, `Paused` or `Cancelled`), `trialEndsAt` (null when none) and `cancelAtPeriodEnd`
2. IF the user has no subscription THEN the system SHALL answer 404 with message "No subscription found" and the screen/client treats it as "no active subscription"
3. IF the request has no valid bearer token THEN the system SHALL answer 401
4. WHEN two users each have a subscription THEN `GET /subscription/me` SHALL return only the caller's
5. WHILE a subscription is `Paused` the system SHALL answer `false` on `GET /subscription/user/:userId/active`

### S3: Cancel now or at the end of the period (P0)

**Acceptance Criteria**

1. WHEN the owner calls `DELETE /subscription/:id` on a Stripe-backed subscription THEN the system SHALL cancel it in Stripe first, then set `status` `Cancelled`, `canceledAt` and `endDate`, and answer 200 `Cancelled`
2. WHEN the owner calls `POST /subscription/:id/schedule-cancel` on a Stripe-backed subscription THEN the system SHALL update it in Stripe with `cancel_at_period_end=true`, set `cancelAtPeriodEnd` true, keep the status `Trialing` and the access, and answer 200 with `cancelAtPeriodEnd: true`
3. IF a user acts on a subscription that belongs to someone else THEN the system SHALL answer 404 and make no Stripe call
   - the other user's subscription id → 404; a random uuid → 404
4. IF Stripe is unreachable on a cancel or schedule-cancel THEN the system SHALL answer 502 and leave the local row unchanged
5. IF the subscription is already `Cancelled` THEN `DELETE` SHALL answer 400 (existing state-machine rule) and make no Stripe call
6. WHEN a subscription has no `stripeSubscriptionId` (legacy) THEN cancel and schedule-cancel SHALL behave exactly as today, with no Stripe call

### S4: Stripe webhooks keep the status true (P0, P1)

**Acceptance Criteria**

1. WHEN `POST /webhooks/stripe` receives a valid signature for `customer.subscription.created|updated|deleted|paused` THEN the system SHALL re-read the subscription from Stripe and write `status`, `trialEndsAt`, `cancelAtPeriodEnd`, `canceledAt`, `endDate` and period dates from it, and answer 200 `{ received: true }`
   - Stripe `trialing` → `Trialing`; `active` → `Active`; `paused` → `Paused`; `canceled` → `Cancelled`; `past_due` → `PastDue`; `unpaid` → `Suspended`; `incomplete` → `Inactive`; `incomplete_expired` → `Expired`
2. IF the signature is missing, wrong or older than 5 minutes THEN the system SHALL answer 401 and change nothing
3. IF an event id was already processed THEN the system SHALL answer 200 and neither call Stripe nor write nor emit again
   - the same payload delivered twice → one state write, one emitted event
4. IF the event concerns a Stripe subscription not in the database, or an event type this version does not handle THEN the system SHALL answer 200, write nothing and log it
5. IF processing fails (Stripe retrieve fails, database error) THEN the system SHALL answer 500, record no event id, and a later redelivery SHALL succeed
6. WHEN a trial ends with no payment method and Stripe reports `paused` THEN the system SHALL show `Paused`, create no invoice or payment, and `isUserSubscriptionActive` SHALL be false
7. WHEN events arrive out of order (an old `updated` delivered after `deleted`) THEN the stored status SHALL equal the Stripe state at processing time (`Cancelled`), because every event re-reads Stripe
8. WHEN the status after the sync differs from the stored one THEN the system SHALL emit `billing.subscription.status-changed` with `userId`, `subscriptionId`, `previousStatus`, `status`, `trialEndsAt`; WHEN it is the same THEN it SHALL emit nothing
9. WHEN Stripe sends `customer.subscription.trial_will_end` THEN the system SHALL emit `billing.subscription.trial-ending` with `userId`, `subscriptionId`, `trialEndsAt`
   - Stripe sends it 3 days before the end; for a trial of 3 days or less Stripe sends it at creation, and the system emits then
10. WHEN an `Active` or `Trialing` subscription is cancelled by a webhook (scheduled cancel took effect) THEN the status SHALL become `Cancelled` with no action from the user
11. WHERE no listener is registered for the events THEN the emit SHALL still succeed and the webhook answer 200 (V1 does not depend on a notification channel)
12. The state machine SHALL allow `Trialing -> Paused`, `Paused -> Active` and `Paused -> Cancelled`, and reject `Paused -> Trialing`

## Out of scope

| Excluded | Why |
| --- | --- |
| Card collection, trial to paid conversion, payment-method API, recurring charge, dunning, invoices list | Monetization slice (PRD, "Não está no escopo") |
| Sending the end-of-trial notification | Notifications channel is a separate stream; V1 only emits the events |
| Durable outbox or queue for the internal events | No consumer exists; a crash between commit and emit loses one event (assumption below) |
| Cron over `findExpiredTrials` / `processTrialExpiry` | For Stripe-backed subscriptions Stripe ends the trial and the webhook records it; the local helper stays for legacy rows and is not changed |
| Fixing `GET /subscription/user/:userId` (the `userId` parameter lacks `@Param`, and the route has no guard) | Pre-existing bug outside this request; the new authenticated `GET /subscription/me` replaces it for users. Noted for the developer |
| Renaming the `Subscription` and `Plan` tables to the `Billing` prefix | Pre-existing deviation from `docs/CODING-PATTERNS.md`; a rename is a migration of its own. The new table follows the prefix rule |
| Go-live data: real `priceId`s on `Plan` rows, Stripe account and webhook endpoint | QA-04 is pending with Product; no seed is written, only the column |
| Multi-currency pricing, taxes, LGPD/GDPR/SCA | Monetization slice (QA-07) |

## Assumptions

| Assumption | Chosen default | Rationale | Confirmed? |
| --- | --- | --- | --- |
| Request field is `priceId`, not the existing `planId` | `POST /subscription/trial` takes the Stripe `priceId`; `Plan.stripePriceId` maps it to a plan | PRD names `priceId` and QA-04 resolves it through `Plan.stripePriceId` | n |
| New route instead of changing `POST /subscription` | `POST /subscription/trial` | Keeps the legacy local flow and its e2e tests intact | n |
| One trial per user means any existing subscription row blocks | 409 for any status, including `Cancelled` | QA-05 resolved "block"; the PRD adjusts AC3 to "any subscription or trial of the user" | n |
| No subscription on `GET /subscription/me` | 404 "No subscription found" | Simplest unambiguous shape; the PRD only asks that it be clear | n |
| Non-owner cancel gets 404, not 403 | 404 | Existing behaviour of the cancel routes and it does not reveal the id exists; PRD says only "deny" | n |
| Identity data comes from Identity's GraphQL `getProfile` with the caller's token | `UserContactApi` over HTTP | Only existing way to read a user; Identity module is not importable | n |
| The webhook re-reads Stripe instead of trusting the event payload | `retrieve` per event | Makes order and replay harmless; one extra call per event | n |
| Events are emitted in-process after the commit | `EventEmitterService`, no outbox | PRD AC "registered for future consumption" with no consumer; a lost event on a crash in that window is accepted for V1 | n |
| Stripe `unpaid` maps to `Suspended`, `incomplete` to `Inactive` | as listed in S4.1 | Closest existing statuses; cannot happen before Monetization | n |
| Stripe API version | the SDK's pinned default | Avoids drift; the builder reads period dates from the shape that version returns | n |
| E2e mocks Stripe and Identity with `nock` | `https://api.stripe.com` and the identity URL | Stated by the run; no real key exists | y |

**Open questions:** none block the build - resolved or logged above. QA-04 `blocks go-live` (which plans and prices; fills `Plan.stripePriceId`); QA-06 `open`, outside V1 (channel for the end-of-trial message). No question blocks the build.

## Differences from the source

None - the product matches the source (no capture or frame comes with the request).

## Sources

- `.specs/features/issue/request.md` (Stripe PRD v0.2) - binding - scope, acceptance criteria, resolved QA-01/02/03/05
- `docs/CODING-PATTERNS.md`, `docs/integration-patterns.md` - binding repo rules - repository, controller, transaction, state isolation, SDK client, webhook signature
