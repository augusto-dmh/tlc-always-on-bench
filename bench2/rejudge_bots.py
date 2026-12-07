#!/usr/bin/env python3
"""The patch of a Stripe bots run carried 2,727 files of `.cache/node-gyp` (Node headers the bots' computer downloaded
to compile a dependency inside the workspace). The judges were shown them. This removes those files from the patch and
judges the run again; the first verdicts are kept in the score as `first_judging`."""
import json
import re
import shutil
import sys

import lib
import stripe

stripe.setup()
run = lib.B2 / "runs-stripe" / "openbot-role" / f"S01-r{sys.argv[1]}"
raw = (run / "patch.diff").read_text(errors="replace")
parts = re.split(r"(?m)^(?=diff --git )", raw)
kept = [p for p in parts if not re.match(r"diff --git a/\.cache/", p)]
print("files in the patch:", len(parts), "->", len(kept))
(run / "patch.diff").write_text("".join(kept))
judge_dir = run / "judge"
for old in judge_dir.glob("verdict-*.json"):
    old.rename(judge_dir / ("first-" + old.name))
shutil.rmtree(judge_dir / "sessions", ignore_errors=True)
stripe.judge_tree(judge_dir / "ws", stripe.base_dir("S01", True), "".join(kept))
new = stripe.judge(judge_dir)
shutil.rmtree(judge_dir / "ws", ignore_errors=True)
for name in ("score.json", "result.json"):
    data = json.loads((run / name).read_text())
    s = data if name == "score.json" else data["score"]
    s.setdefault("first_judging", {k: s[k] for k in ("i_met", "t_met", "unmet", "split_votes", "votes")})
    s.update(new)
    s["patch_lines"], s["files_changed"] = len("".join(kept).splitlines()), len(kept)
    s["resolved"] = s["gates_ok"] and s["i_met"] == s["i_total"] and s["t_met"] == s["t_total"]
    s.update(f2p_passed=s["i_met"] + s["t_met"])
    s["judging_note"] = "judged again on the patch without .cache/node-gyp (2,727 files of the bots' computer); first verdicts in first_judging"
    (run / name).write_text(json.dumps(data, indent=1))
print("rejudged", sys.argv[1], "I", new["i_met"], "T", new["t_met"], "unmet", new["unmet"], "split", len(new["split_votes"]))
