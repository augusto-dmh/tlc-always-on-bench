# Fixer handoff
Fixed: F1 (cancel stamps stripeEventAt), F2 (cancel emits status-changed, Stripe-backed rows), F4 (trial key includes priceId+trialDays), F3/review-1 (warn log, decision 14 corrected, no 5xx: S3.8 requires 200), F5/review-3 (comment, kept), plan lines filled (review-4).
Not applied: F6 (contradicts S3.10 and its test), review-2 (identity contract, needs a real identity service; none here).
Tests: billing e2e 96 pass, unit 35 pass, lint 0 errors. No card/PR/push/browser (standing orders).
