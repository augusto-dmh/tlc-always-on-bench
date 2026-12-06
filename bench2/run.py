#!/usr/bin/env python3
"""Run one benchmark run: run.py <task> <variant> <rep>. Result: bench2/runs/<variant>/<task>-r<rep>/result.json"""
import json
import pathlib
import sys
import time
import traceback

import lib
import variants


def main() -> None:
    task_id, variant, rep = sys.argv[1], sys.argv[2], sys.argv[3]
    keep = "--keep" in sys.argv
    run_dir = lib.B2 / "runs" / variant / f"{task_id}-r{rep}"
    if (run_dir / "result.json").exists():
        print("skip", run_dir)
        return
    run_dir.mkdir(parents=True, exist_ok=True)
    t = lib.task(task_id)
    start = time.time()
    result = {"task": task_id, "variant": variant, "rep": rep, "model": lib.MODEL}
    try:
        sessions = variants.RUN[variant](t, run_dir)
        result["sessions"] = sessions
        for key in ("input", "output", "reasoning", "cache_read", "cache_write", "steps", "tool_calls", "seconds"):
            result[key] = round(sum(s.get(key, 0) for s in sessions), 1)
        result["timed_out"] = any(s.get("timed_out") for s in sessions)
        result["errors"] = sum(len(s.get("errors", [])) for s in sessions)
        result["score"] = lib.score(task_id, run_dir)
    except Exception:
        result["crash"] = traceback.format_exc()[-3000:]
    result["wall_seconds"] = round(time.time() - start, 1)
    (run_dir / "result.json").write_text(json.dumps(result, indent=1))
    specs = run_dir / 'ws' / '.specs'
    if specs.is_dir():
        import shutil
        shutil.copytree(specs, run_dir / 'specs', dirs_exist_ok=True)
    if not keep:
        lib.cleanup(run_dir)
    s = result.get("score", {})
    print(f"{variant} {task_id} r{rep}: f2p {s.get('f2p_passed')}/{s.get('f2p_total')} p2p {s.get('p2p_passed')}/{s.get('p2p_total')} "
          f"resolved={s.get('resolved')} in={result.get('input')} cache={result.get('cache_read')} out={result.get('output')} "
          f"sec={result.get('seconds')} crash={'crash' in result}", flush=True)


if __name__ == "__main__":
    main()
