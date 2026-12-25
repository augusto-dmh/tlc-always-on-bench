# tlc-always-on-bench

**Does a team of AI agents write better code than a single session?**

This benchmark gives the same coding task to one plain agent session and to three multi-step setups, including a team
of always-on bots with an engineer, a reviewer and a QA. It then compares what each one delivers, what it costs and how
long it takes.

**Mostly, no.** Across 37 runs on 5 real tasks, splitting the work by role never gave better results than the
plain session. A chain of skills that starts with a written plan scored slightly higher on the largest task, at 2.7× the
cost.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="charts/results-dark.svg">
  <img alt="Checks passed and cost per run on the Stripe feature. Plain session: 62, 61, 61 of 64, $1.36. Skill chain: 64, 63, 62, $3.69. Personas: 60, 57, 61, $2.93. Role bots: 60, 60, 62, $4.57." src="charts/results-light.svg">
</picture>

[All results](results/) · [Methodology](docs/methodology.md) · [Full write-up (Portuguese)](POST.md)

## What was compared

| Setup | How it works | Sessions |
|---|---|:---:|
| **Plain session** | One agent, from request to commit | 1 |
| **Skill chain** | Plan → build → verify → code review → fix, passing on the plan and the builder's notes | 5 |
| **Personas** | Engineer → reviewer and QA → engineer fixes, passing on the diff and a summary | 4 |
| **Role bots** | The same three personas as bots on OpenBot, sharing one computer | 3 bots |

## Results

### Large feature: Stripe free trial

Claude Sonnet 5.5, three runs per setup. Each run is graded on 64 checks.

| Setup | Average score | Cost per run | Time per run |
|---|---:|---:|---:|
| Plain session | 61.3 / 64 | **$1.36** | **20 min** |
| Skill chain | **63.0 / 64** | $3.69 | 34 min |
| Personas | 59.3 / 64 | $2.93 | 37 min |
| Role bots | 60.7 / 64 | $4.57 | **20 min** |

- **The scores are close.** Regrading the bots' code moved each run by 1 or 2 checks, about the size of the gap between the
  plain session and the chain.
- **The written plan made one clear difference.** Only the chain guaranteed and tested that a paused subscription is
  never billed, and it did so in all three runs. The other nine runs left that to Stripe's settings, untested.

### Bug fixes and smaller features

Each cell shows tasks solved and average cost per run.

| Tasks | Model | Plain session | Skill chain | Personas | Role bots |
|---|---|---:|---:|---:|---:|
| 2 small fixes | Sonnet 5.5 | 2 of 2 · **$0.38** | 2 of 2 · $2.70 | 2 of 2 · $4.20 | not run |
| 2 small fixes | DeepSeek V4 Pro | 2 of 2 · **$1.05** | 2 of 2 · $1.58 | 2 of 2 · $1.97 | 2 of 2 · $1.16 |
| 1 larger change, run twice | Haiku 5.5 | 1 of 2 · **$1.44** | 0 of 2 · $4.79 | 1 of 2 · $2.26 | 0 of 2 · $2.00 |

- **On small fixes, every setup worked.** The extra steps only made them more expensive.
- **On a smaller model, more process did not help.** The chain cost the most and solved neither run.
- **Three more runs used only the plain session,** on larger changes. It solved all three, so the other setups were not
  tried there.

## How it works

1. **Real tasks.** Four merged pull requests from [Monica](https://github.com/monicahq/monica) and
   [Coolify](https://github.com/coollabsio/coolify), plus the Stripe feature from the
   [Tech Leads Club benchmark](https://github.com/tech-leads-club/fakeflix/blob/bench-results/.bench/stripe-trial/RESULTS.md).
2. **Same starting point.** Every setup gets the same request and the code as it was before the real change. Git history
   is erased and GitHub is blocked, so the agent cannot look up the answer.
3. **No human help.** Each run goes from request to finished code unattended.
4. **Independent grading.** For the pull requests, the maintainers' own tests, which the agent never sees, must pass
   without breaking existing ones. For Stripe, the project's build and tests must pass, and three AI judges who do not
   know which setup wrote the code vote on each check.

Costs are tokens used × the model's public API price.

## Limits

- **Small sample.** One to three runs per setup and task: enough to spot large gaps, not to rank close results.
- **One large task.** The Stripe result may not hold for other features.
- **Planning and role-splitting are not separated.** Only the skill chain had a planning step.
- **It tests bots as a team of roles, not everything bots do.** Reacting to outside events and remembering work over
  weeks were not measured.
- **Bots on Claude were not limited to one model.** They also made some calls to a second Claude model, about 2–3% of
  their cost on the Stripe task.

## Explore the runs

Every run in [`results/`](results/) includes the exact prompts, the code the agent wrote, its score and its token usage.
Start with the run-by-run tables: [small fixes](results/tables.md) and [Stripe and Haiku](results/tables-round3.md).

The runner is in [`bench2/`](bench2/). It was built for one machine and is not a packaged tool; the
[methodology](docs/methodology.md#running-it-again) lists what it needs.

## License

Code is [MIT](LICENSE). Issue texts and diffs taken from Monica (AGPL-3.0) and Coolify (Apache-2.0) keep their original
licenses.
