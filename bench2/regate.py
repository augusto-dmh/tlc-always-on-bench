#!/usr/bin/env python3
"""Rerun the gates of a Stripe bots run on a clean tree (base + patch, fresh install) and record both results.
The workspace of a bots run comes back with node_modules built on the bots' computer (Node 24), which fails here."""
import json
import sys

import lib
import stripe

stripe.setup()
run = lib.B2 / "runs-stripe" / "openbot-role" / f"S01-r{sys.argv[1]}"
tmp = run / "regate"
if tmp.exists():
    lib.docker(run, "rm -rf /work/regate")
stripe.judge_tree(tmp, stripe.base_dir("S01", True), (run / "patch.diff").read_text())
gates = stripe.gates(tmp, run / "score-clean-tree.log")
lib.docker(run, "rm -rf /work/regate")
for name in ("score.json", "result.json"):
    data = json.loads((run / name).read_text())
    s = data if name == "score.json" else data["score"]
    s.setdefault("gates_first_scoring", s["gates"])
    s["gates"], s["gates_ok"], s["p2p_passed"] = gates, len(gates) == 5 and all(gates.values()), sum(gates.values())
    s["gates_note"] = "gates rerun on a clean tree (base + patch, fresh install); log: score-clean-tree.log"
    s["resolved"] = s["gates_ok"] and s["i_met"] == s["i_total"] and s["t_met"] == s["t_total"]
    (run / name).write_text(json.dumps(data, indent=1))
print("clean-tree gates", sys.argv[1], gates)
