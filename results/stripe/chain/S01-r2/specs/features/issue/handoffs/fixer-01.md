# Handoff - fixer

- Fixed (see plan `**Fix pass:**` line): idempotency replay after compensation, webhook-before-save race (503 within 10 min), Stripe call moved out of the webhook transaction, mapStripeStatus inside the compensating try, cancel tolerant of already-cancelled (resource_missing), Nest Logger in the controller, six test gaps closed (89 e2e tests).
- Left, with reasons: L3 deploy env vars (rollout note), facade Trialing test (low risk), yarn.lock churn (offline), webhook mapStripeStatus throw (intentional loud failure).
- Checked by command: `nx test:e2e billing` 9 suites / 89 passed (fresh), `nx test:unit billing` 14 passed, `nx lint:check billing` ok, `nx build billing-api` ok, prettier on changed files. Other projects not run. Tree clean after commit.
- Not done: card, PR, push, browser (standing order 4).
