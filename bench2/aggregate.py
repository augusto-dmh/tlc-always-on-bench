#!/usr/bin/env python3
"""Tables of what was run: aggregate.py > ../results2.md. One table per model column, never mixed.
DeepSeek cost is the tokens at the model's list price (matrix.PRICE); Sonnet's is Claude Code's own list-price
figure (nothing was billed: subscription). Counts, not percentages: the sample is one repetition of two tasks."""
import json
import pathlib

B2 = pathlib.Path(__file__).resolve().parent
PRICE = {"input": 0.66, "cache_read": 0.022, "output": 1.98, "reasoning": 1.98}
VARIANTS = ["plain", "persona", "chain", "openbot-role"]
TASKS = ["M08", "C05"]


def cell(root: pathlib.Path, variant: str, task: str, sonnet: bool):
    f = root / variant / f"{task}-r1" / "result.json"
    if not f.exists():
        return None
    r = json.loads(f.read_text())
    s = r.get("score", {})
    cost = r.get("api_price_usd") if sonnet else sum(r.get(k, 0) * p for k, p in PRICE.items()) / 1e6
    sub = sum(x.get("subagents", 0) for x in r.get("sessions", []))
    return {"resolved": s.get("resolved"), "core": f"{s.get('core_passed')}/{s.get('core_total')}",
            "hidden": f"{s.get('f2p_passed')}/{s.get('f2p_total')}", "p2p": f"{s.get('p2p_passed')}/{s.get('p2p_total')}",
            "cost": cost or 0, "min": r.get("wall_seconds", 0) / 60, "steps": int(r.get("steps", 0)),
            "sessions": len(r.get("sessions", [])), "subagents": sub,
            "fresh": int(r.get("input", 0) + r.get("cache_write", 0)), "cached": int(r.get("cache_read", 0)),
            "out": int(r.get("output", 0) + r.get("reasoning", 0)), "errors": r.get("errors", 0),
            "timed_out": r.get("timed_out"), "crash": "crash" in r, "reused": r.get("reused_from"),
            "handoffs": [h for x in r.get("sessions", []) for h in x.get("handoffs", [])]}


def table(title: str, root: pathlib.Path, sonnet: bool) -> None:
    print(f"## {title}\n")
    print("| Variant | Task | Resolved | Core tests | Hidden tests | Old tests kept | Cost (list price) | Minutes | Model calls | Sessions | Subagents | Input not cached | Cached input | Output |")
    print("|---|---|---|---|---|---|---|---|---|---|---|---|---|---|")
    totals = {}
    for v in VARIANTS:
        for t in TASKS:
            c = cell(root, v, t, sonnet)
            if not c:
                continue
            note = " (proof run)" if c["reused"] else ""
            flag = " TIMED OUT" if c["timed_out"] else (" CRASH" if c["crash"] else "")
            print(f"| {v} | {t}{note} | {'yes' if c['resolved'] else 'no'}{flag} | {c['core']} | {c['hidden']} | {c['p2p']} | ${c['cost']:.2f} | {c['min']:.0f} | {c['steps']} | {c['sessions']} | {c['subagents']} | {c['fresh']:,} | {c['cached']:,} | {c['out']:,} |")
            a = totals.setdefault(v, {"n": 0, "res": 0, "cost": 0, "min": 0})
            a["n"] += 1; a["res"] += bool(c["resolved"]); a["cost"] += c["cost"]; a["min"] += c["min"]
    print("\n| Variant | Tasks resolved | Cost, both tasks | Minutes, both tasks |\n|---|---|---|---|")
    for v, a in totals.items():
        print(f"| {v} | {a['res']} of {a['n']} | ${a['cost']:.2f} | {a['min']:.0f} |")
    print()


table("DeepSeek V4 Pro (opencode; OpenBot for the role bots)", B2 / "runs", False)
table("Claude Sonnet 5.5 (Claude Code, subscription)", B2 / "runs-sonnet", True)
retried = sorted(p.name for p in (B2 / "runs" / "_retried").glob("*")) if (B2 / "runs" / "_retried").exists() else []
print("Retried DeepSeek runs:", retried or "none")
