# Reviewer handoff
- HEAD afa0385; tree clean except .specs (ignored). No code changed, no commit.
- Ran: db:migrate:all, test:unit billing, test:e2e billing (83 pass), lint:all (pass).
- Findings: `.specs/features/issue/code-review.md` (B1 idempotency-key replay after compensation, M1 early webhook dropped, M2 Stripe call inside DB tx, L1-L4).
- Next: fix pass. Not done: verify-anchors.sh / per-finding files (single file requested); no card, no browser.
