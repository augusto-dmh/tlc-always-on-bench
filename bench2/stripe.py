#!/usr/bin/env python3
"""The Tech Leads Club Stripe task (tech-leads-club/fakeflix, `.bench/stripe-trial`) on this benchmark's runner.

    stripe.py run <plain|persona|chain> <rep>      one measured run, results in bench2/runs-stripe/
    stripe.py judge-proof                          grade the upstream implementation and the untouched base

The request is the PRD of that benchmark. The score is not hidden tests: it is the repository's own gates run in the
container (migrations, build, lint, unit, e2e) plus the frozen checklist of that benchmark (33 implementation checks
and 31 test checks), each check graded by three fresh judge sessions that do not know which way wrote the code; a
check counts as met when two of the three say so. The judge is always Claude Sonnet 5.5.
The benchmark's own material (PRD folder, evaluator and planner definitions, its spec skill) is removed from the
workspace, so the agent sees the repository and the PRD text only.
"""
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

import lib
import sonnet
import variants

FAKEFLIX = pathlib.Path.home() / "projects" / "fakeflix"
BASE = "62f007ae"                       # the commit the Tech Leads Club Grok campaign started from
REFERENCE = ("5a1b81e^", "6314a91")     # upstream implementation, PRs 112-114 (later reverted in 115)
BENCH_MATERIAL = [".bench", ".cursor/agents", ".agents/skills/bench-run", ".agents/skills/spec-driven-eval",
                  ".agents/skills/tlc-spec-driven", "scripts/clean-session.sh", "scripts/bench-usage.py"]
JUDGE_MODEL = "claude-sonnet-5-5"
JUDGES = 3
# Graded checks per acceptance criterion (implementation checks, test checks): the baseline's own count table.
COUNTS = {"P0-START-AC1": (4, 3), "P0-START-AC2": (2, 3), "P0-START-AC3": (2, 3), "P0-START-AC4": (1, 2),
          "P0-START-AC5": (2, 2), "P0-STATUS-AC1": (2, 2), "P0-STATUS-AC2": (2, 1), "P0-STATUS-AC3": (1, 1),
          "P0-CANCEL-AC1": (2, 2), "P0-CANCEL-AC2": (3, 2), "P0-CANCEL-AC3": (2, 1), "P0-CANCEL-AC4": (1, 1),
          "P1-WARN-AC1": (3, 3), "P1-WARN-AC2": (1, 1), "P1-WARN-AC3": (1, 1), "P1-ENDBEHAVIOR-AC1": (2, 1),
          "P1-ENDBEHAVIOR-AC2": (2, 2)}
CHECKS = [f"{ac}/{kind}{n}" for ac, (i, t) in COUNTS.items() for kind, count in (("I", i), ("T", t)) for n in range(1, count + 1)]

lib.IMAGE = "fakeflix-bench:node22"
lib.INSTALL = "set -e\nyarn install --frozen-lockfile --network-timeout 600000 >/tmp/yarn.log 2>&1 || { tail -30 /tmp/yarn.log; exit 1; }\n"
lib.FACTS["fakeflix"] = (
    "Node 22 and Yarn 1 are installed and the dependencies are already in place. PostgreSQL 15 and Redis 7 are already "
    "running on localhost in this machine with the settings the `.env.local` files expect; do not use Docker. The "
    "database starts empty in every session, so run `yarn db:migrate:all` before the e2e tests. The commands are "
    "`yarn lint:all`, `yarn test:unit:all` and `yarn test:e2e:all` (one project: `npx nx test:unit billing`). No real "
    "Stripe account or key exists here: tests mock Stripe's HTTP API with nock, the way the existing e2e tests mock "
    "external APIs.")


def git_show(ref: str) -> str:
    return subprocess.run(["git", "-C", str(FAKEFLIX), "show", ref], capture_output=True, text=True, check=True).stdout


def task(task_id: str) -> dict:
    return {"id": "S01", "project": "fakeflix", "repo_dir": str(FAKEFLIX), "base": BASE, "interface": "", "core": None,
            "issue_title": "Implement this product requirements document (PRD)",
            "issue_body": git_show(f"{BASE}:.bench/stripe-trial/PRD.md")}


def strip_bench(tree: pathlib.Path) -> None:
    for p in BENCH_MATERIAL:
        target = tree / p
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()


def export(ref: str, out: pathlib.Path) -> None:
    out.mkdir(parents=True)
    env = dict(os.environ, GIT_INDEX_FILE=str(out.parent / f".{out.name}.index"))
    subprocess.run(["git", "-C", str(FAKEFLIX), "--work-tree", str(out), "read-tree", ref], check=True, env=env)
    subprocess.run(["git", "-C", str(FAKEFLIX), "--work-tree", str(out), "checkout-index", "-a", "-f"], check=True, env=env)
    os.unlink(env["GIT_INDEX_FILE"])
    strip_bench(out)


def git(tree: pathlib.Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", "-C", str(tree), "-c", "user.name=bench", "-c", "user.email=bench@example.invalid", *args],
                          capture_output=True, text=True)


def base_dir(task_id: str, harness: bool) -> pathlib.Path:
    """The repository at the base commit without the benchmark's own material: fresh history, dependencies installed."""
    out = lib.B2 / "bases" / "S01-h"
    if (out / ".bench-ready").exists():
        return out
    if out.exists():
        lib.docker(out.parent, f"rm -rf /work/{out.name}")
    export(BASE, out)
    git(out, "init", "-q", "-b", "main")
    git(out, "add", "-A")
    git(out, "commit", "-q", "-m", "Starting point")
    res = lib.docker(out, lib.INSTALL, timeout=3600)
    if res.returncode != 0:
        raise RuntimeError("install failed: " + (res.stdout + res.stderr)[-800:])
    lib.docker(out, "chown -R %d:%d /work" % (os.getuid(), os.getgid()))
    (out / ".git" / "info" / "exclude").write_text(".bench-ready\n.specs/\n")
    (out / ".bench-ready").write_text("ok")
    return out


def repo_setup_note(t: dict, harness: bool) -> str:
    return (" The repository's own instructions for coding agents are in AGENTS.md (with the documents in docs/ and the "
            "skills in .agents/skills/); read them before you start.")


GATES = r"""
cd /work
gate() { local n=$1; shift; "$@" >/tmp/$n.log 2>&1; local e=$?; echo "GATE $n $e"; tail -25 /tmp/$n.log | sed "s/\x1b\[[0-9;]*m//g"; }
yarn install --frozen-lockfile --network-timeout 600000 >/tmp/install.log 2>&1 || yarn install --network-timeout 600000 >/tmp/install.log 2>&1
gate migrate yarn -s db:migrate:all
gate build npx nx run-many --target=build --all --skip-nx-cache
gate lint yarn -s lint:all --skip-nx-cache
gate unit yarn -s test:unit:all --skip-nx-cache
gate e2e yarn -s test:e2e:all --skip-nx-cache
"""


def gates(ws: pathlib.Path, log: pathlib.Path) -> dict:
    res = lib.docker(ws, GATES, timeout=3600)
    log.write_text((res.stdout or "") + (res.stderr or ""))
    out = {}
    for line in (res.stdout or "").splitlines():
        if line.startswith("GATE "):
            _, name, code = line.split()
            out[name] = code == "0"
    return out


JUDGE_PROMPT = """You grade one implementation of a product requirements document against a frozen checklist. You do not
change any file of the repository and you do not run its tests; you read code.

- The requirements: `.judge/PRD.md`.
- The frozen checklist: `.judge/baseline.md`. Use it as written. Do not add, split, merge or reinterpret checks.
- The implementation under review is the last commit of the repository in the current directory: `git diff HEAD~1 HEAD`
  (`git diff --stat HEAD~1 HEAD` first). Everything before that commit already existed.

Grade every graded check of every in-scope acceptance criterion: the implementation checks (I-checks) and the test
checks (T-checks). The check ids are `<criterion>/I<n>` and `<criterion>/T<n>`, numbered in the order the graded checks
appear under that criterion in the checklist (checks marked not applicable, not graded or not scored have no id). The
complete list of ids you must return is in `.judge/ids.json`.

Rules:
1. A check is MET only with evidence you opened yourself: a file and line that does what the check says. For a T-check
   the evidence is a test that asserts the thing, at the level the check names (unit, e2e or outcome), not a test that
   merely runs the code.
2. Before you mark a check UNMET, search the whole diff and the repository for it under other names.
3. Where a check names a field of a payload or a response, open the object that is built and find the field in it.
4. A borderline check is UNMET.
5. Follow the notes of the checklist on `T-outcome` and on the wiring checks exactly.

When you are done, write `.judge/verdict.json` and nothing else in the repository, in this shape:
{"checks": [{"id": "P0-START-AC1/I1", "verdict": "MET" or "UNMET", "evidence": "path:line and one sentence"}]}
with one entry for every id of `.judge/ids.json`. Then answer with one line: the number of checks MET and UNMET.
"""


def judge_tree(out: pathlib.Path, before: pathlib.Path, patch: str) -> None:
    """A clean repository with two commits: the starting point, then the implementation, without any trace of the way
    that produced it (the plan folder and the vendored skills of the chain are left out)."""
    if out.exists():
        shutil.rmtree(out)
    subprocess.run(["git", "clone", "-q", str(before), str(out)], check=True)
    (out / "impl.patch").write_text(patch)
    res = git(out, "apply", "--exclude=.specs/*", "--exclude=.claude/*", "--exclude=CLAUDE.md", "--whitespace=nowarn", "impl.patch")
    if res.returncode != 0:
        raise RuntimeError("the patch does not apply for the judge: " + res.stderr[-500:])
    (out / "impl.patch").unlink()
    git(out, "add", "-A")
    git(out, "commit", "-q", "-m", "Implementation")


def judge(judge_dir: pathlib.Path) -> dict:
    """Three fresh judge sessions on judge_dir/ws; a check is met when at least two say so."""
    ws = judge_dir / "ws"
    (ws / ".git" / "info" / "exclude").write_text(".judge/\n")
    votes, sessions = {c: [] for c in CHECKS}, []
    producer = sonnet.MODEL
    sonnet.MODEL = JUDGE_MODEL
    try:
        for n in range(1, JUDGES + 1):
            if (ws / ".judge").exists():
                shutil.rmtree(ws / ".judge")
            (ws / ".judge").mkdir()
            (ws / ".judge" / "PRD.md").write_text(git_show(f"{BASE}:.bench/stripe-trial/PRD.md"))
            (ws / ".judge" / "baseline.md").write_text(git_show(f"{BASE}:.bench/stripe-trial/evaluations/_ac-baseline.md"))
            (ws / ".judge" / "ids.json").write_text(json.dumps(CHECKS, indent=1))
            s = sonnet.session(judge_dir, f"judge-{n}", JUDGE_PROMPT, timeout=45 * 60)
            sessions.append({k: s.get(k) for k in ("name", "seconds", "api_price_usd", "errors", "timed_out", "steps")})
            try:
                got = {c["id"]: c for c in json.loads((ws / ".judge" / "verdict.json").read_text())["checks"]}
            except Exception as exc:
                sessions[-1]["unreadable"] = repr(exc)[:200]
                got = {}
            (judge_dir / f"verdict-{n}.json").write_text(json.dumps(got, indent=1))
            for c in CHECKS:
                votes[c].append((got.get(c) or {}).get("verdict") == "MET")
    finally:
        sonnet.MODEL = producer
    need = JUDGES // 2 + 1
    met = {c: sum(v) >= need for c, v in votes.items()}
    out = {"i_met": len([c for c in CHECKS if "/I" in c and met[c]]), "i_total": len([c for c in CHECKS if "/I" in c]),
           "t_met": len([c for c in CHECKS if "/T" in c and met[c]]), "t_total": len([c for c in CHECKS if "/T" in c]),
           "unmet": [c for c in CHECKS if not met[c]], "split_votes": [c for c, v in votes.items() if 0 < sum(v) < JUDGES],
           "votes": {c: sum(v) for c, v in votes.items()}, "judge_sessions": sessions,
           "judge_price_usd": round(sum(s.get("api_price_usd") or 0 for s in sessions), 4)}
    shutil.rmtree(ws / ".judge", ignore_errors=True)
    return out


def score(task_id: str, run_dir: pathlib.Path) -> dict:
    ws = run_dir / "ws"
    patch = lib.collect_patch(run_dir)
    out = {"task": "S01", "patch_lines": len(patch.splitlines()),
           "files_changed": len([l for l in patch.splitlines() if l.startswith("+++ b/")])}
    out["gates"] = gates(ws, run_dir / "score.log")
    out["gates_ok"] = len(out["gates"]) == 5 and all(out["gates"].values())
    judge_dir = run_dir / "judge"
    judge_dir.mkdir(exist_ok=True)
    judge_tree(judge_dir / "ws", base_dir("S01", True), patch)
    out.update(judge(judge_dir))
    shutil.rmtree(judge_dir / "ws", ignore_errors=True)
    out["resolved"] = out["gates_ok"] and out["i_met"] == out["i_total"] and out["t_met"] == out["t_total"]
    # the names the round driver prints
    out.update(f2p_passed=out["i_met"] + out["t_met"], f2p_total=out["i_total"] + out["t_total"],
               p2p_passed=sum(out["gates"].values()), p2p_total=5)
    (run_dir / "score.json").write_text(json.dumps(out, indent=1))
    return out


def setup() -> None:
    lib.task = task
    lib.base_dir = base_dir
    lib.score = score
    variants.repo_setup_note = repo_setup_note
    sonnet.RUNS = lib.B2 / "runs-stripe"
    sonnet.SEVEN_DAY_STOP = 0.60


def judge_proof() -> None:
    """Does the judge tell a full implementation from none? Grades the upstream implementation and the untouched base."""
    root = lib.B2 / "runs-stripe" / "_judge-proof"
    for name, refs in (("reference", REFERENCE), ("empty", (BASE, BASE)), ("partial", ("5a1b81e^", "5a1b81e"))):
        d = root / name
        if (d / "result.json").exists():
            print(name, (d / "result.json").read_text()[:400])
            continue
        if d.exists():
            shutil.rmtree(d)
        d.mkdir(parents=True)
        ws = d / "ws"
        export(refs[0], ws)
        git(ws, "init", "-q", "-b", "main")
        git(ws, "add", "-A")
        git(ws, "commit", "-q", "-m", "Starting point")
        after = d / "after"
        export(refs[1], after)
        subprocess.run(["rsync", "-a", "--delete", "--exclude=.git", f"{after}/", f"{ws}/"], check=True)
        shutil.rmtree(after)
        git(ws, "add", "-A")
        git(ws, "commit", "-q", "--allow-empty", "-m", "Implementation")
        result = judge(d)
        (d / "result.json").write_text(json.dumps(result, indent=1))
        shutil.rmtree(ws, ignore_errors=True)
        print(name, f"I {result['i_met']}/{result['i_total']} T {result['t_met']}/{result['t_total']}",
              "split:", len(result["split_votes"]), "unmet:", result["unmet"], f"judge price ${result['judge_price_usd']}", flush=True)


def main() -> None:
    setup()
    if sys.argv[1] == "judge-proof":
        judge_proof()
    elif sys.argv[1] == "run":
        r = sonnet.run_cell("S01", sys.argv[2], sys.argv[3], "--keep" in sys.argv)
        s = r.get("score", {})
        print(f"stripe {sys.argv[2]} r{sys.argv[3]}: gates={s.get('gates')} I {s.get('i_met')}/{s.get('i_total')} "
              f"T {s.get('t_met')}/{s.get('t_total')} price=${r.get('api_price_usd')} judge=${s.get('judge_price_usd')} "
              f"sec={r.get('seconds')} crash={r.get('crash', '')[-300:]}", flush=True)
    else:
        sys.exit(__doc__)


if __name__ == "__main__":
    main()
