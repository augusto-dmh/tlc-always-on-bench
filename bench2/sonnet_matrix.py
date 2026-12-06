#!/usr/bin/env python3
"""Run the Sonnet column, one cell after the other, under the quota rules decided for the user (HANDOFF.md,
"Decisions taken for the user"): M08 first, pause at 80% of the five-hour window, stop for good at 35% of the
seven-day window, no new cell after --not-after (UTC), a cell that failed on infrastructure is retried once.

    sonnet_matrix.py --cells M08:plain,M08:chain,M08:persona,C05:chain,C05:persona --not-after 2026-12-06T08:30

Ledger: bench2/sonnet-ledger.jsonl. Log: bench2/sonnet-matrix.log. Stop: `touch bench2/STOP-SONNET`.
"""
import argparse
import datetime
import json
import shutil
import time

import lib
import sonnet


def log(*parts) -> None:
    line = time.strftime("%m-%d %H:%M:%S ") + " ".join(str(p) for p in parts)
    with open(lib.B2 / "sonnet-matrix.log", "a") as fh:
        fh.write(line + "\n")
    print(line, flush=True)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--cells", required=True)
    ap.add_argument("--rep", default="1")
    ap.add_argument("--not-after", default="")
    ap.add_argument("--c05-forecast-check", action="store_true", help="skip the C05 cells when the M08 cells' seven-day use times 1.3 would pass the stop")
    a = ap.parse_args()
    end = datetime.datetime.fromisoformat(a.not_after).replace(tzinfo=datetime.timezone.utc).timestamp() if a.not_after else 0
    proof = sonnet.RUNS / "plain" / "C05-r1" / "sessions" / "01-build.events.jsonl"
    for line in proof.read_text().splitlines() if proof.exists() else []:  # the last known quota reading
        if '"rate_limit_event"' in line:
            w = json.loads(line)["rate_limit_info"].get("unifiedWindows") or {}
            sonnet.RATE.update({k: w[k]["utilization"] for k in ("five_hour", "seven_day") if k in w})
            sonnet.RATE["five_hour_resets"] = w.get("five_hour", {}).get("resetsAt", 0)
    log("start", vars(a), "quota", sonnet.RATE)
    week_start, m08_use = None, 0.0
    for cell in a.cells.split(","):
        task_id, variant = cell.split(":")
        key = f"{variant}/{task_id}-r{a.rep}"
        run_dir = sonnet.RUNS / variant / f"{task_id}-r{a.rep}"
        if (run_dir / "result.json").exists():
            log("skip (has a result)", key)
            continue
        if a.c05_forecast_check and task_id != "M08" and sonnet.RATE.get("seven_day", 0) + 1.3 * m08_use >= sonnet.SEVEN_DAY_STOP:
            log("STOP: the M08 cells used", round(m08_use, 3), "of the seven-day window; C05 would pass the stop. Skipped", key)
            break
        for attempt in (1, 2):
            if (lib.B2 / "STOP-SONNET").exists() or (end and time.time() > end):
                log("stopped before", key, "(STOP file or --not-after)")
                return
            before = dict(sonnet.RATE)
            try:
                result = sonnet.run_cell(task_id, variant, a.rep)
            except Exception as exc:
                log("DRIVER ERROR", key, repr(exc)[:300])
                return
            after = dict(sonnet.RATE)
            if week_start is None and before.get("seven_day") is not None:
                week_start = before["seven_day"]
            errors = [e for s in result.get("sessions", []) for e in s.get("errors", [])]
            crash = result.get("crash", "")
            s = result.get("score", {})
            row = {"ts": time.time(), "run": key, "attempt": attempt, "quota_before": before, "quota_after": after,
                   "steps": result.get("steps"), "input": result.get("input"), "cache_write": result.get("cache_write"),
                   "cache_read": result.get("cache_read"), "output": result.get("output"),
                   "api_price_usd": result.get("api_price_usd"), "seconds": result.get("wall_seconds"),
                   "resolved": s.get("resolved"), "errors": errors[:5], "crash": crash[-300:]}
            with open(lib.B2 / "sonnet-ledger.jsonl", "a") as fh:
                fh.write(json.dumps(row) + "\n")
            log(key, f"attempt={attempt}", f"resolved={s.get('resolved')} core={s.get('core_passed')}/{s.get('core_total')}",
                f"list-price=${result.get('api_price_usd')} sec={result.get('wall_seconds')}",
                f"five_hour {before.get('five_hour')}->{after.get('five_hour')} seven_day {before.get('seven_day')}->{after.get('seven_day')}",
                f"errors={len(errors)} crash={bool(crash)}")
            if "QuotaStop" in crash or after.get("seven_day", 0) >= sonnet.SEVEN_DAY_STOP:
                if crash:
                    shutil.move(str(run_dir), str(sonnet.RUNS / "_retried" / f"{variant}-{task_id}-{int(time.time())}"))
                log("STOP: seven-day rule", after)
                return
            if not crash and not errors:
                break
            if attempt == 2:
                log("GIVING UP, kept as is, look at it:", key, json.dumps(errors)[:400], crash[-300:])
                break
            (sonnet.RUNS / "_retried").mkdir(parents=True, exist_ok=True)
            shutil.move(str(run_dir), str(sonnet.RUNS / "_retried" / f"{variant}-{task_id}-{int(time.time())}"))
            log("RETRY after", key, json.dumps(errors)[:400], crash[-300:])
            time.sleep(120)
        if task_id == "M08" and before.get("seven_day") is not None:
            m08_use += max(0.0, after.get("seven_day", 0) - before["seven_day"])
    log("sonnet column finished")


if __name__ == "__main__":
    main()
