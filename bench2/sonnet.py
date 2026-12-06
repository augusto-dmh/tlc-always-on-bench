#!/usr/bin/env python3
"""The Sonnet column: the same variants, prompts, workspaces, blocked hosts and scoring as run.py, with Claude Code
headless on the user's Claude SUBSCRIPTION in place of opencode on DeepSeek.

    sonnet.py <task> <plain|persona|chain> <rep> [--keep]

Result: bench2/runs-sonnet/<variant>/<task>-r<rep>/result.json. Never mixed with bench2/runs/ (DeepSeek).

This file changes nothing in lib.py or variants.py (the DeepSeek driver imports them fresh for every run): it
replaces `lib.session` in its own process only, so the variants in variants.py run unchanged.

- Login: the personal Claude subscription in ~/.claude-second (never an API key: ANTHROPIC_API_KEY is not passed, and
  the run is refused if the login is not a subscription). The container gets the current access token only, in an
  env file that is deleted when the session ends; it cannot refresh it, so the host's login is not disturbed.
- Model lock: main model, subagent model and the small helper model are all MODEL; the session gets the error
  `OTHER MODEL USED` if the usage report names any other model.
- Tokens: from Claude Code's own usage report per model (subagents included); when a session is cut before its
  report, from the usage of every message in the stream (subagent messages are in it).
- WebSearch and WebFetch are off: Claude's web search runs on Anthropic's side, where the blocked GitHub hosts do
  not apply, so it could read the real fix.
- The repository's hooks are off (opencode never ran them); its CLAUDE.md and skills load as Claude Code loads them.
"""
import json
import os
import pathlib
import shutil
import sys
import time
import traceback

import lib

MODEL = "claude-sonnet-5-5"
LOGIN = pathlib.Path.home() / ".claude-second"
CLAUDE_BIN = pathlib.Path(os.path.realpath(pathlib.Path.home() / ".local" / "bin" / "claude"))
RUNS = lib.B2 / "runs-sonnet"
MIN_TOKEN_SECONDS = 15 * 60
FIVE_HOUR_PAUSE = 0.80   # start no session at or above this share of the subscription's five-hour window
SEVEN_DAY_STOP = 0.35    # stop the column for good at or above this share of the seven-day window
RATE = {}                # the last reading Claude Code reported: five_hour, seven_day, five_hour_resets


class QuotaStop(RuntimeError):
    pass


def live_quota() -> None:
    """Read the subscription's windows from Anthropic's usage endpoint into RATE (no model call). The orchestrator
    session shares this login, so the reading taken at the end of the last run goes stale."""
    import datetime
    import urllib.request
    try:
        oauth = json.loads((LOGIN / ".credentials.json").read_text())["claudeAiOauth"]
        req = urllib.request.Request("https://api.anthropic.com/api/oauth/usage", headers={
            "Authorization": "Bearer " + oauth["accessToken"], "anthropic-beta": "oauth-2025-04-20",
            "User-Agent": "claude-code/" + CLAUDE_BIN.name, "Accept": "application/json"})
        d = json.loads(urllib.request.urlopen(req, timeout=30).read())
        RATE["five_hour"] = d["five_hour"]["utilization"] / 100
        RATE["seven_day"] = d["seven_day"]["utilization"] / 100
        RATE["five_hour_resets"] = datetime.datetime.fromisoformat(d["five_hour"]["resets_at"]).timestamp()
    except Exception:
        pass  # keep the last reading


def gate(need_seconds: int = 0) -> None:
    """Before a session: wait for the five-hour reset when the window is nearly used, stop on the seven-day rule."""
    live_quota()
    if RATE.get("seven_day", 0) >= SEVEN_DAY_STOP:
        raise QuotaStop("seven-day window at %.2f" % RATE["seven_day"])
    if RATE.get("five_hour", 0) >= FIVE_HOUR_PAUSE and RATE.get("five_hour_resets", 0) > time.time():
        time.sleep(RATE["five_hour_resets"] - time.time() + 120)
        RATE["five_hour"] = 0
    waited = 0
    while True:  # the host renews the token in normal use; wait for that instead of failing the session
        try:
            token(need_seconds)
            return
        except RuntimeError:
            if waited >= 3 * 3600:
                raise
            # The host renews the token when a Claude process on this login needs it; this asks without a model call.
            lib.sh(["claude", "auth", "status"], env=dict(os.environ, CLAUDE_CONFIG_DIR=str(LOGIN)), timeout=60)
            time.sleep(60)
            waited += 60


def token(need_seconds: int) -> str:
    """The subscription's current access token. Refuses anything that is not a subscription login."""
    oauth = json.loads((LOGIN / ".credentials.json").read_text())["claudeAiOauth"]
    if oauth.get("subscriptionType") not in ("max", "pro"):
        raise RuntimeError("the login in %s is not a personal subscription" % LOGIN)
    left = oauth["expiresAt"] / 1000 - time.time()
    if left < max(MIN_TOKEN_SECONDS, need_seconds):
        raise RuntimeError("the subscription's access token ends in %d minutes: too short for a session" % (left // 60))
    return oauth["accessToken"]


def session(run_dir: pathlib.Path, name: str, prompt: str, timeout: int = lib.SESSION_TIMEOUT) -> dict:
    """One fresh Claude Code session on the workspace, inside the test container; the shape lib.session returns."""
    gate(timeout + 300)  # the container cannot renew the token: it must outlive the session
    ws = run_dir / "ws"
    (run_dir / "sessions").mkdir(exist_ok=True)
    (run_dir / "sessions" / f"{name}.prompt.md").write_text(prompt)
    data = run_dir / "cc-data" / name
    data.mkdir(parents=True, exist_ok=True)
    env_file = lib.B2 / "secrets" / f".claude-{os.getpid()}-{name}.env"
    fd = os.open(env_file, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(f"CLAUDE_CODE_OAUTH_TOKEN={token(timeout)}\n")
    env = {"IS_SANDBOX": "1", "CLAUDE_CONFIG_DIR": "/cc", "ANTHROPIC_MODEL": MODEL, "CLAUDE_CODE_SUBAGENT_MODEL": MODEL,
           "ANTHROPIC_SMALL_FAST_MODEL": MODEL, "ANTHROPIC_DEFAULT_HAIKU_MODEL": MODEL, "ANTHROPIC_DEFAULT_OPUS_MODEL": MODEL,
           "ANTHROPIC_DEFAULT_SONNET_MODEL": MODEL, "DISABLE_AUTOUPDATER": "1", "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1"}
    extra = ["-v", f"{CLAUDE_BIN}:/opt/claude/claude:ro", "-v", f"{data}:/cc"] + lib.NO_UPSTREAM
    for key, value in env.items():
        extra += ["-e", f"{key}={value}"]
    settings = json.dumps({"disableAllHooks": True})
    start = time.time()
    try:
        res = lib.docker(ws, f"cd /work; /opt/claude/claude -p --model {MODEL} --output-format stream-json --verbose "
                             f"--dangerously-skip-permissions --disallowedTools WebSearch WebFetch --settings '{settings}'",
                         env_file=env_file, extra=extra, timeout=timeout, stdin=prompt)
    finally:
        env_file.unlink(missing_ok=True)
    seconds = round(time.time() - start, 1)
    (run_dir / "sessions" / f"{name}.events.jsonl").write_text(res.stdout or "")
    usage = {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0, "steps": 0, "tool_calls": 0}
    seen, models, text, errors, final, subagents = {}, set(), [], [], None, set()
    rate_before, key_source = dict(RATE), None
    for line in (res.stdout or "").splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        if ev.get("type") == "assistant":
            msg = ev.get("message") or {}
            if msg.get("id") and msg.get("usage"):
                seen[msg["id"]] = (msg.get("model", "?"), msg["usage"])
            if ev.get("parent_tool_use_id"):
                subagents.add(ev["parent_tool_use_id"])
            for block in msg.get("content") or []:
                if block.get("type") == "tool_use":
                    usage["tool_calls"] += 1
                elif block.get("type") == "text" and not ev.get("parent_tool_use_id"):
                    text.append(block.get("text", ""))
        elif ev.get("type") == "result":
            final = ev
        elif ev.get("type") == "system" and ev.get("subtype") == "init":
            key_source = ev.get("apiKeySource")
        elif ev.get("type") == "rate_limit_event":
            w = (ev.get("rate_limit_info") or {}).get("unifiedWindows") or {}
            for k in ("five_hour", "seven_day"):
                if k in w:
                    RATE[k] = w[k].get("utilization", RATE.get(k, 0))
            if "five_hour" in w:
                RATE["five_hour_resets"] = w["five_hour"].get("resetsAt", 0)
    if final and final.get("modelUsage"):
        for model, u in final["modelUsage"].items():
            models.add(model)
            usage["input"] += u.get("inputTokens", 0)
            usage["output"] += u.get("outputTokens", 0)
            usage["cache_read"] += u.get("cacheReadInputTokens", 0)
            usage["cache_write"] += u.get("cacheCreationInputTokens", 0)
        usage["usage_source"] = "report"
    else:
        for model, u in seen.values():
            models.add(model)
            usage["input"] += u.get("input_tokens", 0)
            usage["output"] += u.get("output_tokens", 0)
            usage["cache_read"] += u.get("cache_read_input_tokens", 0)
            usage["cache_write"] += u.get("cache_creation_input_tokens", 0)
        usage["usage_source"] = "stream"
    usage["steps"] = len(seen)
    usage["subagents"] = len(subagents)
    usage["models"] = sorted(models)
    usage["api_price_usd"] = round((final or {}).get("total_cost_usd") or 0, 4)
    if final is None and res.returncode != 124:
        errors.append("no result from Claude Code: " + ((res.stderr or "") + (res.stdout or "")[-300:])[-500:])
    if final and final.get("is_error"):
        errors.append("claude error: " + json.dumps({k: final.get(k) for k in ("subtype", "result", "api_error_status")})[:500])
    if key_source not in (None, "none"):
        errors.append("NOT THE SUBSCRIPTION: apiKeySource=" + str(key_source))
    usage["quota"] = {"before": rate_before, "after": dict(RATE)}
    if [m for m in models if not m.startswith(MODEL)]:
        errors.append("OTHER MODEL USED: " + ", ".join(sorted(models)))
    lib.docker(run_dir, "chown -R %d:%d /work/ws /work/cc-data" % (os.getuid(), os.getgid()))
    answer = (final or {}).get("result") or (text[-1] if text else "")
    out = {"name": name, "seconds": seconds, "exit": res.returncode, "timed_out": res.returncode == 124,
           "errors": errors, "final_text": answer[-4000:], **usage}
    (run_dir / "sessions" / f"{name}.result.json").write_text(json.dumps(out, indent=1))
    return out


def run_cell(task_id: str, variant: str, rep: str, keep: bool = False) -> dict:
    if variant not in ("plain", "persona", "chain"):
        sys.exit("the Sonnet column has plain, persona and chain only")
    run_dir = RUNS / variant / f"{task_id}-r{rep}"
    if (run_dir / "result.json").exists():
        print("skip", run_dir)
        return json.loads((run_dir / "result.json").read_text())
    gate(0)
    lib.session = session
    import variants
    run_dir.mkdir(parents=True, exist_ok=True)
    t = lib.task(task_id)
    start = time.time()
    result = {"task": task_id, "variant": variant, "rep": rep, "model": MODEL, "runner": "claude-code " + CLAUDE_BIN.name}
    try:
        sessions = variants.RUN[variant](t, run_dir)
        result["sessions"] = sessions
        for key in ("input", "output", "reasoning", "cache_read", "cache_write", "steps", "tool_calls", "seconds", "api_price_usd"):
            result[key] = round(sum(s.get(key, 0) for s in sessions), 4)
        result["timed_out"] = any(s.get("timed_out") for s in sessions)
        result["errors"] = sum(len(s.get("errors", [])) for s in sessions)
        result["score"] = lib.score(task_id, run_dir)
    except Exception:
        result["crash"] = traceback.format_exc()[-3000:]
    result["wall_seconds"] = round(time.time() - start, 1)
    (run_dir / "result.json").write_text(json.dumps(result, indent=1))
    specs = run_dir / "ws" / ".specs"
    if specs.is_dir():
        shutil.copytree(specs, run_dir / "specs", dirs_exist_ok=True)
    if not keep:
        lib.cleanup(run_dir)
    s = result.get("score", {})
    print(f"sonnet {variant} {task_id} r{rep}: f2p {s.get('f2p_passed')}/{s.get('f2p_total')} resolved={s.get('resolved')} "
          f"core={s.get('core_passed')}/{s.get('core_total')} in={result.get('input')} cache_read={result.get('cache_read')} "
          f"cache_write={result.get('cache_write')} out={result.get('output')} api_price=${result.get('api_price_usd')} "
          f"sec={result.get('seconds')} crash={'crash' in result}", flush=True)
    return result


def main() -> None:
    run_cell(sys.argv[1], sys.argv[2], sys.argv[3], "--keep" in sys.argv)


if __name__ == "__main__":
    main()
