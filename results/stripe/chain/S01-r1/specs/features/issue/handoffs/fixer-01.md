# Handoff - fixer

- Fixed: Cancelled is terminal in the webhook (`stripe-webhook.service.ts`); Stripe 404 on cancel is success (`stripe.client.ts`, `stripe.exception.ts` gains `statusCode`); malformed signed event answers 400. Three e2e tests added.
- Left, with reasons: see the plan's `**Fix pass:**` line and decision 12.
- Checked by command: `yarn db:migrate:all`; `npx nx test:e2e billing --skip-nx-cache` 10 suites, 83 tests pass; `npx nx test:unit billing` pass; `npx nx lint:check billing` 0 errors, 2 warnings (as before); prettier on touched files.
- Not done: no build, no identity/other packages, no card, push or PR (standing orders).
