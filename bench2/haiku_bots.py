#!/usr/bin/env python3
"""The role bots (variants.openbot_role) on a Monica or Coolify task, with OpenBot signed in to the Claude subscription
and every Bot on Claude Haiku 5.5 (`scripts/openbot/switch_claude_model.sh claude-haiku-5-5` first).

    haiku_bots.py <task> <rep>

Usage is read from the Claude plan engine's log (`BENCH_USAGE` lines). The score is the hidden tests (lib.score).
Result: bench2/runs-haiku/openbot-role/<task>-r<rep>/result.json.
"""
import json
import subprocess
import sys
import time
import traceback

import lib
import sonnet
import variants
from variants import ob

ENGINE = "openbot-agent-claude-plan-1"
MODEL = "claude-haiku-5-5"


def ready() -> None:
    if ob.learning()["settings"]["enabled"]:
        ob.learning(False)
    env = subprocess.run(["docker", "inspect", "openbot-server-1", "--format", "{{range .Config.Env}}{{println .}}{{end}}"],
                         capture_output=True, text=True).stdout.splitlines()
    if "BOT_MODEL=" + MODEL not in env:
        raise RuntimeError("OpenBot's Bots are not on " + MODEL)
    if [a["id"] for a in ob.api("GET", "/apps")["apps"] if a["id"] in ("exa", "firecrawl", "parallel")]:
        raise RuntimeError("the web search apps are back")
    hosts = " ".join(h for h in lib.NO_UPSTREAM if h != "--add-host").replace(":0.0.0.0", "")
    res = ob.exec_in_computer(f"grep -q bench-block /etc/hosts || echo '0.0.0.0 {hosts} # bench-block' >> /etc/hosts; "
                              "git config --global --replace-all safe.directory '*'", cwd="/")
    if res["exit_code"] != 0:
        raise RuntimeError("computer setup failed: " + res["stderr"][-500:])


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
    task_id, rep = sys.argv[1], sys.argv[2]
    sonnet.RUNS = lib.B2 / "runs-haiku"
    variants.ob_ready = ready
    run_dir = sonnet.RUNS / "openbot-role" / f"{task_id}-r{rep}"
    if (run_dir / "result.json").exists():
        sys.exit("already has a result: " + str(run_dir))
    sonnet.live_quota()
    if sonnet.RATE.get("seven_day", 1) >= 0.57 or sonnet.RATE.get("five_hour", 1) >= sonnet.FIVE_HOUR_PAUSE:
        sys.exit("quota too high to start: %s" % sonnet.RATE)
    run_dir.mkdir(parents=True, exist_ok=True)
    t = lib.task(task_id)
    start = time.time()
    result = {"task": task_id, "variant": "openbot-role", "rep": rep, "model": MODEL, "runner": "openbot claude-plan"}
    try:
        sessions = variants.openbot_role(t, run_dir)
        usage = engine_usage(start, time.time())
        send = json.loads((run_dir / "sessions" / "01-team.send.json").read_text())
        sessions[0].update({k: usage[k] for k in ("input", "output", "cache_read", "cache_write", "steps", "api_price_usd", "models")})
        sessions[0]["repliers"] = sorted({str(r.get("answeredBy") or r.get("botId") or "?") for r in send.get("replies", [])})
        if [m for m in usage["models"] if not m.startswith(MODEL)]:
            sessions[0]["errors"].append("OTHER MODEL USED: " + ", ".join(usage["models"]))
        result["sessions"] = sessions
        for key in ("input", "output", "cache_read", "cache_write", "steps", "seconds", "api_price_usd"):
            result[key] = sessions[0].get(key, 0)
        result["timed_out"] = sessions[0].get("timed_out")
        result["errors"] = len(sessions[0].get("errors", []))
        result["score"] = lib.score(task_id, run_dir)
    except Exception:
        result["crash"] = traceback.format_exc()[-3000:]
    result["wall_seconds"] = round(time.time() - start, 1)
    (run_dir / "result.json").write_text(json.dumps(result, indent=1))
    lib.cleanup(run_dir)
    s = result.get("score", {})
    print(f"haiku openbot-role {task_id} r{rep}: resolved={s.get('resolved')} hidden={s.get('f2p_passed')}/{s.get('f2p_total')} "
          f"old={s.get('p2p_passed')}/{s.get('p2p_total')} price=${result.get('api_price_usd')} sec={result.get('seconds')} "
          f"repliers={(result.get('sessions') or [{}])[0].get('repliers')} crash={result.get('crash', '')[-400:]}", flush=True)


if __name__ == "__main__":
    main()
