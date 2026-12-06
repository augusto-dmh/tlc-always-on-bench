#!/usr/bin/env python3
"""Drive a locally running OpenBot from scripts: no browser, standard library only.

Library:
    import ob
    bot = ob.create_bot("builder", "You build features ...")
    ob.add_skill(bot, "/path/to/skill-dir")          # a directory holding SKILL.md
    out = ob.send(bot, "Do the task")                 # {answer, tool_calls, usage, ...}
    ob.copy_in("/host/repo", ob.workspace(bot) + "/repo")
    ob.exec_in_computer("git -C repo status", bot=bot)
    ob.copy_out(ob.workspace(bot) + "/repo", "/host/out")
    ob.delete_bot(bot)

CLI: python3 ob.py --help

Where things are:
    API            http://localhost:<SERVER_PORT>/api/v2/organizations/default/...
    auth           header X-OpenBot-Install-Token: <OPENBOT_INSTALL_TOKEN from openbot/.env>
    every write    needs a fresh Idempotency-Key header
    computer       one container for the person (all Bots share it):
                   openbot-computer-person-dev-local-user, a Bot's files in
                   /workspace/computers/<bot id>
    usage          results/openbot-usage.jsonl, written by the in-network relay (relay.ts)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
import uuid
from datetime import datetime, timezone
from pathlib import Path

BENCH = Path(__file__).resolve().parents[2]
CHECKOUT = Path(os.environ.get("OPENBOT_CHECKOUT", BENCH / "openbot"))
RESULTS = Path(os.environ.get("OPENBOT_RESULTS", BENCH / "results"))
USAGE_LOG = RESULTS / "openbot-usage.jsonl"
RELAY_LOG = RESULTS / "ds-proxy-docker.log"
DUMP_DIR = RESULTS / "openbot-requests"
ORG = os.environ.get("OPENBOT_ORG", "default")
RELAY_NAME = "openbot-bench-relay"
RELAY_PORT = 4319
MODEL_CONTAINERS = ["openbot-server-1", "openbot-agent-langgraph-ts-1", "openbot-agent-langgraph-agui-1"]
ROLE_LIMIT = 5000


class OpenBotError(RuntimeError):
    def __init__(self, status: int, body: object):
        self.status, self.body = status, body
        detail = body.get("detail") or body.get("title") if isinstance(body, dict) else body
        super().__init__(f"HTTP {status}: {detail}")


# ---------------------------------------------------------------- configuration and HTTP

def _env() -> dict[str, str]:
    values: dict[str, str] = {}
    for line in (CHECKOUT / ".env").read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def _base() -> str:
    env = _env()
    return os.environ.get("OPENBOT_API_URL") or f"http://localhost:{env.get('SERVER_PORT') or env.get('PORT') or '3001'}"


def api(method: str, path: str, body: object | None = None, timeout: float = 120.0) -> object:
    """Call the API. `path` is relative to /api/v2/organizations/<org> unless it starts with /api."""
    url = _base() + (path if path.startswith("/api") else f"/api/v2/organizations/{ORG}{path}")
    # Without this capability the server leaves a turn it is carrying on (between one run and the next) out of a
    # conversation's `work`, and send() took such a turn as over while the Bot was still working.
    headers = {"X-OpenBot-Install-Token": _env()["OPENBOT_INSTALL_TOKEN"], "Accept": "application/json",
               "OpenBot-Capabilities": "conversation-work-turn"}
    data = None
    if method != "GET":
        headers["Idempotency-Key"] = str(uuid.uuid4())
    if body is not None:
        data = json.dumps(body).encode()
        headers["Content-Type"] = "application/json"
    request = urllib.request.Request(url, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        raw = error.read()
        try:
            parsed: object = json.loads(raw)
        except ValueError:
            parsed = raw.decode(errors="replace")
        raise OpenBotError(error.code, parsed) from None
    return json.loads(raw) if raw else None


def _pages(path: str, key: str) -> list[dict]:
    items: list[dict] = []
    cursor = None
    while True:
        sep = "&" if "?" in path else "?"
        page = api("GET", path + (f"{sep}cursor={cursor}" if cursor else ""))
        items += page[key]
        cursor = page.get("nextCursor")
        if not cursor:
            return items


def _run(cmd: list[str], *, stdin: bytes | None = None, check: bool = True, timeout: float | None = None) -> subprocess.CompletedProcess:
    proc = subprocess.run(cmd, input=stdin, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    if check and proc.returncode != 0:
        raise RuntimeError(f"{' '.join(cmd[:4])} ... exited {proc.returncode}: {proc.stderr.decode(errors='replace')[-2000:]}")
    return proc


# ---------------------------------------------------------------- Bots

def list_bots() -> list[dict]:
    return _pages("/bots", "bots")


def bot_id(bot: str | dict) -> str:
    """Accept a Bot id, a Bot name, or the dict create_bot returned."""
    if isinstance(bot, dict):
        return bot["id"]
    bots = list_bots()
    if any(b["id"] == bot for b in bots):
        return bot
    named = [b for b in bots if b["name"] == bot]
    if len(named) != 1:
        raise LookupError(f"{len(named)} Bots are named {bot!r}; pass the id")
    return named[0]["id"]


def create_bot(name: str, instructions: str, title: str = "", visibility: str = "private") -> dict:
    """Make a Bot that runs inside OpenBot on `instructions` (its role description, the persona).

    The role description is capped at 5000 characters by the API. Put anything longer in a skill
    (add_skill) or in a file in the Bot's workspace that the role tells it to read.
    """
    if len(instructions.strip()) > ROLE_LIMIT:
        raise ValueError(f"instructions are {len(instructions.strip())} characters; the API allows {ROLE_LIMIT}")
    return api("POST", "/bots", {"name": name, "title": title, "roleDescription": instructions, "visibility": visibility})["bot"]


def update_bot(bot: str | dict, **fields: object) -> dict:
    """PATCH a Bot: name, title, roleDescription, visibility."""
    return api("PATCH", f"/bots/{bot_id(bot)}", fields)["bot"]


def reset_bot(bot: str | dict, validate_only: bool = False) -> dict:
    """Delete what the Bot holds for the caller: conversations, memory, routines, approvals."""
    return api("POST", f"/bots/{bot_id(bot)}/reset", {"validateOnly": validate_only})


def delete_bot(bot: str | dict, reset: bool = True, purge_workspace: bool = False) -> dict:
    """Reset the Bot (conversations, memory, routines), delete it (soft), optionally remove its files."""
    ident = bot_id(bot)
    report: dict = {"id": ident}
    if reset:
        try:
            report["reset"] = reset_bot(ident)["deleted"]
        except OpenBotError as error:
            report["reset_error"] = str(error)
    api("DELETE", f"/bots/{ident}")
    report["deleted"] = True
    if purge_workspace:
        report["workspace_purged"] = purge_workspace_of(ident)
    return report


# ---------------------------------------------------------------- skills

def _skill_md(skill_dir: str | Path) -> tuple[str, str, str]:
    text = (Path(skill_dir) / "SKILL.md").read_text()
    name, description, body = Path(skill_dir).name, "", text
    match = re.match(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", text, re.S)
    if match:
        front, body = match.group(1), match.group(2)
        lines = front.splitlines()
        for index, line in enumerate(lines):
            key, _, value = line.partition(":")
            value = value.strip()
            if value in (">", ">-", "|", "|-", ""):
                block = []
                for following in lines[index + 1:]:
                    if following[:1] not in (" ", "\t"):
                        break
                    block.append(following.strip())
                value = " ".join(block)
            value = value.strip().strip('"').strip("'")
            if key.strip() == "name" and value:
                name = value
            elif key.strip() == "description":
                description = value
    return name, description, body.strip()


def skill_slug(name: str) -> str:
    slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")[:40].strip("-")
    if len(slug) < 2:
        raise ValueError(f"cannot make a skill slug from {name!r}")
    return slug


def add_skill(bot: str | dict, skill_dir: str | Path, for_everyone: bool = False, copy_files: bool = True) -> dict:
    """Save SKILL.md as an OpenBot skill and give it to the Bot.

    An OpenBot skill is a slug, a title, a one-line summary and an instruction text; it has no files.
    Any other file in `skill_dir` is copied to <bot workspace>/skills/<slug>/ and the instruction
    text is told where they are.
    """
    ident = bot_id(bot)
    name, description, body = _skill_md(skill_dir)
    slug = skill_slug(name)
    extras = [p for p in Path(skill_dir).rglob("*") if p.is_file() and p.name != "SKILL.md"]
    if extras and copy_files:
        where = f"{workspace(ident)}/skills/{slug}"
        copy_in(skill_dir, where)
        body += f"\n\nThis skill's supporting files are on your computer in {where}/ (relative to your workspace: skills/{slug}/)."
    payload: dict = {"title": name, "summary": description[:300], "instructions": body, "tools": []}
    if for_everyone:
        payload["forEveryone"] = True
    skill = api("PUT", f"/skills/{slug}", payload)
    grant = api("PUT", f"/bots/{ident}/grants/skill:{slug}", {})
    return {"slug": slug, "skill": skill, "grant": grant["id"], "files_copied": len(extras) if copy_files else 0}


def remove_skill(slug: str) -> None:
    api("DELETE", f"/skills/{slug}")


# ---------------------------------------------------------------- handing work to another Bot

def grant_handoff(asker: str | dict, *answerers: str | dict) -> dict:
    """Let `asker` hand work to each of `answerers` (directional; an administrator's grant)."""
    ident = bot_id(asker)
    for other in answerers:
        api("PUT", f"/bots/{ident}/grants/bot:{bot_id(other)}", {})
    return api("GET", f"/bots/{ident}/handoff")


# ---------------------------------------------------------------- conversations

def start_conversation(*bots: str | dict, group: bool = False) -> dict:
    body: dict = {"botIds": [bot_id(b) for b in bots]}
    if group:
        body["group"] = True
    return api("POST", "/conversations", body)["conversation"]


def messages(conversation_id: str, bot: str | dict | None = None) -> list[dict]:
    """Every message of a conversation, oldest first. A conversation that is not a group needs `bot`."""
    path = f"/conversations/{conversation_id}/messages" + (f"?botId={bot_id(bot)}" if bot else "")
    return list(reversed(_pages(path, "messages")))


def _usage_lines(since: float, until: float | None = None) -> list[dict]:
    if not USAGE_LOG.exists():
        return []
    lines = []
    for raw in USAGE_LOG.read_text().splitlines():
        try:
            line = json.loads(raw)
            at = datetime.fromisoformat(line["ts"].replace("Z", "+00:00")).timestamp()
        except (ValueError, KeyError):
            continue
        if at >= since and (until is None or at <= until):
            lines.append(line)
    return lines


def usage_between(since: float, until: float | None = None) -> dict:
    """Token usage of every model request the relay saw in the window, summed and per session."""
    total = {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "cached_tokens": 0, "reasoning_tokens": 0, "failed_requests": 0, "uncounted_requests": 0}
    sessions: dict[str, dict] = {}
    for line in _usage_lines(since, until):
        usage = line.get("usage") or {}
        per = sessions.setdefault(line.get("session") or "", {"requests": 0, "prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0, "model": line.get("model"), "system": (line.get("systemHead") or "")[:80]})
        for bucket in (total, per):
            bucket["requests"] += 1
            bucket["prompt_tokens"] += usage.get("prompt_tokens") or 0
            bucket["completion_tokens"] += usage.get("completion_tokens") or 0
            bucket["total_tokens"] += usage.get("total_tokens") or 0
        total["cached_tokens"] += (usage.get("prompt_tokens_details") or {}).get("cached_tokens") or usage.get("prompt_cache_hit_tokens") or 0
        total["reasoning_tokens"] += (usage.get("completion_tokens_details") or {}).get("reasoning_tokens") or 0
        if (line.get("status") or 0) >= 400:
            total["failed_requests"] += 1
        elif not usage:
            total["uncounted_requests"] += 1
    total["by_session"] = sessions
    total["source"] = str(USAGE_LOG) if USAGE_LOG.exists() else "no relay usage log: run `ob.py relay-up`"
    return total


def tool_calls_between(since: float, until: float | None = None) -> list[dict]:
    """Every tool call a model asked for in the window, in order, as the relay saw it."""
    calls = []
    for line in _usage_lines(since, until):
        for call in line.get("toolCalls") or []:
            try:
                arguments: object = json.loads(call.get("arguments") or "{}")
            except ValueError:
                arguments = call.get("arguments")
            calls.append({"ts": line["ts"], "session": line.get("session"), "name": call.get("name"), "arguments": arguments})
    return calls


def computer_actions(bot: str | dict | None = None, since: float | None = None) -> list[dict]:
    """The computer actions OpenBot's audit trail holds (PostgreSQL, table audit_events)."""
    where = ["event_type like 'computer.%'"]
    if bot:
        where.append(f"target_id = '{bot_id(bot)}'")
    if since:
        where.append(f"created_at >= to_timestamp({since:.3f})")
    sql = f"select coalesce(json_agg(row_to_json(t)), '[]') from (select created_at, event_type, target_id as bot, payload from audit_events where {' and '.join(where)} order by created_at) t"
    return json.loads(db(sql))


def stop_run(conversation: str, run: str) -> bool:
    """Stop a Bot's turn. Deleting a Bot does not stop a turn it is in: it goes on calling the model."""
    try:
        api("POST", f"/conversations/{conversation}/runs/{run}/stop", {})
        return True
    except OpenBotError:
        return False


def spent_since(since: float) -> float:
    """Dollars at list price of every model call the relay saw since `since`."""
    return sum((((row.get("usage") or {}).get("opencode") or {}).get("list_cost") or 0) for row in _usage_lines(since))


def over_cost(since: float) -> bool:
    """True when the turn passed OB_MAX_COST dollars: the relay is stopped, so no Bot can spend more."""
    cap = float(os.environ.get("OB_MAX_COST") or 0)
    if cap and spent_since(since) > cap:
        _run(["docker", "stop", "openbot-bench-relay"], check=False)
        return True
    return False


def send(bot: str | dict, message: str, conversation: str | None = None, timeout: float = 1800.0, poll: float = 2.0, settle: float = 45.0, on_start=None) -> dict:
    """Send `message` to `bot`, wait for its turn (and any hand-off it started) to end, return the result.

    Returns answer (the Bot's last reply), replies (every reply of the turn, each with its Bot),
    tool_calls (name and arguments, from the relay log), tool_results (what the tools answered, from
    the transcript), usage (tokens, from the relay log), outcome (succeeded, interrupted, cancelled,
    failed, or timeout), conversation and run ids. Pass `conversation` to continue one.

    usage and tool_calls are everything the relay saw between the send and the end of the turn, so
    they are this turn's only when nothing else is running on the deployment at the same time.
    """
    ident = bot_id(bot)
    if conversation is None:
        conversation = start_conversation(ident)["id"]
    group = False
    try:
        info = api("GET", f"/conversations/{conversation}")["conversation"]
        group = len(info.get("botIds") or []) > 1
    except OpenBotError:
        pass
    message_id = str(uuid.uuid4())
    started = time.time()
    body: dict = {"id": message_id, "text": message}
    if not group:
        body["botId"] = ident
    run_id = api("POST", f"/conversations/{conversation}/messages", body)["id"]
    if on_start:
        on_start(conversation, run_id)

    outcome, ended_at, deadline = None, None, started + timeout
    # A group has no run of its own to ask about (each Bot runs on a thread of its own), so there
    # the transcript alone says when the turn is over.
    checked, capped = time.time(), False
    while not group and time.time() < deadline:
        if time.time() - checked > 30:
            checked = time.time()
            if over_cost(started - 1):
                capped = True
                break
        try:
            run = api("GET", f"/conversations/{conversation}/runs/{run_id}")["run"]
            if run["outcome"]:
                outcome, ended_at = run["outcome"], run["endedAt"]
                break
        except OpenBotError as error:
            if error.status != 404:
                raise
        time.sleep(poll)

    # A hand-off to another Bot, or a group's next speaker, runs after the first run has ended: wait
    # until the conversation shows nothing in progress and the transcript stops growing.
    quiet_since, last_count, said, settled = time.time(), -1, [], False
    while time.time() < deadline and not capped:
        if time.time() - checked > 30:
            checked = time.time()
            if over_cost(started - 1):
                capped = True
                break
        try:
            work = api("GET", f"/conversations/{conversation}")["conversation"].get("work") or []
        except OpenBotError:
            work = []
        said = messages(conversation, None if group else ident)
        position = next((i for i, m in enumerate(said) if m["id"] == message_id), -1)
        answered = any(m["role"] == "bot" for m in said[position + 1:])
        busy = bool(work) or any(m["status"] in ("queued", "running") for m in said) or (group and not answered)
        if busy or len(said) != last_count:
            quiet_since, last_count = time.time(), len(said)
        elif time.time() - quiet_since >= settle:
            settled = True
            break
        time.sleep(poll)
    if capped:
        outcome = "cost-cap"
    if outcome is None:
        if not settled:
            outcome = "timeout"
        else:
            states = [m["status"] for m in said[position + 1:] if m["role"] == "bot"]
            outcome = "failed" if "failed" in states else "interrupted" if "waiting" in states else "succeeded"
    finished = time.time()

    position = next((i for i, m in enumerate(said) if m["id"] == message_id), -1)
    turn = said[position + 1:] if position >= 0 else said
    replies = [{"botId": m["botId"], "text": m["text"], "status": m["status"], **({"answeredBy": m["answeredBy"]} if m.get("answeredBy") else {}), **({"reason": m["reason"]} if m.get("reason") else {})} for m in turn if m["role"] == "bot" and (m["text"] or m["status"] != "completed")]
    tool_results = []
    for m in turn:
        if m["role"] != "tool":
            continue
        try:
            tool_results.append(json.loads(m["text"]))
        except ValueError:
            tool_results.append(m["text"])
    return {
        "answer": next((r["text"] for r in reversed(replies) if r["text"]), ""),
        "replies": replies,
        "tool_calls": tool_calls_between(started - 1, finished + 1),
        "tool_results": tool_results,
        "usage": usage_between(started - 1, finished + 1),
        "outcome": outcome,
        "ended_at": ended_at,
        "seconds": round(finished - started, 1),
        "conversation": conversation,
        "run": run_id,
        "bot": ident,
    }


def delete_conversation(conversation_id: str) -> None:
    api("DELETE", f"/conversations/{conversation_id}")


# ---------------------------------------------------------------- the computer

def computer_container() -> str:
    """The container the supervisor made as the person's computer; every Bot shares it."""
    names = _run(["docker", "ps", "--filter", "label=openbot.supervisor=true", "--filter", "label=openbot.namespace=openbot", "--format", "{{.Names}}"]).stdout.decode().split()
    if not names:
        raise RuntimeError("no computer is running: call wake(bot) or have a Bot run a command first")
    person = [n for n in names if "-person-" in n]
    return (person or names)[0]


def wake(bot: str | dict, timeout: float = 120.0) -> str:
    """Start the Bot's computer when it is not running, and make the Bot's workspace directory."""
    ident = bot_id(bot)
    api("POST", f"/computers/{ident}/exec", {"command": "true"}, timeout=timeout)
    return computer_container()


def workspace(bot: str | dict) -> str:
    """Where a Bot's own files are on the computer; its commands start there."""
    return f"/workspace/computers/{bot_id(bot)}"


def exec_in_computer(cmd: str, bot: str | dict | None = None, cwd: str | None = None, timeout: float | None = None, via_api: bool = False) -> dict:
    """Run a shell command on the computer and return {exit_code, stdout, stderr}.

    Default: `docker exec` as root, in `cwd`, or in the Bot's workspace when `bot` is given. Nothing
    is recorded by OpenBot and there is no time limit. With via_api=True it goes through OpenBot's
    own endpoint as the Bot's action instead: audited, 10 minutes at most, output may be truncated.
    """
    if via_api:
        if bot is None:
            raise ValueError("via_api needs a bot")
        body: dict = {"command": cmd}
        if timeout:
            body["timeoutMs"] = int(min(max(timeout, 1), 600) * 1000)
        out = api("POST", f"/computers/{bot_id(bot)}/exec", body, timeout=(timeout or 600) + 30)
        return {"exit_code": out.get("exitCode"), "stdout": out.get("stdout", ""), "stderr": out.get("stderr", ""), "truncated": out.get("truncated"), "timed_out": out.get("timedOut")}
    workdir = cwd or (workspace(bot) if bot else "/workspace")
    proc = _run(["docker", "exec", "-w", workdir, computer_container(), "bash", "-lc", cmd], check=False, timeout=timeout)
    return {"exit_code": proc.returncode, "stdout": proc.stdout.decode(errors="replace"), "stderr": proc.stderr.decode(errors="replace")}


def install_tools(packages: str = "git") -> dict:
    """apt-get install into the computer (its image has no git). Lost when the computer is recreated."""
    return exec_in_computer(f"command -v {packages.split()[0]} >/dev/null 2>&1 && echo already-installed || (apt-get update -qq && DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends {packages} ca-certificates >/dev/null && echo installed)", cwd="/")


def copy_in(host_dir: str | Path, path: str) -> dict:
    """Copy the contents of a host directory to `path` on the computer (made if missing), as root's files."""
    host_dir = Path(host_dir).resolve()
    if not host_dir.is_dir():
        raise NotADirectoryError(host_dir)
    container = computer_container()
    _run(["docker", "exec", container, "mkdir", "-p", path])
    pack = subprocess.Popen(["tar", "-C", str(host_dir), "-cf", "-", "."], stdout=subprocess.PIPE)
    unpack = subprocess.run(["docker", "exec", "-i", container, "tar", "-C", path, "--no-same-owner", "-xf", "-"], stdin=pack.stdout, stderr=subprocess.PIPE)
    pack.stdout.close()
    if pack.wait() != 0 or unpack.returncode != 0:
        raise RuntimeError(f"copy_in failed: {unpack.stderr.decode(errors='replace')[-1000:]}")
    return {"container": container, "path": path}


def copy_out(path: str, host_dir: str | Path) -> dict:
    """Copy the contents of `path` on the computer into a host directory (made if missing)."""
    host_dir = Path(host_dir).resolve()
    host_dir.mkdir(parents=True, exist_ok=True)
    container = computer_container()
    pack = subprocess.Popen(["docker", "exec", container, "tar", "-C", path, "-cf", "-", "."], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    unpack = subprocess.run(["tar", "-C", str(host_dir), "--no-same-owner", "-xf", "-"], stdin=pack.stdout, stderr=subprocess.PIPE)
    pack.stdout.close()
    err = pack.stderr.read().decode(errors="replace")
    if pack.wait() != 0 or unpack.returncode != 0:
        raise RuntimeError(f"copy_out failed: {err[-1000:]} {unpack.stderr.decode(errors='replace')[-1000:]}")
    return {"container": container, "host_dir": str(host_dir)}


def git_diff(repo_path: str, out_file: str | Path | None = None, base: str = "HEAD") -> str:
    """The repository's changes against `base` as a patch, new files included (stages everything in the copy)."""
    container = computer_container()
    safe = ["-c", "safe.directory=*"]
    _run(["docker", "exec", container, "git", *safe, "-C", repo_path, "add", "-A"])
    patch = _run(["docker", "exec", container, "git", *safe, "-C", repo_path, "diff", "--cached", "--binary", base]).stdout
    if out_file:
        Path(out_file).parent.mkdir(parents=True, exist_ok=True)
        Path(out_file).write_bytes(patch)
    return patch.decode(errors="replace")


def purge_workspace_of(bot_identifier: str) -> bool:
    """Remove a Bot's files from the computer. Takes the id only, and only an agent_<uuid> directory."""
    if not re.fullmatch(r"agent_[0-9a-f-]{36}", bot_identifier):
        raise ValueError("purge takes a made Bot's id (agent_<uuid>)")
    _run(["docker", "exec", computer_container(), "rm", "-rf", "--", f"/workspace/computers/{bot_identifier}"])
    return True


# ---------------------------------------------------------------- learning, database

def learning(enabled: bool | None = None) -> dict:
    """Read Automatic Learning's deployment switch, or set it (PATCH /settings/learning)."""
    if enabled is None:
        return api("GET", "/settings/learning")
    return api("PATCH", "/settings/learning", {"enabled": enabled})


def db(sql: str) -> str:
    """Run one SQL statement in the compose PostgreSQL and return psql's unaligned output."""
    return _run(["docker", "exec", "-i", "openbot-postgres-1", "sh", "-c", 'psql -U "$POSTGRES_USER" -d "$POSTGRES_DB" -At -v ON_ERROR_STOP=1 -f -'], stdin=sql.encode()).stdout.decode().strip()


# ---------------------------------------------------------------- the in-network relay

def relay_check() -> dict:
    """Can the containers that call the model reach OPENAI_BASE_URL?"""
    probe = 'const u=(process.env.OPENAI_BASE_URL||"http://host.docker.internal:4319/v1")+"/models";try{const r=await fetch(u,{signal:AbortSignal.timeout(5000)});console.log(r.status)}catch(e){console.log(e.name)}'
    out = {}
    for name in MODEL_CONTAINERS[:2]:
        proc = _run(["docker", "exec", name, "sh", "-c", f"(command -v bun >/dev/null && bun -e '{probe}') || node --input-type=module -e '{probe}'"], check=False)
        out[name] = proc.stdout.decode().strip() or proc.stderr.decode().strip()[-200:]
    return out


def relay_up(dump: bool = False, recreate: bool = False) -> dict:
    """Run relay.ts on the OpenBot network and point host.docker.internal at it in the model's callers.

    Needed while the host firewall drops container -> host traffic, which makes the host relay on
    port 4319 unreachable from the OpenBot containers (every model call then times out).
    OPENAI_BASE_URL is not changed: the containers' /etc/hosts entry for host.docker.internal is.
    Docker rewrites that file when a container is recreated, so run this again after start.sh.
    """
    RESULTS.mkdir(parents=True, exist_ok=True)
    for file in (USAGE_LOG, RELAY_LOG):
        file.touch()
    running = _run(["docker", "ps", "-a", "--filter", f"name=^{RELAY_NAME}$", "--format", "{{.State}}"]).stdout.decode().strip()
    if running and (recreate or running != "running"):
        _run(["docker", "rm", "-f", RELAY_NAME])
        running = ""
    if not running:
        image = _run(["docker", "inspect", "openbot-server-1", "--format", "{{.Config.Image}}"]).stdout.decode().strip()
        cmd = ["docker", "run", "-d", "--name", RELAY_NAME, "--network", "openbot_default", "--restart", "unless-stopped", "--no-healthcheck",
               "--user", f"{os.getuid()}:{os.getgid()}", "--entrypoint", "bun",
               "-e", f"DS_PROXY_PORT={RELAY_PORT}", "-e", "DS_PROXY_LOG=/results/" + RELAY_LOG.name, "-e", "DS_PROXY_USAGE_LOG=/results/" + USAGE_LOG.name,
               "-v", f"{Path(__file__).resolve().parent / 'relay.ts'}:/relay/relay.ts:ro", "-v", f"{RESULTS}:/results"]
        if dump:
            DUMP_DIR.mkdir(parents=True, exist_ok=True)
            cmd += ["-e", "DS_PROXY_DUMP_DIR=/results/" + DUMP_DIR.name]
        _run(cmd + [image, "/relay/relay.ts"])
        time.sleep(1.5)
    address = _run(["docker", "inspect", RELAY_NAME, "--format", '{{(index .NetworkSettings.Networks "openbot_default").IPAddress}}']).stdout.decode().strip()
    pointed = []
    for name in MODEL_CONTAINERS:
        script = f"H=\"$(grep -v 'host.docker.internal' /etc/hosts)\"; printf '%s\\n%s host.docker.internal\\n' \"$H\" '{address}' > /etc/hosts"
        if _run(["docker", "exec", "-u", "0", name, "sh", "-c", script], check=False).returncode == 0:
            pointed.append(name)
    return {"relay": RELAY_NAME, "address": address, "pointed": pointed, "check": relay_check()}


# ---------------------------------------------------------------- CLI

def _text(value: str) -> str:
    """`@path` reads the file when it exists; anything else, an @mention included, is the text itself."""
    if value.startswith("@") and "\n" not in value and len(value) < 4096 and Path(value[1:]).is_file():
        return Path(value[1:]).read_text()
    return value


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Drive a local OpenBot from scripts.")
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("create-bot"); p.add_argument("name"); p.add_argument("instructions", help="text, or @path of an existing file"); p.add_argument("--title", default="")
    sub.add_parser("list-bots")
    p = sub.add_parser("add-skill"); p.add_argument("bot"); p.add_argument("skill_dir"); p.add_argument("--everyone", action="store_true")
    p = sub.add_parser("send"); p.add_argument("bot"); p.add_argument("message", help="text, or @path of an existing file"); p.add_argument("--conversation"); p.add_argument("--timeout", type=float, default=1800)
    p = sub.add_parser("messages"); p.add_argument("conversation"); p.add_argument("--bot")
    p = sub.add_parser("group"); p.add_argument("bots", nargs="+")
    p = sub.add_parser("grant-handoff"); p.add_argument("asker"); p.add_argument("answerers", nargs="+")
    p = sub.add_parser("exec"); p.add_argument("command"); p.add_argument("--bot"); p.add_argument("--cwd"); p.add_argument("--api", action="store_true"); p.add_argument("--timeout", type=float)
    p = sub.add_parser("wake"); p.add_argument("bot")
    p = sub.add_parser("install-tools"); p.add_argument("packages", nargs="?", default="git")
    p = sub.add_parser("copy-in"); p.add_argument("host_dir"); p.add_argument("path")
    p = sub.add_parser("copy-out"); p.add_argument("path"); p.add_argument("host_dir")
    p = sub.add_parser("diff"); p.add_argument("repo_path"); p.add_argument("--out"); p.add_argument("--base", default="HEAD")
    p = sub.add_parser("reset-bot"); p.add_argument("bot"); p.add_argument("--preview", action="store_true")
    p = sub.add_parser("delete-bot"); p.add_argument("bot"); p.add_argument("--no-reset", action="store_true"); p.add_argument("--purge-workspace", action="store_true")
    p = sub.add_parser("learning"); p.add_argument("state", nargs="?", choices=["on", "off"])
    p = sub.add_parser("actions"); p.add_argument("--bot")
    p = sub.add_parser("relay-up"); p.add_argument("--dump", action="store_true"); p.add_argument("--recreate", action="store_true")
    sub.add_parser("relay-check")
    p = sub.add_parser("api"); p.add_argument("method"); p.add_argument("path"); p.add_argument("body", nargs="?")
    a = parser.parse_args(argv)

    if a.cmd == "create-bot": out = create_bot(a.name, _text(a.instructions), a.title)
    elif a.cmd == "list-bots": out = [{k: b.get(k) for k in ("id", "name", "title", "mine", "framework")} for b in list_bots()]
    elif a.cmd == "add-skill": out = add_skill(a.bot, a.skill_dir, a.everyone)
    elif a.cmd == "send": out = send(a.bot, _text(a.message), a.conversation, a.timeout)
    elif a.cmd == "messages": out = messages(a.conversation, a.bot)
    elif a.cmd == "group": out = start_conversation(*a.bots, group=True)
    elif a.cmd == "grant-handoff": out = grant_handoff(a.asker, *a.answerers)
    elif a.cmd == "exec":
        out = exec_in_computer(a.command, a.bot, a.cwd, a.timeout, a.api)
        sys.stdout.write(out["stdout"]); sys.stderr.write(out["stderr"])
        return out["exit_code"] or 0
    elif a.cmd == "wake": out = wake(a.bot)
    elif a.cmd == "install-tools": out = install_tools(a.packages)
    elif a.cmd == "copy-in": out = copy_in(a.host_dir, a.path)
    elif a.cmd == "copy-out": out = copy_out(a.path, a.host_dir)
    elif a.cmd == "diff":
        patch = git_diff(a.repo_path, a.out, a.base)
        if not a.out:
            sys.stdout.write(patch)
        return 0
    elif a.cmd == "reset-bot": out = reset_bot(a.bot, a.preview)
    elif a.cmd == "delete-bot": out = delete_bot(a.bot, not a.no_reset, a.purge_workspace)
    elif a.cmd == "learning": out = learning(None if a.state is None else a.state == "on")
    elif a.cmd == "actions": out = computer_actions(a.bot)
    elif a.cmd == "relay-up": out = relay_up(a.dump, a.recreate)
    elif a.cmd == "relay-check": out = relay_check()
    else: out = api(a.method.upper(), a.path, json.loads(a.body) if a.body else None)
    print(json.dumps(out, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (OpenBotError, RuntimeError, LookupError, ValueError, OSError) as error:
        print(f"error: {error}", file=sys.stderr)
        if isinstance(error, OpenBotError):
            print(json.dumps(error.body, indent=2) if isinstance(error.body, dict) else error.body, file=sys.stderr)
        sys.exit(1)
