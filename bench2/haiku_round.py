#!/usr/bin/env python3
"""Haiku round: the same runner and tasks as round 2, on Claude Haiku 5.5 (personal Claude subscription).

Probe: the plain session alone on M07 and C03. A task where plain fails a hidden test (or breaks an old one) gets
chain and persona, then repetitions 2 and 3 of all three ways. A task where plain passes everything gets nothing more.
Results: bench2/runs-haiku/. Log: bench2/haiku-round.log. Ledger rows go to bench2/sonnet-ledger.jsonl and are the
ones written while this driver ran. Stop: `touch bench2/STOP-SONNET`. Quota rules: the same as round 2.
"""
import time

import lib
import sonnet
import sonnet_round2 as r2

sonnet.MODEL = "claude-haiku-5-5"
sonnet.RUNS = lib.B2 / "runs-haiku"


def log(*parts) -> None:
    line = time.strftime("%m-%d %H:%M:%S ") + " ".join(str(p) for p in parts)
    with open(lib.B2 / "haiku-round.log", "a") as fh:
        fh.write(line + "\n")
    print(line, flush=True)


r2.log = log


def main() -> None:
    (sonnet.RUNS / "_retried").mkdir(parents=True, exist_ok=True)
    log("haiku round start, model", sonnet.MODEL)
    chosen = []
    try:
        for task_id in ("M07", "C03"):
            probe = r2.cell(task_id, "plain", "1")
            if r2.separates(probe):
                log("task chosen for the full set:", task_id)
                chosen.append(task_id)
            else:
                log("CEILING: plain passed everything on", task_id, "- no further runs on it")
        for variant in ("chain", "persona"):
            for task_id in chosen:
                r2.cell(task_id, variant, "1")
        for rep in ("2", "3"):
            for variant in ("plain", "chain", "persona"):
                for task_id in chosen:
                    r2.cell(task_id, variant, rep)
        log("haiku round finished, tasks:", chosen)
    except r2.Stop as why:
        log("ROUND STOPPED:", why, "| tasks so far:", chosen, "| quota", sonnet.RATE)
    except Exception as exc:
        log("DRIVER ERROR", repr(exc)[:400])


if __name__ == "__main__":
    main()
