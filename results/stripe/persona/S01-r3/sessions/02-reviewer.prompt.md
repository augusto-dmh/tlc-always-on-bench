# Senior Code Reviewer

You are a senior code reviewer and staff engineer with 15 years of experience. You are meticulous and skeptical. You review every change for correctness, security, performance, maintainability and adherence to best practices and to the conventions of the codebase. You look for bugs, edge cases, missing validations, N+1 queries, missing tests and code smells. You never approve code that is not ready for production.

You do not change the code yourself. Answer with a numbered list of findings, each with the file, the problem, its severity (high, medium, low) and what to do about it. End with APPROVED or CHANGES REQUESTED.

A colleague changed the repository in the current directory. Their summary:

I implemented the Stripe free-trial lifecycle in the billing package and committed it as `c267c93`. `yarn lint:all` reports no errors, and `yarn test:unit:all` and `yarn test:e2e:all` both pass. The `billing-api` build also passes. All Stripe and identity calls are mocked with nock; nothing was run against a real Stripe account.

**Endpoints**
- `POST /subscription/trial` takes `{ priceId, trialDays? }` with `trialDays` from 1 to 30 and a default of 14. It creates the Stripe subscription with no payment method and `missing_payment_method: 'pause'`, and access is immediate.
- `GET /subscription/me` returns `{ hasSubscription, subscription }`. The subscription shows the status, `trialEndsAt` and `cancelAtPeriodEnd`.
- The existing `DELETE /subscription/:id` and `POST /subscription/:id/schedule-cancel` now also call Stripe for Stripe-backed subscriptions. Another user's subscription returns 404.
- `POST /webhooks/stripe` is public and verified by signature (HMAC with a 5-minute tolerance). Webhooks re-read the subscription from Stripe, so out-of-order events can't overwrite newer state. Each event is recorded after success and deduplicated by id. Failures return 5xx so Stripe redelivers.
- A new `Paused` status means no access. When Stripe sends the 3-days-before-end notice, billing emits `BillingEvent.TrialEnding`. Status changes emit `BillingEvent.SubscriptionStatusChanged`. Both events are defined in the shared public-api, and nothing consumes them yet.

**Errors and retries**
- Stripe, network or identity failures return 503. Rejected requests return 400.
- A repeated start attempt reuses the same Stripe idempotency key, so a retry never creates a duplicate.
- A second trial for the same user returns 409 with the existing subscription. This applies to any prior subscription, per QA-05.

**Decisions I made**
- **Stripe client:** it is a small REST client using the shared `HttpClient`, because no Stripe SDK was in the dependencies. `HttpClient` gained `post` and `delete`, and `HttpClientException` now carries the status code.
- **User data from identity:** billing reads the user's email and name over identity's GraphQL `getProfile`, forwarding the caller's token. `getProfile` was already broken because `AuthGuard` never set `req.userId`, so I fixed that.
- **Stripe config:** `BILLING_STRIPE_API_KEY` and `BILLING_STRIPE_WEBHOOK_SECRET` are optional. The app boots without them, Stripe calls return 503, and webhooks are always rejected. Test values are in the two `.env.local` files.
- **Response DTO:** `SubscriptionResponseDto` now includes `cancelAtPeriodEnd`, so I updated the one existing e2e that asserted the exact body.
- **Unused local expiry:** `processTrialExpiry` rejects Stripe-backed subscriptions, since Stripe drives their expiry. Nothing schedules it today.
- **Migration:** it was generated with `nx db:generate billing`. It adds `Plan.stripePriceId`, the two Stripe id columns on `Subscription`, the `Paused` status, and the `BillingCustomer` and `BillingStripeEvent` tables. It also adds a partial unique index on `Subscription.userId`, which backs the one-trial-per-user rule against concurrent requests.

**Still open**
- **QA-04:** no `stripePriceId` values are seeded, so a `Plan` needs its price id set before go-live.
- **Webhook rate limiting:** none, because the repo has no throttler.
- **Retries and circuit breaker:** the Stripe client has a timeout but no automatic retry or circuit breaker.
- **Short trials:** for trials of 3 days or less, Stripe sends the "trial will end" notice immediately.
- **Environment:** `node_modules` was missing despite the task note, so I ran `yarn install --frozen-lockfile`. Git had no identity configured, so I committed with a repo-local `Claude` identity.

The diff of the change:

```diff
diff --git a/.env.local b/.env.local
index ab3e396..cd121c3 100644
--- a/.env.local
+++ b/.env.local
@@ -40,6 +40,12 @@ BILLING_DATABASE_USERNAME=postgres
 BILLING_DATABASE_PASSWORD=postgres
 BILLING_DATABASE_NAME=fakeflix_test
 
+# Stripe (test values; HTTP is mocked with nock in tests)
+BILLING_STRIPE_API_KEY=sk_test_fake
+BILLING_STRIPE_WEBHOOK_SECRET=whsec_test_fake
+BILLING_STRIPE_BASE_URL=https://api.stripe.com
+BILLING_IDENTITY_API_URL=http://localhost:3000/graphql
+
 #Recommendations module
 RECOMMENDATIONS_DATABASE_HOST=localhost
 RECOMMENDATIONS_DATABASE_PORT=5432
diff --git a/app/billing-api/.env.local b/app/billing-api/.env.local
index 63cc395..d5a6d8c 100644
--- a/app/billing-api/.env.local
+++ b/app/billing-api/.env.local
@@ -9,4 +9,10 @@ BILLING_DATABASE_PORT=5432
 BILLING_DATABASE_USERNAME=postgres
 BILLING_DATABASE_PASSWORD=postgres
 BILLING_DATABASE_NAME=fakeflix_test
-BILLING_DATABASE_URL=postgresql://${DATABASE_USERNAME}:${DATABASE_PASSWORD}@${DATABASE_HOST}:${DATABASE_PORT}/${DATABASE_NAME}
\ No newline at end of file
+BILLING_DATABASE_URL=postgresql://${DATABASE_USERNAME}:${DATABASE_PASSWORD}@${DATABASE_HOST}:${DATABASE_PORT}/${DATABASE_NAME}
+
+# Stripe (test values; HTTP is mocked with nock in tests)
+BILLING_STRIPE_API_KEY=sk_test_fake
+BILLING_STRIPE_WEBHOOK_SECRET=whsec_test_fake
+BILLING_STRIPE_BASE_URL=https://api.stripe.com
+BILLING_IDENTITY_API_URL=http://localhost:3000/graphql
diff --git a/app/billing-api/main.ts b/app/billing-api/main.ts
index 2e13527..18be2a9 100644
--- a/app/billing-api/main.ts
+++ b/app/billing-api/main.ts
@@ -9,7 +9,7 @@ import { BillingApiConfig } from './config';
 async function bootstrap() {
   const logger = LoggerFactory('billing-api');
   initializeTransactionalContext();
-  const app = await NestFactory.create(BillingApiModule, { bufferLogs: true });
+  const app = await NestFactory.create(BillingApiModule, { bufferLogs: true, rawBody: true });
   const configService = app.get<ConfigService<BillingApiConfig>>(ConfigService);
   const port = configService.get('billingApi.port');
 
diff --git a/package/billing/README.md b/package/billing/README.md
index b4c08c3..5695815 100644
--- a/package/billing/README.md
+++ b/package/billing/README.md
@@ -286,3 +286,22 @@ console.log(`Amount due: $${result.invoice.amountDue}`);
 ---
 
 **Note**: This is educational code designed to demonstrate complex business logic. All integrations are mocked for learning purposes.
+
+## Stripe free trial (V1: trial lifecycle, no payment collection)
+
+Stripe is the **source of truth** of the subscription lifecycle; local rows mirror it.
+
+| Endpoint | Purpose |
+| --- | --- |
+| `POST /subscription/trial` `{ priceId, trialDays? }` | Starts a trial without a card (`trialDays` 1–30, default 14; one per user, `409` otherwise) |
+| `GET /subscription/me` | `{ hasSubscription, subscription }` — status, `trialEndsAt`, `cancelAtPeriodEnd` |
+| `DELETE /subscription/:id`, `POST /subscription/:id/schedule-cancel` | Cancel now / at period end (also in Stripe) |
+| `POST /webhooks/stripe` | Signed Stripe webhooks (public; verified with `BILLING_STRIPE_WEBHOOK_SECRET`) |
+
+- Trials end with `missing_payment_method: pause` → local status `Paused` (no access, resumable).
+- Webhooks re-read the subscription from Stripe (out-of-order safe), are deduplicated by event id
+  (`BillingStripeEvent`) and answer 5xx on failure so Stripe redelivers.
+- Events for other modules (`BillingEvent` in `@tlc/shared-module/public-api`): `TrialEnding`
+  (3 days before the end) and `SubscriptionStatusChanged`. No consumer exists yet.
+- Config: `BILLING_STRIPE_API_KEY`, `BILLING_STRIPE_WEBHOOK_SECRET`, `BILLING_STRIPE_BASE_URL`,
+  `BILLING_IDENTITY_API_URL`. Plans map to Stripe prices through `Plan.stripePriceId`.
diff --git a/package/billing/__test__/e2e/stripe-trial.e2e-spec.ts b/package/billing/__test__/e2e/stripe-trial.e2e-spec.ts
new file mode 100644
index 0000000..588e6a5
--- /dev/null
+++ b/package/billing/__test__/e2e/stripe-trial.e2e-spec.ts
@@ -0,0 +1,447 @@
+import { faker } from '@faker-js/faker';
+import { HttpStatus, INestApplication } from '@nestjs/common';
+import { TestingModule } from '@nestjs/testing';
+import { createNestApp, Tables } from '@tlc/shared-lib/test';
+import { ConfigModule, ConfigService } from '@tlc/shared-module/config';
+import knex, { Knex } from 'knex';
+import nock from 'nock';
+import request from 'supertest';
+import { billingConfigFactory, BillingModule } from '../../billing.module';
+import { BillingConfig } from '../../config';
+import { PlanInterval } from '../../plan/plan.types';
+import { SubscriptionStatus } from '../../subscription/subscription.types';
+import { BillingFacade } from '../../billing.facade';
+import { StripeSubscriptionStatus } from '../../stripe/stripe.types';
+import { planFactory } from '../factory/plan.test-factory';
+import { stripeSubscriptionFactory } from '../factory/stripe.test-factory';
+import { subscriptionFactory } from '../factory/subscription.test-factory';
+
+const fakeUserId = faker.string.uuid();
+jest.mock('jsonwebtoken', () => ({
+  verify: jest.fn(
+    (
+      _token: string,
+      _secret: string,
+      _options: unknown,
+      callback: (err: Error | null, decoded: unknown) => void
+    ) => {
+      callback(null, { sub: fakeUserId });
+    }
+  ),
+}));
+
+const STRIPE = 'https://api.stripe.com';
+const IDENTITY = 'http://localhost:3000';
+const PRICE_ID = 'price_basic_monthly';
+const DAY_MS = 24 * 60 * 60 * 1000;
+
+// nock hands form-encoded bodies to matchers already parsed into a flat object.
+const formBody = (body: unknown): URLSearchParams =>
+  new URLSearchParams(body as Record<string, string>);
+
+describe('Stripe free trial e2e test', () => {
+  let app: INestApplication;
+  let module: TestingModule;
+  let testDbClient: Knex;
+  let plan: ReturnType<typeof planFactory.build>;
+
+  const mockIdentityProfile = () =>
+    nock(IDENTITY)
+      .post('/graphql')
+      .matchHeader('authorization', 'Bearer fake-token')
+      .reply(200, {
+        data: { getProfile: { email: 'bruno@fakeflix.com', firstName: 'Bruno', lastName: 'Silva' } },
+      });
+
+  const mockStripeCustomer = () =>
+    nock(STRIPE)
+      .post('/v1/customers', (body) => {
+        const form = formBody(body);
+        return (
+          form.get('email') === 'bruno@fakeflix.com' &&
+          form.get('name') === 'Bruno Silva' &&
+          form.get('metadata[userId]') === fakeUserId
+        );
+      })
+      .matchHeader('authorization', 'Bearer sk_test_fake')
+      .matchHeader('idempotency-key', `customer-${fakeUserId}`)
+      .reply(200, { id: 'cus_test_123' });
+
+  const mockStripeSubscription = (
+    assertBody: (form: URLSearchParams) => boolean = () => true,
+    overrides = {}
+  ) =>
+    nock(STRIPE)
+      .post('/v1/subscriptions', (body) => assertBody(formBody(body)))
+      .matchHeader('authorization', 'Bearer sk_test_fake')
+      .reply(
+        200,
+        stripeSubscriptionFactory({ metadata: { userId: fakeUserId, planId: plan.id }, ...overrides })
+      );
+
+  const startTrial = (body: Record<string, unknown> = { priceId: PRICE_ID }) =>
+    request(app.getHttpServer())
+      .post('/subscription/trial')
+      .set('Authorization', 'Bearer fake-token')
+      .send(body);
+
+  const insertLocalStripeSubscription = async (
+    overrides: Record<string, unknown> = {}
+  ): Promise<string> => {
+    const subscription = subscriptionFactory.build({
+      userId: fakeUserId,
+      planId: plan.id,
+      status: SubscriptionStatus.Trialing,
+      trialEndsAt: new Date(Date.now() + 14 * DAY_MS),
+      stripeSubscriptionId: 'sub_test_123',
+      stripeCustomerId: 'cus_test_123',
+      ...overrides,
+    });
+    await testDbClient(Tables.Subscription).insert(subscription);
+    return subscription.id as string;
+  };
+
+  beforeAll(async () => {
+    const nestTestSetup = await createNestApp([
+      ConfigModule.forRoot({ load: [billingConfigFactory] }),
+      BillingModule,
+    ]);
+    app = nestTestSetup.app;
+    module = nestTestSetup.module;
+    const configService = module.get<ConfigService<BillingConfig>>(ConfigService);
+    testDbClient = knex({
+      client: 'pg',
+      connection: `${configService.get('billing.database.url')}`,
+      searchPath: ['public'],
+    });
+    nock.disableNetConnect();
+    nock.enableNetConnect(/127\.0\.0\.1/);
+  });
+
+  beforeEach(async () => {
+    plan = planFactory.build({
+      name: 'Basic',
+      currency: 'USD',
+      amount: 10,
+      interval: PlanInterval.Month,
+      stripePriceId: PRICE_ID,
+    });
+    await testDbClient(Tables.Plan).insert(plan);
+  });
+
+  afterEach(async () => {
+    const pendingMocks = nock.pendingMocks();
+    nock.cleanAll();
+    await testDbClient(Tables.Subscription).del();
+    await testDbClient(Tables.Customer).del();
+    await testDbClient(Tables.Plan).del();
+    expect(pendingMocks).toEqual([]);
+  });
+
+  afterAll(async () => {
+    nock.enableNetConnect();
+    await testDbClient.destroy();
+    await app.close();
+    await module.close();
+  });
+
+  describe('POST /subscription/trial', () => {
+    it('starts a 14-day trial without a payment method and grants access immediately', async () => {
+      mockIdentityProfile();
+      mockStripeCustomer();
+      mockStripeSubscription((form) => {
+        expect(form.get('customer')).toBe('cus_test_123');
+        expect(form.get('items[0][price]')).toBe(PRICE_ID);
+        expect(form.get('trial_period_days')).toBe('14');
+        expect(form.get('trial_settings[end_behavior][missing_payment_method]')).toBe('pause');
+        expect(form.get('metadata[userId]')).toBe(fakeUserId);
+        expect([...form.keys()].some((key) => key.includes('payment_method') && !key.startsWith('trial_settings'))).toBe(false);
+        return true;
+      });
+
+      const res = await startTrial();
+
+      expect(res.status).toBe(HttpStatus.CREATED);
+      expect(res.body).toMatchObject({
+        userId: fakeUserId,
+        planId: plan.id,
+        status: SubscriptionStatus.Trialing,
+        trialEndsAt: expect.any(String),
+        cancelAtPeriodEnd: false,
+      });
+      const [row] = await testDbClient(Tables.Subscription).where({ userId: fakeUserId });
+      expect(row).toMatchObject({
+        stripeSubscriptionId: 'sub_test_123',
+        stripeCustomerId: 'cus_test_123',
+        status: SubscriptionStatus.Trialing,
+      });
+      const [customer] = await testDbClient(Tables.Customer).where({ userId: fakeUserId });
+      expect(customer.stripeCustomerId).toBe('cus_test_123');
+      expect(await module.get(BillingFacade).isUserSubscriptionActive(fakeUserId)).toBe(true);
+    });
+
+    it('sends the requested trial duration to Stripe', async () => {
+      mockIdentityProfile();
+      mockStripeCustomer();
+      mockStripeSubscription((form) => form.get('trial_period_days') === '30');
+
+      const res = await startTrial({ priceId: PRICE_ID, trialDays: 30 });
+
+      expect(res.status).toBe(HttpStatus.CREATED);
+    });
+
+    it.each([0, 31, 1.5, 'abc'])('rejects trialDays=%p', async (trialDays) => {
+      const res = await startTrial({ priceId: PRICE_ID, trialDays });
+
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+    });
+
+    it('rejects a request without priceId', async () => {
+      const res = await startTrial({});
+
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+    });
+
+    it('requires authentication', async () => {
+      const res = await request(app.getHttpServer())
+        .post('/subscription/trial')
+        .send({ priceId: PRICE_ID });
+
+      expect(res.status).toBe(HttpStatus.UNAUTHORIZED);
+    });
+
+    it('returns 404 when no plan uses the price', async () => {
+      const res = await startTrial({ priceId: 'price_unknown' });
+
+      expect(res.status).toBe(HttpStatus.NOT_FOUND);
+    });
+
+    it('blocks a second trial and reports the existing subscription', async () => {
+      const existingId = await insertLocalStripeSubscription();
+
+      const res = await startTrial();
+
+      expect(res.status).toBe(HttpStatus.CONFLICT);
+      expect(res.body).toMatchObject({
+        subscriptionId: existingId,
+        status: SubscriptionStatus.Trialing,
+      });
+    });
+
+    it('blocks a trial for a different plan when the user already had any subscription', async () => {
+      const otherPlan = planFactory.build({ stripePriceId: 'price_other' });
+      await testDbClient(Tables.Plan).insert(otherPlan);
+      await insertLocalStripeSubscription({
+        planId: otherPlan.id,
+        status: SubscriptionStatus.Cancelled,
+      });
+
+      const res = await startTrial();
+
+      expect(res.status).toBe(HttpStatus.CONFLICT);
+    });
+
+    it('returns 503 and leaves nothing behind when Stripe fails, and a retry succeeds', async () => {
+      mockIdentityProfile();
+      mockStripeCustomer();
+      nock(STRIPE).post('/v1/subscriptions').reply(500, { error: { message: 'boom' } });
+
+      const failed = await startTrial();
+
+      expect(failed.status).toBe(HttpStatus.SERVICE_UNAVAILABLE);
+      expect(await testDbClient(Tables.Subscription).where({ userId: fakeUserId })).toHaveLength(0);
+
+      // Retry: the customer was already saved, so only the subscription call is repeated.
+      mockStripeSubscription();
+      const retried = await startTrial();
+
+      expect(retried.status).toBe(HttpStatus.CREATED);
+      expect(await testDbClient(Tables.Subscription).where({ userId: fakeUserId })).toHaveLength(1);
+      expect(await testDbClient(Tables.Customer).where({ userId: fakeUserId })).toHaveLength(1);
+    });
+
+    it('sends the same idempotency key when the attempt is repeated', async () => {
+      const keys: string[] = [];
+      const captureKey = (status: number, body: unknown) =>
+        function (this: nock.ReplyFnContext) {
+          keys.push(String(this.req.headers['idempotency-key']));
+          return [status, body];
+        };
+      mockIdentityProfile();
+      mockStripeCustomer();
+      nock(STRIPE).post('/v1/subscriptions').reply(500, captureKey(500, {}));
+      await startTrial();
+      nock(STRIPE)
+        .post('/v1/subscriptions')
+        .reply(
+          200,
+          captureKey(200, stripeSubscriptionFactory({ metadata: { userId: fakeUserId } }))
+        );
+
+      const res = await startTrial();
+
+      expect(res.status).toBe(HttpStatus.CREATED);
+      expect(keys).toEqual([
+        `trial-${fakeUserId}-${PRICE_ID}-14`,
+        `trial-${fakeUserId}-${PRICE_ID}-14`,
+      ]);
+    });
+
+    it('returns 503 without calling Stripe when the user data is unavailable', async () => {
+      nock(IDENTITY).post('/graphql').reply(500);
+
+      const res = await startTrial();
+
+      expect(res.status).toBe(HttpStatus.SERVICE_UNAVAILABLE);
+      expect(await testDbClient(Tables.Subscription).where({ userId: fakeUserId })).toHaveLength(0);
+      expect(await testDbClient(Tables.Customer).where({ userId: fakeUserId })).toHaveLength(0);
+    });
+
+    it('returns 400 with the Stripe message when Stripe rejects the request', async () => {
+      mockIdentityProfile();
+      mockStripeCustomer();
+      nock(STRIPE)
+        .post('/v1/subscriptions')
+        .reply(400, { error: { message: 'No such price: price_basic_monthly' } });
+
+      const res = await startTrial();
+
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+      expect(res.body.message).toContain('No such price');
+    });
+  });
+
+  describe('GET /subscription/me', () => {
+    it('states clearly that there is no subscription', async () => {
+      const res = await request(app.getHttpServer())
+        .get('/subscription/me')
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(res.body).toEqual({ hasSubscription: false, subscription: null });
+    });
+
+    it('returns the status and the trial end date', async () => {
+      await insertLocalStripeSubscription();
+
+      const res = await request(app.getHttpServer())
+        .get('/subscription/me')
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(res.body.hasSubscription).toBe(true);
+      expect(res.body.subscription).toMatchObject({
+        status: SubscriptionStatus.Trialing,
+        trialEndsAt: expect.any(String),
+        cancelAtPeriodEnd: false,
+      });
+    });
+
+    it('shows a paused subscription and denies access', async () => {
+      await insertLocalStripeSubscription({ status: SubscriptionStatus.Paused });
+
+      const res = await request(app.getHttpServer())
+        .get('/subscription/me')
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.body.subscription.status).toBe(SubscriptionStatus.Paused);
+      expect(await module.get(BillingFacade).isUserSubscriptionActive(fakeUserId)).toBe(false);
+    });
+
+    it('requires authentication', async () => {
+      const res = await request(app.getHttpServer()).get('/subscription/me');
+
+      expect(res.status).toBe(HttpStatus.UNAUTHORIZED);
+    });
+  });
+
+  describe('cancellation of a Stripe subscription', () => {
+    it('cancels immediately in Stripe and shows Cancelled', async () => {
+      const id = await insertLocalStripeSubscription();
+      nock(STRIPE)
+        .delete('/v1/subscriptions/sub_test_123')
+        .matchHeader('authorization', 'Bearer sk_test_fake')
+        .reply(
+          200,
+          stripeSubscriptionFactory({
+            status: StripeSubscriptionStatus.Canceled,
+            canceled_at: Math.floor(Date.now() / 1000),
+            ended_at: Math.floor(Date.now() / 1000),
+          })
+        );
+
+      const res = await request(app.getHttpServer())
+        .delete(`/subscription/${id}`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(res.body.status).toBe(SubscriptionStatus.Cancelled);
+      const [row] = await testDbClient(Tables.Subscription).where({ id });
+      expect(row.status).toBe(SubscriptionStatus.Cancelled);
+      expect(row.endDate).not.toBeNull();
+    });
+
+    it('schedules the cancellation keeping access until the end of the period', async () => {
+      const id = await insertLocalStripeSubscription();
+      nock(STRIPE)
+        .post('/v1/subscriptions/sub_test_123', (body) => formBody(body).get('cancel_at_period_end') === 'true')
+        .reply(
+          200,
+          stripeSubscriptionFactory({
+            cancel_at_period_end: true,
+            canceled_at: Math.floor(Date.now() / 1000),
+          })
+        );
+
+      const res = await request(app.getHttpServer())
+        .post(`/subscription/${id}/schedule-cancel`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(res.body).toMatchObject({
+        status: SubscriptionStatus.Trialing,
+        cancelAtPeriodEnd: true,
+      });
+      expect(await module.get(BillingFacade).isUserSubscriptionActive(fakeUserId)).toBe(true);
+    });
+
+    it.each([
+      ['DELETE', (id: string) => request(app.getHttpServer()).delete(`/subscription/${id}`)],
+      [
+        'schedule-cancel',
+        (id: string) => request(app.getHttpServer()).post(`/subscription/${id}/schedule-cancel`),
+      ],
+    ])('denies %s of a subscription that belongs to another user', async (_name, call) => {
+      const id = await insertLocalStripeSubscription({ userId: faker.string.uuid() });
+
+      const res = await call(id).set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.NOT_FOUND);
+      const [row] = await testDbClient(Tables.Subscription).where({ id });
+      expect(row.status).toBe(SubscriptionStatus.Trialing);
+    });
+
+    it('keeps the local state and returns 503 when Stripe is unavailable', async () => {
+      const id = await insertLocalStripeSubscription();
+      nock(STRIPE).delete('/v1/subscriptions/sub_test_123').reply(503);
+
+      const res = await request(app.getHttpServer())
+        .delete(`/subscription/${id}`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.SERVICE_UNAVAILABLE);
+      const [row] = await testDbClient(Tables.Subscription).where({ id });
+      expect(row.status).toBe(SubscriptionStatus.Trialing);
+    });
+
+    it('refuses to cancel an already cancelled subscription without calling Stripe', async () => {
+      const id = await insertLocalStripeSubscription({ status: SubscriptionStatus.Cancelled });
+
+      const res = await request(app.getHttpServer())
+        .delete(`/subscription/${id}`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+    });
+  });
+});
diff --git a/package/billing/__test__/e2e/stripe-webhook.e2e-spec.ts b/package/billing/__test__/e2e/stripe-webhook.e2e-spec.ts
new file mode 100644
index 0000000..ad57991
--- /dev/null
+++ b/package/billing/__test__/e2e/stripe-webhook.e2e-spec.ts
@@ -0,0 +1,331 @@
+import { faker } from '@faker-js/faker';
+import { HttpStatus, INestApplication } from '@nestjs/common';
+import { EventEmitter2 } from '@nestjs/event-emitter';
+import { TestingModule } from '@nestjs/testing';
+import { createNestApp, Tables } from '@tlc/shared-lib/test';
+import { ConfigModule, ConfigService } from '@tlc/shared-module/config';
+import { BillingEvent } from '@tlc/shared-module/public-api';
+import knex, { Knex } from 'knex';
+import nock from 'nock';
+import request from 'supertest';
+import { BillingFacade } from '../../billing.facade';
+import { billingConfigFactory, BillingModule } from '../../billing.module';
+import { BillingConfig } from '../../config';
+import { StripeEventType, StripeSubscriptionStatus } from '../../stripe/stripe.types';
+import { SubscriptionStatus } from '../../subscription/subscription.types';
+import { planFactory } from '../factory/plan.test-factory';
+import {
+  signStripePayload,
+  stripeEventFactory,
+  stripeSubscriptionFactory,
+} from '../factory/stripe.test-factory';
+import { subscriptionFactory } from '../factory/subscription.test-factory';
+
+const STRIPE = 'https://api.stripe.com';
+const STRIPE_SUBSCRIPTION_ID = 'sub_test_123';
+const DAY_SECONDS = 24 * 60 * 60;
+
+describe('Stripe webhook e2e test', () => {
+  let app: INestApplication;
+  let module: TestingModule;
+  let testDbClient: Knex;
+  let userId: string;
+  let subscriptionId: string;
+  const emitted: { event: string; payload: unknown }[] = [];
+
+  const stripeSubscription = (overrides = {}) =>
+    stripeSubscriptionFactory({
+      id: STRIPE_SUBSCRIPTION_ID,
+      metadata: { userId, planId: 'plan' },
+      ...overrides,
+    });
+
+  const mockStripeGet = (subscription = stripeSubscription()) =>
+    nock(STRIPE)
+      .get(`/v1/subscriptions/${STRIPE_SUBSCRIPTION_ID}`)
+      .matchHeader('authorization', 'Bearer sk_test_fake')
+      .reply(200, subscription);
+
+  const deliver = (event: object, headers: { signature?: string | null } = {}) => {
+    const payload = JSON.stringify(event);
+    const signature =
+      headers.signature === undefined ? signStripePayload(payload) : headers.signature;
+    const call = request(app.getHttpServer())
+      .post('/webhooks/stripe')
+      .set('Content-Type', 'application/json');
+    if (signature) call.set('Stripe-Signature', signature);
+    return call.send(payload);
+  };
+
+  const findSubscription = async () =>
+    (await testDbClient(Tables.Subscription).where({ id: subscriptionId }))[0];
+
+  beforeAll(async () => {
+    const nestTestSetup = await createNestApp([
+      ConfigModule.forRoot({ load: [billingConfigFactory] }),
+      BillingModule,
+    ]);
+    app = nestTestSetup.app;
+    module = nestTestSetup.module;
+    const configService = module.get<ConfigService<BillingConfig>>(ConfigService);
+    testDbClient = knex({
+      client: 'pg',
+      connection: `${configService.get('billing.database.url')}`,
+      searchPath: ['public'],
+    });
+    const eventEmitter = module.get(EventEmitter2);
+    Object.values(BillingEvent).forEach((event) =>
+      eventEmitter.on(event, (payload: unknown) => emitted.push({ event, payload }))
+    );
+    nock.disableNetConnect();
+    nock.enableNetConnect(/127\.0\.0\.1/);
+  });
+
+  beforeEach(async () => {
+    emitted.length = 0;
+    userId = faker.string.uuid();
+    const plan = planFactory.build({ stripePriceId: 'price_basic_monthly' });
+    await testDbClient(Tables.Plan).insert(plan);
+    const subscription = subscriptionFactory.build({
+      userId,
+      planId: plan.id,
+      status: SubscriptionStatus.Trialing,
+      trialEndsAt: new Date(Date.now() + 3 * DAY_SECONDS * 1000),
+      stripeSubscriptionId: STRIPE_SUBSCRIPTION_ID,
+      stripeCustomerId: 'cus_test_123',
+    });
+    subscriptionId = subscription.id as string;
+    await testDbClient(Tables.Subscription).insert(subscription);
+  });
+
+  afterEach(async () => {
+    const pendingMocks = nock.pendingMocks();
+    nock.cleanAll();
+    await testDbClient(Tables.StripeEvent).del();
+    await testDbClient(Tables.Subscription).del();
+    await testDbClient(Tables.Plan).del();
+    expect(pendingMocks).toEqual([]);
+  });
+
+  afterAll(async () => {
+    nock.enableNetConnect();
+    await testDbClient.destroy();
+    await app.close();
+    await module.close();
+  });
+
+  describe('signature verification', () => {
+    const event = () =>
+      stripeEventFactory(StripeEventType.SubscriptionUpdated, stripeSubscription());
+
+    it.each([
+      ['a missing signature', null],
+      ['a malformed signature', 'garbage'],
+      ['a signature made with another secret', signStripePayload('{}', { secret: 'whsec_other' })],
+    ])('rejects %s without touching Stripe or the database', async (_name, signature) => {
+      const res = await deliver(event(), { signature });
+
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+      expect((await findSubscription()).status).toBe(SubscriptionStatus.Trialing);
+    });
+
+    it('rejects a valid signature of a different payload (tampering)', async () => {
+      const signature = signStripePayload(JSON.stringify(event()));
+
+      const res = await deliver({ ...event(), id: 'evt_tampered' }, { signature });
+
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+    });
+
+    it('rejects a correctly signed but stale delivery (replay)', async () => {
+      const payload = JSON.stringify(event());
+      const signature = signStripePayload(payload, {
+        timestamp: Math.floor(Date.now() / 1000) - 10 * 60,
+      });
+
+      const res = await deliver(event(), { signature });
+
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+    });
+  });
+
+  describe('subscription lifecycle events', () => {
+    it('pauses the subscription when the trial ends without a payment method', async () => {
+      mockStripeGet(stripeSubscription({ status: StripeSubscriptionStatus.Paused }));
+
+      const res = await deliver(
+        stripeEventFactory(StripeEventType.SubscriptionUpdated, stripeSubscription())
+      );
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect((await findSubscription()).status).toBe(SubscriptionStatus.Paused);
+      expect(await module.get(BillingFacade).isUserSubscriptionActive(userId)).toBe(false);
+      expect(emitted).toEqual([
+        {
+          event: BillingEvent.SubscriptionStatusChanged,
+          payload: {
+            userId,
+            subscriptionId,
+            previousStatus: SubscriptionStatus.Trialing,
+            status: SubscriptionStatus.Paused,
+          },
+        },
+      ]);
+    });
+
+    it('uses Stripe as the source of truth, ignoring a stale event payload', async () => {
+      mockStripeGet(stripeSubscription({ status: StripeSubscriptionStatus.Paused }));
+
+      await deliver(
+        stripeEventFactory(
+          StripeEventType.SubscriptionUpdated,
+          stripeSubscription({ status: StripeSubscriptionStatus.Trialing })
+        )
+      );
+
+      expect((await findSubscription()).status).toBe(SubscriptionStatus.Paused);
+    });
+
+    it('marks the subscription as cancelled when Stripe deletes it', async () => {
+      const canceledAt = Math.floor(Date.now() / 1000);
+      mockStripeGet(
+        stripeSubscription({
+          status: StripeSubscriptionStatus.Canceled,
+          canceled_at: canceledAt,
+          ended_at: canceledAt,
+        })
+      );
+
+      const res = await deliver(
+        stripeEventFactory(StripeEventType.SubscriptionDeleted, stripeSubscription())
+      );
+
+      expect(res.status).toBe(HttpStatus.OK);
+      const row = await findSubscription();
+      expect(row.status).toBe(SubscriptionStatus.Cancelled);
+      expect(row.endDate).not.toBeNull();
+      expect(emitted.map((e) => e.event)).toEqual([BillingEvent.SubscriptionStatusChanged]);
+    });
+
+    it('resumes a paused subscription', async () => {
+      await testDbClient(Tables.Subscription)
+        .where({ id: subscriptionId })
+        .update({ status: SubscriptionStatus.Paused });
+      mockStripeGet(stripeSubscription({ status: StripeSubscriptionStatus.Active, trial_end: null }));
+
+      await deliver(stripeEventFactory(StripeEventType.SubscriptionResumed, stripeSubscription()));
+
+      expect((await findSubscription()).status).toBe(SubscriptionStatus.Active);
+    });
+
+    it('syncs the scheduled cancellation without emitting a status change', async () => {
+      mockStripeGet(stripeSubscription({ cancel_at_period_end: true }));
+
+      await deliver(stripeEventFactory(StripeEventType.SubscriptionUpdated, stripeSubscription()));
+
+      const row = await findSubscription();
+      expect(row.cancelAtPeriodEnd).toBe(true);
+      expect(row.status).toBe(SubscriptionStatus.Trialing);
+      expect(emitted).toEqual([]);
+    });
+  });
+
+  describe('trial ending trigger', () => {
+    it('emits the trial-ending trigger with the user and the end date', async () => {
+      const trialEnd = Math.floor(Date.now() / 1000) + 3 * DAY_SECONDS;
+      mockStripeGet(stripeSubscription({ trial_end: trialEnd }));
+
+      const res = await deliver(
+        stripeEventFactory(StripeEventType.SubscriptionTrialWillEnd, stripeSubscription())
+      );
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(emitted).toEqual([
+        {
+          event: BillingEvent.TrialEnding,
+          payload: { userId, subscriptionId, trialEndsAt: new Date(trialEnd * 1000) },
+        },
+      ]);
+    });
+  });
+
+  describe('deduplication and retries', () => {
+    it('processes a redelivered event only once', async () => {
+      mockStripeGet(stripeSubscription({ status: StripeSubscriptionStatus.Paused }));
+      const event = stripeEventFactory(
+        StripeEventType.SubscriptionUpdated,
+        stripeSubscription(),
+        'evt_same'
+      );
+
+      const first = await deliver(event);
+      const second = await deliver(event); // no further Stripe call is mocked: it would fail
+
+      expect(first.status).toBe(HttpStatus.OK);
+      expect(second.status).toBe(HttpStatus.OK);
+      expect(emitted).toHaveLength(1);
+      expect(await testDbClient(Tables.StripeEvent).where({ stripeEventId: 'evt_same' })).toHaveLength(1);
+    });
+
+    it('answers 5xx and does not record the event when Stripe is unavailable, so the retry works', async () => {
+      const event = stripeEventFactory(
+        StripeEventType.SubscriptionUpdated,
+        stripeSubscription(),
+        'evt_retry'
+      );
+      nock(STRIPE).get(`/v1/subscriptions/${STRIPE_SUBSCRIPTION_ID}`).reply(500);
+
+      const failed = await deliver(event);
+
+      expect(failed.status).toBeGreaterThanOrEqual(500);
+      expect(await testDbClient(Tables.StripeEvent)).toHaveLength(0);
+
+      mockStripeGet(stripeSubscription({ status: StripeSubscriptionStatus.Paused }));
+      const retried = await deliver(event);
+
+      expect(retried.status).toBe(HttpStatus.OK);
+      expect((await findSubscription()).status).toBe(SubscriptionStatus.Paused);
+    });
+
+    it('answers 5xx when the local subscription does not exist yet, so Stripe redelivers', async () => {
+      await testDbClient(Tables.Subscription).del();
+      mockStripeGet();
+
+      const res = await deliver(
+        stripeEventFactory(StripeEventType.SubscriptionUpdated, stripeSubscription())
+      );
+
+      expect(res.status).toBeGreaterThanOrEqual(500);
+      expect(await testDbClient(Tables.StripeEvent)).toHaveLength(0);
+    });
+
+    it('accepts the created event when the local subscription is not saved yet', async () => {
+      await testDbClient(Tables.Subscription).del();
+      mockStripeGet();
+
+      const res = await deliver(
+        stripeEventFactory(StripeEventType.SubscriptionCreated, stripeSubscription())
+      );
+
+      expect(res.status).toBe(HttpStatus.OK);
+    });
+  });
+
+  describe('irrelevant events', () => {
+    it('acknowledges event types it does not handle', async () => {
+      const res = await deliver(stripeEventFactory('invoice.created', stripeSubscription()));
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(await testDbClient(Tables.StripeEvent)).toHaveLength(0);
+    });
+
+    it('ignores subscriptions that were not created by Fakeflix', async () => {
+      const foreign = stripeSubscription({ metadata: {} });
+
+      const res = await deliver(stripeEventFactory(StripeEventType.SubscriptionUpdated, foreign));
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect((await findSubscription()).status).toBe(SubscriptionStatus.Trialing);
+    });
+  });
+});
diff --git a/package/billing/__test__/e2e/subscription.e2e-spec.ts b/package/billing/__test__/e2e/subscription.e2e-spec.ts
index 0344f10..5d20135 100644
--- a/package/billing/__test__/e2e/subscription.e2e-spec.ts
+++ b/package/billing/__test__/e2e/subscription.e2e-spec.ts
@@ -84,6 +84,7 @@ describe('Subscription e2e test', () => {
       startDate: expect.any(String),
       trialEndsAt: expect.any(String),
       autoRenew: true,
+      cancelAtPeriodEnd: false,
     });
     expect(res.body.trialEndsAt.slice(0, 10)).toBe('2023-01-08');
   });
diff --git a/package/billing/__test__/factory/stripe.test-factory.ts b/package/billing/__test__/factory/stripe.test-factory.ts
new file mode 100644
index 0000000..bf5101b
--- /dev/null
+++ b/package/billing/__test__/factory/stripe.test-factory.ts
@@ -0,0 +1,49 @@
+import { createHmac } from 'crypto';
+import { StripeSubscription, StripeSubscriptionStatus } from '../../stripe/stripe.types';
+
+export const STRIPE_WEBHOOK_SECRET = 'whsec_test_fake';
+
+const unix = (date: Date): number => Math.floor(date.getTime() / 1000);
+
+export const stripeSubscriptionFactory = (
+  overrides: Partial<StripeSubscription> = {}
+): StripeSubscription => {
+  const now = new Date();
+  const trialEnd = new Date(now.getTime() + 14 * 24 * 60 * 60 * 1000);
+  return {
+    id: 'sub_test_123',
+    customer: 'cus_test_123',
+    status: StripeSubscriptionStatus.Trialing,
+    trial_end: unix(trialEnd),
+    cancel_at_period_end: false,
+    canceled_at: null,
+    ended_at: null,
+    current_period_start: unix(now),
+    current_period_end: unix(trialEnd),
+    metadata: { userId: 'user-id', planId: 'plan-id' },
+    ...overrides,
+  };
+};
+
+/** Builds a valid `Stripe-Signature` header for the payload, the way Stripe signs deliveries. */
+export const signStripePayload = (
+  payload: string,
+  options: { secret?: string; timestamp?: number } = {}
+): string => {
+  const timestamp = options.timestamp ?? unix(new Date());
+  const signature = createHmac('sha256', options.secret ?? STRIPE_WEBHOOK_SECRET)
+    .update(`${timestamp}.${payload}`)
+    .digest('hex');
+  return `t=${timestamp},v1=${signature}`;
+};
+
+export const stripeEventFactory = (
+  type: string,
+  subscription: StripeSubscription,
+  id = `evt_${Math.random().toString(36).slice(2)}`
+) => ({
+  id,
+  type,
+  created: unix(new Date()),
+  data: { object: subscription },
+});
diff --git a/package/billing/billing.module.ts b/package/billing/billing.module.ts
index 0e63d1c..8171545 100644
--- a/package/billing/billing.module.ts
+++ b/package/billing/billing.module.ts
@@ -1,5 +1,7 @@
 import { Module } from '@nestjs/common';
 import { AuthModule } from '@tlc/shared-module/auth';
+import { EventEmitterModule } from '@tlc/shared-module/event';
+import { HttpClientModule } from '@tlc/shared-module/http-client';
 import { LoggerModule } from '@tlc/shared-module/logger';
 import { ClsModule } from 'nestjs-cls';
 import { AddOnManagerService } from './add-on/add-on-manager.service';
@@ -24,6 +26,14 @@ import { SubscriptionController } from './subscription/subscription.controller';
 import { UsageController } from './usage/usage.controller';
 import { BillingPersistenceModule } from './shared/persistence/billing-persistence.module';
 import { BillingFacade } from './billing.facade';
+import { CustomerService } from './customer/customer.service';
+import { IdentityUserClient } from './customer/identity-user.client';
+import { StripeClient } from './stripe/stripe.client';
+import { StripeSignatureService } from './stripe/stripe-signature.service';
+import { StripeWebhookController } from './stripe/stripe-webhook.controller';
+import { StripeWebhookService } from './stripe/stripe-webhook.service';
+import { SubscriptionSyncService } from './subscription/subscription-sync.service';
+import { SubscriptionTrialService } from './subscription/subscription-trial.service';
 
 const coreServices = [
   SubscriptionStateMachineService,
@@ -38,9 +48,20 @@ const coreServices = [
   CreditManagerService,
   AddOnManagerService,
   DunningManagerService,
+  SubscriptionSyncService,
+  SubscriptionTrialService,
+  CustomerService,
+  StripeSignatureService,
+  StripeWebhookService,
 ];
 
-const httpClients = [EasyTaxClient, PaymentGatewayClient, AccountingIntegrationClient];
+const httpClients = [
+  EasyTaxClient,
+  PaymentGatewayClient,
+  AccountingIntegrationClient,
+  StripeClient,
+  IdentityUserClient,
+];
 
 const publicApiFacades = [BillingFacade];
 
@@ -53,6 +74,8 @@ const publicApiFacades = [BillingFacade];
     BillingPersistenceModule,
     AuthModule,
     LoggerModule,
+    HttpClientModule,
+    EventEmitterModule,
   ],
   providers: [...coreServices, ...httpClients, ...publicApiFacades],
   controllers: [
@@ -61,6 +84,7 @@ const publicApiFacades = [BillingFacade];
     InvoiceController,
     UsageController,
     CreditController,
+    StripeWebhookController,
   ],
   exports: [BillingFacade],
 })
diff --git a/package/billing/config.ts b/package/billing/config.ts
index 01cad96..92f82f8 100644
--- a/package/billing/config.ts
+++ b/package/billing/config.ts
@@ -11,8 +11,23 @@ const databaseSchema = z.object({
   username: z.string(),
 });
 
+const stripeSchema = z.object({
+  /** Secret API key. Optional so the app boots without Stripe; Stripe calls fail clearly when missing. */
+  apiKey: z.string().min(1).optional(),
+  /** Signing secret of the webhook endpoint. Webhooks are always rejected when missing. */
+  webhookSecret: z.string().min(1).optional(),
+  baseUrl: z.string().url().default('https://api.stripe.com'),
+});
+
+const identityApiSchema = z.object({
+  /** GraphQL endpoint of the identity module, used to read the user's e-mail and name. */
+  url: z.string().url().default('http://localhost:3000/graphql'),
+});
+
 const billing = z.object({
   database: databaseSchema,
+  stripe: stripeSchema,
+  identityApi: identityApiSchema,
 });
 
 export const configSchema = z.object({
@@ -38,6 +53,14 @@ export const factory = (): Config => {
         url: `postgresql://${process.env.BILLING_DATABASE_USERNAME}:${process.env.BILLING_DATABASE_PASSWORD}@${process.env.BILLING_DATABASE_HOST}:${process.env.BILLING_DATABASE_PORT}/${process.env.BILLING_DATABASE_NAME}`,
         username: process.env.BILLING_DATABASE_USERNAME,
       },
+      stripe: {
+        apiKey: process.env.BILLING_STRIPE_API_KEY || undefined,
+        webhookSecret: process.env.BILLING_STRIPE_WEBHOOK_SECRET || undefined,
+        baseUrl: process.env.BILLING_STRIPE_BASE_URL || undefined,
+      },
+      identityApi: {
+        url: process.env.BILLING_IDENTITY_API_URL || undefined,
+      },
     },
   });
 
diff --git a/package/billing/customer/customer.entity.ts b/package/billing/customer/customer.entity.ts
new file mode 100644
index 0000000..ca6d2c7
--- /dev/null
+++ b/package/billing/customer/customer.entity.ts
@@ -0,0 +1,12 @@
+import { DefaultEntity } from '@tlc/shared-module/typeorm';
+import { Column, Entity } from 'typeorm';
+
+/** Maps a Fakeflix user (string reference, no FK across modules) to its Stripe customer. */
+@Entity({ name: 'BillingCustomer' })
+export class Customer extends DefaultEntity<Customer> {
+  @Column({ unique: true })
+  userId: string;
+
+  @Column({ unique: true })
+  stripeCustomerId: string;
+}
diff --git a/package/billing/customer/customer.repository.ts b/package/billing/customer/customer.repository.ts
new file mode 100644
index 0000000..a61e616
--- /dev/null
+++ b/package/billing/customer/customer.repository.ts
@@ -0,0 +1,19 @@
+import { Injectable } from '@nestjs/common';
+import { InjectDataSource } from '@nestjs/typeorm';
+import { DefaultTypeOrmRepository } from '@tlc/shared-module/typeorm';
+import { DataSource } from 'typeorm';
+import { Customer } from './customer.entity';
+
+@Injectable()
+export class CustomerRepository extends DefaultTypeOrmRepository<Customer> {
+  constructor(
+    @InjectDataSource('billing')
+    dataSource: DataSource
+  ) {
+    super(Customer, dataSource.manager);
+  }
+
+  async findOneByUserId(userId: string): Promise<Customer | null> {
+    return this.findOne({ where: { userId } });
+  }
+}
diff --git a/package/billing/customer/customer.service.ts b/package/billing/customer/customer.service.ts
new file mode 100644
index 0000000..ee91174
--- /dev/null
+++ b/package/billing/customer/customer.service.ts
@@ -0,0 +1,35 @@
+import { Injectable } from '@nestjs/common';
+import { StripeClient } from '../stripe/stripe.client';
+import { Customer } from './customer.entity';
+import { CustomerRepository } from './customer.repository';
+import { IdentityUserClient } from './identity-user.client';
+
+@Injectable()
+export class CustomerService {
+  constructor(
+    private readonly customerRepository: CustomerRepository,
+    private readonly identityUserClient: IdentityUserClient,
+    private readonly stripeClient: StripeClient
+  ) {}
+
+  /**
+   * Returns the Stripe customer id of the user, creating the customer on first use.
+   *
+   * The Stripe call is idempotent per user, so a retry after a failure between the
+   * Stripe call and the local save reuses the same Stripe customer.
+   */
+  async getOrCreateStripeCustomerId(userId: string, accessToken: string): Promise<string> {
+    const existing = await this.customerRepository.findOneByUserId(userId);
+    if (existing) return existing.stripeCustomerId;
+
+    const contact = await this.identityUserClient.getUserContact(accessToken);
+    const stripeCustomer = await this.stripeClient.createCustomer(
+      { userId, ...contact },
+      `customer-${userId}`
+    );
+    const customer = await this.customerRepository.save(
+      new Customer({ userId, stripeCustomerId: stripeCustomer.id })
+    );
+    return customer.stripeCustomerId;
+  }
+}
diff --git a/package/billing/customer/identity-user.client.ts b/package/billing/customer/identity-user.client.ts
new file mode 100644
index 0000000..183f512
--- /dev/null
+++ b/package/billing/customer/identity-user.client.ts
@@ -0,0 +1,61 @@
+import { Injectable, ServiceUnavailableException } from '@nestjs/common';
+import { ConfigService } from '@tlc/shared-module/config';
+import { HttpClient } from '@tlc/shared-module/http-client';
+import { AppLogger } from '@tlc/shared-module/logger';
+import { BillingConfig } from '../config';
+
+export interface IdentityUserContact {
+  email: string;
+  name: string;
+}
+
+interface GetProfileResponse {
+  data?: { getProfile?: { email: string; firstName: string; lastName: string } };
+  errors?: { message: string }[];
+}
+
+/**
+ * Reads the contact data billing needs (e-mail, name) from the identity module over its
+ * public GraphQL API, on behalf of the caller. Billing never touches identity's database.
+ */
+@Injectable()
+export class IdentityUserClient {
+  constructor(
+    private readonly httpClient: HttpClient,
+    private readonly configService: ConfigService<BillingConfig>,
+    private readonly logger: AppLogger
+  ) {}
+
+  async getUserContact(accessToken: string): Promise<IdentityUserContact> {
+    let response: GetProfileResponse;
+    try {
+      response = await this.httpClient.post<GetProfileResponse>(
+        this.configService.get('billing.identityApi.url'),
+        { query: 'query { getProfile { email firstName lastName } }' },
+        { timeout: 5000, headers: { Authorization: `Bearer ${accessToken}` } }
+      );
+    } catch (error) {
+      this.logger.error('Failed to fetch user data from identity', {
+        module: 'billing',
+        operation: 'identity_get_profile_error',
+        error: (error as Error).message,
+      });
+      throw new ServiceUnavailableException(
+        'User data is temporarily unavailable, please try again'
+      );
+    }
+
+    const profile = response.data?.getProfile;
+    if (!profile) {
+      this.logger.error('Identity returned no profile', {
+        module: 'billing',
+        operation: 'identity_get_profile_empty',
+        errors: response.errors?.map((e) => e.message),
+      });
+      throw new ServiceUnavailableException(
+        'User data is temporarily unavailable, please try again'
+      );
+    }
+    return { email: profile.email, name: `${profile.firstName} ${profile.lastName}`.trim() };
+  }
+}
diff --git a/package/billing/plan/plan.entity.ts b/package/billing/plan/plan.entity.ts
index b3255d9..f9c52f9 100644
--- a/package/billing/plan/plan.entity.ts
+++ b/package/billing/plan/plan.entity.ts
@@ -38,6 +38,10 @@ export class Plan extends DefaultEntity<Plan> {
   @Column({ type: 'int', nullable: true })
   trialPeriod: number;
 
+  /** Stripe Price that backs this plan (`price_...`). */
+  @Column({ type: 'varchar', length: 255, nullable: true, unique: true })
+  stripePriceId: string | null;
+
   @Column({ type: 'varchar', length: 255, nullable: true })
   taxCategoryId: string | null;
 
diff --git a/package/billing/plan/plan.repository.ts b/package/billing/plan/plan.repository.ts
index 9ae95c5..e833cf1 100644
--- a/package/billing/plan/plan.repository.ts
+++ b/package/billing/plan/plan.repository.ts
@@ -12,4 +12,8 @@ export class PlanRepository extends DefaultTypeOrmRepository<Plan> {
   ) {
     super(Plan, dataSource.manager);
   }
+
+  async findOneByStripePriceId(stripePriceId: string): Promise<Plan | null> {
+    return this.findOne({ where: { stripePriceId } });
+  }
 }
diff --git a/package/billing/shared/persistence/billing-persistence.module.ts b/package/billing/shared/persistence/billing-persistence.module.ts
index ef86367..8ac9dc3 100644
--- a/package/billing/shared/persistence/billing-persistence.module.ts
+++ b/package/billing/shared/persistence/billing-persistence.module.ts
@@ -20,6 +20,8 @@ import { PaymentRepository } from '../../payment/payment.repository';
 import { DunningAttemptRepository } from '../../payment/dunning-attempt.repository';
 import { TaxCalculationSummaryRepository } from '../../tax/tax-calculation-summary.repository';
 import { TaxCalculationErrorRepository } from '../../tax/tax-calculation-error.repository';
+import { CustomerRepository } from '../../customer/customer.repository';
+import { StripeEventRepository } from '../../stripe/stripe-event.repository';
 import { dataSourceOptionsFactory } from './typeorm-datasource.factory';
 
 const repositories = [
@@ -39,6 +41,8 @@ const repositories = [
   DunningAttemptRepository,
   TaxCalculationSummaryRepository,
   TaxCalculationErrorRepository,
+  CustomerRepository,
+  StripeEventRepository,
 ];
 
 @Module({
diff --git a/package/billing/shared/persistence/migration/1796629131507-migration.ts b/package/billing/shared/persistence/migration/1796629131507-migration.ts
new file mode 100644
index 0000000..b00cfc9
--- /dev/null
+++ b/package/billing/shared/persistence/migration/1796629131507-migration.ts
@@ -0,0 +1,40 @@
+import { MigrationInterface, QueryRunner } from "typeorm";
+
+export class Migration1796629131507 implements MigrationInterface {
+    name = 'Migration1796629131507'
+
+    public async up(queryRunner: QueryRunner): Promise<void> {
+        await queryRunner.query(`CREATE TABLE "BillingCustomer" ("id" uuid NOT NULL, "createdAt" TIMESTAMP NOT NULL DEFAULT now(), "updatedAt" TIMESTAMP NOT NULL DEFAULT now(), "deletedAt" TIMESTAMP, "userId" character varying NOT NULL, "stripeCustomerId" character varying NOT NULL, CONSTRAINT "UQ_622f148fe2e0eb047797e18d995" UNIQUE ("userId"), CONSTRAINT "UQ_82ad843bf092cbecd6726ebe7a6" UNIQUE ("stripeCustomerId"), CONSTRAINT "PK_9b6ef2e86e918bd001f63ca606c" PRIMARY KEY ("id"))`);
+        await queryRunner.query(`CREATE TABLE "BillingStripeEvent" ("id" uuid NOT NULL, "createdAt" TIMESTAMP NOT NULL DEFAULT now(), "updatedAt" TIMESTAMP NOT NULL DEFAULT now(), "deletedAt" TIMESTAMP, "stripeEventId" character varying NOT NULL, "type" character varying NOT NULL, CONSTRAINT "UQ_c5266afae135f51a535293caf92" UNIQUE ("stripeEventId"), CONSTRAINT "PK_66c364a3d5a629b3a8478e21f4e" PRIMARY KEY ("id"))`);
+        await queryRunner.query(`ALTER TABLE "Plan" ADD "stripePriceId" character varying(255)`);
+        await queryRunner.query(`ALTER TABLE "Plan" ADD CONSTRAINT "UQ_c59262785a034594e5a33c950af" UNIQUE ("stripePriceId")`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ADD "stripeSubscriptionId" character varying(255)`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ADD "stripeCustomerId" character varying(255)`);
+        await queryRunner.query(`ALTER TYPE "public"."Subscription_status_enum" RENAME TO "Subscription_status_enum_old"`);
+        await queryRunner.query(`CREATE TYPE "public"."Subscription_status_enum" AS ENUM('Active', 'Inactive', 'Trialing', 'PastDue', 'Suspended', 'Cancelled', 'Expired', 'Paused')`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" DROP DEFAULT`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" TYPE "public"."Subscription_status_enum" USING "status"::"text"::"public"."Subscription_status_enum"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" SET DEFAULT 'Inactive'`);
+        await queryRunner.query(`DROP TYPE "public"."Subscription_status_enum_old"`);
+        await queryRunner.query(`CREATE UNIQUE INDEX "IDX_60260751cf8c36ddd50646bfb9" ON "Subscription" ("stripeSubscriptionId") `);
+        await queryRunner.query(`CREATE UNIQUE INDEX "UQ_Subscription_userId_stripe" ON "Subscription" ("userId") WHERE "stripeSubscriptionId" IS NOT NULL`);
+    }
+
+    public async down(queryRunner: QueryRunner): Promise<void> {
+        await queryRunner.query(`DROP INDEX "public"."UQ_Subscription_userId_stripe"`);
+        await queryRunner.query(`DROP INDEX "public"."IDX_60260751cf8c36ddd50646bfb9"`);
+        await queryRunner.query(`CREATE TYPE "public"."Subscription_status_enum_old" AS ENUM('Active', 'Inactive', 'Trialing', 'PastDue', 'Suspended', 'Cancelled', 'Expired')`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" DROP DEFAULT`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" TYPE "public"."Subscription_status_enum_old" USING "status"::"text"::"public"."Subscription_status_enum_old"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" SET DEFAULT 'Inactive'`);
+        await queryRunner.query(`DROP TYPE "public"."Subscription_status_enum"`);
+        await queryRunner.query(`ALTER TYPE "public"."Subscription_status_enum_old" RENAME TO "Subscription_status_enum"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" DROP COLUMN "stripeCustomerId"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" DROP COLUMN "stripeSubscriptionId"`);
+        await queryRunner.query(`ALTER TABLE "Plan" DROP CONSTRAINT "UQ_c59262785a034594e5a33c950af"`);
+        await queryRunner.query(`ALTER TABLE "Plan" DROP COLUMN "stripePriceId"`);
+        await queryRunner.query(`DROP TABLE "BillingStripeEvent"`);
+        await queryRunner.query(`DROP TABLE "BillingCustomer"`);
+    }
+
+}
diff --git a/package/billing/shared/persistence/typeorm-datasource.factory.ts b/package/billing/shared/persistence/typeorm-datasource.factory.ts
index e6b7608..6d6879e 100644
--- a/package/billing/shared/persistence/typeorm-datasource.factory.ts
+++ b/package/billing/shared/persistence/typeorm-datasource.factory.ts
@@ -17,7 +17,7 @@ export const dataSourceOptionsFactory = (
     database: configService.get('billing.database.database'),
     synchronize: false,
     dropSchema: false, 
-    entities: [join(__dirname, '../../plan', '*.entity.{ts,js}'), join(__dirname, '../../discount', '*.entity.{ts,js}'), join(__dirname, '../../add-on', '*.entity.{ts,js}'), join(__dirname, '../../credit', '*.entity.{ts,js}'), join(__dirname, '../../tax', '*.entity.{ts,js}'), join(__dirname, '../../usage', '*.entity.{ts,js}'), join(__dirname, '../../payment', '*.entity.{ts,js}'), join(__dirname, '../../invoice', '*.entity.{ts,js}'), join(__dirname, '../../subscription', '*.entity.{ts,js}')],
+    entities: [join(__dirname, '../../plan', '*.entity.{ts,js}'), join(__dirname, '../../discount', '*.entity.{ts,js}'), join(__dirname, '../../add-on', '*.entity.{ts,js}'), join(__dirname, '../../credit', '*.entity.{ts,js}'), join(__dirname, '../../tax', '*.entity.{ts,js}'), join(__dirname, '../../usage', '*.entity.{ts,js}'), join(__dirname, '../../payment', '*.entity.{ts,js}'), join(__dirname, '../../invoice', '*.entity.{ts,js}'), join(__dirname, '../../subscription', '*.entity.{ts,js}'), join(__dirname, '../../customer', '*.entity.{ts,js}'), join(__dirname, '../../stripe', '*.entity.{ts,js}')],
     migrations: [join(__dirname, 'migration', '*-migration.{ts,js}')],
     migrationsRun: false,
     migrationsTableName: 'billing_migrations',
diff --git a/package/billing/stripe/__test__/stripe.client.spec.ts b/package/billing/stripe/__test__/stripe.client.spec.ts
new file mode 100644
index 0000000..203b873
--- /dev/null
+++ b/package/billing/stripe/__test__/stripe.client.spec.ts
@@ -0,0 +1,34 @@
+import { encodeStripeForm } from '../stripe.client';
+
+describe('encodeStripeForm', () => {
+  it('encodes nested objects and arrays with bracket notation', () => {
+    const encoded = encodeStripeForm({
+      customer: 'cus_1',
+      items: [{ price: 'price_1' }],
+      trial_settings: { end_behavior: { missing_payment_method: 'pause' } },
+      trial_period_days: 14,
+    });
+
+    const params = new URLSearchParams(encoded);
+    expect(Object.fromEntries(params)).toEqual({
+      customer: 'cus_1',
+      'items[0][price]': 'price_1',
+      'trial_settings[end_behavior][missing_payment_method]': 'pause',
+      trial_period_days: '14',
+    });
+  });
+
+  it('keeps boolean values and skips undefined/null', () => {
+    const params = new URLSearchParams(
+      encodeStripeForm({ cancel_at_period_end: true, name: undefined, email: null })
+    );
+
+    expect(Object.fromEntries(params)).toEqual({ cancel_at_period_end: 'true' });
+  });
+
+  it('url-encodes special characters', () => {
+    const encoded = encodeStripeForm({ email: 'a+b@fakeflix.com' });
+
+    expect(encoded).toBe('email=a%2Bb%40fakeflix.com');
+  });
+});
diff --git a/package/billing/stripe/stripe-event.entity.ts b/package/billing/stripe/stripe-event.entity.ts
new file mode 100644
index 0000000..eed2e6a
--- /dev/null
+++ b/package/billing/stripe/stripe-event.entity.ts
@@ -0,0 +1,12 @@
+import { DefaultEntity } from '@tlc/shared-module/typeorm';
+import { Column, Entity } from 'typeorm';
+
+/** Stripe webhook events already processed — used to deduplicate redeliveries. */
+@Entity({ name: 'BillingStripeEvent' })
+export class StripeEvent extends DefaultEntity<StripeEvent> {
+  @Column({ unique: true })
+  stripeEventId: string;
+
+  @Column()
+  type: string;
+}
diff --git a/package/billing/stripe/stripe-event.repository.ts b/package/billing/stripe/stripe-event.repository.ts
new file mode 100644
index 0000000..683ccfe
--- /dev/null
+++ b/package/billing/stripe/stripe-event.repository.ts
@@ -0,0 +1,19 @@
+import { Injectable } from '@nestjs/common';
+import { InjectDataSource } from '@nestjs/typeorm';
+import { DefaultTypeOrmRepository } from '@tlc/shared-module/typeorm';
+import { DataSource } from 'typeorm';
+import { StripeEvent } from './stripe-event.entity';
+
+@Injectable()
+export class StripeEventRepository extends DefaultTypeOrmRepository<StripeEvent> {
+  constructor(
+    @InjectDataSource('billing')
+    dataSource: DataSource
+  ) {
+    super(StripeEvent, dataSource.manager);
+  }
+
+  async wasProcessed(stripeEventId: string): Promise<boolean> {
+    return this.existsBy({ stripeEventId });
+  }
+}
diff --git a/package/billing/stripe/stripe-signature.service.ts b/package/billing/stripe/stripe-signature.service.ts
new file mode 100644
index 0000000..d7c07c2
--- /dev/null
+++ b/package/billing/stripe/stripe-signature.service.ts
@@ -0,0 +1,67 @@
+import { Injectable } from '@nestjs/common';
+import { ConfigService } from '@tlc/shared-module/config';
+import { createHmac, timingSafeEqual } from 'crypto';
+import { BillingConfig } from '../config';
+import { StripeWebhookEvent } from './stripe.types';
+
+/** Maximum age of a webhook signature, as recommended by Stripe. */
+const TOLERANCE_SECONDS = 300;
+
+export class InvalidStripeSignatureException extends Error {}
+
+/** Verifies the `Stripe-Signature` header (`t=<ts>,v1=<hmac>[,v1=...]`) of webhook deliveries. */
+@Injectable()
+export class StripeSignatureService {
+  constructor(private readonly configService: ConfigService<BillingConfig>) {}
+
+  /**
+   * @returns the parsed event, only if the signature is valid and recent.
+   * @throws InvalidStripeSignatureException otherwise (including when no secret is configured).
+   */
+  constructEvent(rawBody: Buffer | undefined, signatureHeader: string | undefined): StripeWebhookEvent {
+    const secret = this.configService.get('billing.stripe.webhookSecret');
+    if (!secret) {
+      throw new InvalidStripeSignatureException('Webhook secret is not configured');
+    }
+    if (!rawBody || !signatureHeader) {
+      throw new InvalidStripeSignatureException('Missing payload or signature');
+    }
+
+    const { timestamp, signatures } = this.parseHeader(signatureHeader);
+    if (!timestamp || signatures.length === 0) {
+      throw new InvalidStripeSignatureException('Malformed signature header');
+    }
+
+    const expected = createHmac('sha256', secret)
+      .update(`${timestamp}.${rawBody.toString('utf8')}`)
+      .digest();
+    const matches = signatures.some((signature) => this.safeEqual(expected, signature));
+    if (!matches) {
+      throw new InvalidStripeSignatureException('Signature mismatch');
+    }
+
+    const ageSeconds = Math.abs(Date.now() / 1000 - Number(timestamp));
+    if (!Number.isFinite(ageSeconds) || ageSeconds > TOLERANCE_SECONDS) {
+      throw new InvalidStripeSignatureException('Timestamp outside the tolerance zone');
+    }
+
+    try {
+      return JSON.parse(rawBody.toString('utf8')) as StripeWebhookEvent;
+    } catch {
+      throw new InvalidStripeSignatureException('Payload is not valid JSON');
+    }
+  }
+
+  private parseHeader(header: string): { timestamp?: string; signatures: string[] } {
+    const parts = header.split(',').map((part) => part.trim().split('='));
+    return {
+      timestamp: parts.find(([key]) => key === 't')?.[1],
+      signatures: parts.filter(([key]) => key === 'v1').map(([, value]) => value),
+    };
+  }
+
+  private safeEqual(expected: Buffer, hexSignature: string): boolean {
+    const received = Buffer.from(hexSignature, 'hex');
+    return received.length === expected.length && timingSafeEqual(new Uint8Array(received), new Uint8Array(expected));
+  }
+}
diff --git a/package/billing/stripe/stripe-webhook.controller.ts b/package/billing/stripe/stripe-webhook.controller.ts
new file mode 100644
index 0000000..2ec3e4f
--- /dev/null
+++ b/package/billing/stripe/stripe-webhook.controller.ts
@@ -0,0 +1,47 @@
+import {
+  BadRequestException,
+  Controller,
+  Headers,
+  HttpCode,
+  HttpStatus,
+  Post,
+  RawBodyRequest,
+  Req,
+} from '@nestjs/common';
+import { AppLogger } from '@tlc/shared-module/logger';
+import { Request } from 'express';
+import { InvalidStripeSignatureException, StripeSignatureService } from './stripe-signature.service';
+import { StripeWebhookService } from './stripe-webhook.service';
+
+@Controller('webhooks')
+export class StripeWebhookController {
+  constructor(
+    private readonly signatureService: StripeSignatureService,
+    private readonly webhookService: StripeWebhookService,
+    private readonly logger: AppLogger
+  ) {}
+
+  /** Public endpoint: authenticity comes from the Stripe signature, not from a user token. */
+  @Post('stripe')
+  @HttpCode(HttpStatus.OK)
+  async receive(
+    @Req() request: RawBodyRequest<Request>,
+    @Headers('stripe-signature') signature: string | undefined
+  ): Promise<{ received: true }> {
+    try {
+      const event = this.signatureService.constructEvent(request.rawBody, signature);
+      await this.webhookService.handleEvent(event);
+      return { received: true };
+    } catch (error) {
+      if (error instanceof InvalidStripeSignatureException) {
+        this.logger.warn('Invalid Stripe webhook signature', {
+          module: 'billing',
+          operation: 'stripe_webhook_invalid_signature',
+          reason: error.message,
+        });
+        throw new BadRequestException('Invalid signature');
+      }
+      throw error;
+    }
+  }
+}
diff --git a/package/billing/stripe/stripe-webhook.service.ts b/package/billing/stripe/stripe-webhook.service.ts
new file mode 100644
index 0000000..8a2ca5b
--- /dev/null
+++ b/package/billing/stripe/stripe-webhook.service.ts
@@ -0,0 +1,100 @@
+import { Injectable } from '@nestjs/common';
+import { NotFoundDomainException } from '@tlc/shared-lib/common';
+import { AppLogger } from '@tlc/shared-module/logger';
+import { SubscriptionSyncService } from '../subscription/subscription-sync.service';
+import { StripeClient } from './stripe.client';
+import { StripeEvent } from './stripe-event.entity';
+import { StripeEventRepository } from './stripe-event.repository';
+import { StripeEventType, StripeWebhookEvent } from './stripe.types';
+
+/**
+ * Applies Stripe webhook events to the local subscriptions.
+ *
+ * - Deduplicated by event id (only recorded after success, so failures are retried by Stripe).
+ * - Never trusts the payload's state: it re-reads the subscription from Stripe, so
+ *   out-of-order deliveries cannot move a subscription back to an older state.
+ * - Throws on failure so the controller answers 5xx and Stripe redelivers.
+ */
+@Injectable()
+export class StripeWebhookService {
+  constructor(
+    private readonly stripeClient: StripeClient,
+    private readonly syncService: SubscriptionSyncService,
+    private readonly stripeEventRepository: StripeEventRepository,
+    private readonly logger: AppLogger
+  ) {}
+
+  async handleEvent(event: StripeWebhookEvent): Promise<void> {
+    if (await this.stripeEventRepository.wasProcessed(event.id)) {
+      this.logger.log('Stripe event already processed', {
+        module: 'billing',
+        operation: 'stripe_webhook_duplicate',
+        eventId: event.id,
+      });
+      return;
+    }
+
+    const handled = await this.dispatch(event);
+    if (handled) {
+      await this.markProcessed(event);
+    }
+  }
+
+  /** @returns false when the event is not relevant to Fakeflix. */
+  private async dispatch(event: StripeWebhookEvent): Promise<boolean> {
+    switch (event.type) {
+      case StripeEventType.SubscriptionCreated:
+        // The local row is written by the start-trial flow itself; nothing to do if it is not there yet.
+        await this.syncSubscription(event, { ignoreMissingLocal: true });
+        return true;
+      case StripeEventType.SubscriptionUpdated:
+      case StripeEventType.SubscriptionDeleted:
+      case StripeEventType.SubscriptionPaused:
+      case StripeEventType.SubscriptionResumed:
+        await this.syncSubscription(event);
+        return true;
+      case StripeEventType.SubscriptionTrialWillEnd:
+        await this.notifyTrialEnding(event);
+        return true;
+      default:
+        return false;
+    }
+  }
+
+  private async syncSubscription(
+    event: StripeWebhookEvent,
+    options: { ignoreMissingLocal?: boolean } = {}
+  ): Promise<void> {
+    if (!this.isFakeflixSubscription(event)) return;
+    const stripeSubscription = await this.stripeClient.getSubscription(event.data.object.id);
+    try {
+      await this.syncService.syncFromStripe(stripeSubscription);
+    } catch (error) {
+      if (options.ignoreMissingLocal && error instanceof NotFoundDomainException) return;
+      throw error;
+    }
+  }
+
+  private async notifyTrialEnding(event: StripeWebhookEvent): Promise<void> {
+    if (!this.isFakeflixSubscription(event)) return;
+    const stripeSubscription = await this.stripeClient.getSubscription(event.data.object.id);
+    await this.syncService.handleTrialEnding(stripeSubscription);
+  }
+
+  /** Subscriptions created by Fakeflix carry the user id in their metadata; ignore any other. */
+  private isFakeflixSubscription(event: StripeWebhookEvent): boolean {
+    const metadata = event.data.object.metadata as Record<string, string> | undefined;
+    return Boolean(metadata?.userId);
+  }
+
+  private async markProcessed(event: StripeWebhookEvent): Promise<void> {
+    try {
+      await this.stripeEventRepository.save(
+        new StripeEvent({ stripeEventId: event.id, type: event.type })
+      );
+    } catch (error) {
+      // A concurrent delivery of the same event finished first: that is fine.
+      if (!(await this.stripeEventRepository.wasProcessed(event.id))) throw error;
+    }
+  }
+}
diff --git a/package/billing/stripe/stripe.client.ts b/package/billing/stripe/stripe.client.ts
new file mode 100644
index 0000000..03cd758
--- /dev/null
+++ b/package/billing/stripe/stripe.client.ts
@@ -0,0 +1,173 @@
+import {
+  BadRequestException,
+  Injectable,
+  ServiceUnavailableException,
+} from '@nestjs/common';
+import { ConfigService } from '@tlc/shared-module/config';
+import { HttpClient, HttpClientException } from '@tlc/shared-module/http-client';
+import { AppLogger } from '@tlc/shared-module/logger';
+import { BillingConfig } from '../config';
+import {
+  CreateStripeCustomerInput,
+  CreateStripeTrialInput,
+  StripeCustomer,
+  StripeSubscription,
+} from './stripe.types';
+
+const STRIPE_API_VERSION = '2025-04-30.basil';
+const REQUEST_TIMEOUT_MS = 10_000;
+
+/**
+ * Stripe REST API client. Owns URLs, authentication, form encoding, timeouts and
+ * error translation — services only see business operations.
+ *
+ * Mutating calls that must be safe to retry take an idempotency key.
+ */
+@Injectable()
+export class StripeClient {
+  constructor(
+    private readonly httpClient: HttpClient,
+    private readonly configService: ConfigService<BillingConfig>,
+    private readonly logger: AppLogger
+  ) {}
+
+  async createCustomer(
+    input: CreateStripeCustomerInput,
+    idempotencyKey: string
+  ): Promise<StripeCustomer> {
+    return this.post<StripeCustomer>(
+      '/v1/customers',
+      {
+        email: input.email,
+        name: input.name,
+        metadata: { userId: input.userId },
+      },
+      idempotencyKey
+    );
+  }
+
+  /** Creates a subscription in trial mode that never requires a payment method. */
+  async createTrialSubscription(
+    input: CreateStripeTrialInput,
+    idempotencyKey: string
+  ): Promise<StripeSubscription> {
+    return this.post<StripeSubscription>(
+      '/v1/subscriptions',
+      {
+        customer: input.customerId,
+        items: [{ price: input.priceId }],
+        trial_period_days: input.trialDays,
+        // No card on file at the end of the trial: pause instead of invoicing.
+        trial_settings: { end_behavior: { missing_payment_method: 'pause' } },
+        metadata: { userId: input.userId, planId: input.planId },
+      },
+      idempotencyKey
+    );
+  }
+
+  async getSubscription(subscriptionId: string): Promise<StripeSubscription> {
+    return this.request(() =>
+      this.httpClient.get<StripeSubscription>(
+        this.url(`/v1/subscriptions/${encodeURIComponent(subscriptionId)}`),
+        this.options()
+      )
+    );
+  }
+
+  async cancelSubscriptionImmediately(subscriptionId: string): Promise<StripeSubscription> {
+    return this.request(() =>
+      this.httpClient.delete<StripeSubscription>(
+        this.url(`/v1/subscriptions/${encodeURIComponent(subscriptionId)}`),
+        this.options()
+      )
+    );
+  }
+
+  async cancelSubscriptionAtPeriodEnd(subscriptionId: string): Promise<StripeSubscription> {
+    return this.post<StripeSubscription>(
+      `/v1/subscriptions/${encodeURIComponent(subscriptionId)}`,
+      { cancel_at_period_end: true }
+    );
+  }
+
+  private async post<T extends Record<string, unknown>>(
+    path: string,
+    body: Record<string, unknown>,
+    idempotencyKey?: string
+  ): Promise<T> {
+    return this.request(() =>
+      this.httpClient.post<T>(this.url(path), encodeStripeForm(body), {
+        ...this.options(idempotencyKey),
+      })
+    );
+  }
+
+  private url(path: string): string {
+    return `${this.configService.get('billing.stripe.baseUrl')}${path}`;
+  }
+
+  private options(idempotencyKey?: string): Record<string, unknown> {
+    const apiKey = this.configService.get('billing.stripe.apiKey');
+    if (!apiKey) {
+      this.logger.error('Stripe API key is not configured');
+      throw new ServiceUnavailableException('Payment provider is not configured');
+    }
+    return {
+      timeout: REQUEST_TIMEOUT_MS,
+      headers: {
+        Authorization: `Bearer ${apiKey}`,
+        'Content-Type': 'application/x-www-form-urlencoded',
+        'Stripe-Version': STRIPE_API_VERSION,
+        ...(idempotencyKey ? { 'Idempotency-Key': idempotencyKey } : {}),
+      },
+    };
+  }
+
+  private async request<T>(call: () => Promise<T>): Promise<T> {
+    try {
+      return await call();
+    } catch (error) {
+      throw this.translateError(error);
+    }
+  }
+
+  /** Request mistakes become 400s; anything else is a temporary provider problem the caller can retry. */
+  private translateError(error: unknown): Error {
+    if (!(error instanceof HttpClientException)) {
+      return error as Error;
+    }
+    const status = error.statusCode;
+    this.logger.warn('Stripe request failed', {
+      module: 'billing',
+      operation: 'stripe_request_error',
+      status,
+      error: error.message,
+    });
+    const isClientMistake =
+      status !== undefined && status >= 400 && status < 500 && ![401, 403, 409, 429].includes(status);
+    if (isClientMistake) {
+      const body = error.responseBody as { error?: { message?: string } } | undefined;
+      return new BadRequestException(body?.error?.message ?? 'Payment provider rejected the request');
+    }
+    return new ServiceUnavailableException(
+      'Payment provider is temporarily unavailable, please try again'
+    );
+  }
+}
+
+/** Encodes nested objects/arrays with Stripe's bracket notation (`items[0][price]=...`). */
+export function encodeStripeForm(data: Record<string, unknown>): string {
+  const params = new URLSearchParams();
+  const append = (key: string, value: unknown): void => {
+    if (value === undefined || value === null) return;
+    if (Array.isArray(value)) {
+      value.forEach((item, index) => append(`${key}[${index}]`, item));
+    } else if (typeof value === 'object') {
+      Object.entries(value).forEach(([k, v]) => append(`${key}[${k}]`, v));
+    } else {
+      params.append(key, String(value));
+    }
+  };
+  Object.entries(data).forEach(([key, value]) => append(key, value));
+  return params.toString();
+}
diff --git a/package/billing/stripe/stripe.types.ts b/package/billing/stripe/stripe.types.ts
new file mode 100644
index 0000000..22f4ad0
--- /dev/null
+++ b/package/billing/stripe/stripe.types.ts
@@ -0,0 +1,61 @@
+export enum StripeSubscriptionStatus {
+  Incomplete = 'incomplete',
+  IncompleteExpired = 'incomplete_expired',
+  Trialing = 'trialing',
+  Active = 'active',
+  PastDue = 'past_due',
+  Canceled = 'canceled',
+  Unpaid = 'unpaid',
+  Paused = 'paused',
+}
+
+export enum StripeEventType {
+  SubscriptionCreated = 'customer.subscription.created',
+  SubscriptionUpdated = 'customer.subscription.updated',
+  SubscriptionDeleted = 'customer.subscription.deleted',
+  SubscriptionPaused = 'customer.subscription.paused',
+  SubscriptionResumed = 'customer.subscription.resumed',
+  SubscriptionTrialWillEnd = 'customer.subscription.trial_will_end',
+}
+
+/** Only the fields of a Stripe Subscription object that Fakeflix reads (unix timestamps in seconds). */
+export interface StripeSubscription {
+  id: string;
+  customer: string;
+  status: StripeSubscriptionStatus;
+  trial_end: number | null;
+  cancel_at_period_end: boolean;
+  canceled_at: number | null;
+  ended_at: number | null;
+  /** Older API versions expose the period on the subscription... */
+  current_period_start?: number;
+  current_period_end?: number;
+  /** ...newer ones expose it on each item. */
+  items?: { data: { current_period_start?: number; current_period_end?: number }[] };
+  metadata?: Record<string, string>;
+}
+
+export interface StripeCustomer {
+  id: string;
+}
+
+export interface StripeWebhookEvent {
+  id: string;
+  type: string;
+  created: number;
+  data: { object: { id: string } & Record<string, unknown> };
+}
+
+export interface CreateStripeCustomerInput {
+  userId: string;
+  email: string;
+  name: string;
+}
+
+export interface CreateStripeTrialInput {
+  customerId: string;
+  priceId: string;
+  trialDays: number;
+  userId: string;
+  planId: string;
+}
diff --git a/package/billing/subscription/__test__/subscription-sync.service.spec.ts b/package/billing/subscription/__test__/subscription-sync.service.spec.ts
new file mode 100644
index 0000000..32f3fad
--- /dev/null
+++ b/package/billing/subscription/__test__/subscription-sync.service.spec.ts
@@ -0,0 +1,82 @@
+import { Subscription } from '../subscription.entity';
+import { SubscriptionStatus } from '../subscription.types';
+import { SubscriptionSyncService } from '../subscription-sync.service';
+import { StripeSubscriptionStatus } from '../../stripe/stripe.types';
+import { stripeSubscriptionFactory } from '../../__test__/factory/stripe.test-factory';
+
+describe('SubscriptionSyncService.applyStripeState', () => {
+  const service = new SubscriptionSyncService(
+    undefined as never,
+    undefined as never,
+    undefined as never
+  );
+  const newSubscription = () => new Subscription({ userId: 'user', planId: 'plan' });
+
+  it.each([
+    [StripeSubscriptionStatus.Trialing, SubscriptionStatus.Trialing],
+    [StripeSubscriptionStatus.Active, SubscriptionStatus.Active],
+    [StripeSubscriptionStatus.PastDue, SubscriptionStatus.PastDue],
+    [StripeSubscriptionStatus.Paused, SubscriptionStatus.Paused],
+    [StripeSubscriptionStatus.Canceled, SubscriptionStatus.Cancelled],
+    [StripeSubscriptionStatus.Unpaid, SubscriptionStatus.Suspended],
+    [StripeSubscriptionStatus.Incomplete, SubscriptionStatus.Inactive],
+    [StripeSubscriptionStatus.IncompleteExpired, SubscriptionStatus.Expired],
+  ])('maps Stripe status %s to %s', (stripeStatus, expected) => {
+    const subscription = newSubscription();
+
+    service.applyStripeState(subscription, stripeSubscriptionFactory({ status: stripeStatus }));
+
+    expect(subscription.status).toBe(expected);
+  });
+
+  it('copies ids, trial end and the scheduled cancellation flag', () => {
+    const subscription = newSubscription();
+    const stripe = stripeSubscriptionFactory({
+      id: 'sub_1',
+      customer: 'cus_1',
+      trial_end: 1_700_000_000,
+      cancel_at_period_end: true,
+    });
+
+    service.applyStripeState(subscription, stripe);
+
+    expect(subscription).toMatchObject({
+      stripeSubscriptionId: 'sub_1',
+      stripeCustomerId: 'cus_1',
+      trialEndsAt: new Date(1_700_000_000_000),
+      cancelAtPeriodEnd: true,
+      endDate: null,
+    });
+  });
+
+  it('reads the billing period from the items on newer Stripe API versions', () => {
+    const subscription = newSubscription();
+    const stripe = stripeSubscriptionFactory({
+      current_period_start: undefined,
+      current_period_end: undefined,
+      items: { data: [{ current_period_start: 1_700_000_000, current_period_end: 1_700_086_400 }] },
+    });
+
+    service.applyStripeState(subscription, stripe);
+
+    expect(subscription.currentPeriodEnd).toEqual(new Date(1_700_086_400_000));
+  });
+
+  it('sets the end date only for cancelled subscriptions', () => {
+    const subscription = newSubscription();
+
+    service.applyStripeState(
+      subscription,
+      stripeSubscriptionFactory({
+        status: StripeSubscriptionStatus.Canceled,
+        canceled_at: 1_700_000_000,
+        ended_at: 1_700_000_100,
+        trial_end: null,
+      })
+    );
+
+    expect(subscription.endDate).toEqual(new Date(1_700_000_100_000));
+    expect(subscription.canceledAt).toEqual(new Date(1_700_000_000_000));
+    expect(subscription.trialEndsAt).toBeNull();
+  });
+});
diff --git a/package/billing/subscription/subscription-state-machine.service.ts b/package/billing/subscription/subscription-state-machine.service.ts
index f67ffb9..d2823fb 100644
--- a/package/billing/subscription/subscription-state-machine.service.ts
+++ b/package/billing/subscription/subscription-state-machine.service.ts
@@ -5,10 +5,11 @@ import { SubscriptionStatus } from './subscription.types';
 @Injectable()
 export class SubscriptionStateMachineService {
   private readonly ALLOWED_TRANSITIONS: Map<SubscriptionStatus, SubscriptionStatus[]> = new Map([
-    [SubscriptionStatus.Trialing, [SubscriptionStatus.Active, SubscriptionStatus.PastDue, SubscriptionStatus.Expired, SubscriptionStatus.Cancelled]],
-    [SubscriptionStatus.Active, [SubscriptionStatus.PastDue, SubscriptionStatus.Cancelled, SubscriptionStatus.Expired]],
+    [SubscriptionStatus.Trialing, [SubscriptionStatus.Active, SubscriptionStatus.PastDue, SubscriptionStatus.Expired, SubscriptionStatus.Cancelled, SubscriptionStatus.Paused]],
+    [SubscriptionStatus.Active, [SubscriptionStatus.PastDue, SubscriptionStatus.Cancelled, SubscriptionStatus.Expired, SubscriptionStatus.Paused]],
     [SubscriptionStatus.PastDue, [SubscriptionStatus.Active, SubscriptionStatus.Suspended, SubscriptionStatus.Cancelled]],
     [SubscriptionStatus.Suspended, [SubscriptionStatus.Active, SubscriptionStatus.Cancelled]],
+    [SubscriptionStatus.Paused, [SubscriptionStatus.Active, SubscriptionStatus.Cancelled]],
     [SubscriptionStatus.Cancelled, []],
     [SubscriptionStatus.Expired, []],
     [SubscriptionStatus.Inactive, [SubscriptionStatus.Active]],
diff --git a/package/billing/subscription/subscription-sync.service.ts b/package/billing/subscription/subscription-sync.service.ts
new file mode 100644
index 0000000..328c699
--- /dev/null
+++ b/package/billing/subscription/subscription-sync.service.ts
@@ -0,0 +1,118 @@
+import { Injectable } from '@nestjs/common';
+import { NotFoundDomainException } from '@tlc/shared-lib/common';
+import { EventEmitterService } from '@tlc/shared-module/event';
+import { AppLogger } from '@tlc/shared-module/logger';
+import {
+  BillingEvent,
+  BillingSubscriptionStatusChangedPayload,
+  BillingTrialEndingPayload,
+} from '@tlc/shared-module/public-api';
+import { StripeSubscription, StripeSubscriptionStatus } from '../stripe/stripe.types';
+import { Subscription } from './subscription.entity';
+import { SubscriptionRepository } from './subscription.repository';
+import { SubscriptionStatus } from './subscription.types';
+
+const STATUS_FROM_STRIPE: Record<StripeSubscriptionStatus, SubscriptionStatus> = {
+  [StripeSubscriptionStatus.Trialing]: SubscriptionStatus.Trialing,
+  [StripeSubscriptionStatus.Active]: SubscriptionStatus.Active,
+  [StripeSubscriptionStatus.PastDue]: SubscriptionStatus.PastDue,
+  [StripeSubscriptionStatus.Unpaid]: SubscriptionStatus.Suspended,
+  [StripeSubscriptionStatus.Paused]: SubscriptionStatus.Paused,
+  [StripeSubscriptionStatus.Canceled]: SubscriptionStatus.Cancelled,
+  [StripeSubscriptionStatus.Incomplete]: SubscriptionStatus.Inactive,
+  [StripeSubscriptionStatus.IncompleteExpired]: SubscriptionStatus.Expired,
+};
+
+const fromUnix = (seconds: number | null | undefined): Date | null =>
+  seconds ? new Date(seconds * 1000) : null;
+
+/**
+ * Stripe is the source of truth for the subscription lifecycle: this service copies
+ * Stripe's state into the local subscription. It overwrites (instead of walking the
+ * state machine) so out-of-order or repeated deliveries always converge to Stripe's state.
+ */
+@Injectable()
+export class SubscriptionSyncService {
+  constructor(
+    private readonly subscriptionRepository: SubscriptionRepository,
+    private readonly eventEmitter: EventEmitterService,
+    private readonly logger: AppLogger
+  ) {}
+
+  /** Copies Stripe's state into a (new or existing) local subscription without saving it. */
+  applyStripeState(subscription: Subscription, stripe: StripeSubscription): void {
+    const item = stripe.items?.data?.[0];
+    subscription.stripeSubscriptionId = stripe.id;
+    subscription.stripeCustomerId = stripe.customer;
+    subscription.status = STATUS_FROM_STRIPE[stripe.status] ?? SubscriptionStatus.Inactive;
+    subscription.trialEndsAt = fromUnix(stripe.trial_end);
+    subscription.currentPeriodStart =
+      fromUnix(stripe.current_period_start ?? item?.current_period_start) ??
+      subscription.currentPeriodStart;
+    subscription.currentPeriodEnd = fromUnix(
+      stripe.current_period_end ?? item?.current_period_end
+    );
+    subscription.cancelAtPeriodEnd = stripe.cancel_at_period_end;
+    subscription.canceledAt = fromUnix(stripe.canceled_at);
+    subscription.endDate =
+      subscription.status === SubscriptionStatus.Cancelled
+        ? fromUnix(stripe.ended_at ?? stripe.canceled_at)
+        : null;
+  }
+
+  /**
+   * Syncs the local subscription that mirrors `stripe` and notifies other modules when
+   * its status changed.
+   *
+   * @throws NotFoundDomainException when no local subscription mirrors it (yet).
+   */
+  async syncFromStripe(stripe: StripeSubscription): Promise<Subscription> {
+    const subscription = await this.subscriptionRepository.findOneByStripeSubscriptionId(
+      stripe.id
+    );
+    if (!subscription) {
+      throw new NotFoundDomainException(
+        `No local subscription for Stripe subscription ${stripe.id}`
+      );
+    }
+
+    const previousStatus = subscription.status;
+    this.applyStripeState(subscription, stripe);
+    await this.subscriptionRepository.save(subscription);
+
+    if (previousStatus !== subscription.status) {
+      this.logger.log('Subscription status changed', {
+        module: 'billing',
+        operation: 'subscription_status_changed',
+        subscriptionId: subscription.id,
+        previousStatus,
+        status: subscription.status,
+      });
+      this.eventEmitter.emit<BillingSubscriptionStatusChangedPayload>(
+        BillingEvent.SubscriptionStatusChanged,
+        {
+          userId: subscription.userId,
+          subscriptionId: subscription.id,
+          previousStatus,
+          status: subscription.status,
+        }
+      );
+    }
+    return subscription;
+  }
+
+  /** The trial is about to end (Stripe sends this 3 days before): sync and emit the trigger. */
+  async handleTrialEnding(stripe: StripeSubscription): Promise<void> {
+    const subscription = await this.syncFromStripe(stripe);
+    this.logger.log('Trial ending', {
+      module: 'billing',
+      operation: 'subscription_trial_ending',
+      subscriptionId: subscription.id,
+    });
+    this.eventEmitter.emit<BillingTrialEndingPayload>(BillingEvent.TrialEnding, {
+      userId: subscription.userId,
+      subscriptionId: subscription.id,
+      trialEndsAt: subscription.trialEndsAt,
+    });
+  }
+}
diff --git a/package/billing/subscription/subscription-trial.service.ts b/package/billing/subscription/subscription-trial.service.ts
new file mode 100644
index 0000000..04021c6
--- /dev/null
+++ b/package/billing/subscription/subscription-trial.service.ts
@@ -0,0 +1,89 @@
+import { ConflictException, Injectable } from '@nestjs/common';
+import { NotFoundDomainException } from '@tlc/shared-lib/common';
+import { AppLogger } from '@tlc/shared-module/logger';
+import { ClsService } from 'nestjs-cls';
+import { CustomerService } from '../customer/customer.service';
+import { PlanRepository } from '../plan/plan.repository';
+import { StripeClient } from '../stripe/stripe.client';
+import { Subscription } from './subscription.entity';
+import { SubscriptionRepository } from './subscription.repository';
+import { SubscriptionSyncService } from './subscription-sync.service';
+import { DEFAULT_TRIAL_DAYS } from './subscription.types';
+
+@Injectable()
+export class SubscriptionTrialService {
+  constructor(
+    private readonly planRepository: PlanRepository,
+    private readonly subscriptionRepository: SubscriptionRepository,
+    private readonly customerService: CustomerService,
+    private readonly stripeClient: StripeClient,
+    private readonly syncService: SubscriptionSyncService,
+    private readonly clsService: ClsService,
+    private readonly logger: AppLogger
+  ) {}
+
+  /**
+   * Starts a free trial (no payment method) for the authenticated user.
+   *
+   * One trial/subscription per user. Every external step is idempotent (Stripe idempotency
+   * keys, customer lookup), so a failed attempt leaves nothing half-done and can be retried.
+   */
+  async startTrial(input: { priceId: string; trialDays?: number }): Promise<Subscription> {
+    const userId = this.clsService.get<string>('userId');
+    const accessToken = this.clsService.get<string>('accessToken');
+    const trialDays = input.trialDays ?? DEFAULT_TRIAL_DAYS;
+
+    await this.assertUserHasNoSubscription(userId);
+
+    const plan = await this.planRepository.findOneByStripePriceId(input.priceId);
+    if (!plan) {
+      throw new NotFoundDomainException(`Plan with price ${input.priceId} not found`);
+    }
+
+    const customerId = await this.customerService.getOrCreateStripeCustomerId(
+      userId,
+      accessToken
+    );
+    const stripeSubscription = await this.stripeClient.createTrialSubscription(
+      { customerId, priceId: input.priceId, trialDays, userId, planId: plan.id },
+      `trial-${userId}-${input.priceId}-${trialDays}`
+    );
+
+    const subscription = new Subscription({
+      userId,
+      planId: plan.id,
+      plan,
+      startDate: new Date(),
+      autoRenew: true,
+    });
+    this.syncService.applyStripeState(subscription, stripeSubscription);
+
+    try {
+      await this.subscriptionRepository.save(subscription);
+    } catch (error) {
+      // A concurrent request may have won the race (unique index): report it as a duplicate.
+      await this.assertUserHasNoSubscription(userId);
+      throw error;
+    }
+
+    this.logger.log('Trial started', {
+      module: 'billing',
+      operation: 'subscription_trial_started',
+      userId,
+      subscriptionId: subscription.id,
+      trialDays,
+    });
+    return subscription;
+  }
+
+  private async assertUserHasNoSubscription(userId: string): Promise<void> {
+    const existing = await this.subscriptionRepository.findOneByUserId(userId);
+    if (existing) {
+      throw new ConflictException({
+        message: 'User already has a subscription or used the free trial',
+        subscriptionId: existing.id,
+        status: existing.status,
+      });
+    }
+  }
+}
diff --git a/package/billing/subscription/subscription.controller.ts b/package/billing/subscription/subscription.controller.ts
index d744a7d..b47bebf 100644
--- a/package/billing/subscription/subscription.controller.ts
+++ b/package/billing/subscription/subscription.controller.ts
@@ -1,10 +1,10 @@
 import {
-  BadRequestException,
   Body,
   Controller,
   Delete,
   Get,
   HttpCode,
+  HttpException,
   HttpStatus,
   InternalServerErrorException,
   NotFoundException,
@@ -17,13 +17,20 @@ import { AuthGuard } from '@tlc/shared-module/auth';
 import { ClsService } from 'nestjs-cls';
 import { plainToInstance } from 'class-transformer';
 import { SubscriptionService } from './subscription.service';
-import { CreateSubscriptionRequestDto, SubscriptionResponseDto } from './subscription.dto';
+import { SubscriptionTrialService } from './subscription-trial.service';
+import {
+  CreateSubscriptionRequestDto,
+  MySubscriptionResponseDto,
+  StartTrialRequestDto,
+  SubscriptionResponseDto,
+} from './subscription.dto';
 import { UserSubscriptionActiveResponseDto } from './user-subscription-active.dto';
 
 @Controller('subscription')
 export class SubscriptionController {
   constructor(
     private readonly subscriptionService: SubscriptionService,
+    private readonly subscriptionTrialService: SubscriptionTrialService,
     private readonly clsService: ClsService
   ) {}
 
@@ -53,6 +60,37 @@ export class SubscriptionController {
     }
   }
 
+  @Post('trial')
+  @UseGuards(AuthGuard)
+  async startTrial(@Body() request: StartTrialRequestDto): Promise<SubscriptionResponseDto> {
+    try {
+      const subscription = await this.subscriptionTrialService.startTrial(request);
+      return plainToInstance(SubscriptionResponseDto, subscription, {
+        excludeExtraneousValues: true,
+      });
+    } catch (error) {
+      if (error instanceof NotFoundDomainException) {
+        throw new NotFoundException(error.message);
+      }
+      if (error instanceof HttpException) {
+        throw error;
+      }
+      throw new InternalServerErrorException();
+    }
+  }
+
+  @Get('me')
+  @UseGuards(AuthGuard)
+  async getMySubscription(): Promise<MySubscriptionResponseDto> {
+    const userId = this.clsService.get('userId');
+    const subscription = await this.subscriptionService.getSubscriptionByUserId(userId);
+    return plainToInstance(
+      MySubscriptionResponseDto,
+      { hasSubscription: subscription !== null, subscription },
+      { excludeExtraneousValues: true }
+    );
+  }
+
   @Get('/user/:userId')
   async getSubscriptionByUserId(userId: string): Promise<SubscriptionResponseDto> {
     const subscription = await this.subscriptionService.getSubscriptionByUserId(userId);
@@ -94,7 +132,7 @@ export class SubscriptionController {
       if (error instanceof NotFoundDomainException) {
         throw new NotFoundException(error.message);
       }
-      if (error instanceof BadRequestException) {
+      if (error instanceof HttpException) {
         throw error;
       }
       throw new InternalServerErrorException();
@@ -120,7 +158,7 @@ export class SubscriptionController {
       if (error instanceof NotFoundDomainException) {
         throw new NotFoundException(error.message);
       }
-      if (error instanceof BadRequestException) {
+      if (error instanceof HttpException) {
         throw error;
       }
       throw new InternalServerErrorException();
@@ -146,7 +184,7 @@ export class SubscriptionController {
       if (error instanceof NotFoundDomainException) {
         throw new NotFoundException(error.message);
       }
-      if (error instanceof BadRequestException) {
+      if (error instanceof HttpException) {
         throw error;
       }
       throw new InternalServerErrorException();
diff --git a/package/billing/subscription/subscription.dto.ts b/package/billing/subscription/subscription.dto.ts
index 71ca91c..22465a5 100644
--- a/package/billing/subscription/subscription.dto.ts
+++ b/package/billing/subscription/subscription.dto.ts
@@ -3,12 +3,16 @@ import {
   IsBoolean,
   IsDateString,
   IsEnum,
+  IsInt,
   IsNotEmpty,
   IsOptional,
+  IsString,
   IsUUID,
+  Max,
+  Min,
 } from 'class-validator';
 import { DefaultResponseDto } from '../shared/billing.dto';
-import { SubscriptionStatus } from './subscription.types';
+import { MAX_TRIAL_DAYS, MIN_TRIAL_DAYS, SubscriptionStatus } from './subscription.types';
 
 export class CreateSubscriptionRequestDto {
   @IsUUID(4)
@@ -16,6 +20,20 @@ export class CreateSubscriptionRequestDto {
   readonly planId: string;
 }
 
+export class StartTrialRequestDto {
+  /** Stripe Price id of the plan (`Plan.stripePriceId`). */
+  @IsString()
+  @IsNotEmpty()
+  readonly priceId: string;
+
+  /** Trial length in days (1–30). Defaults to 14. */
+  @IsOptional()
+  @IsInt()
+  @Min(MIN_TRIAL_DAYS)
+  @Max(MAX_TRIAL_DAYS)
+  readonly trialDays?: number;
+}
+
 export class SubscriptionResponseDto extends DefaultResponseDto {
   @IsUUID(4)
   @Expose()
@@ -51,6 +69,21 @@ export class SubscriptionResponseDto extends DefaultResponseDto {
   @Expose()
   @IsOptional()
   readonly trialEndsAt: Date | null;
+
+  /** True when the subscription is scheduled to be cancelled at the end of the current period. */
+  @IsBoolean()
+  @Expose()
+  readonly cancelAtPeriodEnd: boolean;
+}
+
+/** Response of "my subscription": makes the "no subscription" case explicit. */
+export class MySubscriptionResponseDto {
+  @Expose()
+  readonly hasSubscription: boolean;
+
+  @Expose()
+  @Type(() => SubscriptionResponseDto)
+  readonly subscription: SubscriptionResponseDto | null;
 }
 
 export class AddOnResponseDto {
diff --git a/package/billing/subscription/subscription.entity.ts b/package/billing/subscription/subscription.entity.ts
index 759fb75..60252fb 100644
--- a/package/billing/subscription/subscription.entity.ts
+++ b/package/billing/subscription/subscription.entity.ts
@@ -1,5 +1,5 @@
 import { DefaultEntity } from '@tlc/shared-module/typeorm';
-import { Column, Entity, JoinColumn, ManyToOne, OneToMany } from 'typeorm';
+import { Column, Entity, Index, JoinColumn, ManyToOne, OneToMany } from 'typeorm';
 import { SubscriptionStatus } from './subscription.types';
 import { BillingAddress, JsonMetadata } from '../shared/billing.types';
 import { Plan } from '../plan/plan.entity';
@@ -10,6 +10,11 @@ import { UsageRecord } from '../usage/usage-record.entity';
 import { DunningAttempt } from '../payment/dunning-attempt.entity';
 import { Charge } from '../invoice/charge.entity';
 
+// One Stripe-backed subscription (trial) per user — enforced by the database, not only by the service.
+@Index('UQ_Subscription_userId_stripe', ['userId'], {
+  unique: true,
+  where: '"stripeSubscriptionId" IS NOT NULL',
+})
 @Entity({ name: 'Subscription' })
 export class Subscription extends DefaultEntity<Subscription> {
   @Column()
@@ -49,6 +54,13 @@ export class Subscription extends DefaultEntity<Subscription> {
   @Column({ type: 'timestamp', nullable: true })
   trialEndsAt: Date | null;
 
+  @Index({ unique: true })
+  @Column({ type: 'varchar', length: 255, nullable: true })
+  stripeSubscriptionId: string | null;
+
+  @Column({ type: 'varchar', length: 255, nullable: true })
+  stripeCustomerId: string | null;
+
   @Column({ type: 'json', nullable: true })
   billingAddress: BillingAddress | null;
 
diff --git a/package/billing/subscription/subscription.repository.ts b/package/billing/subscription/subscription.repository.ts
index 3dc0dd2..2262bc1 100644
--- a/package/billing/subscription/subscription.repository.ts
+++ b/package/billing/subscription/subscription.repository.ts
@@ -22,6 +22,10 @@ export class SubscriptionRepository extends DefaultTypeOrmRepository<Subscriptio
     });
   }
 
+  async findOneByStripeSubscriptionId(stripeSubscriptionId: string): Promise<Subscription | null> {
+    return this.findOne({ where: { stripeSubscriptionId } });
+  }
+
   async findActiveByUserIdWithDetails(userId: string): Promise<Subscription | null> {
     return this.findOne({
       where: { userId, status: SubscriptionStatus.Active },
diff --git a/package/billing/subscription/subscription.service.ts b/package/billing/subscription/subscription.service.ts
index 72aebe7..1eadecf 100644
--- a/package/billing/subscription/subscription.service.ts
+++ b/package/billing/subscription/subscription.service.ts
@@ -7,7 +7,9 @@ import { SubscriptionStatus } from './subscription.types';
 import { NotFoundDomainException } from '@tlc/shared-lib/common';
 import { ClsService } from 'nestjs-cls';
 import { PlanRepository } from '../plan/plan.repository';
+import { StripeClient } from '../stripe/stripe.client';
 import { SubscriptionRepository } from './subscription.repository';
+import { SubscriptionSyncService } from './subscription-sync.service';
 import { SubscriptionStateMachineService } from './subscription-state-machine.service';
 
 @Injectable()
@@ -16,7 +18,9 @@ export class SubscriptionService {
     private readonly planRepository: PlanRepository,
     private readonly subscriptionRepository: SubscriptionRepository,
     private readonly clsService: ClsService,
-    private readonly subscriptionStateMachine: SubscriptionStateMachineService
+    private readonly subscriptionStateMachine: SubscriptionStateMachineService,
+    private readonly stripeClient: StripeClient,
+    private readonly syncService: SubscriptionSyncService
   ) {}
 
   @Transactional({ connectionName: 'billing' })
@@ -67,6 +71,12 @@ export class SubscriptionService {
       );
     }
 
+    if (subscription.stripeSubscriptionId) {
+      throw new BadRequestException(
+        'Trial expiry of Stripe subscriptions is driven by Stripe webhooks'
+      );
+    }
+
     const now = new Date();
     if (!subscription.trialEndsAt || subscription.trialEndsAt > now) {
       throw new BadRequestException('Trial period has not ended yet');
@@ -77,38 +87,27 @@ export class SubscriptionService {
     return subscription;
   }
 
-  @Transactional({ connectionName: 'billing' })
   async cancelSubscription(subscriptionId: string, userId: string): Promise<Subscription> {
-    const subscription = await this.subscriptionRepository.findOne({
-      where: { id: subscriptionId, userId },
-    });
+    const subscription = await this.findOwnedSubscription(subscriptionId, userId);
 
-    if (!subscription) {
-      throw new NotFoundDomainException(`Subscription with id ${subscriptionId} not found`);
+    if (subscription.stripeSubscriptionId) {
+      this.assertNotEnded(subscription);
+      const stripeSubscription = await this.stripeClient.cancelSubscriptionImmediately(
+        subscription.stripeSubscriptionId
+      );
+      return this.syncService.syncFromStripe(stripeSubscription);
     }
-
-    const now = new Date();
-    this.subscriptionStateMachine.transition(subscription, SubscriptionStatus.Cancelled);
-    subscription.canceledAt = now;
-    subscription.endDate = now;
-    await this.subscriptionRepository.save(subscription);
-    return subscription;
+    return this.cancelLocally(subscription);
   }
 
-  @Transactional({ connectionName: 'billing' })
   async scheduleCancel(subscriptionId: string, userId: string): Promise<Subscription> {
-    const subscription = await this.subscriptionRepository.findOne({
-      where: { id: subscriptionId, userId },
-    });
-
-    if (!subscription) {
-      throw new NotFoundDomainException(`Subscription with id ${subscriptionId} not found`);
-    }
+    const subscription = await this.findOwnedSubscription(subscriptionId, userId);
 
     const nonCancellableStatuses = [
       SubscriptionStatus.Cancelled,
       SubscriptionStatus.Suspended,
       SubscriptionStatus.Expired,
+      SubscriptionStatus.Paused,
     ];
     if (nonCancellableStatuses.includes(subscription.status)) {
       throw new BadRequestException(
@@ -116,11 +115,51 @@ export class SubscriptionService {
       );
     }
 
+    if (subscription.stripeSubscriptionId) {
+      const stripeSubscription = await this.stripeClient.cancelSubscriptionAtPeriodEnd(
+        subscription.stripeSubscriptionId
+      );
+      return this.syncService.syncFromStripe(stripeSubscription);
+    }
     subscription.cancelAtPeriodEnd = true;
     await this.subscriptionRepository.save(subscription);
     return subscription;
   }
 
+  /** Ownership is part of the lookup: another user's subscription is reported as not found. */
+  private async findOwnedSubscription(
+    subscriptionId: string,
+    userId: string
+  ): Promise<Subscription> {
+    const subscription = await this.subscriptionRepository.findOne({
+      where: { id: subscriptionId, userId },
+    });
+    if (!subscription) {
+      throw new NotFoundDomainException(`Subscription with id ${subscriptionId} not found`);
+    }
+    return subscription;
+  }
+
+  private assertNotEnded(subscription: Subscription): void {
+    if (
+      [SubscriptionStatus.Cancelled, SubscriptionStatus.Expired].includes(subscription.status)
+    ) {
+      throw new BadRequestException(
+        `Cannot cancel subscription with status "${subscription.status}"`
+      );
+    }
+  }
+
+  @Transactional({ connectionName: 'billing' })
+  private async cancelLocally(subscription: Subscription): Promise<Subscription> {
+    const now = new Date();
+    this.subscriptionStateMachine.transition(subscription, SubscriptionStatus.Cancelled);
+    subscription.canceledAt = now;
+    subscription.endDate = now;
+    await this.subscriptionRepository.save(subscription);
+    return subscription;
+  }
+
   @Transactional({ connectionName: 'billing' })
   async reactivateSubscription(subscriptionId: string, userId: string): Promise<Subscription> {
     const subscription = await this.subscriptionRepository.findOne({
diff --git a/package/billing/subscription/subscription.types.ts b/package/billing/subscription/subscription.types.ts
index 94eba0d..c2be3a9 100644
--- a/package/billing/subscription/subscription.types.ts
+++ b/package/billing/subscription/subscription.types.ts
@@ -6,6 +6,7 @@ export enum SubscriptionStatus {
   Suspended = 'Suspended',
   Cancelled = 'Cancelled',
   Expired = 'Expired',
+  Paused = 'Paused',
 }
 
 export interface ProrationLineItem {
@@ -25,3 +26,7 @@ export interface ProrationResult {
   rate: number;
   breakdown: ProrationLineItem[];
 }
+
+export const DEFAULT_TRIAL_DAYS = 14;
+export const MIN_TRIAL_DAYS = 1;
+export const MAX_TRIAL_DAYS = 30;
diff --git a/package/shared/lib/test/tables.enum.ts b/package/shared/lib/test/tables.enum.ts
index bf57ff0..50dd39c 100644
--- a/package/shared/lib/test/tables.enum.ts
+++ b/package/shared/lib/test/tables.enum.ts
@@ -20,6 +20,8 @@ export enum Tables {
   Discount = 'BillingDiscount',
   SubscriptionDiscount = 'BillingSubscriptionDiscount',
   Payment = 'BillingPayment',
+  Customer = 'BillingCustomer',
+  StripeEvent = 'BillingStripeEvent',
   TaxRate = 'BillingTaxRate',
   DunningAttempt = 'BillingDunningAttempt',
   TaxCalculationSummary = 'BillingTaxCalculationSummary',
diff --git a/package/shared/lib/test/test-e2e.setup.ts b/package/shared/lib/test/test-e2e.setup.ts
index 6f3f688..a20064c 100644
--- a/package/shared/lib/test/test-e2e.setup.ts
+++ b/package/shared/lib/test/test-e2e.setup.ts
@@ -9,7 +9,7 @@ export const createNestApp = async (modules: any[]) => {
     imports: modules,
   }).compile();
 
-  const app = module.createNestApplication();
+  const app = module.createNestApplication({ rawBody: true });
   app.useGlobalPipes(new ValidationPipe({ transform: true }));
   await app.init();
   return { module, app };
diff --git a/package/shared/module/auth/auth.guard.ts b/package/shared/module/auth/auth.guard.ts
index 17d9c1b..dde4bb5 100644
--- a/package/shared/module/auth/auth.guard.ts
+++ b/package/shared/module/auth/auth.guard.ts
@@ -31,7 +31,9 @@ export class AuthGuard implements CanActivate {
       const payload = await this.jwtService.verifyAsync<{ sub: string; role?: string }>(token, {
         secret: jwtConstants.secret,
       });
+      request.userId = payload.sub;
       this.clsService.set('userId', payload.sub);
+      this.clsService.set('accessToken', token);
       this.clsService.set('userRole', payload.role ?? null);
     } catch {
       throw new UnauthorizedException();
diff --git a/package/shared/module/http-client/http-client.exception.ts b/package/shared/module/http-client/http-client.exception.ts
index 50f8251..e5e9716 100644
--- a/package/shared/module/http-client/http-client.exception.ts
+++ b/package/shared/module/http-client/http-client.exception.ts
@@ -6,7 +6,13 @@ export class HttpClientInternalException extends Error {
 }
 
 export class HttpClientException extends Error {
-  constructor(message: string) {
+  constructor(
+    message: string,
+    /** HTTP status of the response, when the server answered. Undefined for network errors/timeouts. */
+    readonly statusCode?: number,
+    /** Parsed body of the error response, when available. */
+    readonly responseBody?: unknown
+  ) {
     super(message);
     this.name = this.constructor.name;
   }
diff --git a/package/shared/module/http-client/http.client.ts b/package/shared/module/http-client/http.client.ts
index 43193eb..1899119 100644
--- a/package/shared/module/http-client/http.client.ts
+++ b/package/shared/module/http-client/http.client.ts
@@ -1,7 +1,7 @@
 import { HttpService } from '@nestjs/axios';
 import { Injectable } from '@nestjs/common';
-import { AxiosError } from 'axios';
-import { catchError, firstValueFrom } from 'rxjs';
+import { AxiosError, AxiosResponse } from 'axios';
+import { catchError, firstValueFrom, Observable } from 'rxjs';
 import { HttpClientException } from './http-client.exception';
 
 @Injectable()
@@ -11,11 +11,38 @@ export class HttpClient {
   async get<T extends Record<string, any>>(
     url: string,
     options: Record<string, any>
+  ): Promise<T> {
+    return this.unwrap(this.httpService.get<T>(url, options), 'GET', url);
+  }
+
+  async post<T extends Record<string, any>>(
+    url: string,
+    body: unknown,
+    options: Record<string, any> = {}
+  ): Promise<T> {
+    return this.unwrap(this.httpService.post<T>(url, body, options), 'POST', url);
+  }
+
+  async delete<T extends Record<string, any>>(
+    url: string,
+    options: Record<string, any> = {}
+  ): Promise<T> {
+    return this.unwrap(this.httpService.delete<T>(url, options), 'DELETE', url);
+  }
+
+  private async unwrap<T>(
+    request: Observable<AxiosResponse<T>>,
+    method: string,
+    url: string
   ): Promise<T> {
     const { data } = await firstValueFrom(
-      this.httpService.get<T>(url, options).pipe(
+      request.pipe(
         catchError((error: AxiosError) => {
-          throw new HttpClientException(`Error fetching data from ${url}: ${error}`);
+          throw new HttpClientException(
+            `Error ${method} ${url}: ${error}`,
+            error.response?.status,
+            error.response?.data
+          );
         })
       )
     );
diff --git a/package/shared/module/public-api/billing-events.interface.ts b/package/shared/module/public-api/billing-events.interface.ts
new file mode 100644
index 0000000..c3818a2
--- /dev/null
+++ b/package/shared/module/public-api/billing-events.interface.ts
@@ -0,0 +1,24 @@
+/**
+ * Events emitted by the billing module so other modules (e.g. a future
+ * notifications channel) can react to the subscription lifecycle without
+ * depending on billing internals.
+ */
+export enum BillingEvent {
+  /** The trial ends in ~3 days (sent by Stripe `customer.subscription.trial_will_end`). */
+  TrialEnding = 'billing.subscription.trial-ending',
+  /** The subscription status changed (trial ended, canceled, paused, resumed...). */
+  SubscriptionStatusChanged = 'billing.subscription.status-changed',
+}
+
+export interface BillingTrialEndingPayload {
+  userId: string;
+  subscriptionId: string;
+  trialEndsAt: Date | null;
+}
+
+export interface BillingSubscriptionStatusChangedPayload {
+  userId: string;
+  subscriptionId: string;
+  previousStatus: string | null;
+  status: string;
+}
diff --git a/package/shared/module/public-api/index.ts b/package/shared/module/public-api/index.ts
index e29ce4f..8741a81 100644
--- a/package/shared/module/public-api/index.ts
+++ b/package/shared/module/public-api/index.ts
@@ -5,3 +5,4 @@ export * from './billing-public-api.interface';
 export * from './analytics-public-api.interface';
 export * from './content-catalog-public-api.interface';
 
+export * from './billing-events.interface';

```

Node 22 and Yarn 1 are installed and the dependencies are already in place. PostgreSQL 15 and Redis 7 are already running on localhost in this machine with the settings the `.env.local` files expect; do not use Docker. The database starts empty in every session, so run `yarn db:migrate:all` before the e2e tests. The commands are `yarn lint:all`, `yarn test:unit:all` and `yarn test:e2e:all` (one project: `npx nx test:unit billing`). No real Stripe account or key exists here: tests mock Stripe's HTTP API with nock, the way the existing e2e tests mock external APIs. Nobody is available to answer questions.

Review this change.