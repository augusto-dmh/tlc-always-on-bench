#!/usr/bin/env python3
"""Run the reduced matrix under a hard spending limit, resumable.

    matrix.py --budget 13 [--tasks M08,C05,M04,C04] [--variants plain,chain,persona,openbot-role] [--rep 1]
              [--window 8] [--not-before 2026-12-06T09:00]

The subscription is small, so this driver is built not to waste it:
- every finished run (kept or retried) is written to bench2/spend.jsonl with its cost at the model's list price;
- a run starts only if the total in spend.jsonl plus the run's estimate stays under --budget, and the spend of the
  last 5 hours plus the estimate stays under --window (the subscription has a 5-hour cap);
- no run starts in the hours the provider charges double (Mon-Fri 01-04 and 06-10 UTC), nor in the hour before;
- tasks go one after the other, so what is finished is always whole tasks: for each task the session variants run
  one at a time in one thread and the OpenBot variant in another (OpenBot's usage is attributed by time window, so
  only one OpenBot conversation at a time);
- a run that already has result.json is skipped; a run that died on a provider error or a usage limit is moved to
  runs/_retried/ and tried once more after a pause (30 minutes on a limit). Nothing is tried a third time.
Log: bench2/matrix.log. Stop: `touch bench2/STOP` (running runs finish first).
"""
import argparse
import datetime
import json
import re
import shutil
import subprocess
import sys
import threading
import time

import lib

PRICE = {"input": 0.66, "cache_read": 0.022, "output": 1.98, "reasoning": 1.98}  # dollars per million tokens
ESTIMATE = {"plain": 1.0, "plain-nh": 1.0, "chain": 2.0, "chain-nh": 2.0, "persona": 3.0, "openbot-role": 3.5, "openbot-skills": 3.5}
OPENBOT = ("openbot-role", "openbot-skills")
LIMIT = re.compile(r"usage.?limit|quota|rate.?limit|\b429\b|limit reached|limit exceeded|insufficient", re.I)
SPEND = lib.B2 / "spend.jsonl"
lock = threading.Lock()
reserved = {}
pause_until = 0.0


def log(*parts) -> None:
    line = time.strftime("%m-%d %H:%M:%S ") + " ".join(str(p) for p in parts)
    with lock:
        with open(lib.B2 / "matrix.log", "a") as fh:
            fh.write(line + "\n")
    print(line, flush=True)


def cost(result: dict) -> float:
    return round(sum(result.get(k, 0) * p for k, p in PRICE.items()) / 1e6, 3)


def spent(since: float = 0.0) -> float:
    total = 0.0
    if SPEND.exists():
        for line in SPEND.read_text().splitlines():
            row = json.loads(line)
            if row["ts"] >= since:
                total += row["cost"]
    return total


def record(key: str, result: dict, verdict_: str) -> float:
    c = cost(result)
    with lock:
        with open(SPEND, "a") as fh:
            fh.write(json.dumps({"ts": time.time(), "run": key, "cost": c, "verdict": verdict_}) + "\n")
    return c


def double_price_soon() -> bool:
    now = datetime.datetime.now(datetime.timezone.utc)
    for ahead in (0, 60):
        t = now + datetime.timedelta(minutes=ahead)
        if t.weekday() < 5 and (1 <= t.hour < 4 or 6 <= t.hour < 10):
            return True
    return False


def admit(key: str, variant: str, budget: float, window: float) -> str:
    """Reserve the run's estimate, or say why it may not start: 'budget' (stop for good) or 'wait'."""
    with lock:
        held = sum(reserved.values())
        if spent() + held + ESTIMATE[variant] > budget:
            return "budget"
        if spent(time.time() - 5 * 3600) + held + ESTIMATE[variant] > window or double_price_soon() or time.time() < pause_until:
            return "wait"
        reserved[key] = ESTIMATE[variant]
        return "go"


def verdict(result: dict) -> str:
    sessions = result.get("sessions", [])
    text = json.dumps([s.get("errors") for s in sessions]) + result.get("crash", "")
    dead = [s for s in sessions if s.get("exit") not in (0, None) and not s.get("timed_out") and s.get("outcome") != "interrupted"]
    if LIMIT.search(text) or [s for s in dead if s.get("steps", 0) < 5]:
        return "limit"
    if "crash" in result or dead or "OTHER MODEL USED" in text:
        return "infra"
    return "ok"


def one(task_id: str, variant: str, rep: str, budget: float, window: float) -> bool:
    """Run one cell. False means the budget is spent and nothing more should start."""
    global pause_until
    key = f"{variant}/{task_id}-r{rep}"
    run_dir = lib.B2 / "runs" / variant / f"{task_id}-r{rep}"
    for attempt in (1, 2):
        if (run_dir / "result.json").exists() and attempt == 1:
            log("skip (has a result)", key)
            return True
        while True:
            if (lib.B2 / "STOP").exists():
                return False
            state = admit(key, variant, budget, window)
            if state == "go":
                break
            if state == "budget":
                log("BUDGET REACHED before", key, f"spent={spent():.2f} budget={budget}")
                return False
            time.sleep(60)
        try:
            subprocess.run([sys.executable, str(lib.B2 / "run.py"), task_id, variant, rep], capture_output=True, text=True)
        finally:
            with lock:
                reserved.pop(key, None)
        if not (run_dir / "result.json").exists():
            log("NO RESULT", key)
            return True
        result = json.loads((run_dir / "result.json").read_text())
        v = verdict(result)
        c = record(key, result, v)
        s = result.get("score", {})
        log(key, f"attempt={attempt}", v, f"cost=${c}", f"resolved={s.get('resolved')} core={s.get('core_passed')}/{s.get('core_total')}",
            f"sec={result.get('wall_seconds')} | spent=${spent():.2f} of {budget}")
        if v == "ok":
            return True
        errors = json.dumps([e for x in result.get("sessions", []) for e in x.get("errors", [])])[:500] + result.get("crash", "")[-300:]
        if attempt == 2:
            log("GIVING UP, kept as is, look at it:", key, v, errors)
            return True
        aside = lib.B2 / "runs" / "_retried" / f"{variant}-{task_id}-r{rep}-{int(time.time())}"
        aside.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(run_dir), str(aside))
        wait = 1800 if v == "limit" else 300
        with lock:
            pause_until = max(pause_until, time.time() + wait)
        log("PAUSE", wait // 60, "minutes after", v, key, errors)
    return True


def main() -> None:
    global pause_until
    ap = argparse.ArgumentParser()
    ap.add_argument("--budget", type=float, required=True, help="dollars, total of bench2/spend.jsonl")
    ap.add_argument("--window", type=float, default=8.0, help="dollars in any 5 hours")
    ap.add_argument("--tasks", default="M08,C05,M04,C04")
    ap.add_argument("--variants", default="plain,chain,persona,openbot-role")
    ap.add_argument("--rep", default="1")
    ap.add_argument("--not-before", default="", help="UTC, e.g. 2026-12-06T09:00")
    a = ap.parse_args()
    if a.not_before:
        pause_until = datetime.datetime.fromisoformat(a.not_before).replace(tzinfo=datetime.timezone.utc).timestamp()
    variants = a.variants.split(",")
    log("start", vars(a), f"spent so far=${spent():.2f}")
    go = {"on": True}

    def lane(task_id: str, names: list) -> None:
        for variant in names:
            if not go["on"]:
                return
            try:
                if not one(task_id, variant, a.rep, a.budget, a.window):
                    go["on"] = False
            except Exception as exc:
                log("DRIVER ERROR", task_id, variant, repr(exc)[:300])

    for task_id in a.tasks.split(","):
        if not go["on"]:
            break
        for harness in (True, False):
            if any(v.endswith("-nh") != harness for v in variants):
                lib.base_dir(task_id, harness)
        lanes = [threading.Thread(target=lane, args=(task_id, [v for v in variants if v not in OPENBOT])),
                 threading.Thread(target=lane, args=(task_id, [v for v in variants if v in OPENBOT]))]
        for th in lanes:
            th.start()
        for th in lanes:
            th.join()
        log("task done", task_id)
    log("matrix stopped" if not go["on"] else "matrix finished", f"spent=${spent():.2f}")


if __name__ == "__main__":
    main()
