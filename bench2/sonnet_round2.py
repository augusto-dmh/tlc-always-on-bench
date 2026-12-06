#!/usr/bin/env python3
"""Second round: Sonnet on bigger tasks, by the rules in ../decisions-sonnet-big-tasks.md.

Probe: the plain session alone on M07 and C03. A task where plain fails a hidden test (or breaks an old one) gets
the full set: persona and chain, then repetition 2 of all three. A task where plain passes everything is reported
as a ceiling and gets nothing more: the fallback is the Tech Leads Club Stripe task (fakeflix), which is another
build and is decided with the user. One run at a time; repetition 1 of every cell before any repetition 2.
Quota: pause at 80% of the five-hour window (sonnet.gate), stop for good at 50% of the seven-day window.
Log: bench2/sonnet-round2.log. Ledger: bench2/sonnet-ledger.jsonl. Stop: `touch bench2/STOP-SONNET`.
"""
import json
import shutil
import time

import lib
import sonnet

sonnet.SEVEN_DAY_STOP = 0.50


class Stop(Exception):
    pass


def log(*parts) -> None:
    line = time.strftime("%m-%d %H:%M:%S ") + " ".join(str(p) for p in parts)
    with open(lib.B2 / "sonnet-round2.log", "a") as fh:
        fh.write(line + "\n")
    print(line, flush=True)


def cell(task_id: str, variant: str, rep: str) -> dict:
    """One run, retried once when it died on infrastructure. Raises Stop on the quota rule or the stop file."""
    key = f"{variant}/{task_id}-r{rep}"
    run_dir = sonnet.RUNS / variant / f"{task_id}-r{rep}"
    for attempt in (1, 2):
        if (lib.B2 / "STOP-SONNET").exists():
            raise Stop("stop file")
        sonnet.live_quota()
        if sonnet.RATE.get("seven_day", 0) >= sonnet.SEVEN_DAY_STOP:
            raise Stop("seven-day window at %s" % sonnet.RATE.get("seven_day"))
        had = (run_dir / "result.json").exists()
        before = dict(sonnet.RATE)
        result = sonnet.run_cell(task_id, variant, rep)
        after = dict(sonnet.RATE)
        s = result.get("score", {})
        errors = [e for x in result.get("sessions", []) for e in x.get("errors", [])]
        crash = result.get("crash", "")
        if had:
            log("has a result", key, f"hidden={s.get('f2p_passed')}/{s.get('f2p_total')}")
            return result
        with open(lib.B2 / "sonnet-ledger.jsonl", "a") as fh:
            fh.write(json.dumps({"ts": time.time(), "run": key, "attempt": attempt, "quota_before": before, "quota_after": after,
                                 "steps": result.get("steps"), "api_price_usd": result.get("api_price_usd"),
                                 "seconds": result.get("wall_seconds"), "resolved": s.get("resolved"),
                                 "hidden": [s.get("f2p_passed"), s.get("f2p_total")], "errors": errors[:5], "crash": crash[-300:]}) + "\n")
        log(key, f"attempt={attempt}", f"resolved={s.get('resolved')} hidden={s.get('f2p_passed')}/{s.get('f2p_total')}",
            f"core={s.get('core_passed')}/{s.get('core_total')} old={s.get('p2p_passed')}/{s.get('p2p_total')}",
            f"list-price=${result.get('api_price_usd')} sec={result.get('wall_seconds')} timed_out={result.get('timed_out')}",
            f"five_hour {before.get('five_hour')}->{after.get('five_hour')} seven_day {before.get('seven_day')}->{after.get('seven_day')}",
            f"errors={len(errors)} crash={bool(crash)}")
        if "QuotaStop" in crash:
            shutil.move(str(run_dir), str(sonnet.RUNS / "_retried" / f"{variant}-{task_id}-r{rep}-{int(time.time())}"))
            raise Stop("seven-day rule inside a run")
        if not crash and not errors:
            return result
        if attempt == 2:
            log("GIVING UP, kept as is, look at it:", key, json.dumps(errors)[:400], crash[-300:])
            return result
        shutil.move(str(run_dir), str(sonnet.RUNS / "_retried" / f"{variant}-{task_id}-r{rep}-{int(time.time())}"))
        log("RETRY after", key, json.dumps(errors)[:400], crash[-300:])
        time.sleep(120)
    return result


def separates(result: dict) -> bool:
    return not result.get("score", {}).get("resolved")


def main() -> None:
    (sonnet.RUNS / "_retried").mkdir(parents=True, exist_ok=True)
    log("round 2 start")
    chosen = []
    try:
        for first in ("M07", "C03"):
            task_id = first
            probe = cell(task_id, "plain", "1")
            if not separates(probe):
                log("CEILING: plain passed everything on", task_id, "- no further runs on it; the fallback is the TLC Stripe task")
                continue
            log("task chosen for the full set:", task_id)
            chosen.append(task_id)
        for variant in ("chain", "persona"):
            for task_id in chosen:
                cell(task_id, variant, "1")
        for variant in ("plain", "chain", "persona"):
            for task_id in chosen:
                cell(task_id, variant, "2")
        log("round 2 finished, tasks:", chosen)
    except Stop as why:
        log("ROUND STOPPED:", why, "| tasks so far:", chosen, "| quota", sonnet.RATE)
    except Exception as exc:
        log("DRIVER ERROR", repr(exc)[:400])


if __name__ == "__main__":
    main()
