#!/usr/bin/env python3
"""Tables of round 3: the Stripe task on Sonnet 5.5 (runs-stripe/) and Haiku 5.5 on M07 and C03 (runs-haiku/)."""
import json

import lib

WAYS = ["plain", "chain", "persona", "openbot-role"]


def load(root, way, task):
    out = []
    for rep in "123":
        p = lib.B2 / root / way / f"{task}-r{rep}" / "result.json"
        if p.exists():
            out.append(json.loads(p.read_text()))
    return out


def session_minutes(r):
    return round(sum(s.get("seconds", 0) for s in r.get("sessions", [])) / 60)


print("## Stripe task, Claude Sonnet 5.5 (checklist: 33 implementation checks + 31 test checks, 3 judges, majority)\n")
print("| Way | Run | Checks met (of 64) | Implementation (of 33) | Tests (of 31) | Gates (of 5) | Judges split on | List price | Session minutes | Model calls |")
print("|---|---|---|---|---|---|---|---|---|---|")
for way in WAYS:
    for r in load("runs-stripe", way, "S01"):
        s = r["score"]
        print(f"| {way} | {r['rep']} | {s['i_met'] + s['t_met']} | {s['i_met']} | {s['t_met']} | {sum(s['gates'].values())} | "
              f"{len(s['split_votes'])} | ${r['api_price_usd']:.2f} | {session_minutes(r)} | {r.get('steps')} |")
print("\n| Way | Runs | Checks met, each run | Sum | List price, sum | Session minutes, sum |\n|---|---|---|---|---|---|")
for way in WAYS:
    rs = load("runs-stripe", way, "S01")
    met = [r["score"]["i_met"] + r["score"]["t_met"] for r in rs]
    print(f"| {way} | {len(rs)} | {', '.join(map(str, met))} | {sum(met)} of {64 * len(rs)} | ${sum(r['api_price_usd'] for r in rs):.2f} | {sum(session_minutes(r) for r in rs)} |")
print("\nChecks not met, by run:\n")
for way in WAYS:
    for r in load("runs-stripe", way, "S01"):
        print(f"- {way} r{r['rep']}: {', '.join(r['score']['unmet']) or 'none'}")

print("\n## Claude Haiku 5.5 on M07 and C03 (hidden tests of the real fix)\n")
print("| Way | Task | Run | Resolved | Hidden tests | Old tests | List price | Session minutes | Model calls |")
print("|---|---|---|---|---|---|---|---|---|")
for task in ("M07", "C03"):
    for way in WAYS:
        for r in load("runs-haiku", way, task):
            s = r.get("score", {})
            print(f"| {way} | {task} | {r['rep']} | {'yes' if s.get('resolved') else 'no'} | {s.get('f2p_passed')}/{s.get('f2p_total')} | "
                  f"{s.get('p2p_passed')}/{s.get('p2p_total')} | ${r['api_price_usd']:.2f} | {session_minutes(r)} | {r.get('steps')} |")
