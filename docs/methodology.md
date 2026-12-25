# Methodology

How the runs were set up, graded and priced, and what went wrong along the way. For the results, see the
[README](../README.md).

## Tasks

| Id | Project | What the agent was asked to do | Real change |
|---|---|---|---|
| M08 | Monica | Make contacts created through the API show up in global search | [PR 8141](https://github.com/monicahq/monica/pull/8141) |
| C05 | Coolify | Validate two `coolify.json` fields that the API and the interface already validate | [PR 12705](https://github.com/coollabsio/coolify/pull/12705) |
| M07 | Monica | Add birthday reminders for animals | [PR 8126](https://github.com/monicahq/monica/pull/8126) |
| C03 | Coolify | Stop sharing every environment variable with every container in a Compose project | [PR 12585](https://github.com/coollabsio/coolify/pull/12585) |
| S01 | Fakeflix | Build a Stripe free trial that needs no card, from a product requirements document | [Tech Leads Club benchmark](https://github.com/tech-leads-club/fakeflix/blob/bench-results/.bench/stripe-trial/RESULTS.md) |

M08 and C05 are the "small fixes" in the README. C03 is the "larger change".

## Runs

| Round | Tasks | Model | Setups | Runs |
|---|---|---|---|---:|
| 1 | M08, C05 | DeepSeek V4 Pro | all four, once each | 8 |
| 1 | M08, C05 | Claude Sonnet 5.5 | all but the role bots, once each | 6 |
| 2 | M07, C03 | Claude Sonnet 5.5 | plain session, once each | 2 |
| 2 | M07 | Claude Haiku 5.5 | plain session, once | 1 |
| 2 | C03 | Claude Haiku 5.5 | all four, twice each | 8 |
| 3 | S01 | Claude Sonnet 5.5 | all four, three times each | 12 |

In round 2 the other setups only ran where the plain session failed at least once, which happened only on C03 with Haiku.

DeepSeek sessions ran in opencode and Claude sessions in Claude Code. The bots ran in OpenBot. Because the tool changes
with the model, compare setups within a model, not one model with another.

## Setups

- **Plain session:** the request and nothing else.
- **Skill chain:** five sessions, using [`tlc-spec-lean`](https://github.com/tech-leads-club/agent-skills) (CC-BY-4.0)
  to plan, build and verify, and `cdv-code-review` from [cdv-harness](https://github.com/Clube-do-Valor/cdv-harness)
  v0.5.0 to review. A script plays the part of the developer: no questions are answered and the plan is approved
  automatically.
- **Personas:** an engineer builds, a reviewer and a QA each get the diff with a summary, and the engineer fixes.
- **Role bots:** three OpenBot bots with the same persona texts. The engineer gets the request and is told to hand the
  work to the other two before finishing.

The exact texts are in [`bench2/variants.py`](../bench2/variants.py) and [`bench2/personas/`](../bench2/personas/).

## A run, step by step

1. The repository is copied at the commit before the real change, with its git history erased.
2. The agent gets the request. For the pull requests, that is the issue without its comments, plus a short description
   of the interface the hidden tests expect.
3. GitHub is blocked. Each session has a 75-minute limit.
4. The result is graded.

## Grading

**Pull requests.** The maintainers' test files are copied over the agent's work and run. A task is solved when every new
test passes and no existing test breaks.

**Stripe feature.** There are two parts:

- The project's own five gates: migrations, build, lint, unit tests and end-to-end tests. All 12 runs passed all five.
- A fixed list of 64 checks from the Tech Leads Club benchmark, 33 on the implementation and 31 on the tests. Three
  fresh Sonnet 5.5 sessions, not told which setup wrote the code, judge each check. The majority wins.

The judge was tested on known code first:

| Code | Checks passed |
|---|---:|
| Reference implementation | 63 / 64 |
| Only the first of its three pull requests | 31 / 64 |
| Untouched repository | 0 / 64 |

**The requirement only the chain met.** Check `P1-ENDBEHAVIOR-AC2` asks that a paused subscription is not charged and has
no open invoice. All setups used Stripe's pause option, but only the chain's three runs also tested that no invoice or
payment is created. In all three, the plan had written that behavior down.

## Cost

Cost is tokens used × the model's public API price, subagents included. The Claude runs used a subscription, so nothing
was charged at those prices.

## Known problems

**Affecting how to read the numbers**

- **A second model in the bot runs.** All five bot runs on Claude are flagged `OTHER MODEL USED`: Haiku appears next to
  Sonnet in the Stripe runs, and Sonnet next to Haiku in the C03 runs. The logs do not split tokens by model. Comparing
  recorded cost with the cost of the logged tokens puts the extra calls at about 2–3% of cost on Stripe and roughly
  9–14% on C03.
- **One cost is understated.** In the second Haiku run with personas, the QA session hit the 75-minute limit and was
  recorded at $0. Its logged tokens are worth about $0.12.
- **One expensive outlier.** Monica has a skill that translates the changelog using subagents. In one Sonnet run with
  personas it started eight of them, and that run cost $6.96 of the $8.40 total.
- **Bots do not always split the work.** On M08 with DeepSeek, the engineer bot never called the reviewer or the QA.
- **Reused runs.** Three of the eight DeepSeek runs come from the trial phase (`reused_from` in `result.json`).

**Affecting the Stripe runs**

- Dependencies were missing at the start although the prompt said they were installed. Each session-based run had to
  install them. The bots were told to install them.
- The bots read the request from a file, because OpenBot limits message length. They ran on Node 24 and PostgreSQL 16;
  the sessions ran on Node 22 and PostgreSQL 15.
- Bot runs were graded a second time, after files generated by the bots' computer were removed from their code. This
  raised their total from 180 to 182 of 192. The earlier verdicts are kept next to the final ones.

**Fixed during the benchmark**

- OpenBot needed three changes to work with DeepSeek: the context window size, a 60-second silence timeout, and the
  removal of its web search tools.
- One bot run was discarded and repeated because the script ended the turn too early. It is kept in
  [`results/deepseek/_discarded/`](../results/deepseek/_discarded/).

## What is in each run folder

| File | Contents |
|---|---|
| `result.json` | Tokens, time and sessions |
| `score.json` | The grade |
| `patch.diff` | Everything the agent changed |
| `sessions/*.prompt.md` | The exact prompt of each session |
| `sessions/*.result.json` | Usage and final answer of each session |
| `specs/` | Skill chain only: the plan, reviews and handoff notes |
| `judge/` | Stripe only: the verdicts of the three judges |

Raw event logs are not included.

## Running it again

The code expects the folder layout of the machine it was written on, so plan to adapt paths. You need:

- Docker, with the images built from `monica/env/Dockerfile` and `fakeflix/env/Dockerfile`
- clones of the projects in `monica/repo`, `coolify/repo` and `~/projects/fakeflix`
- opencode with a key in `bench2/secrets/opencode.env` for DeepSeek, or Claude Code for Claude
- a local OpenBot for the role bots

| Script | What it runs |
|---|---|
| `bench2/matrix.py` | Round 1 on DeepSeek, with a spending cap |
| `bench2/sonnet_matrix.py` | Round 1 on Sonnet |
| `bench2/sonnet_round2.py`, `haiku_round.py`, `haiku_bots.py` | Round 2 |
| `bench2/stripe.py`, `stripe_bots.py` | Round 3 |
| `bench2/aggregate.py`, `aggregate3.py` | The result tables |
| `charts/readme_chart.py` | The README chart |
