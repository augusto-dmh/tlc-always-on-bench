"""Shared pieces of the always-on benchmark: workspaces, agent sessions in the test container, scoring."""
import json
import os
import pathlib
import shutil
import subprocess
import time
import xml.etree.ElementTree as ET

ROOT = pathlib.Path(__file__).resolve().parent.parent
B2 = ROOT / "bench2"
IMAGE = "monica-bench:php85"
MODEL = "opencode-go/deepseek-v4-pro"
OPENCODE_BIN = pathlib.Path.home() / ".opencode" / "bin"
HARNESS_PATHS = [".claude", ".agents", ".codex", ".cursor", ".ai", ".junie", ".gemini", "AGENTS.md", "CLAUDE.md",
                 "GEMINI.md", "boost.json", ".mcp.json", "opencode.json", ".opencode"]
SESSION_TIMEOUT = 75 * 60
# The agent must not be able to read the real fix: the hosts that serve the upstream repository are unreachable.
NO_UPSTREAM = [a for h in ("github.com", "api.github.com", "raw.githubusercontent.com", "codeload.github.com", "patch-diff.githubusercontent.com", "gist.github.com", "www.github.com") for a in ("--add-host", f"{h}:0.0.0.0")]


def task(task_id: str) -> dict:
    proj = "monica" if task_id.startswith("M") else "coolify"
    meta = json.loads((ROOT / proj / "tasks" / task_id / "meta.json").read_text())
    issue = json.loads((ROOT / proj / "tasks" / task_id / "issue.json").read_text())
    meta.update(project=proj, repo_dir=str(ROOT / proj / "repo"), issue_title=issue["title"], issue_body=issue["body"] or "")
    meta["expected"] = json.loads((B2 / "verify" / task_id / "expected.json").read_text())
    tdir = ROOT / proj / "tasks" / task_id
    meta["interface"] = (tdir / "interface.md").read_text().strip() if (tdir / "interface.md").exists() else ""
    meta["core"] = json.loads((tdir / "core.json").read_text())["core"] if (tdir / "core.json").exists() else None
    meta["test_files"] = (B2 / "verify" / task_id / "test_files.txt").read_text().split()
    return meta


def sh(cmd, **kw):
    return subprocess.run(cmd, shell=isinstance(cmd, str), text=True, capture_output=True, **kw)


def docker(workdir: pathlib.Path, script: str, env_file=None, extra=(), timeout=None, stdin=None):
    cmd = ["docker", "run", "--rm", "-i", "-v", f"{workdir}:/work", "-v", "bench-composer-cache:/root/.composer/cache",
           "-v", "bench-npm-cache:/root/.npm", "-v", "bench-bun-cache:/root/.bun/install/cache"]
    if env_file:
        cmd += ["--env-file", str(env_file)]
    cmd += list(extra) + [IMAGE, "bash", "-c", script]
    try:
        return subprocess.run(cmd, text=True, capture_output=True, timeout=timeout, input=stdin)
    except subprocess.TimeoutExpired as exc:
        return subprocess.CompletedProcess(cmd, 124, (exc.stdout or b"").decode(errors="replace") if isinstance(exc.stdout, bytes) else (exc.stdout or ""), "TIMEOUT")


INSTALL = r"""
set -e
composer install --no-interaction --no-progress -q
[ -f .env ] || cp .env.example .env 2>/dev/null || true
php artisan key:generate -q 2>/dev/null || true
touch database/database.sqlite 2>/dev/null || true
if [ -f package.json ]; then
  if grep -q 'packageManager.*bun' package.json; then bun install --frozen-lockfile >/dev/null 2>&1; bun run build >/dev/null 2>&1
  else (npm ci --no-audit --no-fund >/dev/null 2>&1 || npm install --no-audit --no-fund >/dev/null 2>&1; npm run build >/dev/null 2>&1) || echo FRONTEND_BUILD_FAILED; fi
fi
"""


def base_dir(task_id: str, harness: bool) -> pathlib.Path:
    """A prepared copy of the repository at the commit before the fix: fresh git history, dependencies installed."""
    out = B2 / "bases" / f"{task_id}-{'h' if harness else 'nh'}"
    if (out / ".bench-ready").exists():
        return out
    t = task(task_id)
    if out.exists():
        docker(out.parent, f"rm -rf /work/{out.name}")
    out.mkdir(parents=True)
    # Not `git archive`: the repository's export-ignore rules would drop tests, .gitignore and the agent setup.
    env = dict(os.environ, GIT_INDEX_FILE=str(out.parent / f".{out.name}.index"))
    subprocess.run(["git", "-C", t["repo_dir"], "--work-tree", str(out), "read-tree", t["base"]], check=True, env=env)
    subprocess.run(["git", "-C", t["repo_dir"], "--work-tree", str(out), "checkout-index", "-a", "-f"], check=True, env=env)
    os.unlink(env["GIT_INDEX_FILE"])
    if not harness:
        for p in HARNESS_PATHS:
            target = out / p
            if target.is_dir():
                shutil.rmtree(target)
            elif target.exists():
                target.unlink()
    git = ["git", "-C", str(out), "-c", "user.name=bench", "-c", "user.email=bench@example.invalid"]
    subprocess.run(git + ["init", "-q", "-b", "main"], check=True)
    subprocess.run(git + ["add", "-A"], check=True)
    subprocess.run(git + ["commit", "-q", "-m", "Starting point"], check=True)
    res = docker(out, INSTALL, timeout=3600)
    if res.returncode != 0:
        raise RuntimeError(f"install failed for {task_id}: {res.stdout[-800:]} {res.stderr[-800:]}")
    (out.parent / f".{out.name}.install.log").write_text((res.stdout or "") + (res.stderr or ""))
    docker(out, "chown -R %d:%d /work" % (os.getuid(), os.getgid()))
    (out / ".git" / "info" / "exclude").write_text(".bench-ready\n.specs/\n")
    (out / ".bench-ready").write_text("ok")
    return out


def new_workspace(task_id: str, harness: bool, run_dir: pathlib.Path) -> pathlib.Path:
    ws = run_dir / "ws"
    if ws.exists():
        docker(run_dir, "rm -rf /work/ws")
    subprocess.run(["cp", "-a", str(base_dir(task_id, harness)), str(ws)], check=True)
    (ws / ".bench-ready").unlink()
    return ws


def oc_config() -> pathlib.Path:
    """A system config for the agent that leaves one model available: every other model of the subscription is
    disabled, so a subagent cannot be started on another model (a repository's own skill may ask for one)."""
    out = B2 / "oc-config"
    target = out / "opencode.json"
    if target.exists() and time.time() - target.stat().st_mtime < 6 * 3600:
        return out
    out.mkdir(exist_ok=True)
    res = docker(out, "export PATH=/opt/opencode:$PATH; mkdir -p /tmp/e && cd /tmp/e && opencode models",
                 env_file=B2 / "secrets" / "opencode.env", extra=["-v", f"{OPENCODE_BIN}:/opt/opencode:ro"], timeout=300)
    models = [l.strip() for l in res.stdout.splitlines() if "/" in l and " " not in l.strip()]
    if MODEL not in models:
        raise RuntimeError("cannot list the models: " + (res.stdout + res.stderr)[-500:])
    provider = MODEL.split("/")[0]
    cfg = {"$schema": "https://opencode.ai/config.json",
           "disabled_providers": sorted({m.split("/")[0] for m in models} - {provider}),
           "providers": {provider: {"models": {m.split("/", 1)[1]: {"disabled": True}
                                               for m in models if m.startswith(provider + "/") and m != MODEL}}}}
    tmp = out / "opencode.json.tmp"
    tmp.write_text(json.dumps(cfg, indent=1))
    os.replace(tmp, target)
    return out


def db_usage(data: pathlib.Path) -> dict:
    """Token totals of a session and of every subagent it started, read from the agent's own database."""
    import sqlite3
    db = sqlite3.connect(f"file:{data / 'opencode.db'}?mode=ro", uri=True)
    rows = db.execute("select model, tokens_input, tokens_output, tokens_reasoning, tokens_cache_read, tokens_cache_write, parent_id from session_v2").fetchall()
    db.close()
    out = {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0}
    for row in rows:
        for key, value in zip(out, row[1:6]):
            out[key] += value or 0
    out["subagents"] = len([r for r in rows if r[6]])
    out["models"] = sorted({(json.loads(r[0]) if r[0] else {}).get("id", "?") for r in rows})
    return out


def session(run_dir: pathlib.Path, name: str, prompt: str, timeout: int = SESSION_TIMEOUT) -> dict:
    """One fresh agent session on the workspace, inside the test container. Returns usage read from the event stream."""
    ws = run_dir / "ws"
    (run_dir / "sessions").mkdir(exist_ok=True)
    (run_dir / "sessions" / f"{name}.prompt.md").write_text(prompt)
    data = run_dir / "oc-data" / name
    data.mkdir(parents=True, exist_ok=True)
    start = time.time()
    res = docker(ws, f"export PATH=/opt/opencode:$PATH; cd /work; opencode run -m {MODEL} --format json",
                 env_file=B2 / "secrets" / "opencode.env",
                 extra=["-v", f"{OPENCODE_BIN}:/opt/opencode:ro", "-v", f"{data}:/root/.local/share/opencode",
                        "-v", f"{oc_config()}:/etc/opencode:ro"] + NO_UPSTREAM,
                 timeout=timeout, stdin=prompt)
    seconds = round(time.time() - start, 1)
    (run_dir / "sessions" / f"{name}.events.jsonl").write_text(res.stdout or "")
    usage = {"input": 0, "output": 0, "reasoning": 0, "cache_read": 0, "cache_write": 0, "steps": 0, "tool_calls": 0}
    text, errors = [], []
    for line in (res.stdout or "").splitlines():
        try:
            ev = json.loads(line)
        except json.JSONDecodeError:
            continue
        part = ev.get("part") or {}
        if ev.get("type") == "step_finish":
            tk = part.get("tokens") or {}
            usage["input"] += tk.get("input", 0)
            usage["output"] += tk.get("output", 0)
            usage["reasoning"] += tk.get("reasoning", 0)
            usage["cache_read"] += (tk.get("cache") or {}).get("read", 0)
            usage["cache_write"] += (tk.get("cache") or {}).get("write", 0)
            usage["steps"] += 1
        elif ev.get("type") == "tool_use":
            usage["tool_calls"] += 1
        elif ev.get("type") == "text":
            text.append(part.get("text", ""))
        elif ev.get("type") == "error":
            errors.append(json.dumps(ev)[:500])
    docker(run_dir, "chown -R %d:%d /work/ws /work/oc-data" % (os.getuid(), os.getgid()))
    try:  # the event stream carries the main session only; the database also has its subagents
        usage.update(db_usage(data))
        if usage["models"] != [MODEL.split("/", 1)[1]]:
            errors.append("OTHER MODEL USED: " + ", ".join(usage["models"]))
    except Exception as exc:
        errors.append("usage database unreadable: " + repr(exc)[:200])
    out = {"name": name, "seconds": seconds, "exit": res.returncode, "timed_out": res.returncode == 124,
           "errors": errors, "final_text": (text[-1] if text else "")[-4000:], **usage}
    (run_dir / "sessions" / f"{name}.result.json").write_text(json.dumps(out, indent=1))
    return out


def collect_patch(run_dir: pathlib.Path) -> str:
    ws = run_dir / "ws"
    git = ["git", "-C", str(ws), "-c", "user.name=bench", "-c", "user.email=bench@example.invalid"]
    subprocess.run(git + ["add", "-A"], capture_output=True)
    first = subprocess.run(git + ["rev-list", "--max-parents=0", "HEAD"], capture_output=True, text=True).stdout.split()[0]
    patch = subprocess.run(git + ["diff", "--cached", "--binary", first], capture_output=True, text=True, errors="replace").stdout
    (run_dir / "patch.diff").write_text(patch)
    return patch


def junit(path: pathlib.Path):
    ok, bad = set(), set()
    for tc in ET.parse(path).getroot().iter("testcase"):
        name = (tc.get("classname") or tc.get("class") or "") + "::" + tc.get("name", "")
        (bad if (tc.find("failure") is not None or tc.find("error") is not None) else ok).add(name)
    return ok, bad


def score(task_id: str, run_dir: pathlib.Path) -> dict:
    """Overlay the hidden test files of the real PR on the workspace and run them."""
    t = task(task_id)
    ws = run_dir / "ws"
    patch = collect_patch(run_dir)
    changed = [l[6:] for l in patch.splitlines() if l.startswith("+++ b/")]
    hidden = sh(["git", "-C", t["repo_dir"], "diff", "--name-only", t["base"], t["merge"]]).stdout.split()
    hidden = [f for f in hidden if f.startswith("tests/")]
    for f in hidden:
        blob = subprocess.run(["git", "-C", t["repo_dir"], "show", f"{t['merge']}:{f}"], capture_output=True)
        target = ws / f
        if blob.returncode == 0:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(blob.stdout)
        elif target.exists():
            target.unlink()
    script = r"""
composer install --no-interaction --no-progress -q 2>&1 | tail -3
if [ -f package.json ]; then
  if grep -q 'packageManager.*bun' package.json; then (bun install >/dev/null 2>&1; bun run build >/dev/null 2>&1) || echo FRONTEND_BUILD_FAILED
  else (npm install --no-audit --no-fund >/dev/null 2>&1; npm run build >/dev/null 2>&1) || echo FRONTEND_BUILD_FAILED; fi
fi
runner=vendor/bin/pest; [ -x $runner ] || runner=vendor/bin/phpunit
rm -f /work/junit-score.xml
php -d memory_limit=-1 $runner --log-junit /work/junit-score.xml %s 2>&1 | sed "s/\x1b\[[0-9;]*m//g" | tail -40
""" % " ".join(t["test_files"])
    res = docker(ws, script, timeout=3600)
    (run_dir / "score.log").write_text((res.stdout or "") + (res.stderr or ""))
    f2p, p2p = t["expected"]["fail_to_pass"], t["expected"]["pass_to_pass"]
    out = {"task": task_id, "patch_lines": len(patch.splitlines()), "files_changed": len(changed),
           "frontend_build_failed": "FRONTEND_BUILD_FAILED" in (res.stdout or ""), "f2p_total": len(f2p), "p2p_total": len(p2p)}
    jx = ws / "junit-score.xml"
    if jx.exists():
        ok, _ = junit(jx)
        shutil.copy(jx, run_dir / "junit-score.xml")
        out.update(f2p_passed=len([n for n in f2p if n in ok]), p2p_passed=len([n for n in p2p if n in ok]), ran=True)
    else:
        out.update(f2p_passed=0, p2p_passed=0, ran=False)
    out["resolved"] = out["ran"] and out["f2p_passed"] == out["f2p_total"] and out["p2p_passed"] == out["p2p_total"]
    if t.get("core") is not None:
        passed = junit(run_dir / "junit-score.xml")[0] if out["ran"] else set()
        out["core_total"] = len(t["core"])
        out["core_passed"] = len([n for n in t["core"] if n in passed])
        out["core_resolved"] = out["ran"] and out["core_passed"] == out["core_total"] and out["p2p_passed"] == out["p2p_total"]
    (run_dir / "score.json").write_text(json.dumps(out, indent=1))
    return out


def cleanup(run_dir: pathlib.Path):
    docker(run_dir, "rm -rf /work/ws")


FACTS = {
    "monica": "Run the tests with `php artisan test` (a single file: `php artisan test path/to/Test.php`). PHP 8.5, Composer and Bun are installed and the dependencies are already in place; the frontend is built with `bun run build`. The tests use an in-memory SQLite database.",
    "coolify": "Run the tests with `vendor/bin/pest` (a single file: `vendor/bin/pest path/to/Test.php`). PHP 8.5, Composer, Node and npm are installed and the dependencies are already in place. The tests use an in-memory SQLite database.",
}


def request_text(t: dict) -> str:
    text = f"# {t['issue_title']}\n\n{t['issue_body'].strip()}\n"
    if t.get("interface"):
        text += "\n" + t["interface"] + "\n"
    return text


def common_rules(t: dict) -> str:
    return ("You are working alone in the repository in the current directory; nobody is available to answer questions, "
            "so decide what is unclear yourself and note the decision. " + FACTS[t["project"]] +
            " Include tests for what you change. When the work is done, commit it with git.")
