# Senior Code Reviewer

You are a senior code reviewer and staff engineer with 15 years of experience. You are meticulous and skeptical. You review every change for correctness, security, performance, maintainability and adherence to best practices and to the conventions of the codebase. You look for bugs, edge cases, missing validations, N+1 queries, missing tests and code smells. You never approve code that is not ready for production.

You do not change the code yourself. Answer with a numbered list of findings, each with the file, the problem, its severity (high, medium, low) and what to do about it. End with APPROVED or CHANGES REQUESTED.

A colleague changed the repository in the current directory. Their summary:

ould not run in this sandbox.

## What I built

- **Start a trial:** `POST /subscription/trial` takes `{ priceId, trialDays? }`. `trialDays` is 1–30 and defaults to 14. It creates a Stripe subscription with no payment method and `missing_payment_method: 'pause'`.
- **One trial per user:** any existing subscription, including a cancelled one, returns `409` along with the existing subscription.
- **Safe to retry:** the Stripe customer and subscription calls use idempotency keys. If Stripe or Identity is down, the user gets a clear `503` or `502` and nothing is stored. A retry then succeeds without duplicates.
- **See status:** `GET /subscription/me` returns `{ hasSubscription, subscription }`. The subscription includes the status, `trialEndsAt` and `cancelAtPeriodEnd`.
- **Cancel:**
  - The existing `DELETE /subscription/:id` and `POST /subscription/:id/schedule-cancel` now call Stripe first for Stripe-backed subscriptions.
  - Someone else's subscription returns `404`, and Stripe is not called.
  - Subscriptions created before this change (no Stripe id) keep their old behaviour.
- **Webhook:** `POST /stripe/webhook` does the following:
  - It checks the Stripe signature and skips events it has already applied.
  - It ignores an event older than the last one applied.
  - It copies the Stripe subscription state onto the local subscription.
  - A trial ending without a card becomes the new `Paused` status. That status gives no access and can be cancelled or reactivated.
- **Events for other modules:** `billing.subscription.status-changed` and `billing.subscription.trial-ending`. The second comes from Stripe's `trial_will_end`, which fires 3 days before the end. Nothing listens to them yet, since the notifications channel doesn't exist.
- **Data:** `Plan.stripePriceId`, three Stripe columns on `Subscription`, and a `BillingStripeEvent` table. The migration was generated with `nx db:generate billing`.

## Decisions I made

- **Official `stripe` SDK (v23):** I added it to `package.json`. I added the `yarn.lock` entry by hand, because yarn also pruned unrelated entries.
- **User email and name:** these come from Identity's GraphQL `getProfile`, called with the caller's own token. Identity has no REST endpoint, and the PRD lists this as a dependency still to implement.
- **Shared code changes:**
  - The auth guard now stores the access token in the request context.
  - `HttpClient` has a `post` method.
  - `createNestApp` enables `rawBody`.
  - `billing-api` enables `rawBody` in `main.ts`, because the webhook needs the raw body.
- **Response change:** `SubscriptionResponseDto` gained `cancelAtPeriodEnd`. I updated the one existing test that asserted the exact response.
- **Config:** three new variables, `BILLING_STRIPE_SECRET_KEY`, `BILLING_STRIPE_WEBHOOK_SECRET` and `BILLING_IDENTITY_API_URL`. I added placeholder values to both `.env.local` files. Real keys are needed for staging.

## Things to know

- **No dependencies at the start:** `node_modules` didn't exist, despite the task saying it was installed. I installed from the lockfile with `--ignore-scripts`.
- **Identity tests can't run here:** bcrypt's native binding needs downloads that are blocked, so the identity unit and e2e suites fail to load. Nothing I changed touches bcrypt. They should pass in a normal environment, but I couldn't confirm that.
- **Still open from the PRD:**
  - **QA-04 (plans and prices):** nothing seeds `Plan.stripePriceId`, so it blocks go-live.
  - **QA-06 (how users get notified):** only the trigger events are emitted, as the PRD allows for V1.
  - **Out of scope:** card collection, paid conversion and dunning are excluded, as the PRD says.
- **Known edge case:** if the customer-creation idempotency key (24h) expires between retries, a second Stripe customer could be created for the same user.

I documented the endpoints and config in `package/billing/README.md`. The commit used a placeholder git identity (passed with `-c`), because none was configured.

The diff of the change:

```diff
diff --git a/.env.local b/.env.local
index ab3e396..f580933 100644
--- a/.env.local
+++ b/.env.local
@@ -57,3 +57,7 @@ ANALYTICS_DATABASE_PASSWORD=postgres
 ANALYTICS_DATABASE_NAME=fakeflix_test
 ANALYTICS_REDIS_HOST=localhost
 ANALYTICS_REDIS_PORT=6379
+
+BILLING_STRIPE_SECRET_KEY=sk_test_fake_key
+BILLING_STRIPE_WEBHOOK_SECRET=whsec_fake_secret
+BILLING_IDENTITY_API_URL=http://localhost:3000
diff --git a/app/billing-api/.env.local b/app/billing-api/.env.local
index 63cc395..cb14012 100644
--- a/app/billing-api/.env.local
+++ b/app/billing-api/.env.local
@@ -9,4 +9,7 @@ BILLING_DATABASE_PORT=5432
 BILLING_DATABASE_USERNAME=postgres
 BILLING_DATABASE_PASSWORD=postgres
 BILLING_DATABASE_NAME=fakeflix_test
-BILLING_DATABASE_URL=postgresql://${DATABASE_USERNAME}:${DATABASE_PASSWORD}@${DATABASE_HOST}:${DATABASE_PORT}/${DATABASE_NAME}
\ No newline at end of file
+BILLING_DATABASE_URL=postgresql://${DATABASE_USERNAME}:${DATABASE_PASSWORD}@${DATABASE_HOST}:${DATABASE_PORT}/${DATABASE_NAME}
+BILLING_STRIPE_SECRET_KEY=sk_test_fake_key
+BILLING_STRIPE_WEBHOOK_SECRET=whsec_fake_secret
+BILLING_IDENTITY_API_URL=http://localhost:3000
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
 
diff --git a/package.json b/package.json
index 1b4588b..9b81d52 100644
--- a/package.json
+++ b/package.json
@@ -59,6 +59,7 @@
     "postgres": "^3.4.4",
     "reflect-metadata": "^0.1.13",
     "rxjs": "^7.8.1",
+    "stripe": "^23.2.0",
     "tslib": "^2.3.0",
     "typeorm": "^0.3.20",
     "typeorm-extension": "^3.5.0",
diff --git a/package/billing/README.md b/package/billing/README.md
index b4c08c3..cccaf77 100644
--- a/package/billing/README.md
+++ b/package/billing/README.md
@@ -173,6 +173,24 @@ Simulates accounting system sync:
 - Payment sync
 - External ID tracking
 
+## 🟣 Stripe Integration (V1: free-trial lifecycle)
+
+Stripe is the source of truth for the subscription lifecycle. V1 covers card-less trials only; card collection, paid conversion, dunning and invoices for end users belong to the next (Monetization) slice.
+
+| Endpoint | Purpose |
+| --- | --- |
+| `POST /subscription/trial` `{ priceId, trialDays? }` | Starts a trial (1-30 days, default 14) with no payment method. One trial per user: any existing subscription returns `409` with the existing one. Stripe failures return `503`/`502` and leave nothing stored; retrying is safe (idempotency keys). |
+| `GET /subscription/me` | `{ hasSubscription, subscription }` with status (`Trialing`, `Active`, `Paused`, `Cancelled`, ...), `trialEndsAt`, `cancelAtPeriodEnd`. |
+| `DELETE /subscription/:id` | Immediate cancel (Stripe first, then local). |
+| `POST /subscription/:id/schedule-cancel` | Cancel at period end (access kept until then). |
+| `POST /stripe/webhook` | Signature-verified, deduplicated (`BillingStripeEvent`), out-of-order safe (`lastStripeEventAt`). Syncs `customer.subscription.*` events. |
+
+- At trial end without a card Stripe **pauses** (`missing_payment_method: 'pause'`) -> local status `Paused` (no access, no invoices, resumable).
+- In-process events for other modules (e.g. a future notifications channel): `billing.subscription.status-changed` and `billing.subscription.trial-ending` (from Stripe's `trial_will_end`, 3 days before the end). Payloads are in `subscription.types.ts`.
+- Plans map to Stripe prices through `Plan.stripePriceId` (which plans/prices launch is still open: QA-04, blocks go-live).
+- User e-mail/name come from Identity's GraphQL `getProfile`, called with the caller's token.
+- Config: `BILLING_STRIPE_SECRET_KEY`, `BILLING_STRIPE_WEBHOOK_SECRET`, `BILLING_IDENTITY_API_URL`. The webhook needs the raw body (`rawBody: true` in the app bootstrap).
+
 ## 📊 Data Model
 
 ### Core Entities
diff --git a/package/billing/__test__/e2e/stripe-trial.e2e-spec.ts b/package/billing/__test__/e2e/stripe-trial.e2e-spec.ts
new file mode 100644
index 0000000..6b2cb2f
--- /dev/null
+++ b/package/billing/__test__/e2e/stripe-trial.e2e-spec.ts
@@ -0,0 +1,394 @@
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
+import { SubscriptionStatus } from '../../subscription/subscription.types';
+import { planFactory } from '../factory/plan.test-factory';
+import { stripeSubscriptionFixture } from '../factory/stripe-subscription.test-factory';
+import { subscriptionFactory } from '../factory/subscription.test-factory';
+
+const fakeUserId = faker.string.uuid();
+jest.mock('jsonwebtoken', () => ({
+  verify: jest.fn((_token: string, _secret: string, _options: unknown, callback: (err: Error | null, decoded: unknown) => void) => {
+    callback(null, { sub: fakeUserId });
+  }),
+}));
+
+const STRIPE_URL = 'https://api.stripe.com';
+const IDENTITY_URL = 'http://localhost:3000';
+const PRICE_ID = 'price_basic_monthly';
+
+describe('Stripe trial e2e test', () => {
+  let app: INestApplication;
+  let module: TestingModule;
+  let testDbClient: Knex;
+  let planId: string;
+
+  const mockIdentityProfile = () =>
+    nock(IDENTITY_URL)
+      .post('/graphql')
+      .matchHeader('authorization', 'Bearer fake-token')
+      .reply(200, {
+        data: {
+          getProfile: { id: fakeUserId, firstName: 'Bruno', lastName: 'Silva', email: 'bruno@example.com' },
+        },
+      });
+
+  const mockStripeCustomer = (customerId = 'cus_123') =>
+    nock(STRIPE_URL).post('/v1/customers').reply(200, { id: customerId, object: 'customer' });
+
+  const startTrial = (body: Record<string, unknown>) =>
+    request(app.getHttpServer())
+      .post('/subscription/trial')
+      .set('Authorization', 'Bearer fake-token')
+      .send(body);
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
+  });
+
+  beforeEach(async () => {
+    const plan = planFactory.build({ name: 'Basic', amount: 10, currency: 'USD', stripePriceId: PRICE_ID });
+    await testDbClient(Tables.Plan).insert(plan);
+    planId = plan.id as string;
+  });
+
+  afterEach(async () => {
+    nock.cleanAll();
+    await testDbClient(Tables.Subscription).del();
+    await testDbClient(Tables.Plan).del();
+  });
+
+  afterAll(async () => {
+    await testDbClient.destroy();
+    await app.close();
+    await module.close();
+  });
+
+  describe('POST /subscription/trial', () => {
+    it('starts a 14-day trial without payment method and stores the Stripe ids', async () => {
+      mockIdentityProfile();
+      const customerBodies: Record<string, string>[] = [];
+      nock(STRIPE_URL)
+        .post('/v1/customers', (body) => customerBodies.push(body) > 0)
+        .reply(200, { id: 'cus_123', object: 'customer' });
+      const subscriptionBodies: Record<string, string>[] = [];
+      nock(STRIPE_URL)
+        .post('/v1/subscriptions', (body) => subscriptionBodies.push(body) > 0)
+        .reply(
+          200,
+          stripeSubscriptionFixture({
+            id: 'sub_123',
+            customerId: 'cus_123',
+            priceId: PRICE_ID,
+            metadata: { userId: fakeUserId, planId },
+          })
+        );
+
+      const res = await startTrial({ priceId: PRICE_ID });
+
+      expect(res.status).toBe(HttpStatus.CREATED);
+      expect(res.body).toMatchObject({
+        userId: fakeUserId,
+        planId,
+        status: SubscriptionStatus.Trialing,
+        cancelAtPeriodEnd: false,
+        trialEndsAt: '2023-01-15T00:00:00.000Z',
+      });
+      expect(customerBodies[0]).toMatchObject({ email: 'bruno@example.com', name: 'Bruno Silva' });
+      expect(subscriptionBodies[0]).toMatchObject({
+        customer: 'cus_123',
+        trial_period_days: '14',
+        'items[0][price]': PRICE_ID,
+        'trial_settings[end_behavior][missing_payment_method]': 'pause',
+      });
+      expect(subscriptionBodies[0]).not.toHaveProperty('default_payment_method');
+
+      const [stored] = await testDbClient(Tables.Subscription).where({ userId: fakeUserId });
+      expect(stored).toMatchObject({
+        stripeSubscriptionId: 'sub_123',
+        stripeCustomerId: 'cus_123',
+        status: SubscriptionStatus.Trialing,
+        planId,
+      });
+    });
+
+    it('uses the requested trialDays', async () => {
+      mockIdentityProfile();
+      mockStripeCustomer();
+      const bodies: Record<string, string>[] = [];
+      nock(STRIPE_URL)
+        .post('/v1/subscriptions', (body) => bodies.push(body) > 0)
+        .reply(200, stripeSubscriptionFixture({ priceId: PRICE_ID, metadata: { userId: fakeUserId, planId } }));
+
+      const res = await startTrial({ priceId: PRICE_ID, trialDays: 30 });
+
+      expect(res.status).toBe(HttpStatus.CREATED);
+      expect(bodies[0].trial_period_days).toBe('30');
+    });
+
+    it.each([0, 31, 1.5, 'ten'])('rejects invalid trialDays (%p)', async (trialDays) => {
+      const res = await startTrial({ priceId: PRICE_ID, trialDays });
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+    });
+
+    it('rejects a request without priceId', async () => {
+      const res = await startTrial({});
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+    });
+
+    it('requires authentication', async () => {
+      const res = await request(app.getHttpServer()).post('/subscription/trial').send({ priceId: PRICE_ID });
+      expect(res.status).toBe(HttpStatus.UNAUTHORIZED);
+    });
+
+    it('returns 404 when no plan has the given priceId', async () => {
+      const res = await startTrial({ priceId: 'price_unknown' });
+      expect(res.status).toBe(HttpStatus.NOT_FOUND);
+    });
+
+    it.each([SubscriptionStatus.Trialing, SubscriptionStatus.Active, SubscriptionStatus.Cancelled])(
+      'blocks a second trial when the user already has a %s subscription, returning the existing one',
+      async (status) => {
+        const otherPlan = planFactory.build({ stripePriceId: 'price_other' });
+        await testDbClient(Tables.Plan).insert(otherPlan);
+        const existing = subscriptionFactory.build({ userId: fakeUserId, planId: otherPlan.id, status });
+        await testDbClient(Tables.Subscription).insert(existing);
+        const stripeCalls = nock(STRIPE_URL).post(/.*/).reply(500).persist();
+
+        const res = await startTrial({ priceId: PRICE_ID });
+
+        expect(res.status).toBe(HttpStatus.CONFLICT);
+        expect(res.body.subscription).toMatchObject({ id: existing.id, status, planId: otherPlan.id });
+        expect(stripeCalls.isDone()).toBe(false);
+        const rows = await testDbClient(Tables.Subscription).where({ userId: fakeUserId });
+        expect(rows).toHaveLength(1);
+      }
+    );
+
+    it('returns 503 and stores nothing when Stripe is unavailable, then succeeds on retry', async () => {
+      mockIdentityProfile();
+      mockStripeCustomer();
+      nock(STRIPE_URL).post('/v1/subscriptions').times(3).replyWithError('connection reset');
+
+      const failed = await startTrial({ priceId: PRICE_ID });
+
+      expect(failed.status).toBe(HttpStatus.SERVICE_UNAVAILABLE);
+      expect(await testDbClient(Tables.Subscription).where({ userId: fakeUserId })).toHaveLength(0);
+
+      mockIdentityProfile();
+      mockStripeCustomer();
+      nock(STRIPE_URL)
+        .post('/v1/subscriptions')
+        .reply(200, stripeSubscriptionFixture({ id: 'sub_retry', priceId: PRICE_ID, metadata: { userId: fakeUserId, planId } }));
+
+      const retried = await startTrial({ priceId: PRICE_ID });
+
+      expect(retried.status).toBe(HttpStatus.CREATED);
+      expect(await testDbClient(Tables.Subscription).where({ userId: fakeUserId })).toHaveLength(1);
+    }, 30000);
+
+    it('sends idempotency keys so a retry cannot duplicate customer or subscription', async () => {
+      mockIdentityProfile();
+      const keys: Record<string, string | string[] | undefined> = {};
+      nock(STRIPE_URL)
+        .post('/v1/customers')
+        .reply(function () {
+          keys.customer = this.req.headers['idempotency-key'];
+          return [200, { id: 'cus_1', object: 'customer' }];
+        });
+      nock(STRIPE_URL)
+        .post('/v1/subscriptions')
+        .reply(function () {
+          keys.subscription = this.req.headers['idempotency-key'];
+          return [200, stripeSubscriptionFixture({ priceId: PRICE_ID, metadata: { userId: fakeUserId, planId } })];
+        });
+
+      await startTrial({ priceId: PRICE_ID });
+
+      expect(keys.customer).toBe(`customer:${fakeUserId}`);
+      expect(keys.subscription).toBe(`trial:${fakeUserId}:${PRICE_ID}:14`);
+    });
+
+    it('returns 503 when the user profile cannot be loaded, without calling Stripe', async () => {
+      nock(IDENTITY_URL).post('/graphql').reply(500);
+      const stripeCalls = nock(STRIPE_URL).post(/.*/).reply(200, {}).persist();
+
+      const res = await startTrial({ priceId: PRICE_ID });
+
+      expect(res.status).toBe(HttpStatus.SERVICE_UNAVAILABLE);
+      expect(stripeCalls.isDone()).toBe(false);
+      expect(await testDbClient(Tables.Subscription).where({ userId: fakeUserId })).toHaveLength(0);
+    });
+  });
+
+  describe('GET /subscription/me', () => {
+    const getMine = () =>
+      request(app.getHttpServer()).get('/subscription/me').set('Authorization', 'Bearer fake-token');
+
+    it('states clearly when the user has no subscription', async () => {
+      const res = await getMine();
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(res.body).toEqual({ hasSubscription: false, subscription: null });
+    });
+
+    it('returns the current status and trial end date', async () => {
+      const trialEndsAt = new Date('2023-01-15T00:00:00Z');
+      await testDbClient(Tables.Subscription).insert(
+        subscriptionFactory.build({ userId: fakeUserId, planId, status: SubscriptionStatus.Trialing, trialEndsAt })
+      );
+
+      const res = await getMine();
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(res.body.hasSubscription).toBe(true);
+      expect(res.body.subscription).toMatchObject({
+        status: SubscriptionStatus.Trialing,
+        trialEndsAt: trialEndsAt.toISOString(),
+      });
+    });
+
+    it('does not expose other users subscriptions', async () => {
+      await testDbClient(Tables.Subscription).insert(
+        subscriptionFactory.build({ userId: faker.string.uuid(), planId })
+      );
+      const res = await getMine();
+      expect(res.body.hasSubscription).toBe(false);
+    });
+
+    it('requires authentication', async () => {
+      const res = await request(app.getHttpServer()).get('/subscription/me');
+      expect(res.status).toBe(HttpStatus.UNAUTHORIZED);
+    });
+  });
+
+  describe('cancellation of Stripe subscriptions', () => {
+    const insertTrial = async (userId = fakeUserId) => {
+      const subscription = subscriptionFactory.build({
+        userId,
+        planId,
+        status: SubscriptionStatus.Trialing,
+        stripeSubscriptionId: 'sub_cancel',
+        stripeCustomerId: 'cus_1',
+        trialEndsAt: new Date('2023-01-15T00:00:00Z'),
+      });
+      await testDbClient(Tables.Subscription).insert(subscription);
+      return subscription;
+    };
+
+    it('cancels immediately in Stripe and reflects Cancelled locally', async () => {
+      const subscription = await insertTrial();
+      const stripeCancel = nock(STRIPE_URL)
+        .delete('/v1/subscriptions/sub_cancel')
+        .reply(
+          200,
+          stripeSubscriptionFixture({
+            id: 'sub_cancel',
+            status: 'canceled',
+            priceId: PRICE_ID,
+            canceledAt: new Date('2023-01-05T00:00:00Z'),
+            endedAt: new Date('2023-01-05T00:00:00Z'),
+          })
+        );
+
+      const res = await request(app.getHttpServer())
+        .delete(`/subscription/${subscription.id}`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(res.body.status).toBe(SubscriptionStatus.Cancelled);
+      expect(stripeCancel.isDone()).toBe(true);
+      const [stored] = await testDbClient(Tables.Subscription).where({ id: subscription.id });
+      expect(stored.status).toBe(SubscriptionStatus.Cancelled);
+      expect(stored.canceledAt).not.toBeNull();
+    });
+
+    it('schedules the cancellation at period end keeping the trial running', async () => {
+      const subscription = await insertTrial();
+      const bodies: Record<string, string>[] = [];
+      nock(STRIPE_URL)
+        .post('/v1/subscriptions/sub_cancel', (body) => bodies.push(body) > 0)
+        .reply(
+          200,
+          stripeSubscriptionFixture({
+            id: 'sub_cancel',
+            priceId: PRICE_ID,
+            cancelAtPeriodEnd: true,
+            canceledAt: new Date('2023-01-05T00:00:00Z'),
+          })
+        );
+
+      const res = await request(app.getHttpServer())
+        .post(`/subscription/${subscription.id}/schedule-cancel`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(res.body).toMatchObject({ status: SubscriptionStatus.Trialing, cancelAtPeriodEnd: true });
+      expect(bodies[0]).toEqual({ cancel_at_period_end: 'true' });
+    });
+
+    it('denies cancelling a subscription that belongs to someone else, without calling Stripe', async () => {
+      const subscription = await insertTrial(faker.string.uuid());
+      const stripeCalls = nock(STRIPE_URL).delete(/.*/).reply(200, {}).persist();
+
+      const res = await request(app.getHttpServer())
+        .delete(`/subscription/${subscription.id}`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.NOT_FOUND);
+      expect(stripeCalls.isDone()).toBe(false);
+      const [stored] = await testDbClient(Tables.Subscription).where({ id: subscription.id });
+      expect(stored.status).toBe(SubscriptionStatus.Trialing);
+    });
+
+    it('keeps the local status untouched when Stripe fails', async () => {
+      const subscription = await insertTrial();
+      nock(STRIPE_URL).delete('/v1/subscriptions/sub_cancel').times(3).reply(500, { error: { type: 'api_error' } });
+
+      const res = await request(app.getHttpServer())
+        .delete(`/subscription/${subscription.id}`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.SERVICE_UNAVAILABLE);
+      const [stored] = await testDbClient(Tables.Subscription).where({ id: subscription.id });
+      expect(stored.status).toBe(SubscriptionStatus.Trialing);
+    }, 30000);
+
+    it('can cancel a paused subscription', async () => {
+      const subscription = subscriptionFactory.build({
+        userId: fakeUserId,
+        planId,
+        status: SubscriptionStatus.Paused,
+        stripeSubscriptionId: 'sub_cancel',
+      });
+      await testDbClient(Tables.Subscription).insert(subscription);
+      nock(STRIPE_URL)
+        .delete('/v1/subscriptions/sub_cancel')
+        .reply(200, stripeSubscriptionFixture({ id: 'sub_cancel', status: 'canceled', priceId: PRICE_ID }));
+
+      const res = await request(app.getHttpServer())
+        .delete(`/subscription/${subscription.id}`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(res.body.status).toBe(SubscriptionStatus.Cancelled);
+    });
+  });
+});
diff --git a/package/billing/__test__/e2e/stripe-webhook.e2e-spec.ts b/package/billing/__test__/e2e/stripe-webhook.e2e-spec.ts
new file mode 100644
index 0000000..596d35d
--- /dev/null
+++ b/package/billing/__test__/e2e/stripe-webhook.e2e-spec.ts
@@ -0,0 +1,300 @@
+import { faker } from '@faker-js/faker';
+import { HttpStatus, INestApplication } from '@nestjs/common';
+import { EventEmitter2 } from '@nestjs/event-emitter';
+import { TestingModule } from '@nestjs/testing';
+import { createNestApp, Tables } from '@tlc/shared-lib/test';
+import { ConfigModule, ConfigService } from '@tlc/shared-module/config';
+import knex, { Knex } from 'knex';
+import Stripe from 'stripe';
+import request from 'supertest';
+import { billingConfigFactory, BillingModule } from '../../billing.module';
+import { BillingConfig } from '../../config';
+import { StripeEventType } from '../../stripe/stripe.types';
+import {
+  BillingEvent,
+  SubscriptionStatus,
+  SubscriptionStatusChangedEvent,
+  TrialEndingEvent,
+} from '../../subscription/subscription.types';
+import { planFactory } from '../factory/plan.test-factory';
+import { stripeEventFixture, stripeSubscriptionFixture } from '../factory/stripe-subscription.test-factory';
+import { subscriptionFactory } from '../factory/subscription.test-factory';
+
+const PRICE_ID = 'price_basic_monthly';
+
+describe('Stripe webhook e2e test', () => {
+  let app: INestApplication;
+  let module: TestingModule;
+  let testDbClient: Knex;
+  let webhookSecret: string;
+  let planId: string;
+  let userId: string;
+  let statusChanged: jest.Mock<void, [SubscriptionStatusChangedEvent]>;
+  let trialEnding: jest.Mock<void, [TrialEndingEvent]>;
+
+  const sign = (payload: string, secret = webhookSecret) =>
+    new Stripe('sk_test_unused').webhooks.generateTestHeaderString({ payload, secret });
+
+  const sendEvent = (event: object, signature?: string) => {
+    const payload = JSON.stringify(event);
+    return request(app.getHttpServer())
+      .post('/stripe/webhook')
+      .set('Content-Type', 'application/json')
+      .set('Stripe-Signature', signature ?? sign(payload))
+      .send(payload);
+  };
+
+  const insertSubscription = async (overrides: Record<string, unknown> = {}) => {
+    const subscription = subscriptionFactory.build({
+      userId,
+      planId,
+      status: SubscriptionStatus.Trialing,
+      stripeSubscriptionId: 'sub_1',
+      stripeCustomerId: 'cus_1',
+      ...overrides,
+    });
+    await testDbClient(Tables.Subscription).insert(subscription);
+    return subscription;
+  };
+
+  const findSubscription = async (id: string) => {
+    const [row] = await testDbClient(Tables.Subscription).where({ id });
+    return row;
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
+    webhookSecret = configService.get('billing.stripe.webhookSecret');
+    testDbClient = knex({
+      client: 'pg',
+      connection: `${configService.get('billing.database.url')}`,
+      searchPath: ['public'],
+    });
+  });
+
+  beforeEach(async () => {
+    userId = faker.string.uuid();
+    const plan = planFactory.build({ stripePriceId: PRICE_ID });
+    await testDbClient(Tables.Plan).insert(plan);
+    planId = plan.id as string;
+    statusChanged = jest.fn();
+    trialEnding = jest.fn();
+    const emitter = module.get(EventEmitter2);
+    emitter.on(BillingEvent.SubscriptionStatusChanged, statusChanged);
+    emitter.on(BillingEvent.TrialEnding, trialEnding);
+  });
+
+  afterEach(async () => {
+    module.get(EventEmitter2).removeAllListeners();
+    await testDbClient(Tables.StripeEvent).del();
+    await testDbClient(Tables.Subscription).del();
+    await testDbClient(Tables.Plan).del();
+  });
+
+  afterAll(async () => {
+    await testDbClient.destroy();
+    await app.close();
+    await module.close();
+  });
+
+  it('rejects a payload with an invalid signature', async () => {
+    const event = stripeEventFixture(
+      StripeEventType.SubscriptionUpdated,
+      stripeSubscriptionFixture({ id: 'sub_1', status: 'paused', priceId: PRICE_ID })
+    );
+    const subscription = await insertSubscription();
+
+    const res = await sendEvent(event, sign(JSON.stringify(event), 'whsec_wrong'));
+
+    expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+    expect((await findSubscription(subscription.id as string)).status).toBe(SubscriptionStatus.Trialing);
+  });
+
+  it('rejects a request without signature header', async () => {
+    const res = await request(app.getHttpServer())
+      .post('/stripe/webhook')
+      .set('Content-Type', 'application/json')
+      .send(JSON.stringify({ id: 'evt_1' }));
+    expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+  });
+
+  it('pauses the subscription when the trial ends without payment method and emits a status change', async () => {
+    const subscription = await insertSubscription();
+    const event = stripeEventFixture(
+      StripeEventType.SubscriptionUpdated,
+      stripeSubscriptionFixture({
+        id: 'sub_1',
+        customerId: 'cus_1',
+        status: 'paused',
+        priceId: PRICE_ID,
+        metadata: { userId, planId },
+      })
+    );
+
+    const res = await sendEvent(event);
+
+    expect(res.status).toBe(HttpStatus.OK);
+    expect((await findSubscription(subscription.id as string)).status).toBe(SubscriptionStatus.Paused);
+    expect(statusChanged).toHaveBeenCalledTimes(1);
+    expect(statusChanged).toHaveBeenCalledWith(
+      expect.objectContaining({
+        subscriptionId: subscription.id,
+        userId,
+        previousStatus: SubscriptionStatus.Trialing,
+        status: SubscriptionStatus.Paused,
+      })
+    );
+  });
+
+  it.each([
+    ['active', SubscriptionStatus.Active],
+    ['past_due', SubscriptionStatus.PastDue],
+    ['canceled', SubscriptionStatus.Cancelled],
+  ])('maps Stripe status %s to %s', async (stripeStatus, expected) => {
+    const subscription = await insertSubscription({ status: SubscriptionStatus.Paused });
+    const event = stripeEventFixture(
+      StripeEventType.SubscriptionUpdated,
+      stripeSubscriptionFixture({ id: 'sub_1', status: stripeStatus, priceId: PRICE_ID })
+    );
+
+    await sendEvent(event);
+
+    expect((await findSubscription(subscription.id as string)).status).toBe(expected);
+  });
+
+  it('marks the subscription as cancelled on customer.subscription.deleted', async () => {
+    const subscription = await insertSubscription();
+    const event = stripeEventFixture(
+      StripeEventType.SubscriptionDeleted,
+      stripeSubscriptionFixture({
+        id: 'sub_1',
+        status: 'canceled',
+        priceId: PRICE_ID,
+        canceledAt: new Date('2023-01-03T00:00:00Z'),
+        endedAt: new Date('2023-01-03T00:00:00Z'),
+      })
+    );
+
+    await sendEvent(event);
+
+    const stored = await findSubscription(subscription.id as string);
+    expect(stored.status).toBe(SubscriptionStatus.Cancelled);
+    expect(stored.endDate).not.toBeNull();
+  });
+
+  it('reflects a scheduled cancellation made outside Fakeflix', async () => {
+    const subscription = await insertSubscription();
+    const event = stripeEventFixture(
+      StripeEventType.SubscriptionUpdated,
+      stripeSubscriptionFixture({ id: 'sub_1', priceId: PRICE_ID, cancelAtPeriodEnd: true })
+    );
+
+    await sendEvent(event);
+
+    const stored = await findSubscription(subscription.id as string);
+    expect(stored).toMatchObject({ status: SubscriptionStatus.Trialing, cancelAtPeriodEnd: true });
+    expect(statusChanged).not.toHaveBeenCalled();
+  });
+
+  it('applies a redelivered event only once', async () => {
+    const subscription = await insertSubscription();
+    const event = stripeEventFixture(
+      StripeEventType.SubscriptionUpdated,
+      stripeSubscriptionFixture({ id: 'sub_1', status: 'paused', priceId: PRICE_ID }),
+      { id: 'evt_dup' }
+    );
+
+    expect((await sendEvent(event)).status).toBe(HttpStatus.OK);
+    await testDbClient(Tables.Subscription)
+      .where({ id: subscription.id })
+      .update({ status: SubscriptionStatus.Active });
+    expect((await sendEvent(event)).status).toBe(HttpStatus.OK);
+
+    expect(await testDbClient(Tables.StripeEvent).where({ stripeEventId: 'evt_dup' })).toHaveLength(1);
+    expect((await findSubscription(subscription.id as string)).status).toBe(SubscriptionStatus.Active);
+    expect(statusChanged).toHaveBeenCalledTimes(1);
+  });
+
+  it('ignores an event older than the last one applied', async () => {
+    const subscription = await insertSubscription();
+    const newer = stripeEventFixture(
+      StripeEventType.SubscriptionUpdated,
+      stripeSubscriptionFixture({ id: 'sub_1', status: 'paused', priceId: PRICE_ID }),
+      { createdAt: new Date('2023-01-15T00:00:00Z') }
+    );
+    const older = stripeEventFixture(
+      StripeEventType.SubscriptionUpdated,
+      stripeSubscriptionFixture({ id: 'sub_1', status: 'trialing', priceId: PRICE_ID }),
+      { createdAt: new Date('2023-01-10T00:00:00Z') }
+    );
+
+    await sendEvent(newer);
+    const res = await sendEvent(older);
+
+    expect(res.status).toBe(HttpStatus.OK);
+    expect((await findSubscription(subscription.id as string)).status).toBe(SubscriptionStatus.Paused);
+  });
+
+  it('emits a trial-ending trigger on customer.subscription.trial_will_end', async () => {
+    const subscription = await insertSubscription();
+    const trialEnd = new Date('2023-01-15T00:00:00Z');
+    const event = stripeEventFixture(
+      StripeEventType.SubscriptionTrialWillEnd,
+      stripeSubscriptionFixture({ id: 'sub_1', priceId: PRICE_ID, trialEnd })
+    );
+
+    const res = await sendEvent(event);
+
+    expect(res.status).toBe(HttpStatus.OK);
+    expect(trialEnding).toHaveBeenCalledWith({
+      subscriptionId: subscription.id,
+      userId,
+      trialEndsAt: trialEnd,
+    });
+    expect(statusChanged).not.toHaveBeenCalled();
+  });
+
+  it('creates the local subscription when the created event arrives first', async () => {
+    const event = stripeEventFixture(
+      StripeEventType.SubscriptionCreated,
+      stripeSubscriptionFixture({
+        id: 'sub_new',
+        customerId: 'cus_new',
+        priceId: PRICE_ID,
+        metadata: { userId, planId },
+      })
+    );
+
+    const res = await sendEvent(event);
+
+    expect(res.status).toBe(HttpStatus.OK);
+    const [stored] = await testDbClient(Tables.Subscription).where({ stripeSubscriptionId: 'sub_new' });
+    expect(stored).toMatchObject({ userId, planId, status: SubscriptionStatus.Trialing, stripeCustomerId: 'cus_new' });
+  });
+
+  it('ignores subscriptions that Fakeflix did not create', async () => {
+    const event = stripeEventFixture(
+      StripeEventType.SubscriptionCreated,
+      stripeSubscriptionFixture({ id: 'sub_foreign', priceId: 'price_other' })
+    );
+
+    const res = await sendEvent(event);
+
+    expect(res.status).toBe(HttpStatus.OK);
+    expect(await testDbClient(Tables.Subscription).where({ stripeSubscriptionId: 'sub_foreign' })).toHaveLength(0);
+  });
+
+  it('acknowledges event types it does not handle', async () => {
+    const event = { id: 'evt_other', object: 'event', type: 'invoice.created', created: 1672531200, data: { object: { object: 'invoice' } } };
+
+    const res = await sendEvent(event);
+
+    expect(res.status).toBe(HttpStatus.OK);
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
diff --git a/package/billing/__test__/factory/stripe-subscription.test-factory.ts b/package/billing/__test__/factory/stripe-subscription.test-factory.ts
new file mode 100644
index 0000000..b79fa15
--- /dev/null
+++ b/package/billing/__test__/factory/stripe-subscription.test-factory.ts
@@ -0,0 +1,68 @@
+import { faker } from '@faker-js/faker';
+import { StripeEventType } from '../../stripe/stripe.types';
+
+const toSeconds = (date: Date): number => Math.floor(date.getTime() / 1000);
+
+export interface StripeSubscriptionFixtureOptions {
+  id?: string;
+  customerId?: string;
+  status?: string;
+  priceId?: string;
+  metadata?: Record<string, string>;
+  startDate?: Date;
+  trialEnd?: Date | null;
+  periodEnd?: Date;
+  cancelAtPeriodEnd?: boolean;
+  canceledAt?: Date | null;
+  endedAt?: Date | null;
+}
+
+/** Minimal Stripe `subscription` object, shaped like the real API response. */
+export const stripeSubscriptionFixture = ({
+  id = `sub_${faker.string.alphanumeric(14)}`,
+  customerId = `cus_${faker.string.alphanumeric(14)}`,
+  status = 'trialing',
+  priceId = 'price_test',
+  metadata = {},
+  startDate = new Date('2023-01-01T00:00:00Z'),
+  trialEnd = new Date('2023-01-15T00:00:00Z'),
+  periodEnd = trialEnd ?? new Date('2023-02-01T00:00:00Z'),
+  cancelAtPeriodEnd = false,
+  canceledAt = null,
+  endedAt = null,
+}: StripeSubscriptionFixtureOptions = {}) => ({
+  id,
+  object: 'subscription',
+  customer: customerId,
+  status,
+  start_date: toSeconds(startDate),
+  trial_end: trialEnd ? toSeconds(trialEnd) : null,
+  cancel_at_period_end: cancelAtPeriodEnd,
+  canceled_at: canceledAt ? toSeconds(canceledAt) : null,
+  ended_at: endedAt ? toSeconds(endedAt) : null,
+  metadata,
+  items: {
+    object: 'list',
+    data: [
+      {
+        id: `si_${faker.string.alphanumeric(14)}`,
+        object: 'subscription_item',
+        current_period_start: toSeconds(startDate),
+        current_period_end: toSeconds(periodEnd),
+        price: { id: priceId, object: 'price' },
+      },
+    ],
+  },
+});
+
+export const stripeEventFixture = (
+  type: StripeEventType,
+  subscription: ReturnType<typeof stripeSubscriptionFixture>,
+  { id = `evt_${faker.string.alphanumeric(14)}`, createdAt = new Date('2023-01-02T00:00:00Z') } = {}
+) => ({
+  id,
+  object: 'event',
+  type,
+  created: toSeconds(createdAt),
+  data: { object: subscription },
+});
diff --git a/package/billing/billing.module.ts b/package/billing/billing.module.ts
index 0e63d1c..ea0facd 100644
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
@@ -11,6 +13,12 @@ import { InvoiceService } from './invoice/invoice.service';
 import { ProrationCalculatorService } from './subscription/proration-calculator.service';
 import { SubscriptionBillingService } from './subscription/subscription-billing.service';
 import { SubscriptionService } from './subscription/subscription.service';
+import { SubscriptionStripeSyncService } from './subscription/subscription-stripe-sync.service';
+import { SubscriptionTrialService } from './subscription/subscription-trial.service';
+import { StripeWebhookService } from './stripe/stripe-webhook.service';
+import { StripeWebhookController } from './stripe/stripe-webhook.controller';
+import { StripeClient } from './stripe/stripe.client';
+import { IdentityUserClient } from './subscription/identity-user.client';
 import { SubscriptionStateMachineService } from './subscription/subscription-state-machine.service';
 import { TaxCalculatorService } from './tax/tax-calculator.service';
 import { UsageBillingService } from './usage/usage-billing.service';
@@ -28,6 +36,9 @@ import { BillingFacade } from './billing.facade';
 const coreServices = [
   SubscriptionStateMachineService,
   SubscriptionService,
+  SubscriptionTrialService,
+  SubscriptionStripeSyncService,
+  StripeWebhookService,
   SubscriptionBillingService,
   ProrationCalculatorService,
   UsageBillingService,
@@ -40,7 +51,13 @@ const coreServices = [
   DunningManagerService,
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
 
@@ -53,6 +70,8 @@ const publicApiFacades = [BillingFacade];
     BillingPersistenceModule,
     AuthModule,
     LoggerModule,
+    HttpClientModule,
+    EventEmitterModule,
   ],
   providers: [...coreServices, ...httpClients, ...publicApiFacades],
   controllers: [
@@ -61,6 +80,7 @@ const publicApiFacades = [BillingFacade];
     InvoiceController,
     UsageController,
     CreditController,
+    StripeWebhookController,
   ],
   exports: [BillingFacade],
 })
diff --git a/package/billing/config.ts b/package/billing/config.ts
index 01cad96..599fe5d 100644
--- a/package/billing/config.ts
+++ b/package/billing/config.ts
@@ -11,8 +11,19 @@ const databaseSchema = z.object({
   username: z.string(),
 });
 
+const stripeSchema = z.object({
+  secretKey: z.string().min(1),
+  webhookSecret: z.string().min(1),
+});
+
+const identityApiSchema = z.object({
+  url: z.string().url(),
+});
+
 const billing = z.object({
   database: databaseSchema,
+  stripe: stripeSchema,
+  identityApi: identityApiSchema,
 });
 
 export const configSchema = z.object({
@@ -38,6 +49,13 @@ export const factory = (): Config => {
         url: `postgresql://${process.env.BILLING_DATABASE_USERNAME}:${process.env.BILLING_DATABASE_PASSWORD}@${process.env.BILLING_DATABASE_HOST}:${process.env.BILLING_DATABASE_PORT}/${process.env.BILLING_DATABASE_NAME}`,
         username: process.env.BILLING_DATABASE_USERNAME,
       },
+      stripe: {
+        secretKey: process.env.BILLING_STRIPE_SECRET_KEY,
+        webhookSecret: process.env.BILLING_STRIPE_WEBHOOK_SECRET,
+      },
+      identityApi: {
+        url: process.env.BILLING_IDENTITY_API_URL,
+      },
     },
   });
 
diff --git a/package/billing/plan/plan.entity.ts b/package/billing/plan/plan.entity.ts
index b3255d9..ee261f6 100644
--- a/package/billing/plan/plan.entity.ts
+++ b/package/billing/plan/plan.entity.ts
@@ -1,6 +1,6 @@
 import { JsonMetadata } from '../shared/billing.types';
 import { DefaultEntity } from '@tlc/shared-module/typeorm';
-import { Column, Entity, OneToMany } from 'typeorm';
+import { Column, Entity, Index, OneToMany } from 'typeorm';
 import { PlanInterval } from './plan.types';
 import { Subscription } from '../subscription/subscription.entity';
 
@@ -38,6 +38,10 @@ export class Plan extends DefaultEntity<Plan> {
   @Column({ type: 'int', nullable: true })
   trialPeriod: number;
 
+  @Index({ unique: true })
+  @Column({ type: 'varchar', length: 255, nullable: true })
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
index ef86367..e340fa2 100644
--- a/package/billing/shared/persistence/billing-persistence.module.ts
+++ b/package/billing/shared/persistence/billing-persistence.module.ts
@@ -20,6 +20,7 @@ import { PaymentRepository } from '../../payment/payment.repository';
 import { DunningAttemptRepository } from '../../payment/dunning-attempt.repository';
 import { TaxCalculationSummaryRepository } from '../../tax/tax-calculation-summary.repository';
 import { TaxCalculationErrorRepository } from '../../tax/tax-calculation-error.repository';
+import { StripeEventRepository } from '../../stripe/stripe-event.repository';
 import { dataSourceOptionsFactory } from './typeorm-datasource.factory';
 
 const repositories = [
@@ -39,6 +40,7 @@ const repositories = [
   DunningAttemptRepository,
   TaxCalculationSummaryRepository,
   TaxCalculationErrorRepository,
+  StripeEventRepository,
 ];
 
 @Module({
diff --git a/package/billing/shared/persistence/migration/1796611263356-migration.ts b/package/billing/shared/persistence/migration/1796611263356-migration.ts
new file mode 100644
index 0000000..f14358e
--- /dev/null
+++ b/package/billing/shared/persistence/migration/1796611263356-migration.ts
@@ -0,0 +1,40 @@
+import { MigrationInterface, QueryRunner } from "typeorm";
+
+export class Migration1796611263356 implements MigrationInterface {
+    name = 'Migration1796611263356'
+
+    public async up(queryRunner: QueryRunner): Promise<void> {
+        await queryRunner.query(`CREATE TABLE "BillingStripeEvent" ("id" uuid NOT NULL, "createdAt" TIMESTAMP NOT NULL DEFAULT now(), "updatedAt" TIMESTAMP NOT NULL DEFAULT now(), "deletedAt" TIMESTAMP, "stripeEventId" character varying NOT NULL, "type" character varying NOT NULL, CONSTRAINT "PK_66c364a3d5a629b3a8478e21f4e" PRIMARY KEY ("id"))`);
+        await queryRunner.query(`CREATE UNIQUE INDEX "IDX_c5266afae135f51a535293caf9" ON "BillingStripeEvent" ("stripeEventId") `);
+        await queryRunner.query(`ALTER TABLE "Plan" ADD "stripePriceId" character varying(255)`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ADD "stripeSubscriptionId" character varying`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ADD "stripeCustomerId" character varying`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ADD "lastStripeEventAt" TIMESTAMP`);
+        await queryRunner.query(`ALTER TYPE "public"."Subscription_status_enum" RENAME TO "Subscription_status_enum_old"`);
+        await queryRunner.query(`CREATE TYPE "public"."Subscription_status_enum" AS ENUM('Active', 'Inactive', 'Trialing', 'Paused', 'PastDue', 'Suspended', 'Cancelled', 'Expired')`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" DROP DEFAULT`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" TYPE "public"."Subscription_status_enum" USING "status"::"text"::"public"."Subscription_status_enum"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" SET DEFAULT 'Inactive'`);
+        await queryRunner.query(`DROP TYPE "public"."Subscription_status_enum_old"`);
+        await queryRunner.query(`CREATE UNIQUE INDEX "IDX_c59262785a034594e5a33c950a" ON "Plan" ("stripePriceId") `);
+        await queryRunner.query(`CREATE UNIQUE INDEX "IDX_60260751cf8c36ddd50646bfb9" ON "Subscription" ("stripeSubscriptionId") `);
+    }
+
+    public async down(queryRunner: QueryRunner): Promise<void> {
+        await queryRunner.query(`DROP INDEX "public"."IDX_60260751cf8c36ddd50646bfb9"`);
+        await queryRunner.query(`DROP INDEX "public"."IDX_c59262785a034594e5a33c950a"`);
+        await queryRunner.query(`CREATE TYPE "public"."Subscription_status_enum_old" AS ENUM('Active', 'Inactive', 'Trialing', 'PastDue', 'Suspended', 'Cancelled', 'Expired')`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" DROP DEFAULT`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" TYPE "public"."Subscription_status_enum_old" USING "status"::"text"::"public"."Subscription_status_enum_old"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" SET DEFAULT 'Inactive'`);
+        await queryRunner.query(`DROP TYPE "public"."Subscription_status_enum"`);
+        await queryRunner.query(`ALTER TYPE "public"."Subscription_status_enum_old" RENAME TO "Subscription_status_enum"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" DROP COLUMN "lastStripeEventAt"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" DROP COLUMN "stripeCustomerId"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" DROP COLUMN "stripeSubscriptionId"`);
+        await queryRunner.query(`ALTER TABLE "Plan" DROP COLUMN "stripePriceId"`);
+        await queryRunner.query(`DROP INDEX "public"."IDX_c5266afae135f51a535293caf9"`);
+        await queryRunner.query(`DROP TABLE "BillingStripeEvent"`);
+    }
+
+}
diff --git a/package/billing/shared/persistence/typeorm-datasource.factory.ts b/package/billing/shared/persistence/typeorm-datasource.factory.ts
index e6b7608..b35dc28 100644
--- a/package/billing/shared/persistence/typeorm-datasource.factory.ts
+++ b/package/billing/shared/persistence/typeorm-datasource.factory.ts
@@ -17,7 +17,7 @@ export const dataSourceOptionsFactory = (
     database: configService.get('billing.database.database'),
     synchronize: false,
     dropSchema: false, 
-    entities: [join(__dirname, '../../plan', '*.entity.{ts,js}'), join(__dirname, '../../discount', '*.entity.{ts,js}'), join(__dirname, '../../add-on', '*.entity.{ts,js}'), join(__dirname, '../../credit', '*.entity.{ts,js}'), join(__dirname, '../../tax', '*.entity.{ts,js}'), join(__dirname, '../../usage', '*.entity.{ts,js}'), join(__dirname, '../../payment', '*.entity.{ts,js}'), join(__dirname, '../../invoice', '*.entity.{ts,js}'), join(__dirname, '../../subscription', '*.entity.{ts,js}')],
+    entities: [join(__dirname, '../../plan', '*.entity.{ts,js}'), join(__dirname, '../../discount', '*.entity.{ts,js}'), join(__dirname, '../../add-on', '*.entity.{ts,js}'), join(__dirname, '../../credit', '*.entity.{ts,js}'), join(__dirname, '../../tax', '*.entity.{ts,js}'), join(__dirname, '../../usage', '*.entity.{ts,js}'), join(__dirname, '../../payment', '*.entity.{ts,js}'), join(__dirname, '../../invoice', '*.entity.{ts,js}'), join(__dirname, '../../subscription', '*.entity.{ts,js}'), join(__dirname, '../../stripe', '*.entity.{ts,js}')],
     migrations: [join(__dirname, 'migration', '*-migration.{ts,js}')],
     migrationsRun: false,
     migrationsTableName: 'billing_migrations',
diff --git a/package/billing/stripe/stripe-event.entity.ts b/package/billing/stripe/stripe-event.entity.ts
new file mode 100644
index 0000000..c41f911
--- /dev/null
+++ b/package/billing/stripe/stripe-event.entity.ts
@@ -0,0 +1,15 @@
+import { DefaultEntity } from '@tlc/shared-module/typeorm';
+import { Column, Entity, Index } from 'typeorm';
+
+/**
+ * Ledger of Stripe webhook events already applied. It deduplicates redeliveries.
+ */
+@Entity({ name: 'BillingStripeEvent' })
+export class StripeEvent extends DefaultEntity<StripeEvent> {
+  @Index({ unique: true })
+  @Column()
+  stripeEventId: string;
+
+  @Column()
+  type: string;
+}
diff --git a/package/billing/stripe/stripe-event.repository.ts b/package/billing/stripe/stripe-event.repository.ts
new file mode 100644
index 0000000..8bdd195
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
+  async existsByStripeEventId(stripeEventId: string): Promise<boolean> {
+    return this.existsBy({ stripeEventId });
+  }
+}
diff --git a/package/billing/stripe/stripe-webhook.controller.ts b/package/billing/stripe/stripe-webhook.controller.ts
new file mode 100644
index 0000000..f390cf3
--- /dev/null
+++ b/package/billing/stripe/stripe-webhook.controller.ts
@@ -0,0 +1,19 @@
+import { Controller, Headers, HttpCode, HttpStatus, Post, Req } from '@nestjs/common';
+import type { RawBodyRequest } from '@nestjs/common';
+import type { Request } from 'express';
+import { StripeWebhookService } from './stripe-webhook.service';
+
+@Controller('stripe')
+export class StripeWebhookController {
+  constructor(private readonly stripeWebhookService: StripeWebhookService) {}
+
+  @Post('webhook')
+  @HttpCode(HttpStatus.OK)
+  async handleWebhook(
+    @Req() request: RawBodyRequest<Request>,
+    @Headers('stripe-signature') signature?: string
+  ): Promise<{ received: boolean }> {
+    await this.stripeWebhookService.handle(request.rawBody, signature);
+    return { received: true };
+  }
+}
diff --git a/package/billing/stripe/stripe-webhook.service.ts b/package/billing/stripe/stripe-webhook.service.ts
new file mode 100644
index 0000000..26a2a1a
--- /dev/null
+++ b/package/billing/stripe/stripe-webhook.service.ts
@@ -0,0 +1,96 @@
+import { BadRequestException, Injectable, Logger } from '@nestjs/common';
+import { EventEmitterService } from '@tlc/shared-module/event';
+import { Transactional } from 'typeorm-transactional';
+import { SubscriptionStripeSyncService } from '../subscription/subscription-stripe-sync.service';
+import { SubscriptionRepository } from '../subscription/subscription.repository';
+import {
+  BillingEvent,
+  SubscriptionStatusChangedEvent,
+  TrialEndingEvent,
+} from '../subscription/subscription.types';
+import { StripeClient } from './stripe.client';
+import { StripeEvent } from './stripe-event.entity';
+import { StripeEventRepository } from './stripe-event.repository';
+import { StripeEventType, StripeWebhookEvent } from './stripe.types';
+
+const SUBSCRIPTION_SYNC_EVENTS: string[] = [
+  StripeEventType.SubscriptionCreated,
+  StripeEventType.SubscriptionUpdated,
+  StripeEventType.SubscriptionDeleted,
+  StripeEventType.SubscriptionPaused,
+  StripeEventType.SubscriptionResumed,
+];
+
+interface Notifications {
+  statusChanged: SubscriptionStatusChangedEvent | null;
+  trialEnding: TrialEndingEvent | null;
+}
+
+@Injectable()
+export class StripeWebhookService {
+  private readonly logger = new Logger(StripeWebhookService.name);
+
+  constructor(
+    private readonly stripeClient: StripeClient,
+    private readonly stripeEventRepository: StripeEventRepository,
+    private readonly subscriptionRepository: SubscriptionRepository,
+    private readonly stripeSync: SubscriptionStripeSyncService,
+    private readonly eventEmitter: EventEmitterService
+  ) {}
+
+  /**
+   * Verifies, deduplicates and applies a Stripe event. Throwing makes Stripe redeliver it.
+   * Domain events are emitted only after the transaction has committed.
+   */
+  async handle(rawBody: Buffer | undefined, signature: string | undefined): Promise<void> {
+    if (!rawBody || !signature) {
+      throw new BadRequestException('Missing Stripe webhook payload or signature');
+    }
+    const event = this.stripeClient.constructWebhookEvent(rawBody, signature);
+    const notifications = await this.processEvent(event);
+    if (notifications.statusChanged) {
+      this.eventEmitter.emit(BillingEvent.SubscriptionStatusChanged, notifications.statusChanged);
+    }
+    if (notifications.trialEnding) {
+      this.eventEmitter.emit(BillingEvent.TrialEnding, notifications.trialEnding);
+    }
+  }
+
+  @Transactional({ connectionName: 'billing' })
+  private async processEvent(event: StripeWebhookEvent): Promise<Notifications> {
+    const none: Notifications = { statusChanged: null, trialEnding: null };
+    if (await this.stripeEventRepository.existsByStripeEventId(event.id)) {
+      this.logger.log(`Stripe event ${event.id} already processed`);
+      return none;
+    }
+
+    let notifications = none;
+    if (event.subscription && SUBSCRIPTION_SYNC_EVENTS.includes(event.type)) {
+      const { statusChanged } = await this.stripeSync.apply(event.subscription, event.createdAt);
+      notifications = { ...none, statusChanged };
+    } else if (event.subscription && event.type === StripeEventType.SubscriptionTrialWillEnd) {
+      notifications = { ...none, trialEnding: await this.buildTrialEnding(event) };
+    } else {
+      this.logger.log(`Ignoring Stripe event ${event.id} of type ${event.type}`);
+    }
+
+    await this.stripeEventRepository.save(
+      new StripeEvent({ stripeEventId: event.id, type: event.type })
+    );
+    return notifications;
+  }
+
+  private async buildTrialEnding(event: StripeWebhookEvent): Promise<TrialEndingEvent | null> {
+    const stripeSubscription = event.subscription;
+    if (!stripeSubscription?.trialEnd) return null;
+    const subscription = await this.subscriptionRepository.findOneByStripeSubscriptionId(
+      stripeSubscription.id
+    );
+    if (!subscription) return null;
+    return {
+      subscriptionId: subscription.id,
+      userId: subscription.userId,
+      trialEndsAt: stripeSubscription.trialEnd,
+    };
+  }
+}
diff --git a/package/billing/stripe/stripe.client.ts b/package/billing/stripe/stripe.client.ts
new file mode 100644
index 0000000..f4c93a0
--- /dev/null
+++ b/package/billing/stripe/stripe.client.ts
@@ -0,0 +1,151 @@
+import {
+  BadGatewayException,
+  BadRequestException,
+  Injectable,
+  Logger,
+  ServiceUnavailableException,
+} from '@nestjs/common';
+import { ConfigService } from '@tlc/shared-module/config';
+import Stripe from 'stripe';
+import { BillingConfig } from '../config';
+import {
+  CreateCustomerInput,
+  CreateTrialSubscriptionInput,
+  StripeSubscriptionSnapshot,
+  StripeSubscriptionStatus,
+  StripeWebhookEvent,
+} from './stripe.types';
+
+const REQUEST_TIMEOUT_MS = 10_000;
+const MAX_NETWORK_RETRIES = 2;
+
+const toDate = (seconds: number | null | undefined): Date | null =>
+  typeof seconds === 'number' ? new Date(seconds * 1000) : null;
+
+/**
+ * Owns every Stripe detail (SDK, authentication, idempotency, error mapping). Services only see
+ * business operations and provider-agnostic snapshots.
+ */
+@Injectable()
+export class StripeClient {
+  private readonly logger = new Logger(StripeClient.name);
+  private stripe?: Stripe;
+
+  constructor(private readonly configService: ConfigService<BillingConfig>) {}
+
+  async createCustomer({ userId, email, name }: CreateCustomerInput): Promise<string> {
+    const customer = await this.call(() =>
+      this.sdk().customers.create(
+        { email, name, metadata: { userId } },
+        { idempotencyKey: `customer:${userId}` }
+      )
+    );
+    return customer.id;
+  }
+
+  /** Trial without payment method: Stripe pauses the subscription when the trial ends. */
+  async createTrialSubscription(
+    input: CreateTrialSubscriptionInput
+  ): Promise<StripeSubscriptionSnapshot> {
+    const { customerId, priceId, planId, userId, trialDays } = input;
+    const subscription = await this.call(() =>
+      this.sdk().subscriptions.create(
+        {
+          customer: customerId,
+          items: [{ price: priceId }],
+          trial_period_days: trialDays,
+          trial_settings: { end_behavior: { missing_payment_method: 'pause' } },
+          metadata: { userId, planId },
+        },
+        { idempotencyKey: `trial:${userId}:${priceId}:${trialDays}` }
+      )
+    );
+    return this.toSnapshot(subscription);
+  }
+
+  async cancelSubscription(stripeSubscriptionId: string): Promise<StripeSubscriptionSnapshot> {
+    const subscription = await this.call(() =>
+      this.sdk().subscriptions.cancel(stripeSubscriptionId)
+    );
+    return this.toSnapshot(subscription);
+  }
+
+  async cancelSubscriptionAtPeriodEnd(
+    stripeSubscriptionId: string
+  ): Promise<StripeSubscriptionSnapshot> {
+    const subscription = await this.call(() =>
+      this.sdk().subscriptions.update(stripeSubscriptionId, { cancel_at_period_end: true })
+    );
+    return this.toSnapshot(subscription);
+  }
+
+  constructWebhookEvent(rawBody: Buffer, signature: string): StripeWebhookEvent {
+    let event: Stripe.Event;
+    try {
+      event = this.sdk().webhooks.constructEvent(
+        rawBody.toString('utf8'),
+        signature,
+        this.configService.get('billing.stripe.webhookSecret')
+      );
+    } catch {
+      throw new BadRequestException('Invalid Stripe webhook signature');
+    }
+    const object = event.data.object as { object?: string };
+    const isSubscription = object.object === 'subscription';
+    return {
+      id: event.id,
+      type: event.type,
+      createdAt: new Date(event.created * 1000),
+      subscription: isSubscription ? this.toSnapshot(event.data.object as Stripe.Subscription) : null,
+    };
+  }
+
+  private sdk(): Stripe {
+    this.stripe ??= new Stripe(this.configService.get('billing.stripe.secretKey'), {
+      timeout: REQUEST_TIMEOUT_MS,
+      maxNetworkRetries: MAX_NETWORK_RETRIES,
+    });
+    return this.stripe;
+  }
+
+  private async call<T>(operation: () => Promise<T>): Promise<T> {
+    try {
+      return await operation();
+    } catch (error) {
+      const { errors } = Stripe;
+      if (
+        error instanceof errors.StripeConnectionError ||
+        error instanceof errors.StripeAPIError ||
+        error instanceof errors.StripeRateLimitError ||
+        error instanceof errors.StripeIdempotencyError
+      ) {
+        this.logger.warn(`Stripe temporarily unavailable: ${error.message}`);
+        throw new ServiceUnavailableException(
+          'The payment provider is temporarily unavailable. Please try again.'
+        );
+      }
+      this.logger.error(`Stripe request failed: ${(error as Error).message}`);
+      throw new BadGatewayException('The payment provider rejected the request.');
+    }
+  }
+
+  private toSnapshot(subscription: Stripe.Subscription): StripeSubscriptionSnapshot {
+    const item = subscription.items.data[0];
+    return {
+      id: subscription.id,
+      customerId:
+        typeof subscription.customer === 'string' ? subscription.customer : subscription.customer.id,
+      status: subscription.status as StripeSubscriptionStatus,
+      priceId: item?.price?.id ?? null,
+      metadataUserId: subscription.metadata?.userId ?? null,
+      metadataPlanId: subscription.metadata?.planId ?? null,
+      startDate: new Date(subscription.start_date * 1000),
+      currentPeriodStart: toDate(item?.current_period_start),
+      currentPeriodEnd: toDate(item?.current_period_end),
+      trialEnd: toDate(subscription.trial_end),
+      cancelAtPeriodEnd: subscription.cancel_at_period_end,
+      canceledAt: toDate(subscription.canceled_at),
+      endedAt: toDate(subscription.ended_at),
+    };
+  }
+}
diff --git a/package/billing/stripe/stripe.types.ts b/package/billing/stripe/stripe.types.ts
new file mode 100644
index 0000000..9e0ead7
--- /dev/null
+++ b/package/billing/stripe/stripe.types.ts
@@ -0,0 +1,70 @@
+import { SubscriptionStatus } from '../subscription/subscription.types';
+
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
+export const STRIPE_TO_SUBSCRIPTION_STATUS: Record<StripeSubscriptionStatus, SubscriptionStatus> = {
+  [StripeSubscriptionStatus.Incomplete]: SubscriptionStatus.Inactive,
+  [StripeSubscriptionStatus.IncompleteExpired]: SubscriptionStatus.Expired,
+  [StripeSubscriptionStatus.Trialing]: SubscriptionStatus.Trialing,
+  [StripeSubscriptionStatus.Active]: SubscriptionStatus.Active,
+  [StripeSubscriptionStatus.PastDue]: SubscriptionStatus.PastDue,
+  [StripeSubscriptionStatus.Canceled]: SubscriptionStatus.Cancelled,
+  [StripeSubscriptionStatus.Unpaid]: SubscriptionStatus.Suspended,
+  [StripeSubscriptionStatus.Paused]: SubscriptionStatus.Paused,
+};
+
+/** Provider-agnostic view of a Stripe subscription, so services never touch SDK types. */
+export interface StripeSubscriptionSnapshot {
+  id: string;
+  customerId: string;
+  status: StripeSubscriptionStatus;
+  priceId: string | null;
+  metadataUserId: string | null;
+  metadataPlanId: string | null;
+  startDate: Date;
+  currentPeriodStart: Date | null;
+  currentPeriodEnd: Date | null;
+  trialEnd: Date | null;
+  cancelAtPeriodEnd: boolean;
+  canceledAt: Date | null;
+  endedAt: Date | null;
+}
+
+export interface StripeWebhookEvent {
+  id: string;
+  type: string;
+  createdAt: Date;
+  subscription: StripeSubscriptionSnapshot | null;
+}
+
+export interface CreateTrialSubscriptionInput {
+  customerId: string;
+  priceId: string;
+  planId: string;
+  userId: string;
+  trialDays: number;
+}
+
+export interface CreateCustomerInput {
+  userId: string;
+  email: string;
+  name: string;
+}
diff --git a/package/billing/subscription/__test__/subscription-state-machine.service.spec.ts b/package/billing/subscription/__test__/subscription-state-machine.service.spec.ts
new file mode 100644
index 0000000..4e8fc92
--- /dev/null
+++ b/package/billing/subscription/__test__/subscription-state-machine.service.spec.ts
@@ -0,0 +1,28 @@
+import { BadRequestException } from '@nestjs/common';
+import { Subscription } from '../subscription.entity';
+import { SubscriptionStatus } from '../subscription.types';
+import { SubscriptionStateMachineService } from '../subscription-state-machine.service';
+
+describe('SubscriptionStateMachineService - Paused', () => {
+  const machine = new SubscriptionStateMachineService();
+
+  it.each([
+    [SubscriptionStatus.Trialing, SubscriptionStatus.Paused],
+    [SubscriptionStatus.Paused, SubscriptionStatus.Active],
+    [SubscriptionStatus.Paused, SubscriptionStatus.Cancelled],
+  ])('allows %s -> %s', (from, to) => {
+    const subscription = new Subscription({ status: from });
+    machine.transition(subscription, to);
+    expect(subscription.status).toBe(to);
+  });
+
+  it('does not allow Paused -> Trialing', () => {
+    const subscription = new Subscription({ status: SubscriptionStatus.Paused });
+    expect(() => machine.transition(subscription, SubscriptionStatus.Trialing)).toThrow(BadRequestException);
+  });
+
+  it('does not grant access to paused subscriptions', () => {
+    expect(machine.isAccessGranted(new Subscription({ status: SubscriptionStatus.Paused }))).toBe(false);
+    expect(machine.isAccessGranted(new Subscription({ status: SubscriptionStatus.Trialing }))).toBe(true);
+  });
+});
diff --git a/package/billing/subscription/__test__/subscription-stripe-sync.service.spec.ts b/package/billing/subscription/__test__/subscription-stripe-sync.service.spec.ts
new file mode 100644
index 0000000..c7dedb9
--- /dev/null
+++ b/package/billing/subscription/__test__/subscription-stripe-sync.service.spec.ts
@@ -0,0 +1,131 @@
+import { PlanRepository } from '../../plan/plan.repository';
+import { StripeSubscriptionSnapshot, StripeSubscriptionStatus } from '../../stripe/stripe.types';
+import { Subscription } from '../subscription.entity';
+import { SubscriptionRepository } from '../subscription.repository';
+import { SubscriptionStatus } from '../subscription.types';
+import { SubscriptionStripeSyncService } from '../subscription-stripe-sync.service';
+
+const snapshot = (overrides: Partial<StripeSubscriptionSnapshot> = {}): StripeSubscriptionSnapshot => ({
+  id: 'sub_1',
+  customerId: 'cus_1',
+  status: StripeSubscriptionStatus.Trialing,
+  priceId: 'price_1',
+  metadataUserId: 'user-1',
+  metadataPlanId: 'plan-1',
+  startDate: new Date('2023-01-01'),
+  currentPeriodStart: new Date('2023-01-01'),
+  currentPeriodEnd: new Date('2023-01-15'),
+  trialEnd: new Date('2023-01-15'),
+  cancelAtPeriodEnd: false,
+  canceledAt: null,
+  endedAt: null,
+  ...overrides,
+});
+
+describe('SubscriptionStripeSyncService', () => {
+  let service: SubscriptionStripeSyncService;
+  let subscriptionRepository: jest.Mocked<
+    Pick<SubscriptionRepository, 'findOneByStripeSubscriptionId' | 'save'>
+  >;
+  let planRepository: jest.Mocked<Pick<PlanRepository, 'findOneByStripePriceId'>>;
+
+  beforeEach(() => {
+    subscriptionRepository = {
+      findOneByStripeSubscriptionId: jest.fn().mockResolvedValue(null),
+      save: jest.fn().mockImplementation(async (s) => s),
+    };
+    planRepository = { findOneByStripePriceId: jest.fn().mockResolvedValue({ id: 'plan-from-price' }) };
+    service = new SubscriptionStripeSyncService(
+      subscriptionRepository as unknown as SubscriptionRepository,
+      planRepository as unknown as PlanRepository
+    );
+  });
+
+  it('creates a local subscription from Stripe metadata, resolving the plan by price', async () => {
+    const { subscription, statusChanged } = await service.apply(snapshot());
+
+    expect(subscription).toMatchObject({
+      userId: 'user-1',
+      planId: 'plan-from-price',
+      status: SubscriptionStatus.Trialing,
+      stripeSubscriptionId: 'sub_1',
+      stripeCustomerId: 'cus_1',
+      trialEndsAt: new Date('2023-01-15'),
+      autoRenew: true,
+    });
+    expect(statusChanged).toBeNull();
+    expect(subscriptionRepository.save).toHaveBeenCalledTimes(1);
+  });
+
+  it('falls back to the plan id in metadata when the price is unknown', async () => {
+    planRepository.findOneByStripePriceId.mockResolvedValue(null);
+
+    const { subscription } = await service.apply(snapshot());
+
+    expect(subscription?.planId).toBe('plan-1');
+  });
+
+  it('skips subscriptions without user metadata', async () => {
+    const result = await service.apply(snapshot({ metadataUserId: null }));
+
+    expect(result).toEqual({ subscription: null, statusChanged: null });
+    expect(subscriptionRepository.save).not.toHaveBeenCalled();
+  });
+
+  it.each([
+    [StripeSubscriptionStatus.Paused, SubscriptionStatus.Paused],
+    [StripeSubscriptionStatus.Active, SubscriptionStatus.Active],
+    [StripeSubscriptionStatus.Canceled, SubscriptionStatus.Cancelled],
+    [StripeSubscriptionStatus.PastDue, SubscriptionStatus.PastDue],
+    [StripeSubscriptionStatus.Unpaid, SubscriptionStatus.Suspended],
+    [StripeSubscriptionStatus.IncompleteExpired, SubscriptionStatus.Expired],
+  ])('maps Stripe %s to %s and reports the change', async (stripeStatus, expected) => {
+    const existing = new Subscription({ id: 'local-1', userId: 'user-1', status: SubscriptionStatus.Trialing });
+    subscriptionRepository.findOneByStripeSubscriptionId.mockResolvedValue(existing);
+
+    const { subscription, statusChanged } = await service.apply(snapshot({ status: stripeStatus }));
+
+    expect(subscription?.status).toBe(expected);
+    expect(statusChanged).toMatchObject({
+      subscriptionId: 'local-1',
+      userId: 'user-1',
+      previousStatus: SubscriptionStatus.Trialing,
+      status: expected,
+    });
+  });
+
+  it('does not report a status change when the status is the same', async () => {
+    const existing = new Subscription({ id: 'local-1', userId: 'user-1', status: SubscriptionStatus.Trialing });
+    subscriptionRepository.findOneByStripeSubscriptionId.mockResolvedValue(existing);
+
+    const { statusChanged } = await service.apply(snapshot({ cancelAtPeriodEnd: true }));
+
+    expect(statusChanged).toBeNull();
+    expect(existing.cancelAtPeriodEnd).toBe(true);
+    expect(existing.autoRenew).toBe(false);
+  });
+
+  it('ignores events older than the last applied one', async () => {
+    const existing = new Subscription({
+      id: 'local-1',
+      status: SubscriptionStatus.Paused,
+      lastStripeEventAt: new Date('2023-01-15'),
+    });
+    subscriptionRepository.findOneByStripeSubscriptionId.mockResolvedValue(existing);
+
+    const result = await service.apply(snapshot(), new Date('2023-01-10'));
+
+    expect(result.statusChanged).toBeNull();
+    expect(existing.status).toBe(SubscriptionStatus.Paused);
+    expect(subscriptionRepository.save).not.toHaveBeenCalled();
+  });
+
+  it('records the timestamp of the applied event', async () => {
+    const existing = new Subscription({ id: 'local-1', status: SubscriptionStatus.Trialing });
+    subscriptionRepository.findOneByStripeSubscriptionId.mockResolvedValue(existing);
+
+    await service.apply(snapshot(), new Date('2023-01-10'));
+
+    expect(existing.lastStripeEventAt).toEqual(new Date('2023-01-10'));
+  });
+});
diff --git a/package/billing/subscription/__test__/subscription-trial.service.spec.ts b/package/billing/subscription/__test__/subscription-trial.service.spec.ts
new file mode 100644
index 0000000..466b5c6
--- /dev/null
+++ b/package/billing/subscription/__test__/subscription-trial.service.spec.ts
@@ -0,0 +1,95 @@
+import { ConflictException } from '@nestjs/common';
+import { NotFoundDomainException } from '@tlc/shared-lib/common';
+import { PlanRepository } from '../../plan/plan.repository';
+import { StripeClient } from '../../stripe/stripe.client';
+import { StripeSubscriptionSnapshot } from '../../stripe/stripe.types';
+import { IdentityUserClient } from '../identity-user.client';
+import { Subscription } from '../subscription.entity';
+import { SubscriptionRepository } from '../subscription.repository';
+import { SubscriptionStatus } from '../subscription.types';
+import { SubscriptionStripeSyncService } from '../subscription-stripe-sync.service';
+import { SubscriptionTrialService } from '../subscription-trial.service';
+
+describe('SubscriptionTrialService', () => {
+  const stripeSnapshot = { id: 'sub_1' } as StripeSubscriptionSnapshot;
+  let service: SubscriptionTrialService;
+  let planRepository: { findOneByStripePriceId: jest.Mock };
+  let subscriptionRepository: { findLatestByUserId: jest.Mock };
+  let identityUserClient: { getProfile: jest.Mock };
+  let stripeClient: { createCustomer: jest.Mock; createTrialSubscription: jest.Mock };
+  let stripeSync: { apply: jest.Mock };
+
+  beforeEach(() => {
+    planRepository = { findOneByStripePriceId: jest.fn().mockResolvedValue({ id: 'plan-1' }) };
+    subscriptionRepository = { findLatestByUserId: jest.fn().mockResolvedValue(null) };
+    identityUserClient = {
+      getProfile: jest.fn().mockResolvedValue({ firstName: 'Lia', lastName: 'Costa', email: 'lia@example.com' }),
+    };
+    stripeClient = {
+      createCustomer: jest.fn().mockResolvedValue('cus_1'),
+      createTrialSubscription: jest.fn().mockResolvedValue(stripeSnapshot),
+    };
+    stripeSync = { apply: jest.fn().mockResolvedValue({ subscription: new Subscription({ id: 'local-1' }) }) };
+    service = new SubscriptionTrialService(
+      planRepository as unknown as PlanRepository,
+      subscriptionRepository as unknown as SubscriptionRepository,
+      identityUserClient as unknown as IdentityUserClient,
+      stripeClient as unknown as StripeClient,
+      stripeSync as unknown as SubscriptionStripeSyncService
+    );
+  });
+
+  const input = { userId: 'user-1', accessToken: 'token', priceId: 'price_1' };
+
+  it('defaults the trial to 14 days', async () => {
+    await service.startTrial(input);
+
+    expect(stripeClient.createTrialSubscription).toHaveBeenCalledWith({
+      customerId: 'cus_1',
+      priceId: 'price_1',
+      planId: 'plan-1',
+      userId: 'user-1',
+      trialDays: 14,
+    });
+  });
+
+  it('creates the customer from the identity profile and stores the Stripe subscription', async () => {
+    const subscription = await service.startTrial({ ...input, trialDays: 7 });
+
+    expect(identityUserClient.getProfile).toHaveBeenCalledWith('token');
+    expect(stripeClient.createCustomer).toHaveBeenCalledWith({
+      userId: 'user-1',
+      email: 'lia@example.com',
+      name: 'Lia Costa',
+    });
+    expect(stripeSync.apply).toHaveBeenCalledWith(stripeSnapshot);
+    expect(subscription.id).toBe('local-1');
+  });
+
+  it('throws NotFound when no plan has the price', async () => {
+    planRepository.findOneByStripePriceId.mockResolvedValue(null);
+
+    await expect(service.startTrial(input)).rejects.toBeInstanceOf(NotFoundDomainException);
+    expect(stripeClient.createCustomer).not.toHaveBeenCalled();
+  });
+
+  it('refuses a second trial and describes the existing subscription', async () => {
+    subscriptionRepository.findLatestByUserId.mockResolvedValue(
+      new Subscription({ id: 'old', planId: 'plan-9', status: SubscriptionStatus.Cancelled, trialEndsAt: null })
+    );
+
+    const error = await service.startTrial(input).catch((e) => e);
+
+    expect(error).toBeInstanceOf(ConflictException);
+    expect(error.getResponse().subscription).toMatchObject({ id: 'old', status: SubscriptionStatus.Cancelled });
+    expect(identityUserClient.getProfile).not.toHaveBeenCalled();
+    expect(stripeClient.createCustomer).not.toHaveBeenCalled();
+  });
+
+  it('does not store anything when Stripe fails', async () => {
+    stripeClient.createTrialSubscription.mockRejectedValue(new Error('down'));
+
+    await expect(service.startTrial(input)).rejects.toThrow('down');
+    expect(stripeSync.apply).not.toHaveBeenCalled();
+  });
+});
diff --git a/package/billing/subscription/identity-user.client.ts b/package/billing/subscription/identity-user.client.ts
new file mode 100644
index 0000000..267b867
--- /dev/null
+++ b/package/billing/subscription/identity-user.client.ts
@@ -0,0 +1,53 @@
+import { Injectable, ServiceUnavailableException } from '@nestjs/common';
+import { ConfigService } from '@tlc/shared-module/config';
+import { HttpClient } from '@tlc/shared-module/http-client';
+import { BillingConfig } from '../config';
+
+export interface IdentityUserProfile {
+  id: string;
+  firstName: string;
+  lastName: string;
+  email: string;
+}
+
+interface GetProfileGraphqlResponse {
+  data?: { getProfile?: IdentityUserProfile };
+  errors?: unknown[];
+}
+
+const GET_PROFILE_QUERY = 'query { getProfile { id firstName lastName email } }';
+
+/**
+ * Reads the authenticated user's profile from the Identity module (cross-module call over its
+ * GraphQL API, forwarding the caller's access token). Billing keeps only what it needs.
+ */
+@Injectable()
+export class IdentityUserClient {
+  constructor(
+    private readonly httpClient: HttpClient,
+    private readonly configService: ConfigService<BillingConfig>
+  ) {}
+
+  async getProfile(accessToken: string): Promise<IdentityUserProfile> {
+    const url = `${this.configService.get('billing.identityApi.url')}/graphql`;
+    try {
+      const response = await this.httpClient.post<GetProfileGraphqlResponse>(
+        url,
+        { query: GET_PROFILE_QUERY },
+        {
+          headers: { Authorization: `Bearer ${accessToken}`, 'Content-Type': 'application/json' },
+          timeout: 5000,
+        }
+      );
+      const profile = response.data?.getProfile;
+      if (response.errors?.length || !profile) {
+        throw new Error('Identity returned no profile');
+      }
+      return profile;
+    } catch {
+      throw new ServiceUnavailableException(
+        'Could not load the user profile right now. Please try again.'
+      );
+    }
+  }
+}
diff --git a/package/billing/subscription/subscription-state-machine.service.ts b/package/billing/subscription/subscription-state-machine.service.ts
index f67ffb9..98c0560 100644
--- a/package/billing/subscription/subscription-state-machine.service.ts
+++ b/package/billing/subscription/subscription-state-machine.service.ts
@@ -5,7 +5,8 @@ import { SubscriptionStatus } from './subscription.types';
 @Injectable()
 export class SubscriptionStateMachineService {
   private readonly ALLOWED_TRANSITIONS: Map<SubscriptionStatus, SubscriptionStatus[]> = new Map([
-    [SubscriptionStatus.Trialing, [SubscriptionStatus.Active, SubscriptionStatus.PastDue, SubscriptionStatus.Expired, SubscriptionStatus.Cancelled]],
+    [SubscriptionStatus.Trialing, [SubscriptionStatus.Active, SubscriptionStatus.PastDue, SubscriptionStatus.Expired, SubscriptionStatus.Cancelled, SubscriptionStatus.Paused]],
+    [SubscriptionStatus.Paused, [SubscriptionStatus.Active, SubscriptionStatus.Cancelled]],
     [SubscriptionStatus.Active, [SubscriptionStatus.PastDue, SubscriptionStatus.Cancelled, SubscriptionStatus.Expired]],
     [SubscriptionStatus.PastDue, [SubscriptionStatus.Active, SubscriptionStatus.Suspended, SubscriptionStatus.Cancelled]],
     [SubscriptionStatus.Suspended, [SubscriptionStatus.Active, SubscriptionStatus.Cancelled]],
diff --git a/package/billing/subscription/subscription-stripe-sync.service.ts b/package/billing/subscription/subscription-stripe-sync.service.ts
new file mode 100644
index 0000000..f6f5edd
--- /dev/null
+++ b/package/billing/subscription/subscription-stripe-sync.service.ts
@@ -0,0 +1,110 @@
+import { Injectable, Logger } from '@nestjs/common';
+import { PlanRepository } from '../plan/plan.repository';
+import {
+  STRIPE_TO_SUBSCRIPTION_STATUS,
+  StripeSubscriptionSnapshot,
+} from '../stripe/stripe.types';
+import { Subscription } from './subscription.entity';
+import { SubscriptionRepository } from './subscription.repository';
+import { SubscriptionStatus, SubscriptionStatusChangedEvent } from './subscription.types';
+
+export interface StripeSyncResult {
+  subscription: Subscription | null;
+  statusChanged: SubscriptionStatusChangedEvent | null;
+}
+
+/**
+ * Stripe is the source of truth for the subscription lifecycle: this service copies a Stripe
+ * subscription snapshot onto the local record. It does not open transactions; callers decide.
+ */
+@Injectable()
+export class SubscriptionStripeSyncService {
+  private readonly logger = new Logger(SubscriptionStripeSyncService.name);
+
+  constructor(
+    private readonly subscriptionRepository: SubscriptionRepository,
+    private readonly planRepository: PlanRepository
+  ) {}
+
+  /**
+   * Creates or updates the local subscription mirroring `snapshot`.
+   * When `eventAt` is given (webhooks), events older than the last applied one are ignored.
+   * Subscriptions Fakeflix did not create (no user metadata) are skipped.
+   */
+  async apply(snapshot: StripeSubscriptionSnapshot, eventAt?: Date): Promise<StripeSyncResult> {
+    const existing = await this.subscriptionRepository.findOneByStripeSubscriptionId(snapshot.id);
+    if (existing) {
+      return this.applyToExisting(existing, snapshot, eventAt);
+    }
+
+    const created = await this.buildFromSnapshot(snapshot);
+    if (!created) {
+      this.logger.warn(`Ignoring Stripe subscription ${snapshot.id}: not created by Fakeflix`);
+      return { subscription: null, statusChanged: null };
+    }
+    this.copyStripeState(created, snapshot, eventAt);
+    await this.subscriptionRepository.save(created);
+    return { subscription: created, statusChanged: null };
+  }
+
+  async applyToExisting(
+    subscription: Subscription,
+    snapshot: StripeSubscriptionSnapshot,
+    eventAt?: Date
+  ): Promise<StripeSyncResult> {
+    if (eventAt && subscription.lastStripeEventAt && eventAt < subscription.lastStripeEventAt) {
+      return { subscription, statusChanged: null };
+    }
+
+    const previousStatus = subscription.status;
+    this.copyStripeState(subscription, snapshot, eventAt);
+    await this.subscriptionRepository.save(subscription);
+
+    const statusChanged =
+      previousStatus !== subscription.status
+        ? {
+            subscriptionId: subscription.id,
+            userId: subscription.userId,
+            previousStatus,
+            status: subscription.status,
+            occurredAt: new Date(),
+          }
+        : null;
+    return { subscription, statusChanged };
+  }
+
+  private async buildFromSnapshot(snapshot: StripeSubscriptionSnapshot): Promise<Subscription | null> {
+    if (!snapshot.metadataUserId) return null;
+    const plan = snapshot.priceId
+      ? await this.planRepository.findOneByStripePriceId(snapshot.priceId)
+      : null;
+    const planId = plan?.id ?? snapshot.metadataPlanId;
+    if (!planId) return null;
+    return new Subscription({
+      userId: snapshot.metadataUserId,
+      planId,
+      stripeSubscriptionId: snapshot.id,
+      status: SubscriptionStatus.Inactive,
+    });
+  }
+
+  private copyStripeState(
+    subscription: Subscription,
+    snapshot: StripeSubscriptionSnapshot,
+    eventAt?: Date
+  ): void {
+    subscription.status = STRIPE_TO_SUBSCRIPTION_STATUS[snapshot.status];
+    subscription.stripeCustomerId = snapshot.customerId;
+    subscription.startDate = snapshot.startDate;
+    subscription.currentPeriodStart = snapshot.currentPeriodStart ?? subscription.currentPeriodStart;
+    subscription.currentPeriodEnd = snapshot.currentPeriodEnd;
+    subscription.trialEndsAt = snapshot.trialEnd;
+    subscription.cancelAtPeriodEnd = snapshot.cancelAtPeriodEnd;
+    subscription.autoRenew = !snapshot.cancelAtPeriodEnd;
+    subscription.canceledAt = snapshot.canceledAt;
+    subscription.endDate = snapshot.endedAt;
+    if (eventAt) {
+      subscription.lastStripeEventAt = eventAt;
+    }
+  }
+}
diff --git a/package/billing/subscription/subscription-trial.service.ts b/package/billing/subscription/subscription-trial.service.ts
new file mode 100644
index 0000000..4303aa7
--- /dev/null
+++ b/package/billing/subscription/subscription-trial.service.ts
@@ -0,0 +1,77 @@
+import { ConflictException, Injectable } from '@nestjs/common';
+import { NotFoundDomainException } from '@tlc/shared-lib/common';
+import { PlanRepository } from '../plan/plan.repository';
+import { StripeClient } from '../stripe/stripe.client';
+import { IdentityUserClient } from './identity-user.client';
+import { SubscriptionStripeSyncService } from './subscription-stripe-sync.service';
+import { Subscription } from './subscription.entity';
+import { SubscriptionRepository } from './subscription.repository';
+import { DEFAULT_TRIAL_DAYS } from './subscription.types';
+
+export interface StartTrialInput {
+  userId: string;
+  accessToken: string;
+  priceId: string;
+  trialDays?: number;
+}
+
+@Injectable()
+export class SubscriptionTrialService {
+  constructor(
+    private readonly planRepository: PlanRepository,
+    private readonly subscriptionRepository: SubscriptionRepository,
+    private readonly identityUserClient: IdentityUserClient,
+    private readonly stripeClient: StripeClient,
+    private readonly stripeSync: SubscriptionStripeSyncService
+  ) {}
+
+  /**
+   * Starts a card-less trial. Safe to retry: the Stripe calls use idempotency keys and nothing is
+   * stored locally until Stripe has accepted the subscription (webhooks reconcile the rest).
+   * One trial per user (anti-abuse): any previous subscription blocks a new trial.
+   */
+  async startTrial({
+    userId,
+    accessToken,
+    priceId,
+    trialDays = DEFAULT_TRIAL_DAYS,
+  }: StartTrialInput): Promise<Subscription> {
+    const plan = await this.planRepository.findOneByStripePriceId(priceId);
+    if (!plan) {
+      throw new NotFoundDomainException(`Plan with price ${priceId} not found`);
+    }
+
+    const existing = await this.subscriptionRepository.findLatestByUserId(userId);
+    if (existing) {
+      throw new ConflictException({
+        message: 'User already has a subscription or has already used the free trial',
+        subscription: {
+          id: existing.id,
+          planId: existing.planId,
+          status: existing.status,
+          trialEndsAt: existing.trialEndsAt,
+        },
+      });
+    }
+
+    const profile = await this.identityUserClient.getProfile(accessToken);
+    const customerId = await this.stripeClient.createCustomer({
+      userId,
+      email: profile.email,
+      name: `${profile.firstName} ${profile.lastName}`.trim(),
+    });
+    const stripeSubscription = await this.stripeClient.createTrialSubscription({
+      customerId,
+      priceId,
+      planId: plan.id,
+      userId,
+      trialDays,
+    });
+
+    const { subscription } = await this.stripeSync.apply(stripeSubscription);
+    if (!subscription) {
+      throw new Error(`Stripe subscription ${stripeSubscription.id} could not be stored`);
+    }
+    return subscription;
+  }
+}
diff --git a/package/billing/subscription/subscription.controller.ts b/package/billing/subscription/subscription.controller.ts
index d744a7d..9c47b86 100644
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
@@ -16,14 +16,22 @@ import { NotFoundDomainException } from '@tlc/shared-lib/common';
 import { AuthGuard } from '@tlc/shared-module/auth';
 import { ClsService } from 'nestjs-cls';
 import { plainToInstance } from 'class-transformer';
+import { Subscription } from './subscription.entity';
 import { SubscriptionService } from './subscription.service';
-import { CreateSubscriptionRequestDto, SubscriptionResponseDto } from './subscription.dto';
+import {
+  CreateSubscriptionRequestDto,
+  CurrentSubscriptionResponseDto,
+  StartTrialRequestDto,
+  SubscriptionResponseDto,
+} from './subscription.dto';
+import { SubscriptionTrialService } from './subscription-trial.service';
 import { UserSubscriptionActiveResponseDto } from './user-subscription-active.dto';
 
 @Controller('subscription')
 export class SubscriptionController {
   constructor(
     private readonly subscriptionService: SubscriptionService,
+    private readonly subscriptionTrialService: SubscriptionTrialService,
     private readonly clsService: ClsService
   ) {}
 
@@ -53,6 +61,37 @@ export class SubscriptionController {
     }
   }
 
+  @Post('trial')
+  @UseGuards(AuthGuard)
+  async startTrial(@Body() request: StartTrialRequestDto): Promise<SubscriptionResponseDto> {
+    try {
+      const subscription = await this.subscriptionTrialService.startTrial({
+        userId: this.clsService.get('userId'),
+        accessToken: this.clsService.get('accessToken'),
+        priceId: request.priceId,
+        trialDays: request.trialDays,
+      });
+      return this.toResponse(subscription);
+    } catch (error) {
+      if (error instanceof NotFoundDomainException) {
+        throw new NotFoundException(error.message);
+      }
+      throw error;
+    }
+  }
+
+  @Get('me')
+  @UseGuards(AuthGuard)
+  async getMySubscription(): Promise<CurrentSubscriptionResponseDto> {
+    const subscription = await this.subscriptionService.getCurrentSubscriptionByUserId(
+      this.clsService.get('userId')
+    );
+    return {
+      hasSubscription: subscription !== null,
+      subscription: subscription ? this.toResponse(subscription) : null,
+    };
+  }
+
   @Get('/user/:userId')
   async getSubscriptionByUserId(userId: string): Promise<SubscriptionResponseDto> {
     const subscription = await this.subscriptionService.getSubscriptionByUserId(userId);
@@ -94,7 +133,7 @@ export class SubscriptionController {
       if (error instanceof NotFoundDomainException) {
         throw new NotFoundException(error.message);
       }
-      if (error instanceof BadRequestException) {
+      if (error instanceof HttpException) {
         throw error;
       }
       throw new InternalServerErrorException();
@@ -120,7 +159,7 @@ export class SubscriptionController {
       if (error instanceof NotFoundDomainException) {
         throw new NotFoundException(error.message);
       }
-      if (error instanceof BadRequestException) {
+      if (error instanceof HttpException) {
         throw error;
       }
       throw new InternalServerErrorException();
@@ -146,10 +185,16 @@ export class SubscriptionController {
       if (error instanceof NotFoundDomainException) {
         throw new NotFoundException(error.message);
       }
-      if (error instanceof BadRequestException) {
+      if (error instanceof HttpException) {
         throw error;
       }
       throw new InternalServerErrorException();
     }
   }
+
+  private toResponse(subscription: Subscription): SubscriptionResponseDto {
+    return plainToInstance(SubscriptionResponseDto, subscription, {
+      excludeExtraneousValues: true,
+    });
+  }
 }
diff --git a/package/billing/subscription/subscription.dto.ts b/package/billing/subscription/subscription.dto.ts
index 71ca91c..7174c7b 100644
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
@@ -16,6 +20,18 @@ export class CreateSubscriptionRequestDto {
   readonly planId: string;
 }
 
+export class StartTrialRequestDto {
+  @IsString()
+  @IsNotEmpty()
+  readonly priceId: string;
+
+  @IsInt()
+  @Min(MIN_TRIAL_DAYS)
+  @Max(MAX_TRIAL_DAYS)
+  @IsOptional()
+  readonly trialDays?: number;
+}
+
 export class SubscriptionResponseDto extends DefaultResponseDto {
   @IsUUID(4)
   @Expose()
@@ -51,6 +67,15 @@ export class SubscriptionResponseDto extends DefaultResponseDto {
   @Expose()
   @IsOptional()
   readonly trialEndsAt: Date | null;
+
+  @IsBoolean()
+  @Expose()
+  readonly cancelAtPeriodEnd: boolean;
+}
+
+export class CurrentSubscriptionResponseDto {
+  readonly hasSubscription: boolean;
+  readonly subscription: SubscriptionResponseDto | null;
 }
 
 export class AddOnResponseDto {
diff --git a/package/billing/subscription/subscription.entity.ts b/package/billing/subscription/subscription.entity.ts
index 759fb75..b047245 100644
--- a/package/billing/subscription/subscription.entity.ts
+++ b/package/billing/subscription/subscription.entity.ts
@@ -1,5 +1,5 @@
 import { DefaultEntity } from '@tlc/shared-module/typeorm';
-import { Column, Entity, JoinColumn, ManyToOne, OneToMany } from 'typeorm';
+import { Column, Entity, Index, JoinColumn, ManyToOne, OneToMany } from 'typeorm';
 import { SubscriptionStatus } from './subscription.types';
 import { BillingAddress, JsonMetadata } from '../shared/billing.types';
 import { Plan } from '../plan/plan.entity';
@@ -49,6 +49,16 @@ export class Subscription extends DefaultEntity<Subscription> {
   @Column({ type: 'timestamp', nullable: true })
   trialEndsAt: Date | null;
 
+  @Index({ unique: true })
+  @Column({ type: 'varchar', nullable: true })
+  stripeSubscriptionId: string | null;
+
+  @Column({ type: 'varchar', nullable: true })
+  stripeCustomerId: string | null;
+
+  @Column({ type: 'timestamp', nullable: true })
+  lastStripeEventAt: Date | null;
+
   @Column({ type: 'json', nullable: true })
   billingAddress: BillingAddress | null;
 
diff --git a/package/billing/subscription/subscription.repository.ts b/package/billing/subscription/subscription.repository.ts
index 3dc0dd2..cd2dc8f 100644
--- a/package/billing/subscription/subscription.repository.ts
+++ b/package/billing/subscription/subscription.repository.ts
@@ -22,6 +22,18 @@ export class SubscriptionRepository extends DefaultTypeOrmRepository<Subscriptio
     });
   }
 
+  async findLatestByUserId(userId: string): Promise<Subscription | null> {
+    return this.findOne({ where: { userId }, order: { createdAt: 'DESC' } });
+  }
+
+  async findOneByIdAndUserId(subscriptionId: string, userId: string): Promise<Subscription | null> {
+    return this.findOne({ where: { id: subscriptionId, userId } });
+  }
+
+  async findOneByStripeSubscriptionId(stripeSubscriptionId: string): Promise<Subscription | null> {
+    return this.findOne({ where: { stripeSubscriptionId } });
+  }
+
   async findActiveByUserIdWithDetails(userId: string): Promise<Subscription | null> {
     return this.findOne({
       where: { userId, status: SubscriptionStatus.Active },
diff --git a/package/billing/subscription/subscription.service.ts b/package/billing/subscription/subscription.service.ts
index 72aebe7..9e5e4ee 100644
--- a/package/billing/subscription/subscription.service.ts
+++ b/package/billing/subscription/subscription.service.ts
@@ -7,8 +7,10 @@ import { SubscriptionStatus } from './subscription.types';
 import { NotFoundDomainException } from '@tlc/shared-lib/common';
 import { ClsService } from 'nestjs-cls';
 import { PlanRepository } from '../plan/plan.repository';
+import { StripeClient } from '../stripe/stripe.client';
 import { SubscriptionRepository } from './subscription.repository';
 import { SubscriptionStateMachineService } from './subscription-state-machine.service';
+import { SubscriptionStripeSyncService } from './subscription-stripe-sync.service';
 
 @Injectable()
 export class SubscriptionService {
@@ -16,7 +18,9 @@ export class SubscriptionService {
     private readonly planRepository: PlanRepository,
     private readonly subscriptionRepository: SubscriptionRepository,
     private readonly clsService: ClsService,
-    private readonly subscriptionStateMachine: SubscriptionStateMachineService
+    private readonly subscriptionStateMachine: SubscriptionStateMachineService,
+    private readonly stripeClient: StripeClient,
+    private readonly stripeSync: SubscriptionStripeSyncService
   ) {}
 
   @Transactional({ connectionName: 'billing' })
@@ -45,6 +49,10 @@ export class SubscriptionService {
     return this.subscriptionRepository.findOneByUserId(userId);
   }
 
+  async getCurrentSubscriptionByUserId(userId: string): Promise<Subscription | null> {
+    return this.subscriptionRepository.findLatestByUserId(userId);
+  }
+
   async isUserSubscriptionActive(userId: string): Promise<boolean> {
     const subscription = await this.subscriptionRepository.findOneByUserId(userId);
     if (!subscription) return false;
@@ -61,6 +69,10 @@ export class SubscriptionService {
       throw new NotFoundDomainException(`Subscription with id ${subscriptionId} not found`);
     }
 
+    if (subscription.stripeSubscriptionId) {
+      throw new BadRequestException('Trial expiry of Stripe subscriptions is driven by Stripe webhooks');
+    }
+
     if (subscription.status !== SubscriptionStatus.Trialing) {
       throw new BadRequestException(
         `Cannot process trial expiry for subscription with status "${subscription.status}"`
@@ -79,16 +91,25 @@ export class SubscriptionService {
 
   @Transactional({ connectionName: 'billing' })
   async cancelSubscription(subscriptionId: string, userId: string): Promise<Subscription> {
-    const subscription = await this.subscriptionRepository.findOne({
-      where: { id: subscriptionId, userId },
-    });
+    const subscription = await this.subscriptionRepository.findOneByIdAndUserId(
+      subscriptionId,
+      userId
+    );
 
     if (!subscription) {
       throw new NotFoundDomainException(`Subscription with id ${subscriptionId} not found`);
     }
 
-    const now = new Date();
     this.subscriptionStateMachine.transition(subscription, SubscriptionStatus.Cancelled);
+    if (subscription.stripeSubscriptionId) {
+      const snapshot = await this.stripeClient.cancelSubscription(
+        subscription.stripeSubscriptionId
+      );
+      await this.stripeSync.applyToExisting(subscription, snapshot);
+      return subscription;
+    }
+
+    const now = new Date();
     subscription.canceledAt = now;
     subscription.endDate = now;
     await this.subscriptionRepository.save(subscription);
@@ -97,9 +118,10 @@ export class SubscriptionService {
 
   @Transactional({ connectionName: 'billing' })
   async scheduleCancel(subscriptionId: string, userId: string): Promise<Subscription> {
-    const subscription = await this.subscriptionRepository.findOne({
-      where: { id: subscriptionId, userId },
-    });
+    const subscription = await this.subscriptionRepository.findOneByIdAndUserId(
+      subscriptionId,
+      userId
+    );
 
     if (!subscription) {
       throw new NotFoundDomainException(`Subscription with id ${subscriptionId} not found`);
@@ -116,6 +138,14 @@ export class SubscriptionService {
       );
     }
 
+    if (subscription.stripeSubscriptionId) {
+      const snapshot = await this.stripeClient.cancelSubscriptionAtPeriodEnd(
+        subscription.stripeSubscriptionId
+      );
+      await this.stripeSync.applyToExisting(subscription, snapshot);
+      return subscription;
+    }
+
     subscription.cancelAtPeriodEnd = true;
     await this.subscriptionRepository.save(subscription);
     return subscription;
diff --git a/package/billing/subscription/subscription.types.ts b/package/billing/subscription/subscription.types.ts
index 94eba0d..a116fbf 100644
--- a/package/billing/subscription/subscription.types.ts
+++ b/package/billing/subscription/subscription.types.ts
@@ -2,6 +2,7 @@ export enum SubscriptionStatus {
   Active = 'Active',
   Inactive = 'Inactive',
   Trialing = 'Trialing',
+  Paused = 'Paused',
   PastDue = 'PastDue',
   Suspended = 'Suspended',
   Cancelled = 'Cancelled',
@@ -25,3 +26,26 @@ export interface ProrationResult {
   rate: number;
   breakdown: ProrationLineItem[];
 }
+
+export const DEFAULT_TRIAL_DAYS = 14;
+export const MIN_TRIAL_DAYS = 1;
+export const MAX_TRIAL_DAYS = 30;
+
+export enum BillingEvent {
+  SubscriptionStatusChanged = 'billing.subscription.status-changed',
+  TrialEnding = 'billing.subscription.trial-ending',
+}
+
+export interface SubscriptionStatusChangedEvent {
+  subscriptionId: string;
+  userId: string;
+  previousStatus: SubscriptionStatus;
+  status: SubscriptionStatus;
+  occurredAt: Date;
+}
+
+export interface TrialEndingEvent {
+  subscriptionId: string;
+  userId: string;
+  trialEndsAt: Date;
+}
diff --git a/package/shared/lib/test/tables.enum.ts b/package/shared/lib/test/tables.enum.ts
index bf57ff0..4991658 100644
--- a/package/shared/lib/test/tables.enum.ts
+++ b/package/shared/lib/test/tables.enum.ts
@@ -24,6 +24,7 @@ export enum Tables {
   DunningAttempt = 'BillingDunningAttempt',
   TaxCalculationSummary = 'BillingTaxCalculationSummary',
   TaxCalculationError = 'BillingTaxCalculationError',
+  StripeEvent = 'BillingStripeEvent',
   AnalyticsViewEvent = 'AnalyticsViewEvent',
   AnalyticsHeartbeat = 'AnalyticsHeartbeat',
   AnalyticsUserWatchHistory = 'AnalyticsUserWatchHistory',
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
index 17d9c1b..d107935 100644
--- a/package/shared/module/auth/auth.guard.ts
+++ b/package/shared/module/auth/auth.guard.ts
@@ -32,6 +32,7 @@ export class AuthGuard implements CanActivate {
         secret: jwtConstants.secret,
       });
       this.clsService.set('userId', payload.sub);
+      this.clsService.set('accessToken', token);
       this.clsService.set('userRole', payload.role ?? null);
     } catch {
       throw new UnauthorizedException();
diff --git a/package/shared/module/http-client/http.client.ts b/package/shared/module/http-client/http.client.ts
index 43193eb..ef92774 100644
--- a/package/shared/module/http-client/http.client.ts
+++ b/package/shared/module/http-client/http.client.ts
@@ -21,4 +21,19 @@ export class HttpClient {
     );
     return data;
   }
+
+  async post<T extends Record<string, any>>(
+    url: string,
+    body: unknown,
+    options: Record<string, any>
+  ): Promise<T> {
+    const { data } = await firstValueFrom(
+      this.httpService.post<T>(url, body, options).pipe(
+        catchError((error: AxiosError) => {
+          throw new HttpClientException(`Error posting data to ${url}: ${error}`);
+        })
+      )
+    );
+    return data;
+  }
 }
diff --git a/yarn.lock b/yarn.lock
index 2a75597..3a5f9d6 100644
--- a/yarn.lock
+++ b/yarn.lock
@@ -13981,6 +13981,11 @@ strip-json-comments@^3.1.1:
   resolved "https://registry.yarnpkg.com/strip-json-comments/-/strip-json-comments-3.1.1.tgz#31f1281b3832630434831c310c01cccda8cbe006"
   integrity sha512-6fPc+R4ihwqP6N/aIv2f1gMH8lOVtWQHoqC4yK6oSDVVocumAsfCqjkXnqiYMhmMwS/mEHLp7Vehlt3ql6lEig==
 
+stripe@^23.2.0:
+  version "23.2.0"
+  resolved "https://registry.yarnpkg.com/stripe/-/stripe-23.2.0.tgz#886c3833d9287940dd7ddb0b2e5c84426c9455e9"
+  integrity sha512-0W0J4yA9qFO2rnF61v8Y62OiO2SmAR+Cv04VJaFUMpCxiq8lG5bxEYbeSMSpMDR9ofFZGd+Z/iUIgSFbOolmUw==
+
 strnum@^1.0.5:
   version "1.0.5"
   resolved "https://registry.yarnpkg.com/strnum/-/strnum-1.0.5.tgz#5c4e829fe15ad4ff0d20c3db5ac97b73c9b072db"

```

Node 22 and Yarn 1 are installed and the dependencies are already in place. PostgreSQL 15 and Redis 7 are already running on localhost in this machine with the settings the `.env.local` files expect; do not use Docker. The database starts empty in every session, so run `yarn db:migrate:all` before the e2e tests. The commands are `yarn lint:all`, `yarn test:unit:all` and `yarn test:e2e:all` (one project: `npx nx test:unit billing`). No real Stripe account or key exists here: tests mock Stripe's HTTP API with nock, the way the existing e2e tests mock external APIs. Nobody is available to answer questions.

Review this change.