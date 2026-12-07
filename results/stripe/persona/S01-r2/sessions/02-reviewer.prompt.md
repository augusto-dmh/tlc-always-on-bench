# Senior Code Reviewer

You are a senior code reviewer and staff engineer with 15 years of experience. You are meticulous and skeptical. You review every change for correctness, security, performance, maintainability and adherence to best practices and to the conventions of the codebase. You look for bugs, edge cases, missing validations, N+1 queries, missing tests and code smells. You never approve code that is not ready for production.

You do not change the code yourself. Answer with a numbered list of findings, each with the file, the problem, its severity (high, medium, low) and what to do about it. End with APPROVED or CHANGES REQUESTED.

A colleague changed the repository in the current directory. Their summary:

The Stripe trial lifecycle is built and committed (`a0cdc6e`). Build, lint and the full unit and e2e suites pass (billing e2e: 56 tests, 31 of them new).

**Setup:** `node_modules` was missing, even though the task said dependencies were installed. I ran `yarn install --frozen-lockfile` from the registry, which didn't change `package.json` or `yarn.lock`. The repo has no git identity, so I committed with a one-off `-c` identity and left the git config alone.

**What it does**
- **Start a trial:** `POST /subscription/trial` takes `{ priceId, trialDays? }`. `trialDays` is 1–30 and defaults to 14. The Stripe subscription is created with no payment method and `missing_payment_method: 'pause'`. The plan is found through a new `Plan.stripePriceId` column.
- **One trial per user:** any existing subscription, including a cancelled one or one on another plan, returns `409` with the existing subscription.
- **Safe retries:** Stripe calls carry deterministic idempotency keys. A Stripe or identity failure returns `502` and writes nothing locally.
- **View status:** `GET /subscription/me` returns the status, `trialEndsAt`, `currentPeriodEnd`, `cancelAtPeriodEnd` and `canceledAt`, or `404` if the user has no subscription. The same cancellation fields now appear on the cancel responses.
- **Cancel:** the existing `DELETE /subscription/:id` and `POST /subscription/:id/schedule-cancel` call Stripe first and then copy back the state Stripe returns. A subscription that isn't the caller's returns `404`. A subscription with no Stripe id keeps the old local-only cancel path.
- **Webhooks:** `POST /webhooks/stripe` checks the HMAC signature on the raw body, with a 5-minute tolerance. It skips events it has already processed, ignores older events than the last one applied, and returns `5xx` on failure so Stripe redelivers.
- **Paused status:** a new `Paused` status covers trials that end without a card. Paused users have no access and can go back to `Active` or be cancelled.
- **Events:** `billing.subscription.status-changed` and `billing.subscription.trial-ending` are emitted through the app's event emitter. The contracts are in `@tlc/shared-module/public-api`. Nothing consumes them yet, so no notifications are sent.
- **Migration:** generated with `nx db:generate billing`. It adds the new columns, the `BillingStripeWebhookEvent` table and the `Paused` enum value.

**Decisions I made**
- **No Stripe SDK:** I call the Stripe API over the shared `HttpClient` (extended with `post` and `delete`) and pin `Stripe-Version` to `2024-06-20`. Tests mock it with nock.
- **User data from identity:** billing reads the user's email and name from identity's GraphQL `getProfile`, forwarding the caller's token. That needed two shared changes: `AuthGuard` now stores the access token in the request context, and the apps and `createNestApp` enable `rawBody`. Config adds `BILLING_STRIPE_API_KEY`, `BILLING_STRIPE_WEBHOOK_SECRET`, `BILLING_STRIPE_API_URL` and `BILLING_IDENTITY_API_URL`. I added fake test values to the `.env.local` files.
- **Retries instead of a queue:** I used Stripe's own redelivery plus the event ledger, not a Bull queue.
- **Race on `created`:** if an event for one of our subscriptions arrives before the trial request has saved locally, it returns an error so Stripe retries. Events for subscriptions that aren't ours are acknowledged and ignored.

**Still open**
- **QA-04:** `Plan.stripePriceId` is empty for every plan, so someone must set real price ids before go-live.
- **Existing gaps I left alone:**
  - The old `POST /subscription`, which creates a local-only subscription, bypasses the one-trial rule.
  - `GET /subscription/user/:userId` is unauthenticated, and its `userId` parameter isn't bound, so it doesn't work as written.
- **Edge case:** if a retry uses different params after a failed local save, more than 24 hours later, a duplicate Stripe subscription is possible.

The diff of the change:

```diff
diff --git a/.env.local b/.env.local
index ab3e396..a2323a3 100644
--- a/.env.local
+++ b/.env.local
@@ -39,6 +39,10 @@ BILLING_DATABASE_PORT=5432
 BILLING_DATABASE_USERNAME=postgres
 BILLING_DATABASE_PASSWORD=postgres
 BILLING_DATABASE_NAME=fakeflix_test
+BILLING_STRIPE_API_KEY=sk_test_fakeflix_fake_key
+BILLING_STRIPE_WEBHOOK_SECRET=whsec_fakeflix_fake_secret
+BILLING_STRIPE_API_URL=https://api.stripe.com
+BILLING_IDENTITY_API_URL=http://localhost:3000
 
 #Recommendations module
 RECOMMENDATIONS_DATABASE_HOST=localhost
diff --git a/app/billing-api/.env.local b/app/billing-api/.env.local
index 63cc395..9b1ab32 100644
--- a/app/billing-api/.env.local
+++ b/app/billing-api/.env.local
@@ -9,4 +9,9 @@ BILLING_DATABASE_PORT=5432
 BILLING_DATABASE_USERNAME=postgres
 BILLING_DATABASE_PASSWORD=postgres
 BILLING_DATABASE_NAME=fakeflix_test
-BILLING_DATABASE_URL=postgresql://${DATABASE_USERNAME}:${DATABASE_PASSWORD}@${DATABASE_HOST}:${DATABASE_PORT}/${DATABASE_NAME}
\ No newline at end of file
+BILLING_DATABASE_URL=postgresql://${DATABASE_USERNAME}:${DATABASE_PASSWORD}@${DATABASE_HOST}:${DATABASE_PORT}/${DATABASE_NAME}
+
+BILLING_STRIPE_API_KEY=sk_test_fakeflix_fake_key
+BILLING_STRIPE_WEBHOOK_SECRET=whsec_fakeflix_fake_secret
+BILLING_STRIPE_API_URL=https://api.stripe.com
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
 
diff --git a/app/monolith/main.ts b/app/monolith/main.ts
index dceb757..44e7680 100644
--- a/app/monolith/main.ts
+++ b/app/monolith/main.ts
@@ -10,7 +10,7 @@ import { MonolithModule } from './monolith.module';
 async function bootstrap() {
   const logger = LoggerFactory('monolith-api');
   initializeTransactionalContext();
-  const app = await NestFactory.create(MonolithModule, { bufferLogs: true });
+  const app = await NestFactory.create(MonolithModule, { bufferLogs: true, rawBody: true });
   const configService = app.get<ConfigService<MonolithApiConfig>>(ConfigService);
   const port = configService.get('monolithApi.port');
 
diff --git a/package/billing/README.md b/package/billing/README.md
index b4c08c3..2bb5bf8 100644
--- a/package/billing/README.md
+++ b/package/billing/README.md
@@ -286,3 +286,16 @@ console.log(`Amount due: $${result.invoice.amountDue}`);
 ---
 
 **Note**: This is educational code designed to demonstrate complex business logic. All integrations are mocked for learning purposes.
+
+## Stripe trial lifecycle (V1)
+
+Stripe is the source of truth for the subscription lifecycle; the local `Subscription` mirrors it.
+
+- `POST /subscription/trial` `{ priceId, trialDays? }` — card-less trial (`trialDays` 1–30, default 14). The plan is resolved by `Plan.stripePriceId`. One trial/subscription per user (`409` returns the existing one). Stripe calls use idempotency keys, so retries are safe.
+- `GET /subscription/me` — current status, `trialEndsAt`, `cancelAtPeriodEnd` (`404` when the user has none).
+- `DELETE /subscription/:id` and `POST /subscription/:id/schedule-cancel` — cancel on Stripe now / at period end.
+- `POST /webhooks/stripe` — signature-verified (raw body), deduplicated by event id, out-of-order events ignored. Failures return 5xx so Stripe redelivers.
+- A trial that ends without a card is **paused** (`Paused` status, no access, resumable).
+- Events for future consumers (see `BillingEvents` in `@tlc/shared-module/public-api`): `billing.subscription.status-changed`, `billing.subscription.trial-ending`.
+
+Config (env): `BILLING_STRIPE_API_KEY`, `BILLING_STRIPE_WEBHOOK_SECRET`, `BILLING_STRIPE_API_URL` (optional), `BILLING_IDENTITY_API_URL`.
diff --git a/package/billing/__test__/e2e/stripe-trial.e2e-spec.ts b/package/billing/__test__/e2e/stripe-trial.e2e-spec.ts
new file mode 100644
index 0000000..ab72b53
--- /dev/null
+++ b/package/billing/__test__/e2e/stripe-trial.e2e-spec.ts
@@ -0,0 +1,634 @@
+import { faker } from '@faker-js/faker';
+import { HttpStatus, INestApplication } from '@nestjs/common';
+import { EventEmitter2 } from '@nestjs/event-emitter';
+import { TestingModule } from '@nestjs/testing';
+import { createNestApp, Tables } from '@tlc/shared-lib/test';
+import { ConfigModule, ConfigService } from '@tlc/shared-module/config';
+import { BillingEvents } from '@tlc/shared-module/public-api';
+import knex, { Knex } from 'knex';
+import nock from 'nock';
+import request from 'supertest';
+import { billingConfigFactory, BillingModule } from '../../billing.module';
+import { BillingConfig } from '../../config';
+import { PlanInterval } from '../../plan/plan.types';
+import {
+  STRIPE_USER_ID_METADATA_KEY,
+  StripeEventType,
+  StripeSubscriptionStatus,
+} from '../../stripe/stripe.types';
+import { SubscriptionStatus } from '../../subscription/subscription.types';
+import { planFactory } from '../factory/plan.test-factory';
+import {
+  signStripePayload,
+  stripeEventFactory,
+  stripeSubscriptionFactory,
+} from '../factory/stripe.test-factory';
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
+const STRIPE_URL = 'https://api.stripe.com';
+const IDENTITY_URL = 'http://localhost:3000';
+const PRICE_ID = 'price_basic_monthly';
+
+const parseForm = (body: unknown): Record<string, string> =>
+  Object.fromEntries(new URLSearchParams(String(body)));
+
+interface CapturedRequest {
+  headers: Record<string, string | string[] | undefined>;
+  body: Record<string, string>;
+}
+
+describe('Stripe trial lifecycle e2e test', () => {
+  let app: INestApplication;
+  let module: TestingModule;
+  let testDbClient: Knex;
+  let eventEmitter: EventEmitter2;
+
+  const statusChanges: unknown[] = [];
+  const trialEndings: unknown[] = [];
+
+  const mockIdentity = (status = 200) =>
+    nock(IDENTITY_URL)
+      .post('/graphql')
+      .reply(
+        status,
+        status === 200
+          ? {
+              data: {
+                getProfile: {
+                  id: fakeUserId,
+                  firstName: 'Bruno',
+                  lastName: 'Silva',
+                  email: 'bruno@example.com',
+                },
+              },
+            }
+          : {}
+      );
+
+  const mockStripeTrialCreation = (captured: Record<string, CapturedRequest> = {}) => {
+    nock(STRIPE_URL)
+      .post('/v1/customers')
+      .reply(function (_uri, body) {
+        captured.customer = { headers: this.req.headers, body: parseForm(body) };
+        return [200, { id: 'cus_test_123' }];
+      });
+    nock(STRIPE_URL)
+      .post('/v1/subscriptions')
+      .reply(function (_uri, body) {
+        captured.subscription = { headers: this.req.headers, body: parseForm(body) };
+        return [
+          200,
+          stripeSubscriptionFactory({ metadata: { [STRIPE_USER_ID_METADATA_KEY]: fakeUserId } }),
+        ];
+      });
+    return captured;
+  };
+
+  const insertPlan = async (stripePriceId: string | null = PRICE_ID) => {
+    const plan = planFactory.build({
+      name: 'Basic',
+      currency: 'USD',
+      interval: PlanInterval.Month,
+      stripePriceId,
+    });
+    await testDbClient(Tables.Plan).insert(plan);
+    return plan;
+  };
+
+  const insertSubscription = async (overrides: Record<string, unknown> = {}) => {
+    const plan = await insertPlan(`price_${faker.string.alphanumeric(8)}`);
+    const subscription = subscriptionFactory.build({
+      userId: fakeUserId,
+      planId: plan.id,
+      status: SubscriptionStatus.Trialing,
+      trialEndsAt: new Date(Date.now() + 5 * 24 * 60 * 60 * 1000),
+      stripeSubscriptionId: 'sub_test_123',
+      stripeCustomerId: 'cus_test_123',
+      ...overrides,
+    });
+    await testDbClient(Tables.Subscription).insert(subscription);
+    return subscription;
+  };
+
+  const getSubscriptionRows = () => testDbClient(Tables.Subscription).select('*');
+
+  const sendWebhook = (event: object, signature?: string) => {
+    const payload = JSON.stringify(event);
+    return request(app.getHttpServer())
+      .post('/webhooks/stripe')
+      .set('Content-Type', 'application/json')
+      .set('Stripe-Signature', signature ?? signStripePayload(payload))
+      .send(payload);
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
+    eventEmitter = module.get(EventEmitter2);
+    eventEmitter.on(BillingEvents.SubscriptionStatusChanged, (event) => statusChanges.push(event));
+    eventEmitter.on(BillingEvents.TrialEnding, (event) => trialEndings.push(event));
+    nock.disableNetConnect();
+    nock.enableNetConnect('127.0.0.1');
+  });
+
+  afterEach(async () => {
+    statusChanges.length = 0;
+    trialEndings.length = 0;
+    nock.cleanAll();
+    await testDbClient(Tables.StripeWebhookEvent).del();
+    await testDbClient(Tables.Subscription).del();
+    await testDbClient(Tables.Plan).del();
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
+    it('starts a 14-day trial without a payment method by default', async () => {
+      const plan = await insertPlan();
+      const captured = mockStripeTrialCreation();
+      mockIdentity();
+
+      const res = await request(app.getHttpServer())
+        .post('/subscription/trial')
+        .set('Authorization', 'Bearer fake-token')
+        .send({ priceId: PRICE_ID });
+
+      expect(res.status).toBe(HttpStatus.CREATED);
+      expect(res.body).toMatchObject({
+        userId: fakeUserId,
+        planId: plan.id,
+        status: SubscriptionStatus.Trialing,
+        trialEndsAt: expect.any(String),
+        cancelAtPeriodEnd: false,
+      });
+      expect(captured.customer.body).toMatchObject({
+        email: 'bruno@example.com',
+        name: 'Bruno Silva',
+      });
+      expect(captured.subscription.body).toMatchObject({
+        customer: 'cus_test_123',
+        'items[0][price]': PRICE_ID,
+        trial_period_days: '14',
+        'trial_settings[end_behavior][missing_payment_method]': 'pause',
+      });
+      expect(Object.keys(captured.subscription.body).join()).not.toMatch(/payment_method(?!\])/);
+      expect(captured.subscription.headers['idempotency-key']).toBeDefined();
+      expect(captured.subscription.headers.authorization).toMatch(/^Bearer sk_test_/);
+
+      const [row] = await getSubscriptionRows();
+      expect(row).toMatchObject({
+        userId: fakeUserId,
+        status: SubscriptionStatus.Trialing,
+        stripeSubscriptionId: 'sub_test_123',
+        stripeCustomerId: 'cus_test_123',
+      });
+      expect(statusChanges).toEqual([
+        expect.objectContaining({
+          userId: fakeUserId,
+          previousStatus: SubscriptionStatus.Inactive,
+          status: SubscriptionStatus.Trialing,
+        }),
+      ]);
+    });
+
+    it('grants access to content right after the trial starts', async () => {
+      await insertPlan();
+      mockStripeTrialCreation();
+      mockIdentity();
+      await request(app.getHttpServer())
+        .post('/subscription/trial')
+        .set('Authorization', 'Bearer fake-token')
+        .send({ priceId: PRICE_ID });
+
+      const res = await request(app.getHttpServer()).get(
+        `/subscription/user/${fakeUserId}/active`
+      );
+
+      expect(res.body.isActive).toBe(true);
+    });
+
+    it('forwards a custom trialDays to Stripe', async () => {
+      await insertPlan();
+      const captured = mockStripeTrialCreation();
+      mockIdentity();
+
+      const res = await request(app.getHttpServer())
+        .post('/subscription/trial')
+        .set('Authorization', 'Bearer fake-token')
+        .send({ priceId: PRICE_ID, trialDays: 30 });
+
+      expect(res.status).toBe(HttpStatus.CREATED);
+      expect(captured.subscription.body.trial_period_days).toBe('30');
+    });
+
+    it.each([
+      ['below the minimum', { priceId: PRICE_ID, trialDays: 0 }],
+      ['above the maximum', { priceId: PRICE_ID, trialDays: 31 }],
+      ['not an integer', { priceId: PRICE_ID, trialDays: 1.5 }],
+      ['without a priceId', { trialDays: 7 }],
+    ])('rejects an invalid request (%s)', async (_name, body) => {
+      const res = await request(app.getHttpServer())
+        .post('/subscription/trial')
+        .set('Authorization', 'Bearer fake-token')
+        .send(body);
+
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+      expect(await getSubscriptionRows()).toHaveLength(0);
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
+      const res = await request(app.getHttpServer())
+        .post('/subscription/trial')
+        .set('Authorization', 'Bearer fake-token')
+        .send({ priceId: 'price_unknown' });
+
+      expect(res.status).toBe(HttpStatus.NOT_FOUND);
+    });
+
+    it('blocks a second trial and returns the existing subscription, even for another plan', async () => {
+      const existing = await insertSubscription({ status: SubscriptionStatus.Cancelled });
+      await insertPlan();
+
+      const res = await request(app.getHttpServer())
+        .post('/subscription/trial')
+        .set('Authorization', 'Bearer fake-token')
+        .send({ priceId: PRICE_ID });
+
+      expect(res.status).toBe(HttpStatus.CONFLICT);
+      expect(res.body.subscription).toMatchObject({
+        id: existing.id,
+        status: SubscriptionStatus.Cancelled,
+      });
+      expect(await getSubscriptionRows()).toHaveLength(1);
+    });
+
+    it('returns a clear error and stores nothing when Stripe fails, then succeeds on retry with the same idempotency key', async () => {
+      await insertPlan();
+      const keys: Array<string | string[] | undefined> = [];
+      nock(STRIPE_URL)
+        .post('/v1/customers')
+        .times(2)
+        .reply(function () {
+          keys.push(this.req.headers['idempotency-key']);
+          return [200, { id: 'cus_test_123' }];
+        });
+      nock(STRIPE_URL)
+        .post('/v1/subscriptions')
+        .reply(function () {
+          keys.push(this.req.headers['idempotency-key']);
+          return [500, { error: { message: 'boom' } }];
+        });
+      nock(STRIPE_URL)
+        .post('/v1/subscriptions')
+        .reply(function () {
+          keys.push(this.req.headers['idempotency-key']);
+          return [200, stripeSubscriptionFactory()];
+        });
+      mockIdentity();
+      mockIdentity();
+
+      const first = await request(app.getHttpServer())
+        .post('/subscription/trial')
+        .set('Authorization', 'Bearer fake-token')
+        .send({ priceId: PRICE_ID });
+      expect(first.status).toBe(HttpStatus.BAD_GATEWAY);
+      expect(await getSubscriptionRows()).toHaveLength(0);
+
+      const second = await request(app.getHttpServer())
+        .post('/subscription/trial')
+        .set('Authorization', 'Bearer fake-token')
+        .send({ priceId: PRICE_ID });
+      expect(second.status).toBe(HttpStatus.CREATED);
+      expect(await getSubscriptionRows()).toHaveLength(1);
+      expect(keys).toHaveLength(4);
+      expect(keys[0]).toBe(keys[2]);
+      expect(keys[1]).toBe(keys[3]);
+    });
+
+    it('returns a clear error without calling Stripe when identity is unavailable', async () => {
+      await insertPlan();
+      mockIdentity(503);
+      const stripeCall = nock(STRIPE_URL).post(/.*/).reply(200, {});
+
+      const res = await request(app.getHttpServer())
+        .post('/subscription/trial')
+        .set('Authorization', 'Bearer fake-token')
+        .send({ priceId: PRICE_ID });
+
+      expect(res.status).toBe(HttpStatus.BAD_GATEWAY);
+      expect(stripeCall.isDone()).toBe(false);
+      expect(await getSubscriptionRows()).toHaveLength(0);
+    });
+  });
+
+  describe('GET /subscription/me', () => {
+    it('returns the status and trial end date', async () => {
+      const subscription = await insertSubscription();
+
+      const res = await request(app.getHttpServer())
+        .get('/subscription/me')
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(res.body).toMatchObject({
+        id: subscription.id,
+        status: SubscriptionStatus.Trialing,
+        trialEndsAt: subscription.trialEndsAt?.toISOString(),
+      });
+    });
+
+    it('returns 404 when the user has no subscription', async () => {
+      const res = await request(app.getHttpServer())
+        .get('/subscription/me')
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.NOT_FOUND);
+    });
+  });
+
+  describe('cancellation', () => {
+    it('cancels immediately on Stripe and reflects the Cancelled status', async () => {
+      const subscription = await insertSubscription();
+      const stripeNow = Math.floor(Date.now() / 1000);
+      nock(STRIPE_URL)
+        .delete('/v1/subscriptions/sub_test_123')
+        .reply(200, stripeSubscriptionFactory({
+          status: StripeSubscriptionStatus.Canceled,
+          canceled_at: stripeNow,
+          ended_at: stripeNow,
+        }));
+
+      const res = await request(app.getHttpServer())
+        .delete(`/subscription/${subscription.id}`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(res.body.status).toBe(SubscriptionStatus.Cancelled);
+      const [row] = await getSubscriptionRows();
+      expect(row.status).toBe(SubscriptionStatus.Cancelled);
+      expect(row.canceledAt).not.toBeNull();
+      expect(statusChanges).toHaveLength(1);
+    });
+
+    it('schedules the cancellation keeping access until the period end', async () => {
+      const subscription = await insertSubscription();
+      let sentBody: unknown;
+      nock(STRIPE_URL)
+        .post('/v1/subscriptions/sub_test_123')
+        .reply(200, (_uri, body) => {
+          sentBody = body;
+          return stripeSubscriptionFactory({ cancel_at_period_end: true });
+        });
+
+      const res = await request(app.getHttpServer())
+        .post(`/subscription/${subscription.id}/schedule-cancel`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.OK);
+      expect(parseForm(sentBody)).toEqual({ cancel_at_period_end: 'true' });
+      expect(res.body).toMatchObject({
+        status: SubscriptionStatus.Trialing,
+        cancelAtPeriodEnd: true,
+      });
+      const [row] = await getSubscriptionRows();
+      expect(row.cancelAtPeriodEnd).toBe(true);
+    });
+
+    it("denies cancelling someone else's subscription without touching Stripe", async () => {
+      const subscription = await insertSubscription({ userId: faker.string.uuid() });
+      const stripeCall = nock(STRIPE_URL).delete(/.*/).reply(200, stripeSubscriptionFactory());
+
+      const res = await request(app.getHttpServer())
+        .delete(`/subscription/${subscription.id}`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.NOT_FOUND);
+      expect(stripeCall.isDone()).toBe(false);
+      const [row] = await getSubscriptionRows();
+      expect(row.status).toBe(SubscriptionStatus.Trialing);
+    });
+
+    it('keeps the local status and reports an error when Stripe fails', async () => {
+      const subscription = await insertSubscription();
+      nock(STRIPE_URL).delete('/v1/subscriptions/sub_test_123').reply(500, {});
+
+      const res = await request(app.getHttpServer())
+        .delete(`/subscription/${subscription.id}`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.BAD_GATEWAY);
+      const [row] = await getSubscriptionRows();
+      expect(row.status).toBe(SubscriptionStatus.Trialing);
+    });
+
+    it('cannot cancel an already cancelled subscription', async () => {
+      const subscription = await insertSubscription({ status: SubscriptionStatus.Cancelled });
+
+      const res = await request(app.getHttpServer())
+        .delete(`/subscription/${subscription.id}`)
+        .set('Authorization', 'Bearer fake-token');
+
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+    });
+  });
+
+  describe('POST /webhooks/stripe', () => {
+    const ownedStripeSubscription = (overrides = {}) =>
+      stripeSubscriptionFactory({
+        metadata: { [STRIPE_USER_ID_METADATA_KEY]: fakeUserId },
+        ...overrides,
+      });
+
+    it.each([
+      ['a wrong signature', 'payload', `t=${Math.floor(Date.now() / 1000)},v1=${'0'.repeat(64)}`],
+      ['no signature', 'payload', undefined],
+    ])('rejects a request with %s', async (_name, _payload, signature) => {
+      const event = stripeEventFactory(StripeEventType.SubscriptionUpdated, ownedStripeSubscription());
+      const req = request(app.getHttpServer())
+        .post('/webhooks/stripe')
+        .set('Content-Type', 'application/json');
+      if (signature) req.set('Stripe-Signature', signature);
+
+      const res = await req.send(JSON.stringify(event));
+
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+    });
+
+    it('rejects a correctly signed but stale payload', async () => {
+      const event = JSON.stringify(
+        stripeEventFactory(StripeEventType.SubscriptionUpdated, ownedStripeSubscription())
+      );
+      const tenMinutesAgo = Math.floor(Date.now() / 1000) - 600;
+
+      const res = await sendWebhook(JSON.parse(event), signStripePayload(event, undefined, tenMinutesAgo));
+
+      expect(res.status).toBe(HttpStatus.BAD_REQUEST);
+    });
+
+    it('pauses the subscription when the trial ends without a payment method and removes access', async () => {
+      await insertSubscription();
+      const event = stripeEventFactory(
+        StripeEventType.SubscriptionUpdated,
+        ownedStripeSubscription({ status: StripeSubscriptionStatus.Paused })
+      );
+
+      const res = await sendWebhook(event);
+
+      expect(res.status).toBe(HttpStatus.OK);
+      const [row] = await getSubscriptionRows();
+      expect(row.status).toBe(SubscriptionStatus.Paused);
+      expect(statusChanges).toEqual([
+        expect.objectContaining({
+          userId: fakeUserId,
+          previousStatus: SubscriptionStatus.Trialing,
+          status: SubscriptionStatus.Paused,
+        }),
+      ]);
+      const active = await request(app.getHttpServer()).get(`/subscription/user/${fakeUserId}/active`);
+      expect(active.body.isActive).toBe(false);
+    });
+
+    it('marks the subscription as cancelled when Stripe deletes it', async () => {
+      await insertSubscription();
+      const event = stripeEventFactory(
+        StripeEventType.SubscriptionDeleted,
+        ownedStripeSubscription({
+          status: StripeSubscriptionStatus.Canceled,
+          canceled_at: Math.floor(Date.now() / 1000),
+          ended_at: Math.floor(Date.now() / 1000),
+        })
+      );
+
+      await sendWebhook(event).expect(HttpStatus.OK);
+
+      const [row] = await getSubscriptionRows();
+      expect(row.status).toBe(SubscriptionStatus.Cancelled);
+      expect(row.endDate).not.toBeNull();
+    });
+
+    it('processes a redelivered event only once', async () => {
+      await insertSubscription();
+      const event = stripeEventFactory(
+        StripeEventType.SubscriptionUpdated,
+        ownedStripeSubscription({ status: StripeSubscriptionStatus.Paused })
+      );
+
+      await sendWebhook(event).expect(HttpStatus.OK);
+      await sendWebhook(event).expect(HttpStatus.OK);
+
+      expect(statusChanges).toHaveLength(1);
+      expect(await testDbClient(Tables.StripeWebhookEvent)).toHaveLength(1);
+    });
+
+    it('ignores an event older than the last one applied', async () => {
+      await insertSubscription();
+      const now = Math.floor(Date.now() / 1000);
+      const newer = stripeEventFactory(
+        StripeEventType.SubscriptionUpdated,
+        ownedStripeSubscription({ status: StripeSubscriptionStatus.Paused }),
+        { created: now }
+      );
+      const older = stripeEventFactory(
+        StripeEventType.SubscriptionUpdated,
+        ownedStripeSubscription({ status: StripeSubscriptionStatus.Trialing }),
+        { created: now - 60 }
+      );
+
+      await sendWebhook(newer).expect(HttpStatus.OK);
+      await sendWebhook(older).expect(HttpStatus.OK);
+
+      const [row] = await getSubscriptionRows();
+      expect(row.status).toBe(SubscriptionStatus.Paused);
+    });
+
+    it('emits a trial-ending trigger with the user and end date three days before the end', async () => {
+      const subscription = await insertSubscription();
+      const trialEnd = Math.floor(Date.now() / 1000) + 3 * 24 * 60 * 60;
+      const event = stripeEventFactory(
+        StripeEventType.SubscriptionTrialWillEnd,
+        ownedStripeSubscription({ trial_end: trialEnd })
+      );
+
+      await sendWebhook(event).expect(HttpStatus.OK);
+
+      expect(trialEndings).toEqual([
+        {
+          userId: fakeUserId,
+          subscriptionId: subscription.id,
+          trialEndsAt: new Date(trialEnd * 1000),
+        },
+      ]);
+    });
+
+    it('does not emit a trial-ending trigger for a subscription that is no longer in trial', async () => {
+      await insertSubscription({ status: SubscriptionStatus.Cancelled });
+      const event = stripeEventFactory(
+        StripeEventType.SubscriptionTrialWillEnd,
+        ownedStripeSubscription({ status: StripeSubscriptionStatus.Canceled })
+      );
+
+      await sendWebhook(event).expect(HttpStatus.OK);
+
+      expect(trialEndings).toHaveLength(0);
+    });
+
+    it('acknowledges and ignores subscriptions that do not belong to Fakeflix', async () => {
+      const event = stripeEventFactory(StripeEventType.SubscriptionUpdated, stripeSubscriptionFactory());
+
+      await sendWebhook(event).expect(HttpStatus.OK);
+
+      expect(await testDbClient(Tables.StripeWebhookEvent)).toHaveLength(0);
+    });
+
+    it('fails (so Stripe retries) for a Fakeflix subscription that is not stored yet', async () => {
+      const event = stripeEventFactory(StripeEventType.SubscriptionUpdated, ownedStripeSubscription());
+
+      await sendWebhook(event).expect(HttpStatus.INTERNAL_SERVER_ERROR);
+
+      expect(await testDbClient(Tables.StripeWebhookEvent)).toHaveLength(0);
+    });
+
+    it('acknowledges event types it does not handle', async () => {
+      const event = stripeEventFactory('invoice.paid', ownedStripeSubscription());
+
+      await sendWebhook(event).expect(HttpStatus.OK);
+    });
+  });
+});
diff --git a/package/billing/__test__/e2e/subscription.e2e-spec.ts b/package/billing/__test__/e2e/subscription.e2e-spec.ts
index 0344f10..d6abbd6 100644
--- a/package/billing/__test__/e2e/subscription.e2e-spec.ts
+++ b/package/billing/__test__/e2e/subscription.e2e-spec.ts
@@ -84,6 +84,9 @@ describe('Subscription e2e test', () => {
       startDate: expect.any(String),
       trialEndsAt: expect.any(String),
       autoRenew: true,
+      currentPeriodEnd: null,
+      cancelAtPeriodEnd: false,
+      canceledAt: null,
     });
     expect(res.body.trialEndsAt.slice(0, 10)).toBe('2023-01-08');
   });
diff --git a/package/billing/__test__/factory/stripe.test-factory.ts b/package/billing/__test__/factory/stripe.test-factory.ts
new file mode 100644
index 0000000..cadb36a
--- /dev/null
+++ b/package/billing/__test__/factory/stripe.test-factory.ts
@@ -0,0 +1,47 @@
+import { createHmac } from 'crypto';
+import { StripeEvent, StripeSubscription, StripeSubscriptionStatus } from '../../stripe/stripe.types';
+
+export const STRIPE_WEBHOOK_SECRET = 'whsec_fakeflix_fake_secret';
+
+const toUnix = (date: Date): number => Math.floor(date.getTime() / 1000);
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
+    trial_end: toUnix(trialEnd),
+    current_period_start: toUnix(now),
+    current_period_end: toUnix(trialEnd),
+    cancel_at_period_end: false,
+    canceled_at: null,
+    ended_at: null,
+    metadata: {},
+    ...overrides,
+  };
+};
+
+export const stripeEventFactory = (
+  type: string,
+  object: StripeSubscription,
+  overrides: Partial<StripeEvent> = {}
+): StripeEvent => ({
+  id: `evt_${Math.random().toString(36).slice(2, 12)}`,
+  type,
+  created: toUnix(new Date()),
+  data: { object: object as unknown as Record<string, any> },
+  ...overrides,
+});
+
+export const signStripePayload = (
+  payload: string,
+  secret = STRIPE_WEBHOOK_SECRET,
+  timestamp = toUnix(new Date())
+): string => {
+  const signature = createHmac('sha256', secret).update(`${timestamp}.${payload}`).digest('hex');
+  return `t=${timestamp},v1=${signature}`;
+};
diff --git a/package/billing/billing.module.ts b/package/billing/billing.module.ts
index 0e63d1c..218a7c8 100644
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
@@ -24,6 +26,12 @@ import { SubscriptionController } from './subscription/subscription.controller';
 import { UsageController } from './usage/usage.controller';
 import { BillingPersistenceModule } from './shared/persistence/billing-persistence.module';
 import { BillingFacade } from './billing.facade';
+import { IdentityUserClient } from './shared/identity-user.client';
+import { StripeClient } from './stripe/stripe.client';
+import { StripeWebhookController } from './stripe/stripe-webhook.controller';
+import { StripeWebhookService } from './stripe/stripe-webhook.service';
+import { SubscriptionStripeSyncService } from './subscription/subscription-stripe-sync.service';
+import { SubscriptionTrialService } from './subscription/subscription-trial.service';
 
 const coreServices = [
   SubscriptionStateMachineService,
@@ -38,9 +46,18 @@ const coreServices = [
   CreditManagerService,
   AddOnManagerService,
   DunningManagerService,
+  SubscriptionTrialService,
+  SubscriptionStripeSyncService,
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
index 01cad96..d1a1b04 100644
--- a/package/billing/config.ts
+++ b/package/billing/config.ts
@@ -11,8 +11,20 @@ const databaseSchema = z.object({
   username: z.string(),
 });
 
+const stripeSchema = z.object({
+  apiKey: z.string().min(1),
+  webhookSecret: z.string().min(1),
+  apiUrl: z.string().url(),
+});
+
+const identitySchema = z.object({
+  apiUrl: z.string().url(),
+});
+
 const billing = z.object({
   database: databaseSchema,
+  stripe: stripeSchema,
+  identity: identitySchema,
 });
 
 export const configSchema = z.object({
@@ -38,6 +50,14 @@ export const factory = (): Config => {
         url: `postgresql://${process.env.BILLING_DATABASE_USERNAME}:${process.env.BILLING_DATABASE_PASSWORD}@${process.env.BILLING_DATABASE_HOST}:${process.env.BILLING_DATABASE_PORT}/${process.env.BILLING_DATABASE_NAME}`,
         username: process.env.BILLING_DATABASE_USERNAME,
       },
+      stripe: {
+        apiKey: process.env.BILLING_STRIPE_API_KEY,
+        webhookSecret: process.env.BILLING_STRIPE_WEBHOOK_SECRET,
+        apiUrl: process.env.BILLING_STRIPE_API_URL ?? 'https://api.stripe.com',
+      },
+      identity: {
+        apiUrl: process.env.BILLING_IDENTITY_API_URL,
+      },
     },
   });
 
diff --git a/package/billing/plan/plan.entity.ts b/package/billing/plan/plan.entity.ts
index b3255d9..509655d 100644
--- a/package/billing/plan/plan.entity.ts
+++ b/package/billing/plan/plan.entity.ts
@@ -38,6 +38,9 @@ export class Plan extends DefaultEntity<Plan> {
   @Column({ type: 'int', nullable: true })
   trialPeriod: number;
 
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
diff --git a/package/billing/shared/identity-user.client.ts b/package/billing/shared/identity-user.client.ts
new file mode 100644
index 0000000..0d1b34a
--- /dev/null
+++ b/package/billing/shared/identity-user.client.ts
@@ -0,0 +1,47 @@
+import { Injectable } from '@nestjs/common';
+import { ConfigService } from '@tlc/shared-module/config';
+import { HttpClient } from '@tlc/shared-module/http-client';
+import { ClsService } from 'nestjs-cls';
+import { BillingConfig } from '../config';
+
+export interface IdentityUser {
+  id: string;
+  email: string;
+  name: string;
+}
+
+interface GetProfileResponse {
+  data?: { getProfile?: { id: string; firstName: string; lastName: string; email: string } };
+  errors?: unknown[];
+}
+
+export class IdentityUserUnavailableException extends Error {}
+
+/** Reads the authenticated user's profile from the identity module's GraphQL API. */
+@Injectable()
+export class IdentityUserClient {
+  constructor(
+    private readonly httpClient: HttpClient,
+    private readonly configService: ConfigService<BillingConfig>,
+    private readonly clsService: ClsService
+  ) {}
+
+  async getCurrentUser(): Promise<IdentityUser> {
+    const token = this.clsService.get('accessToken');
+    const url = `${this.configService.get('billing.identity.apiUrl')}/graphql`;
+    const response = await this.httpClient.post<GetProfileResponse>(
+      url,
+      { query: '{ getProfile { id firstName lastName email } }' },
+      { timeout: 5000, headers: { Authorization: `Bearer ${token}` } }
+    );
+    const profile = response.data?.getProfile;
+    if (!profile) {
+      throw new IdentityUserUnavailableException('Identity did not return the user profile');
+    }
+    return {
+      id: profile.id,
+      email: profile.email,
+      name: `${profile.firstName} ${profile.lastName}`.trim(),
+    };
+  }
+}
diff --git a/package/billing/shared/persistence/billing-persistence.module.ts b/package/billing/shared/persistence/billing-persistence.module.ts
index ef86367..d6d54cc 100644
--- a/package/billing/shared/persistence/billing-persistence.module.ts
+++ b/package/billing/shared/persistence/billing-persistence.module.ts
@@ -20,6 +20,7 @@ import { PaymentRepository } from '../../payment/payment.repository';
 import { DunningAttemptRepository } from '../../payment/dunning-attempt.repository';
 import { TaxCalculationSummaryRepository } from '../../tax/tax-calculation-summary.repository';
 import { TaxCalculationErrorRepository } from '../../tax/tax-calculation-error.repository';
+import { StripeWebhookEventRepository } from '../../stripe/stripe-webhook-event.repository';
 import { dataSourceOptionsFactory } from './typeorm-datasource.factory';
 
 const repositories = [
@@ -39,6 +40,7 @@ const repositories = [
   DunningAttemptRepository,
   TaxCalculationSummaryRepository,
   TaxCalculationErrorRepository,
+  StripeWebhookEventRepository,
 ];
 
 @Module({
diff --git a/package/billing/shared/persistence/migration/1796623132648-migration.ts b/package/billing/shared/persistence/migration/1796623132648-migration.ts
new file mode 100644
index 0000000..cf2ccfd
--- /dev/null
+++ b/package/billing/shared/persistence/migration/1796623132648-migration.ts
@@ -0,0 +1,38 @@
+import { MigrationInterface, QueryRunner } from "typeorm";
+
+export class Migration1796623132648 implements MigrationInterface {
+    name = 'Migration1796623132648'
+
+    public async up(queryRunner: QueryRunner): Promise<void> {
+        await queryRunner.query(`CREATE TABLE "BillingStripeWebhookEvent" ("id" uuid NOT NULL, "createdAt" TIMESTAMP NOT NULL DEFAULT now(), "updatedAt" TIMESTAMP NOT NULL DEFAULT now(), "deletedAt" TIMESTAMP, "stripeEventId" character varying NOT NULL, "type" character varying NOT NULL, CONSTRAINT "UQ_b836176b5d0d092b3c73e128453" UNIQUE ("stripeEventId"), CONSTRAINT "PK_5c84b6d85b29988da723e06d8cf" PRIMARY KEY ("id"))`);
+        await queryRunner.query(`ALTER TABLE "Plan" ADD "stripePriceId" character varying(255)`);
+        await queryRunner.query(`ALTER TABLE "Plan" ADD CONSTRAINT "UQ_c59262785a034594e5a33c950af" UNIQUE ("stripePriceId")`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ADD "stripeCustomerId" character varying`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ADD "stripeSubscriptionId" character varying`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ADD CONSTRAINT "UQ_60260751cf8c36ddd50646bfb96" UNIQUE ("stripeSubscriptionId")`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ADD "lastStripeEventAt" TIMESTAMP`);
+        await queryRunner.query(`ALTER TYPE "public"."Subscription_status_enum" RENAME TO "Subscription_status_enum_old"`);
+        await queryRunner.query(`CREATE TYPE "public"."Subscription_status_enum" AS ENUM('Active', 'Inactive', 'Trialing', 'Paused', 'PastDue', 'Suspended', 'Cancelled', 'Expired')`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" DROP DEFAULT`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" TYPE "public"."Subscription_status_enum" USING "status"::"text"::"public"."Subscription_status_enum"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" SET DEFAULT 'Inactive'`);
+        await queryRunner.query(`DROP TYPE "public"."Subscription_status_enum_old"`);
+    }
+
+    public async down(queryRunner: QueryRunner): Promise<void> {
+        await queryRunner.query(`CREATE TYPE "public"."Subscription_status_enum_old" AS ENUM('Active', 'Inactive', 'Trialing', 'PastDue', 'Suspended', 'Cancelled', 'Expired')`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" DROP DEFAULT`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" TYPE "public"."Subscription_status_enum_old" USING "status"::"text"::"public"."Subscription_status_enum_old"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" ALTER COLUMN "status" SET DEFAULT 'Inactive'`);
+        await queryRunner.query(`DROP TYPE "public"."Subscription_status_enum"`);
+        await queryRunner.query(`ALTER TYPE "public"."Subscription_status_enum_old" RENAME TO "Subscription_status_enum"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" DROP COLUMN "lastStripeEventAt"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" DROP CONSTRAINT "UQ_60260751cf8c36ddd50646bfb96"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" DROP COLUMN "stripeSubscriptionId"`);
+        await queryRunner.query(`ALTER TABLE "Subscription" DROP COLUMN "stripeCustomerId"`);
+        await queryRunner.query(`ALTER TABLE "Plan" DROP CONSTRAINT "UQ_c59262785a034594e5a33c950af"`);
+        await queryRunner.query(`ALTER TABLE "Plan" DROP COLUMN "stripePriceId"`);
+        await queryRunner.query(`DROP TABLE "BillingStripeWebhookEvent"`);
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
diff --git a/package/billing/stripe/__test__/stripe-subscription.mapper.spec.ts b/package/billing/stripe/__test__/stripe-subscription.mapper.spec.ts
new file mode 100644
index 0000000..f9253b4
--- /dev/null
+++ b/package/billing/stripe/__test__/stripe-subscription.mapper.spec.ts
@@ -0,0 +1,48 @@
+import { SubscriptionStatus } from '../../subscription/subscription.types';
+import { mapStripeStatus, toSubscriptionState } from '../stripe-subscription.mapper';
+import { StripeSubscriptionStatus } from '../stripe.types';
+import { stripeSubscriptionFactory } from '../../__test__/factory/stripe.test-factory';
+
+describe('stripe-subscription.mapper', () => {
+  it.each([
+    [StripeSubscriptionStatus.Trialing, SubscriptionStatus.Trialing],
+    [StripeSubscriptionStatus.Active, SubscriptionStatus.Active],
+    [StripeSubscriptionStatus.Paused, SubscriptionStatus.Paused],
+    [StripeSubscriptionStatus.Canceled, SubscriptionStatus.Cancelled],
+    [StripeSubscriptionStatus.PastDue, SubscriptionStatus.PastDue],
+    [StripeSubscriptionStatus.Unpaid, SubscriptionStatus.Suspended],
+    [StripeSubscriptionStatus.Incomplete, SubscriptionStatus.Inactive],
+    [StripeSubscriptionStatus.IncompleteExpired, SubscriptionStatus.Expired],
+  ])('maps Stripe "%s" to "%s"', (stripeStatus, expected) => {
+    expect(mapStripeStatus(stripeStatus)).toBe(expected);
+  });
+
+  it('throws for a status it does not know', () => {
+    expect(() => mapStripeStatus('mystery' as StripeSubscriptionStatus)).toThrow(
+      'Unsupported Stripe subscription status'
+    );
+  });
+
+  it('converts unix timestamps and flags into the local state', () => {
+    const state = toSubscriptionState(
+      stripeSubscriptionFactory({
+        trial_end: 1_700_000_000,
+        current_period_start: 1_699_000_000,
+        current_period_end: 1_700_000_000,
+        cancel_at_period_end: true,
+        canceled_at: null,
+        ended_at: null,
+      })
+    );
+
+    expect(state).toEqual({
+      status: SubscriptionStatus.Trialing,
+      trialEndsAt: new Date(1_700_000_000_000),
+      currentPeriodStart: new Date(1_699_000_000_000),
+      currentPeriodEnd: new Date(1_700_000_000_000),
+      cancelAtPeriodEnd: true,
+      canceledAt: null,
+      endDate: null,
+    });
+  });
+});
diff --git a/package/billing/stripe/__test__/stripe.client.spec.ts b/package/billing/stripe/__test__/stripe.client.spec.ts
new file mode 100644
index 0000000..379525e
--- /dev/null
+++ b/package/billing/stripe/__test__/stripe.client.spec.ts
@@ -0,0 +1,112 @@
+import { ConfigService } from '@tlc/shared-module/config';
+import { HttpClient, HttpClientException } from '@tlc/shared-module/http-client';
+import {
+  signStripePayload,
+  STRIPE_WEBHOOK_SECRET,
+} from '../../__test__/factory/stripe.test-factory';
+import { StripeClient } from '../stripe.client';
+import { StripeClientException, StripeSignatureException } from '../stripe.exception';
+
+describe('StripeClient', () => {
+  const httpClient = { post: jest.fn(), delete: jest.fn() };
+  const configService = {
+    get: jest.fn((path: string) =>
+      ({
+        'billing.stripe.apiKey': 'sk_test_key',
+        'billing.stripe.apiUrl': 'https://stripe.test',
+        'billing.stripe.webhookSecret': STRIPE_WEBHOOK_SECRET,
+      })[path]
+    ),
+  };
+  const client = new StripeClient(
+    httpClient as unknown as HttpClient,
+    configService as unknown as ConfigService<any>
+  );
+
+  beforeEach(() => jest.clearAllMocks());
+
+  describe('createTrialSubscription', () => {
+    it('sends a form-encoded trial without payment method that pauses at the end', async () => {
+      httpClient.post.mockResolvedValue({ id: 'sub_1' });
+
+      await client.createTrialSubscription(
+        { userId: 'user-1', customerId: 'cus_1', priceId: 'price_1', trialDays: 7 },
+        'key-1'
+      );
+
+      const [url, body, options] = httpClient.post.mock.calls[0];
+      expect(url).toBe('https://stripe.test/v1/subscriptions');
+      expect(Object.fromEntries(new URLSearchParams(body))).toEqual({
+        customer: 'cus_1',
+        'items[0][price]': 'price_1',
+        trial_period_days: '7',
+        'trial_settings[end_behavior][missing_payment_method]': 'pause',
+        'metadata[fakeflixUserId]': 'user-1',
+      });
+      expect(options.headers).toMatchObject({
+        Authorization: 'Bearer sk_test_key',
+        'Idempotency-Key': 'key-1',
+      });
+    });
+
+    it('wraps transport failures in a StripeClientException', async () => {
+      httpClient.post.mockRejectedValue(new HttpClientException('timeout'));
+
+      await expect(
+        client.createTrialSubscription(
+          { userId: 'u', customerId: 'c', priceId: 'p', trialDays: 7 },
+          'k'
+        )
+      ).rejects.toBeInstanceOf(StripeClientException);
+    });
+  });
+
+  describe('constructWebhookEvent', () => {
+    const payload = JSON.stringify({ id: 'evt_1', type: 'x', created: 1, data: { object: {} } });
+
+    it('returns the parsed event when the signature is valid', () => {
+      const event = client.constructWebhookEvent(Buffer.from(payload), signStripePayload(payload));
+
+      expect(event.id).toBe('evt_1');
+    });
+
+    it('rejects a payload signed with another secret', () => {
+      const signature = signStripePayload(payload, 'whsec_other');
+
+      expect(() => client.constructWebhookEvent(Buffer.from(payload), signature)).toThrow(
+        StripeSignatureException
+      );
+    });
+
+    it('rejects a payload that was tampered with', () => {
+      const signature = signStripePayload(payload);
+
+      expect(() =>
+        client.constructWebhookEvent(Buffer.from(payload.replace('evt_1', 'evt_2')), signature)
+      ).toThrow(StripeSignatureException);
+    });
+
+    it('rejects a timestamp outside the tolerance window', () => {
+      const old = Math.floor(Date.now() / 1000) - 3600;
+
+      expect(() =>
+        client.constructWebhookEvent(
+          Buffer.from(payload),
+          signStripePayload(payload, undefined, old)
+        )
+      ).toThrow('tolerance');
+    });
+
+    it.each([undefined, 'garbage'])('rejects a missing or malformed header (%s)', (header) => {
+      expect(() => client.constructWebhookEvent(Buffer.from(payload), header)).toThrow(
+        StripeSignatureException
+      );
+    });
+
+    it('rejects a missing body', () => {
+      expect(() => client.constructWebhookEvent(undefined, signStripePayload(payload))).toThrow(
+        StripeSignatureException
+      );
+    });
+  });
+});
diff --git a/package/billing/stripe/stripe-subscription.mapper.ts b/package/billing/stripe/stripe-subscription.mapper.ts
new file mode 100644
index 0000000..ae87873
--- /dev/null
+++ b/package/billing/stripe/stripe-subscription.mapper.ts
@@ -0,0 +1,43 @@
+import { SubscriptionStatus } from '../subscription/subscription.types';
+import { StripeSubscription, StripeSubscriptionStatus } from './stripe.types';
+
+const STATUS_MAP: Record<StripeSubscriptionStatus, SubscriptionStatus> = {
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
+export interface StripeSubscriptionState {
+  status: SubscriptionStatus;
+  trialEndsAt: Date | null;
+  currentPeriodStart: Date;
+  currentPeriodEnd: Date;
+  cancelAtPeriodEnd: boolean;
+  canceledAt: Date | null;
+  endDate: Date | null;
+}
+
+const fromUnix = (seconds: number): Date => new Date(seconds * 1000);
+
+export const mapStripeStatus = (status: StripeSubscriptionStatus): SubscriptionStatus => {
+  const mapped = STATUS_MAP[status];
+  if (!mapped) {
+    throw new Error(`Unsupported Stripe subscription status "${status}"`);
+  }
+  return mapped;
+};
+
+export const toSubscriptionState = (stripe: StripeSubscription): StripeSubscriptionState => ({
+  status: mapStripeStatus(stripe.status),
+  trialEndsAt: stripe.trial_end ? fromUnix(stripe.trial_end) : null,
+  currentPeriodStart: fromUnix(stripe.current_period_start),
+  currentPeriodEnd: fromUnix(stripe.current_period_end),
+  cancelAtPeriodEnd: stripe.cancel_at_period_end,
+  canceledAt: stripe.canceled_at ? fromUnix(stripe.canceled_at) : null,
+  endDate: stripe.ended_at ? fromUnix(stripe.ended_at) : null,
+});
diff --git a/package/billing/stripe/stripe-webhook-event.entity.ts b/package/billing/stripe/stripe-webhook-event.entity.ts
new file mode 100644
index 0000000..3d450e7
--- /dev/null
+++ b/package/billing/stripe/stripe-webhook-event.entity.ts
@@ -0,0 +1,12 @@
+import { DefaultEntity } from '@tlc/shared-module/typeorm';
+import { Column, Entity } from 'typeorm';
+
+/** Ledger of processed Stripe events, used to deduplicate webhook redeliveries. */
+@Entity({ name: 'BillingStripeWebhookEvent' })
+export class StripeWebhookEvent extends DefaultEntity<StripeWebhookEvent> {
+  @Column({ type: 'varchar', unique: true })
+  stripeEventId: string;
+
+  @Column({ type: 'varchar' })
+  type: string;
+}
diff --git a/package/billing/stripe/stripe-webhook-event.repository.ts b/package/billing/stripe/stripe-webhook-event.repository.ts
new file mode 100644
index 0000000..971b23f
--- /dev/null
+++ b/package/billing/stripe/stripe-webhook-event.repository.ts
@@ -0,0 +1,19 @@
+import { Injectable } from '@nestjs/common';
+import { InjectDataSource } from '@nestjs/typeorm';
+import { DefaultTypeOrmRepository } from '@tlc/shared-module/typeorm';
+import { DataSource } from 'typeorm';
+import { StripeWebhookEvent } from './stripe-webhook-event.entity';
+
+@Injectable()
+export class StripeWebhookEventRepository extends DefaultTypeOrmRepository<StripeWebhookEvent> {
+  constructor(
+    @InjectDataSource('billing')
+    dataSource: DataSource
+  ) {
+    super(StripeWebhookEvent, dataSource.manager);
+  }
+
+  async existsByStripeEventId(stripeEventId: string): Promise<boolean> {
+    return this.existsBy({ stripeEventId });
+  }
+}
diff --git a/package/billing/stripe/stripe-webhook.controller.ts b/package/billing/stripe/stripe-webhook.controller.ts
new file mode 100644
index 0000000..58e8fa1
--- /dev/null
+++ b/package/billing/stripe/stripe-webhook.controller.ts
@@ -0,0 +1,35 @@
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
+import { Request } from 'express';
+import { StripeSignatureException } from './stripe.exception';
+import { StripeWebhookService } from './stripe-webhook.service';
+
+@Controller('webhooks/stripe')
+export class StripeWebhookController {
+  constructor(private readonly stripeWebhookService: StripeWebhookService) {}
+
+  @Post()
+  @HttpCode(HttpStatus.OK)
+  async receive(
+    @Req() request: RawBodyRequest<Request>,
+    @Headers('stripe-signature') signature: string | undefined
+  ): Promise<{ received: true }> {
+    try {
+      await this.stripeWebhookService.handle(request.rawBody, signature);
+      return { received: true };
+    } catch (error) {
+      if (error instanceof StripeSignatureException) {
+        throw new BadRequestException(error.message);
+      }
+      throw error;
+    }
+  }
+}
diff --git a/package/billing/stripe/stripe-webhook.service.ts b/package/billing/stripe/stripe-webhook.service.ts
new file mode 100644
index 0000000..fd341b8
--- /dev/null
+++ b/package/billing/stripe/stripe-webhook.service.ts
@@ -0,0 +1,104 @@
+import { Injectable, Logger } from '@nestjs/common';
+import { Transactional } from 'typeorm-transactional';
+import { Subscription } from '../subscription/subscription.entity';
+import { SubscriptionRepository } from '../subscription/subscription.repository';
+import { SubscriptionStripeSyncService, StripeSyncResult } from '../subscription/subscription-stripe-sync.service';
+import { StripeClient } from './stripe.client';
+import {
+  STRIPE_USER_ID_METADATA_KEY,
+  StripeEvent,
+  StripeEventType,
+  StripeSubscription,
+} from './stripe.types';
+import { StripeWebhookEvent } from './stripe-webhook-event.entity';
+import { StripeWebhookEventRepository } from './stripe-webhook-event.repository';
+
+const HANDLED_EVENT_TYPES: string[] = Object.values(StripeEventType);
+
+interface ProcessedEvent {
+  subscription: Subscription;
+  syncResult: StripeSyncResult | null;
+  isTrialWillEnd: boolean;
+}
+
+@Injectable()
+export class StripeWebhookService {
+  private readonly logger = new Logger(StripeWebhookService.name);
+
+  constructor(
+    private readonly stripeClient: StripeClient,
+    private readonly subscriptionRepository: SubscriptionRepository,
+    private readonly webhookEventRepository: StripeWebhookEventRepository,
+    private readonly stripeSync: SubscriptionStripeSyncService
+  ) {}
+
+  /**
+   * Verifies and applies a webhook. Throws on processing failure so Stripe redelivers
+   * it (automatic retry); redeliveries of an applied event are acknowledged and ignored.
+   */
+  async handle(rawBody: Buffer | undefined, signature: string | undefined): Promise<void> {
+    const event = this.stripeClient.constructWebhookEvent(rawBody, signature);
+    if (!HANDLED_EVENT_TYPES.includes(event.type)) return;
+
+    const processed = await this.process(event);
+    if (!processed) return;
+
+    if (processed.syncResult) {
+      this.stripeSync.publishStatusChange(processed.subscription, processed.syncResult);
+    }
+    if (processed.isTrialWillEnd) {
+      this.stripeSync.publishTrialEnding(processed.subscription);
+    }
+  }
+
+  @Transactional({ connectionName: 'billing' })
+  private async process(event: StripeEvent): Promise<ProcessedEvent | null> {
+    if (await this.webhookEventRepository.existsByStripeEventId(event.id)) {
+      this.logger.log(`Stripe event ${event.id} already processed, skipping`);
+      return null;
+    }
+
+    const stripeSubscription = event.data.object as StripeSubscription;
+    const subscription = await this.subscriptionRepository.findOneByStripeSubscriptionId(
+      stripeSubscription.id
+    );
+    if (!subscription) {
+      return this.handleUnknownSubscription(event, stripeSubscription);
+    }
+
+    const eventAt = new Date(event.created * 1000);
+    const isStale = !!subscription.lastStripeEventAt && eventAt < subscription.lastStripeEventAt;
+    let syncResult: StripeSyncResult | null = null;
+    if (!isStale) {
+      syncResult = this.stripeSync.applyStripeState(subscription, stripeSubscription);
+      subscription.lastStripeEventAt = eventAt;
+      await this.subscriptionRepository.save(subscription);
+    }
+    await this.webhookEventRepository.save(
+      new StripeWebhookEvent({ stripeEventId: event.id, type: event.type })
+    );
+
+    return {
+      subscription,
+      syncResult,
+      isTrialWillEnd: event.type === StripeEventType.SubscriptionTrialWillEnd,
+    };
+  }
+
+  /**
+   * Stripe may deliver `created` before the trial request committed locally. Objects
+   * tagged with one of our users are retried (error); anything else is not ours.
+   */
+  private handleUnknownSubscription(
+    event: StripeEvent,
+    stripeSubscription: StripeSubscription
+  ): null {
+    if (stripeSubscription.metadata?.[STRIPE_USER_ID_METADATA_KEY]) {
+      throw new Error(
+        `Subscription ${stripeSubscription.id} from event ${event.id} is not stored yet`
+      );
+    }
+    this.logger.warn(`Ignoring event ${event.id}: subscription ${stripeSubscription.id} is not ours`);
+    return null;
+  }
+}
diff --git a/package/billing/stripe/stripe.client.ts b/package/billing/stripe/stripe.client.ts
new file mode 100644
index 0000000..599cda8
--- /dev/null
+++ b/package/billing/stripe/stripe.client.ts
@@ -0,0 +1,170 @@
+import { Injectable } from '@nestjs/common';
+import { ConfigService } from '@tlc/shared-module/config';
+import { HttpClient, HttpClientException } from '@tlc/shared-module/http-client';
+import { createHmac, timingSafeEqual } from 'crypto';
+import { BillingConfig } from '../config';
+import { StripeClientException, StripeSignatureException } from './stripe.exception';
+import {
+  CreateStripeCustomerInput,
+  CreateStripeTrialInput,
+  STRIPE_USER_ID_METADATA_KEY,
+  StripeCustomer,
+  StripeEvent,
+  StripeSubscription,
+} from './stripe.types';
+
+const STRIPE_API_VERSION = '2024-06-20';
+const REQUEST_TIMEOUT_MS = 10_000;
+const WEBHOOK_TOLERANCE_SECONDS = 300;
+
+type FormValue = string | number | boolean | FormObject | undefined;
+interface FormObject {
+  [key: string]: FormValue;
+}
+
+/**
+ * Stripe REST API client. Owns URLs, authentication, form encoding, idempotency
+ * and webhook signature verification — services only see business operations.
+ */
+@Injectable()
+export class StripeClient {
+  constructor(
+    private readonly httpClient: HttpClient,
+    private readonly configService: ConfigService<BillingConfig>
+  ) {}
+
+  async createCustomer(
+    { userId, email, name }: CreateStripeCustomerInput,
+    idempotencyKey: string
+  ): Promise<StripeCustomer> {
+    return this.post<StripeCustomer>(
+      '/v1/customers',
+      { email, name, metadata: { [STRIPE_USER_ID_METADATA_KEY]: userId } },
+      idempotencyKey
+    );
+  }
+
+  /** Creates a trial that needs no payment method and pauses when it ends without one. */
+  async createTrialSubscription(
+    { userId, customerId, priceId, trialDays }: CreateStripeTrialInput,
+    idempotencyKey: string
+  ): Promise<StripeSubscription> {
+    return this.post<StripeSubscription>(
+      '/v1/subscriptions',
+      {
+        customer: customerId,
+        items: { 0: { price: priceId } },
+        trial_period_days: trialDays,
+        trial_settings: { end_behavior: { missing_payment_method: 'pause' } },
+        metadata: { [STRIPE_USER_ID_METADATA_KEY]: userId },
+      },
+      idempotencyKey
+    );
+  }
+
+  async cancelSubscriptionImmediately(stripeSubscriptionId: string): Promise<StripeSubscription> {
+    return this.request(() =>
+      this.httpClient.delete<StripeSubscription>(
+        this.url(`/v1/subscriptions/${encodeURIComponent(stripeSubscriptionId)}`),
+        this.options()
+      )
+    );
+  }
+
+  async scheduleSubscriptionCancellation(stripeSubscriptionId: string): Promise<StripeSubscription> {
+    return this.post<StripeSubscription>(
+      `/v1/subscriptions/${encodeURIComponent(stripeSubscriptionId)}`,
+      { cancel_at_period_end: true }
+    );
+  }
+
+  /**
+   * Verifies the `Stripe-Signature` header (HMAC-SHA256 over `${timestamp}.${payload}`)
+   * and returns the parsed event.
+   */
+  constructWebhookEvent(rawBody: Buffer | undefined, signatureHeader: string | undefined): StripeEvent {
+    if (!rawBody || !signatureHeader) {
+      throw new StripeSignatureException('Missing webhook payload or signature');
+    }
+    const parts = signatureHeader.split(',').map((part) => part.split('=') as [string, string]);
+    const timestamp = parts.find(([key]) => key === 't')?.[1];
+    const signatures = parts.filter(([key]) => key === 'v1').map(([, value]) => value);
+    if (!timestamp || signatures.length === 0) {
+      throw new StripeSignatureException('Malformed webhook signature header');
+    }
+
+    const secret = this.configService.get('billing.stripe.webhookSecret');
+    const expected = createHmac('sha256', secret)
+      .update(`${timestamp}.${rawBody.toString('utf8')}`)
+      .digest();
+    const isValid = signatures.some((signature) => {
+      const received = Buffer.from(signature, 'hex');
+      return received.length === expected.length && timingSafeEqual(new Uint8Array(received), new Uint8Array(expected));
+    });
+    if (!isValid) {
+      throw new StripeSignatureException('Webhook signature does not match');
+    }
+
+    const ageSeconds = Math.abs(Date.now() / 1000 - Number(timestamp));
+    if (!Number.isFinite(ageSeconds) || ageSeconds > WEBHOOK_TOLERANCE_SECONDS) {
+      throw new StripeSignatureException('Webhook timestamp outside the tolerance window');
+    }
+
+    try {
+      return JSON.parse(rawBody.toString('utf8')) as StripeEvent;
+    } catch {
+      throw new StripeSignatureException('Webhook payload is not valid JSON');
+    }
+  }
+
+  private async post<T extends Record<string, any>>(
+    path: string,
+    params: FormObject,
+    idempotencyKey?: string
+  ): Promise<T> {
+    return this.request(() =>
+      this.httpClient.post<T>(this.url(path), this.encodeForm(params), this.options(idempotencyKey))
+    );
+  }
+
+  private async request<T>(call: () => Promise<T>): Promise<T> {
+    try {
+      return await call();
+    } catch (error) {
+      if (error instanceof HttpClientException) {
+        throw new StripeClientException(`Stripe request failed: ${error.message}`);
+      }
+      throw error;
+    }
+  }
+
+  private url(path: string): string {
+    return `${this.configService.get('billing.stripe.apiUrl')}${path}`;
+  }
+
+  private options(idempotencyKey?: string): Record<string, any> {
+    const apiKey = this.configService.get('billing.stripe.apiKey');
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
+  /** Stripe expects nested params as `a[b][c]=value`. */
+  private encodeForm(params: FormObject, prefix = ''): string {
+    return Object.entries(params)
+      .filter(([, value]) => value !== undefined)
+      .map(([key, value]) => {
+        const name = prefix ? `${prefix}[${key}]` : key;
+        return typeof value === 'object'
+          ? this.encodeForm(value, name)
+          : `${encodeURIComponent(name)}=${encodeURIComponent(String(value))}`;
+      })
+      .join('&');
+  }
+}
diff --git a/package/billing/stripe/stripe.exception.ts b/package/billing/stripe/stripe.exception.ts
new file mode 100644
index 0000000..c347193
--- /dev/null
+++ b/package/billing/stripe/stripe.exception.ts
@@ -0,0 +1,7 @@
+import { DomainException } from '@tlc/shared-lib/common';
+
+/** Stripe could not be reached or rejected the request. */
+export class StripeClientException extends DomainException {}
+
+/** A webhook payload failed signature verification. */
+export class StripeSignatureException extends DomainException {}
diff --git a/package/billing/stripe/stripe.types.ts b/package/billing/stripe/stripe.types.ts
new file mode 100644
index 0000000..cff829a
--- /dev/null
+++ b/package/billing/stripe/stripe.types.ts
@@ -0,0 +1,58 @@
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
+  SubscriptionTrialWillEnd = 'customer.subscription.trial_will_end',
+}
+
+/** Key written to Stripe objects so webhooks can be traced back to a Fakeflix user. */
+export const STRIPE_USER_ID_METADATA_KEY = 'fakeflixUserId';
+
+/** Subset of the Stripe Subscription object that billing relies on (timestamps are unix seconds). */
+export interface StripeSubscription {
+  id: string;
+  customer: string;
+  status: StripeSubscriptionStatus;
+  trial_end: number | null;
+  current_period_start: number;
+  current_period_end: number;
+  cancel_at_period_end: boolean;
+  canceled_at: number | null;
+  ended_at: number | null;
+  metadata: Record<string, string>;
+}
+
+export interface StripeCustomer {
+  id: string;
+}
+
+export interface StripeEvent {
+  id: string;
+  type: string;
+  created: number;
+  data: { object: Record<string, any> };
+}
+
+export interface CreateStripeCustomerInput {
+  userId: string;
+  email: string;
+  name: string;
+}
+
+export interface CreateStripeTrialInput {
+  userId: string;
+  customerId: string;
+  priceId: string;
+  trialDays: number;
+}
diff --git a/package/billing/subscription/__test__/subscription-state-machine.service.spec.ts b/package/billing/subscription/__test__/subscription-state-machine.service.spec.ts
new file mode 100644
index 0000000..87db306
--- /dev/null
+++ b/package/billing/subscription/__test__/subscription-state-machine.service.spec.ts
@@ -0,0 +1,29 @@
+import { Subscription } from '../subscription.entity';
+import { SubscriptionStateMachineService } from '../subscription-state-machine.service';
+import { SubscriptionStatus } from '../subscription.types';
+
+describe('SubscriptionStateMachineService — paused status', () => {
+  const stateMachine = new SubscriptionStateMachineService();
+  const build = (status: SubscriptionStatus) => new Subscription({ status });
+
+  it.each([
+    [SubscriptionStatus.Trialing, SubscriptionStatus.Paused],
+    [SubscriptionStatus.Paused, SubscriptionStatus.Active],
+    [SubscriptionStatus.Paused, SubscriptionStatus.Cancelled],
+  ])('allows %s -> %s', (from, to) => {
+    expect(stateMachine.canTransition(from, to)).toBe(true);
+  });
+
+  it.each([
+    [SubscriptionStatus.Paused, SubscriptionStatus.Trialing],
+    [SubscriptionStatus.Active, SubscriptionStatus.Paused],
+    [SubscriptionStatus.Cancelled, SubscriptionStatus.Paused],
+  ])('rejects %s -> %s', (from, to) => {
+    expect(stateMachine.canTransition(from, to)).toBe(false);
+    expect(() => stateMachine.transition(build(from), to)).toThrow('Invalid subscription status');
+  });
+
+  it('does not grant access to a paused subscription', () => {
+    expect(stateMachine.isAccessGranted(build(SubscriptionStatus.Paused))).toBe(false);
+  });
+});
diff --git a/package/billing/subscription/subscription-already-exists.exception.ts b/package/billing/subscription/subscription-already-exists.exception.ts
new file mode 100644
index 0000000..c4a11f9
--- /dev/null
+++ b/package/billing/subscription/subscription-already-exists.exception.ts
@@ -0,0 +1,9 @@
+import { DomainException } from '@tlc/shared-lib/common';
+import { Subscription } from './subscription.entity';
+
+/** A user may have only one trial/subscription (anti-abuse rule). */
+export class SubscriptionAlreadyExistsException extends DomainException {
+  constructor(readonly existingSubscription: Subscription) {
+    super(`User already has subscription ${existingSubscription.id}`);
+  }
+}
diff --git a/package/billing/subscription/subscription-state-machine.service.ts b/package/billing/subscription/subscription-state-machine.service.ts
index f67ffb9..6ee774f 100644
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
@@ -31,9 +32,12 @@ export class SubscriptionStateMachineService {
     SubscriptionStatus.PastDue,
   ];
 
+  canTransition(from: SubscriptionStatus, to: SubscriptionStatus): boolean {
+    return (this.ALLOWED_TRANSITIONS.get(from) ?? []).includes(to);
+  }
+
   transition(subscription: Subscription, newStatus: SubscriptionStatus): void {
-    const allowed = this.ALLOWED_TRANSITIONS.get(subscription.status) ?? [];
-    if (!allowed.includes(newStatus)) {
+    if (!this.canTransition(subscription.status, newStatus)) {
       throw new BadRequestException(
         `Invalid subscription status transition from "${subscription.status}" to "${newStatus}"`
       );
diff --git a/package/billing/subscription/subscription-stripe-sync.service.ts b/package/billing/subscription/subscription-stripe-sync.service.ts
new file mode 100644
index 0000000..6a68d3c
--- /dev/null
+++ b/package/billing/subscription/subscription-stripe-sync.service.ts
@@ -0,0 +1,61 @@
+import { Injectable, Logger } from '@nestjs/common';
+import { BillingEvents } from '@tlc/shared-module/public-api';
+import type {
+  BillingSubscriptionStatusChangedEvent,
+  BillingTrialEndingEvent,
+} from '@tlc/shared-module/public-api';
+import { EventEmitterService } from '@tlc/shared-module/event';
+import { toSubscriptionState } from '../stripe/stripe-subscription.mapper';
+import { StripeSubscription } from '../stripe/stripe.types';
+import { Subscription } from './subscription.entity';
+import { SubscriptionStatus } from './subscription.types';
+
+export interface StripeSyncResult {
+  previousStatus: SubscriptionStatus;
+}
+
+/**
+ * Stripe is the source of truth for the subscription lifecycle: this service copies
+ * its state onto the local record (bypassing the state machine on purpose) and
+ * publishes the resulting domain events.
+ */
+@Injectable()
+export class SubscriptionStripeSyncService {
+  private readonly logger = new Logger(SubscriptionStripeSyncService.name);
+
+  constructor(private readonly eventEmitter: EventEmitterService) {}
+
+  /** Mutates the subscription; the caller is responsible for persisting it. */
+  applyStripeState(subscription: Subscription, stripeSubscription: StripeSubscription): StripeSyncResult {
+    const previousStatus = subscription.status;
+    Object.assign(subscription, toSubscriptionState(stripeSubscription));
+    subscription.stripeCustomerId = stripeSubscription.customer;
+    subscription.stripeSubscriptionId = stripeSubscription.id;
+    return { previousStatus };
+  }
+
+  publishStatusChange(subscription: Subscription, { previousStatus }: StripeSyncResult): void {
+    if (previousStatus === subscription.status) return;
+    const event: BillingSubscriptionStatusChangedEvent = {
+      userId: subscription.userId,
+      subscriptionId: subscription.id,
+      previousStatus,
+      status: subscription.status,
+    };
+    this.logger.log(
+      `Subscription ${subscription.id} changed from ${previousStatus} to ${subscription.status}`
+    );
+    this.eventEmitter.emit(BillingEvents.SubscriptionStatusChanged, event);
+  }
+
+  publishTrialEnding(subscription: Subscription): void {
+    if (subscription.status !== SubscriptionStatus.Trialing || !subscription.trialEndsAt) return;
+    const event: BillingTrialEndingEvent = {
+      userId: subscription.userId,
+      subscriptionId: subscription.id,
+      trialEndsAt: subscription.trialEndsAt,
+    };
+    this.logger.log(`Trial of subscription ${subscription.id} ends at ${event.trialEndsAt.toISOString()}`);
+    this.eventEmitter.emit(BillingEvents.TrialEnding, event);
+  }
+}
diff --git a/package/billing/subscription/subscription-trial.service.ts b/package/billing/subscription/subscription-trial.service.ts
new file mode 100644
index 0000000..edd41cb
--- /dev/null
+++ b/package/billing/subscription/subscription-trial.service.ts
@@ -0,0 +1,118 @@
+import { BadGatewayException, Injectable, Logger } from '@nestjs/common';
+import { NotFoundDomainException } from '@tlc/shared-lib/common';
+import { HttpClientException } from '@tlc/shared-module/http-client';
+import { PlanRepository } from '../plan/plan.repository';
+import {
+  IdentityUser,
+  IdentityUserClient,
+  IdentityUserUnavailableException,
+} from '../shared/identity-user.client';
+import { StripeClientException } from '../stripe/stripe.exception';
+import { StripeClient } from '../stripe/stripe.client';
+import { StripeSubscription } from '../stripe/stripe.types';
+import { SubscriptionAlreadyExistsException } from './subscription-already-exists.exception';
+import { SubscriptionStripeSyncService } from './subscription-stripe-sync.service';
+import { Subscription } from './subscription.entity';
+import { SubscriptionRepository } from './subscription.repository';
+import { SubscriptionStatus } from './subscription.types';
+
+export const DEFAULT_TRIAL_DAYS = 14;
+
+export interface StartTrialInput {
+  userId: string;
+  priceId: string;
+  trialDays?: number;
+}
+
+@Injectable()
+export class SubscriptionTrialService {
+  private readonly logger = new Logger(SubscriptionTrialService.name);
+
+  constructor(
+    private readonly planRepository: PlanRepository,
+    private readonly subscriptionRepository: SubscriptionRepository,
+    private readonly stripeClient: StripeClient,
+    private readonly identityUserClient: IdentityUserClient,
+    private readonly stripeSync: SubscriptionStripeSyncService
+  ) {}
+
+  /**
+   * Starts a card-less trial. Safe to retry: Stripe calls carry deterministic
+   * idempotency keys, so a retry after a partial failure reuses the Stripe objects
+   * instead of duplicating them, and nothing local is written until Stripe succeeded.
+   */
+  async startTrial({
+    userId,
+    priceId,
+    trialDays = DEFAULT_TRIAL_DAYS,
+  }: StartTrialInput): Promise<Subscription> {
+    const existing = await this.subscriptionRepository.findOneByUserId(userId);
+    if (existing) {
+      throw new SubscriptionAlreadyExistsException(existing);
+    }
+
+    const plan = await this.planRepository.findOneByStripePriceId(priceId);
+    if (!plan) {
+      throw new NotFoundDomainException(`Plan with price ${priceId} not found`);
+    }
+
+    const user = await this.fetchUser();
+    const stripeSubscription = await this.createStripeTrial(user, priceId, trialDays);
+
+    const subscription = new Subscription({
+      plan,
+      userId,
+      status: SubscriptionStatus.Inactive,
+      startDate: new Date(),
+      autoRenew: true,
+    });
+    this.stripeSync.applyStripeState(subscription, stripeSubscription);
+
+    const saved = await this.subscriptionRepository.saveNewIfStripeSubscriptionIsUnused(subscription);
+    if (!saved) {
+      const concurrent = await this.subscriptionRepository.findOneByStripeSubscriptionId(
+        stripeSubscription.id
+      );
+      if (concurrent) throw new SubscriptionAlreadyExistsException(concurrent);
+      throw new BadGatewayException('Could not start the trial, please try again');
+    }
+
+    this.stripeSync.publishStatusChange(subscription, { previousStatus: SubscriptionStatus.Inactive });
+    return subscription;
+  }
+
+  private async fetchUser(): Promise<IdentityUser> {
+    try {
+      return await this.identityUserClient.getCurrentUser();
+    } catch (error) {
+      if (error instanceof HttpClientException || error instanceof IdentityUserUnavailableException) {
+        this.logger.error(`Could not load the user profile: ${error.message}`);
+        throw new BadGatewayException('Could not load the user profile, please try again');
+      }
+      throw error;
+    }
+  }
+
+  private async createStripeTrial(
+    user: IdentityUser,
+    priceId: string,
+    trialDays: number
+  ): Promise<StripeSubscription> {
+    try {
+      const customer = await this.stripeClient.createCustomer(
+        { userId: user.id, email: user.email, name: user.name },
+        `customer:${user.id}:${user.email}`
+      );
+      return await this.stripeClient.createTrialSubscription(
+        { userId: user.id, customerId: customer.id, priceId, trialDays },
+        `trial:${user.id}:${priceId}:${trialDays}`
+      );
+    } catch (error) {
+      if (error instanceof StripeClientException) {
+        this.logger.error(`Stripe trial creation failed: ${error.message}`);
+        throw new BadGatewayException('Payment provider is unavailable, please try again');
+      }
+      throw error;
+    }
+  }
+}
diff --git a/package/billing/subscription/subscription.controller.ts b/package/billing/subscription/subscription.controller.ts
index d744a7d..897b68f 100644
--- a/package/billing/subscription/subscription.controller.ts
+++ b/package/billing/subscription/subscription.controller.ts
@@ -1,10 +1,11 @@
 import {
-  BadRequestException,
   Body,
   Controller,
+  ConflictException,
   Delete,
   Get,
   HttpCode,
+  HttpException,
   HttpStatus,
   InternalServerErrorException,
   NotFoundException,
@@ -17,13 +18,20 @@ import { AuthGuard } from '@tlc/shared-module/auth';
 import { ClsService } from 'nestjs-cls';
 import { plainToInstance } from 'class-transformer';
 import { SubscriptionService } from './subscription.service';
-import { CreateSubscriptionRequestDto, SubscriptionResponseDto } from './subscription.dto';
+import {
+  CreateSubscriptionRequestDto,
+  StartTrialRequestDto,
+  SubscriptionResponseDto,
+} from './subscription.dto';
+import { SubscriptionAlreadyExistsException } from './subscription-already-exists.exception';
+import { SubscriptionTrialService } from './subscription-trial.service';
 import { UserSubscriptionActiveResponseDto } from './user-subscription-active.dto';
 
 @Controller('subscription')
 export class SubscriptionController {
   constructor(
     private readonly subscriptionService: SubscriptionService,
+    private readonly subscriptionTrialService: SubscriptionTrialService,
     private readonly clsService: ClsService
   ) {}
 
@@ -53,6 +61,43 @@ export class SubscriptionController {
     }
   }
 
+  @Post('trial')
+  @UseGuards(AuthGuard)
+  async startTrial(@Body() request: StartTrialRequestDto): Promise<SubscriptionResponseDto> {
+    try {
+      const userId = this.clsService.get('userId');
+      const subscription = await this.subscriptionTrialService.startTrial({ userId, ...request });
+      return this.toResponse(subscription);
+    } catch (error) {
+      if (error instanceof SubscriptionAlreadyExistsException) {
+        throw new ConflictException({
+          statusCode: HttpStatus.CONFLICT,
+          message: 'User already has a trial or subscription',
+          subscription: this.toResponse(error.existingSubscription),
+        });
+      }
+      if (error instanceof NotFoundDomainException) {
+        throw new NotFoundException(error.message);
+      }
+      if (error instanceof HttpException) {
+        throw error;
+      }
+      console.error('Error starting trial', error);
+      throw new InternalServerErrorException();
+    }
+  }
+
+  @Get('me')
+  @UseGuards(AuthGuard)
+  async getMySubscription(): Promise<SubscriptionResponseDto> {
+    const userId = this.clsService.get('userId');
+    const subscription = await this.subscriptionService.getSubscriptionByUserId(userId);
+    if (!subscription) {
+      throw new NotFoundException('User has no subscription');
+    }
+    return this.toResponse(subscription);
+  }
+
   @Get('/user/:userId')
   async getSubscriptionByUserId(userId: string): Promise<SubscriptionResponseDto> {
     const subscription = await this.subscriptionService.getSubscriptionByUserId(userId);
@@ -94,7 +139,7 @@ export class SubscriptionController {
       if (error instanceof NotFoundDomainException) {
         throw new NotFoundException(error.message);
       }
-      if (error instanceof BadRequestException) {
+      if (error instanceof HttpException) {
         throw error;
       }
       throw new InternalServerErrorException();
@@ -120,7 +165,7 @@ export class SubscriptionController {
       if (error instanceof NotFoundDomainException) {
         throw new NotFoundException(error.message);
       }
-      if (error instanceof BadRequestException) {
+      if (error instanceof HttpException) {
         throw error;
       }
       throw new InternalServerErrorException();
@@ -146,10 +191,16 @@ export class SubscriptionController {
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
+  private toResponse(subscription: unknown): SubscriptionResponseDto {
+    return plainToInstance(SubscriptionResponseDto, subscription, {
+      excludeExtraneousValues: true,
+    });
+  }
 }
diff --git a/package/billing/subscription/subscription.dto.ts b/package/billing/subscription/subscription.dto.ts
index 71ca91c..8104fe1 100644
--- a/package/billing/subscription/subscription.dto.ts
+++ b/package/billing/subscription/subscription.dto.ts
@@ -3,9 +3,13 @@ import {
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
 import { SubscriptionStatus } from './subscription.types';
@@ -16,6 +20,20 @@ export class CreateSubscriptionRequestDto {
   readonly planId: string;
 }
 
+export class StartTrialRequestDto {
+  /** Stripe price id of the plan to try. */
+  @IsString()
+  @IsNotEmpty()
+  readonly priceId: string;
+
+  /** Trial length in days (1-30). Defaults to 14. */
+  @IsOptional()
+  @IsInt()
+  @Min(1)
+  @Max(30)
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
+  @IsDateString()
+  @Expose()
+  @IsOptional()
+  readonly currentPeriodEnd: Date | null;
+
+  @IsBoolean()
+  @Expose()
+  @IsNotEmpty()
+  readonly cancelAtPeriodEnd: boolean;
+
+  @IsDateString()
+  @Expose()
+  @IsOptional()
+  readonly canceledAt: Date | null;
 }
 
 export class AddOnResponseDto {
diff --git a/package/billing/subscription/subscription.entity.ts b/package/billing/subscription/subscription.entity.ts
index 759fb75..1ed2f89 100644
--- a/package/billing/subscription/subscription.entity.ts
+++ b/package/billing/subscription/subscription.entity.ts
@@ -49,6 +49,16 @@ export class Subscription extends DefaultEntity<Subscription> {
   @Column({ type: 'timestamp', nullable: true })
   trialEndsAt: Date | null;
 
+  @Column({ type: 'varchar', nullable: true })
+  stripeCustomerId: string | null;
+
+  @Column({ type: 'varchar', nullable: true, unique: true })
+  stripeSubscriptionId: string | null;
+
+  /** Timestamp of the last Stripe event applied; used to discard out-of-order webhooks. */
+  @Column({ type: 'timestamp', nullable: true })
+  lastStripeEventAt: Date | null;
+
   @Column({ type: 'json', nullable: true })
   billingAddress: BillingAddress | null;
 
diff --git a/package/billing/subscription/subscription.repository.ts b/package/billing/subscription/subscription.repository.ts
index 3dc0dd2..6cc49b4 100644
--- a/package/billing/subscription/subscription.repository.ts
+++ b/package/billing/subscription/subscription.repository.ts
@@ -1,10 +1,12 @@
 import { Injectable } from '@nestjs/common';
 import { InjectDataSource } from '@nestjs/typeorm';
 import { DefaultTypeOrmRepository } from '@tlc/shared-module/typeorm';
-import { DataSource, In, LessThanOrEqual } from 'typeorm';
+import { DataSource, In, LessThanOrEqual, QueryFailedError } from 'typeorm';
 import { SubscriptionStatus } from './subscription.types';
 import { Subscription } from './subscription.entity';
 
+const UNIQUE_VIOLATION_CODE = '23505';
+
 @Injectable()
 export class SubscriptionRepository extends DefaultTypeOrmRepository<Subscription> {
   constructor(
@@ -22,6 +24,27 @@ export class SubscriptionRepository extends DefaultTypeOrmRepository<Subscriptio
     });
   }
 
+  async findOneByStripeSubscriptionId(stripeSubscriptionId: string): Promise<Subscription | null> {
+    return this.findOne({ where: { stripeSubscriptionId } });
+  }
+
+  /**
+   * Inserts a new subscription, returning false (instead of throwing) when another
+   * row already uses the same Stripe subscription id — e.g. a concurrent retry.
+   */
+  async saveNewIfStripeSubscriptionIsUnused(subscription: Subscription): Promise<boolean> {
+    try {
+      await this.save(subscription);
+      return true;
+    } catch (error) {
+      const isUniqueViolation =
+        error instanceof QueryFailedError &&
+        (error.driverError as { code?: string } | undefined)?.code === UNIQUE_VIOLATION_CODE;
+      if (isUniqueViolation) return false;
+      throw error;
+    }
+  }
+
   async findActiveByUserIdWithDetails(userId: string): Promise<Subscription | null> {
     return this.findOne({
       where: { userId, status: SubscriptionStatus.Active },
diff --git a/package/billing/subscription/subscription.service.ts b/package/billing/subscription/subscription.service.ts
index 72aebe7..ebbfc99 100644
--- a/package/billing/subscription/subscription.service.ts
+++ b/package/billing/subscription/subscription.service.ts
@@ -1,4 +1,4 @@
-import { BadRequestException, Injectable } from '@nestjs/common';
+import { BadGatewayException, BadRequestException, Injectable, Logger } from '@nestjs/common';
 import { addDays } from 'date-fns';
 import { Transactional } from 'typeorm-transactional';
 import { Subscription } from './subscription.entity';
@@ -7,7 +7,11 @@ import { SubscriptionStatus } from './subscription.types';
 import { NotFoundDomainException } from '@tlc/shared-lib/common';
 import { ClsService } from 'nestjs-cls';
 import { PlanRepository } from '../plan/plan.repository';
+import { StripeClient } from '../stripe/stripe.client';
+import { StripeClientException } from '../stripe/stripe.exception';
+import { StripeSubscription } from '../stripe/stripe.types';
 import { SubscriptionRepository } from './subscription.repository';
+import { SubscriptionStripeSyncService } from './subscription-stripe-sync.service';
 import { SubscriptionStateMachineService } from './subscription-state-machine.service';
 
 @Injectable()
@@ -16,9 +20,13 @@ export class SubscriptionService {
     private readonly planRepository: PlanRepository,
     private readonly subscriptionRepository: SubscriptionRepository,
     private readonly clsService: ClsService,
-    private readonly subscriptionStateMachine: SubscriptionStateMachineService
+    private readonly subscriptionStateMachine: SubscriptionStateMachineService,
+    private readonly stripeClient: StripeClient,
+    private readonly stripeSync: SubscriptionStripeSyncService
   ) {}
 
+  private readonly logger = new Logger(SubscriptionService.name);
+
   @Transactional({ connectionName: 'billing' })
   async createSubscription({ planId }: { planId: string }): Promise<Subscription> {
     const plan = await this.planRepository.findOneById(planId);
@@ -87,6 +95,17 @@ export class SubscriptionService {
       throw new NotFoundDomainException(`Subscription with id ${subscriptionId} not found`);
     }
 
+    if (subscription.stripeSubscriptionId) {
+      if (!this.subscriptionStateMachine.canTransition(subscription.status, SubscriptionStatus.Cancelled)) {
+        throw new BadRequestException(
+          `Cannot cancel subscription with status "${subscription.status}"`
+        );
+      }
+      return this.syncFromStripe(subscription, () =>
+        this.stripeClient.cancelSubscriptionImmediately(subscription.stripeSubscriptionId as string)
+      );
+    }
+
     const now = new Date();
     this.subscriptionStateMachine.transition(subscription, SubscriptionStatus.Cancelled);
     subscription.canceledAt = now;
@@ -109,6 +128,7 @@ export class SubscriptionService {
       SubscriptionStatus.Cancelled,
       SubscriptionStatus.Suspended,
       SubscriptionStatus.Expired,
+      SubscriptionStatus.Paused,
     ];
     if (nonCancellableStatuses.includes(subscription.status)) {
       throw new BadRequestException(
@@ -116,6 +136,12 @@ export class SubscriptionService {
       );
     }
 
+    if (subscription.stripeSubscriptionId) {
+      return this.syncFromStripe(subscription, () =>
+        this.stripeClient.scheduleSubscriptionCancellation(subscription.stripeSubscriptionId as string)
+      );
+    }
+
     subscription.cancelAtPeriodEnd = true;
     await this.subscriptionRepository.save(subscription);
     return subscription;
@@ -141,4 +167,25 @@ export class SubscriptionService {
     await this.subscriptionRepository.save(subscription);
     return subscription;
   }
+
+  /** Runs a Stripe mutation, then mirrors the state Stripe returned onto the local record. */
+  private async syncFromStripe(
+    subscription: Subscription,
+    mutateOnStripe: () => Promise<StripeSubscription>
+  ): Promise<Subscription> {
+    let stripeSubscription: StripeSubscription;
+    try {
+      stripeSubscription = await mutateOnStripe();
+    } catch (error) {
+      if (error instanceof StripeClientException) {
+        this.logger.error(`Stripe update failed for subscription ${subscription.id}: ${error.message}`);
+        throw new BadGatewayException('Payment provider is unavailable, please try again');
+      }
+      throw error;
+    }
+    const result = this.stripeSync.applyStripeState(subscription, stripeSubscription);
+    await this.subscriptionRepository.save(subscription);
+    this.stripeSync.publishStatusChange(subscription, result);
+    return subscription;
+  }
 }
diff --git a/package/billing/subscription/subscription.types.ts b/package/billing/subscription/subscription.types.ts
index 94eba0d..54584e4 100644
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
diff --git a/package/shared/lib/test/tables.enum.ts b/package/shared/lib/test/tables.enum.ts
index bf57ff0..bfdbb91 100644
--- a/package/shared/lib/test/tables.enum.ts
+++ b/package/shared/lib/test/tables.enum.ts
@@ -20,6 +20,7 @@ export enum Tables {
   Discount = 'BillingDiscount',
   SubscriptionDiscount = 'BillingSubscriptionDiscount',
   Payment = 'BillingPayment',
+  StripeWebhookEvent = 'BillingStripeWebhookEvent',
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
index 17d9c1b..c8ac6c5 100644
--- a/package/shared/module/auth/auth.guard.ts
+++ b/package/shared/module/auth/auth.guard.ts
@@ -33,6 +33,7 @@ export class AuthGuard implements CanActivate {
       });
       this.clsService.set('userId', payload.sub);
       this.clsService.set('userRole', payload.role ?? null);
+      this.clsService.set('accessToken', token);
     } catch {
       throw new UnauthorizedException();
     }
diff --git a/package/shared/module/http-client/http.client.ts b/package/shared/module/http-client/http.client.ts
index 43193eb..4d165a9 100644
--- a/package/shared/module/http-client/http.client.ts
+++ b/package/shared/module/http-client/http.client.ts
@@ -21,4 +21,33 @@ export class HttpClient {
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
+
+  async delete<T extends Record<string, any>>(
+    url: string,
+    options: Record<string, any>
+  ): Promise<T> {
+    const { data } = await firstValueFrom(
+      this.httpService.delete<T>(url, options).pipe(
+        catchError((error: AxiosError) => {
+          throw new HttpClientException(`Error deleting data at ${url}: ${error}`);
+        })
+      )
+    );
+    return data;
+  }
 }
diff --git a/package/shared/module/public-api/billing-events.ts b/package/shared/module/public-api/billing-events.ts
new file mode 100644
index 0000000..2deeaf3
--- /dev/null
+++ b/package/shared/module/public-api/billing-events.ts
@@ -0,0 +1,21 @@
+/**
+ * Domain events emitted by the billing module for other modules (e.g. notifications)
+ * to consume through the application event emitter.
+ */
+export const BillingEvents = {
+  SubscriptionStatusChanged: 'billing.subscription.status-changed',
+  TrialEnding: 'billing.subscription.trial-ending',
+} as const;
+
+export interface BillingSubscriptionStatusChangedEvent {
+  userId: string;
+  subscriptionId: string;
+  previousStatus: string;
+  status: string;
+}
+
+export interface BillingTrialEndingEvent {
+  userId: string;
+  subscriptionId: string;
+  trialEndsAt: Date;
+}
diff --git a/package/shared/module/public-api/index.ts b/package/shared/module/public-api/index.ts
index e29ce4f..caa7c27 100644
--- a/package/shared/module/public-api/index.ts
+++ b/package/shared/module/public-api/index.ts
@@ -5,3 +5,4 @@ export * from './billing-public-api.interface';
 export * from './analytics-public-api.interface';
 export * from './content-catalog-public-api.interface';
 
+export * from './billing-events';

```

Node 22 and Yarn 1 are installed and the dependencies are already in place. PostgreSQL 15 and Redis 7 are already running on localhost in this machine with the settings the `.env.local` files expect; do not use Docker. The database starts empty in every session, so run `yarn db:migrate:all` before the e2e tests. The commands are `yarn lint:all`, `yarn test:unit:all` and `yarn test:e2e:all` (one project: `npx nx test:unit billing`). No real Stripe account or key exists here: tests mock Stripe's HTTP API with nock, the way the existing e2e tests mock external APIs. Nobody is available to answer questions.

Review this change.