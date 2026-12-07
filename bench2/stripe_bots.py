#!/usr/bin/env python3
"""The role bots (variants.openbot_role) on the Stripe task, with OpenBot signed in to the Claude subscription.

    stripe_bots.py <rep>

Three always-on Bots (engineer, reviewer, QA) on claude-sonnet-5-5 through OpenBot's Claude plan engine
(`agent-claude-plan`, built from openbot/agent-claude-sdk with one added log line per finished model query).
Usage is read from that engine's log (`BENCH_USAGE` lines) for the time of the turn. The score is stripe.score.
Result: bench2/runs-stripe/openbot-role/S01-r<rep>/result.json.
"""
import json
import subprocess
import sys
import time
import traceback

import lib
import sonnet
import stripe
import variants
from variants import ob

ENGINE = "openbot-agent-claude-plan-1"
MODEL = "claude-sonnet-5-5"


def ready() -> None:
    """Mechanics before a run: no Automatic Learning, no web search apps, upstream unreachable, services up, empty database."""
    if ob.learning()["settings"]["enabled"]:
        ob.learning(False)
    if MODEL not in [m.get("id") for m in ob.api("GET", "/model-catalogue")["models"]]:
        raise RuntimeError("OpenBot does not list " + MODEL)
    if [a["id"] for a in ob.api("GET", "/apps")["apps"] if a["id"] in ("exa", "firecrawl", "parallel")]:
        raise RuntimeError("the web search apps are back: remove them so a Bot cannot read the real implementation")
    hosts = " ".join(h for h in lib.NO_UPSTREAM if h != "--add-host").replace(":0.0.0.0", "")
    cmd = (f"grep -q bench-block /etc/hosts || echo '0.0.0.0 {hosts} # bench-block' >> /etc/hosts; "
           "git config --global --replace-all safe.directory '*'; V=$(ls /usr/lib/postgresql); "
           "pg_ctlcluster $V main start >/dev/null 2>&1; pgrep redis-server >/dev/null || redis-server --daemonize yes --save '' --loglevel warning >/dev/null; "
           "sleep 3; su postgres -c \"psql -qc 'drop database if exists fakeflix_test'\" && su postgres -c \"psql -qc 'create database fakeflix_test'\" "
           "&& redis-cli flushall >/dev/null && PGPASSWORD=postgres psql -h localhost -U postgres -d fakeflix_test -tAc 'select 1'")
    res = subprocess.run(["docker", "exec", "-u", "0", ob.computer_container(), "bash", "-c", cmd], capture_output=True, text=True)
    if res.returncode != 0 or res.stdout.strip().splitlines()[-1:] != ["1"]:
        raise RuntimeError("computer setup failed: " + (res.stdout + res.stderr)[-500:])


def engine_usage(since: float, until: float) -> dict:
    log = subprocess.run(["docker", "logs", "--since", str(int(since) - 5), ENGINE], capture_output=True, text=True)
    out = {"input": 0, "output": 0, "cache_read": 0, "cache_write": 0, "steps": 0, "api_price_usd": 0.0, "models": set(), "query_errors": 0}
    for line in (log.stdout + log.stderr).splitlines():
        if not line.startswith("BENCH_USAGE "):
            continue
        d = json.loads(line[12:])
        if not since <= d["ts"] <= until + 30:
            continue
        u = d.get("usage") or {}
        out["input"] += u.get("input_tokens") or 0
        out["output"] += u.get("output_tokens") or 0
        out["cache_read"] += u.get("cache_read_input_tokens") or 0
        out["cache_write"] += u.get("cache_creation_input_tokens") or 0
        out["steps"] += 1
        out["api_price_usd"] += d.get("cost") or 0
        out["models"] |= set((d.get("model_usage") or {}).keys())
        out["query_errors"] += 1 if d.get("is_error") else 0
    out["models"] = sorted(out["models"])
    out["api_price_usd"] = round(out["api_price_usd"], 4)
    return out


def main() -> None:
    rep = sys.argv[1]
    stripe.setup()
    lib.FACTS["fakeflix"] = (
        "Node 24, Yarn 1, PostgreSQL 16 and Redis are installed on this computer, and PostgreSQL and Redis are already "
        "running on localhost with the settings the `.env.local` files expect; do not use Docker. The dependencies are "
        "not installed yet, and this computer sets NODE_ENV=production, so install them with "
        "`yarn install --production=false`. The database is empty: run `yarn db:migrate:all` before the e2e tests. The "
        "commands are `yarn lint:all`, `yarn test:unit:all` and `yarn test:e2e:all` (one project: `npx nx test:unit "
        "billing`). No real Stripe account or key exists here: tests mock Stripe's HTTP API with nock, the way the "
        "existing e2e tests mock external APIs.")
    variants.ob_ready = ready
    # OpenBot takes a message of at most 16,000 characters and the PRD alone is 15,571: the request goes in a file.
    full_request, make_workspace = lib.request_text(lib.task("S01")), lib.new_workspace

    def workspace_with_request(task_id, harness, run_dir):
        ws = make_workspace(task_id, harness, run_dir)
        (ws / "REQUEST.md").write_text(full_request)
        with open(ws / ".git" / "info" / "exclude", "a") as fh:
            fh.write("REQUEST.md\n")
        return ws

    lib.new_workspace = workspace_with_request
    lib.request_text = lambda t: ("The full text of the request is in the file `REQUEST.md` at the root of the repository "
                                  "(a product requirements document). Read it completely first. Do not commit that file.\n")
    run_dir = sonnet.RUNS / "openbot-role" / f"S01-r{rep}"
    if (run_dir / "result.json").exists():
        sys.exit("already has a result: " + str(run_dir))
    sonnet.live_quota()
    if sonnet.RATE.get("seven_day", 1) >= 0.57 or sonnet.RATE.get("five_hour", 1) >= sonnet.FIVE_HOUR_PAUSE:
        sys.exit("quota too high to start: %s" % sonnet.RATE)
    run_dir.mkdir(parents=True, exist_ok=True)
    t = lib.task("S01")
    start = time.time()
    result = {"task": "S01", "variant": "openbot-role", "rep": rep, "model": MODEL, "runner": "openbot claude-plan"}
    try:
        sessions = variants.openbot_role(t, run_dir)
        end = start + sessions[0]["seconds"] + (time.time() - start - sessions[0]["seconds"])
        usage = engine_usage(start, time.time())
        send = json.loads((run_dir / "sessions" / "01-team.send.json").read_text())
        sessions[0].update({k: usage[k] for k in ("input", "output", "cache_read", "cache_write", "steps", "api_price_usd", "models")})
        sessions[0]["repliers"] = sorted({str(r.get("answeredBy") or r.get("botId") or "?") for r in send.get("replies", [])})
        sessions[0]["tool_results"] = len(send.get("tool_results") or [])
        if [m for m in usage["models"] if not m.startswith(MODEL)]:
            sessions[0]["errors"].append("OTHER MODEL USED: " + ", ".join(usage["models"]))
        result["sessions"] = sessions
        for key in ("input", "output", "cache_read", "cache_write", "steps", "seconds", "api_price_usd"):
            result[key] = sessions[0].get(key, 0)
        result["timed_out"] = sessions[0].get("timed_out")
        result["errors"] = len(sessions[0].get("errors", []))
        result["score"] = lib.score("S01", run_dir)
    except Exception:
        result["crash"] = traceback.format_exc()[-3000:]
    result["wall_seconds"] = round(time.time() - start, 1)
    (run_dir / "result.json").write_text(json.dumps(result, indent=1))
    lib.cleanup(run_dir)
    s = result.get("score", {})
    print(f"stripe openbot-role r{rep}: gates={s.get('gates')} I {s.get('i_met')}/{s.get('i_total')} T {s.get('t_met')}/{s.get('t_total')} "
          f"price=${result.get('api_price_usd')} sec={result.get('seconds')} repliers={(result.get('sessions') or [{}])[0].get('repliers')} "
          f"crash={result.get('crash', '')[-400:]}", flush=True)


if __name__ == "__main__":
    main()
