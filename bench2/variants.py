"""The ways of working under comparison. Each takes the task and the run folder and returns its sessions."""
import json
import pathlib
import subprocess
import sys
import time
import uuid

import lib

HARNESS = pathlib.Path.home() / "projects" / "cdv-harness"
HARNESS_TAG = "v0.5.0"
FEATURE = "issue"
WORK = f".specs/features/{FEATURE}"


def repo_setup_note(t: dict, harness: bool) -> str:
    if not harness:
        return ""
    where = ".claude/CLAUDE.md (with the rules in .claude/rules/ and the skills in .claude/skills/)" if t["project"] == "monica" \
        else "AGENTS.md (with the skills in .claude/skills/)"
    return f" The repository's own instructions for coding agents are in {where}; read them before you start."


# 1. Plain session ---------------------------------------------------------------------------------------------------

def plain(t: dict, run_dir: pathlib.Path, harness: bool = True) -> list:
    lib.new_workspace(t["id"], harness, run_dir)
    prompt = lib.common_rules(t) + repo_setup_note(t, harness) + "\n\nResolve this issue:\n\n" + lib.request_text(t)
    return [lib.session(run_dir, "01-build", prompt)]


# 2. Persona files with a pasted handoff between sessions (the 2024 way) ---------------------------------------------

def persona(t: dict, run_dir: pathlib.Path, harness: bool = True) -> list:
    lib.new_workspace(t["id"], harness, run_dir)
    p = {n: (lib.B2 / "personas" / f"{n}.md").read_text().strip() for n in ("engineer", "reviewer", "qa")}
    env = lib.common_rules(t) + repo_setup_note(t, harness)
    out = [lib.session(run_dir, "01-engineer", f"{p['engineer']}\n\n{env}\n\nResolve this issue:\n\n{lib.request_text(t)}")]
    summary = out[0]["final_text"]
    diff = lib.collect_patch(run_dir)
    if len(diff) > 150_000:
        diff = diff[:150_000] + "\n[diff cut here: read the rest in the repository with git]\n"
    handoff = (f"A colleague changed the repository in the current directory. Their summary:\n\n{summary}\n\n"
               f"The diff of the change:\n\n```diff\n{diff}\n```\n\n" + lib.FACTS[t["project"]] +
               " Nobody is available to answer questions.")
    out.append(lib.session(run_dir, "02-reviewer", f"{p['reviewer']}\n\n{handoff}\n\nReview this change."))
    out.append(lib.session(run_dir, "03-qa", f"{p['qa']}\n\n{handoff}\n\nTest this change."))
    out.append(lib.session(run_dir, "04-engineer", (
        f"{p['engineer']}\n\n{env}\n\nYou resolved the issue below earlier; your summary then was:\n\n{summary}\n\n"
        f"The code reviewer answered:\n\n{out[1]['final_text']}\n\nThe QA specialist answered:\n\n{out[2]['final_text']}\n\n"
        f"Address what they raised, where they are right.\n\nThe issue:\n\n{lib.request_text(t)}")))
    return out


# 3. The skill chain of cdv-harness, staged by this runner -----------------------------------------------------------

STANDING = """# Standing orders of this run

This run is unattended. The developer is away for the whole run and no question dialog exists.

1. One piece per session: this session does one stage and stops. It ends by committing its work (when the stage
   changes code) and writing its handoff file `{work}/handoffs/<role>-01.md`: the state checked by command (HEAD, clean
   tree or not, which tests ran and their result), what is next, and what was not done.
2. No question is asked. Where a skill says to ask the developer a product decision, take the option you would
   recommend, and log it in `{work}/decisions.md` as one numbered line with the reason. Where a skill needs the
   developer's approval of the plan, the approval line reads `**Approved**: unattended run - no developer available`.
3. Tests: before a commit, only the tests of the files touched, plus the formatter on changed files.
4. No card, no ticket, no pull request, no push, no deploy, no browser: this repository has no ticket system and no
   running app in this run. Skip any step of a skill that needs one, and say so in the handoff file.
5. The review and the code review never change the code. The fix pass is one pass.
6. Stay inside this repository. Conventional Commits in English with a scope, no `Co-Authored-By` trailer.
"""


def chain_workspace(t: dict, run_dir: pathlib.Path, harness: bool) -> pathlib.Path:
    """The workspace with cdv-harness vendored by its own sync and the repository's profile, committed as the start."""
    ws = lib.new_workspace(t["id"], harness, run_dir)
    (ws / ".claude" / "harness").mkdir(parents=True, exist_ok=True)
    profile = (lib.B2 / "profiles" / f"{t['project']}.yaml").read_text()
    if not harness:
        profile = profile.replace("instructions_file: .claude/CLAUDE.md", "instructions_file: CLAUDE.md")
        profile = profile.replace("instructions_file: AGENTS.md", "instructions_file: CLAUDE.md")
        (ws / "CLAUDE.md").write_text("# Instructions\n")
    (ws / ".claude" / "harness" / "profile.yaml").write_text(profile)
    res = lib.sh([str(HARNESS / "bin" / "harness"), "sync", HARNESS_TAG, "--from", str(HARNESS), "--repo", str(ws)])
    if res.returncode != 0:
        raise RuntimeError("harness sync failed: " + (res.stdout + res.stderr)[-1500:])
    work = ws / WORK
    (work / "handoffs").mkdir(parents=True, exist_ok=True)
    (work / "request.md").write_text(lib.request_text(t))
    (work / "standing-orders.md").write_text(STANDING.format(work=WORK))
    git = ["git", "-C", str(ws), "-c", "user.name=bench", "-c", "user.email=bench@example.invalid"]
    subprocess.run(git + ["add", "-A"], check=True, capture_output=True)
    subprocess.run(git + ["commit", "-q", "--amend", "-m", "Starting point"], check=True, capture_output=True)
    return ws


def chain_stages(t: dict, base: str, harness: bool) -> list:
    """The stages of the chain: (session name, prompt, the skill the stage runs)."""
    head = (f"You are one stage of an unattended run in the repository in the current directory. Read "
            f"`{WORK}/standing-orders.md` first: it binds you. " + lib.FACTS[t["project"]] + repo_setup_note(t, harness) +
            f" The user's request is in `{WORK}/request.md`.")
    spec = ".claude/skills/tlc-spec-lean"
    return [
        ("01-plan", f"{head}\n\nYour stage is the plan. Read `{spec}/SKILL.md` and `{spec}/references/plan.md` and do the Plan "
                    f"phase for the request, writing `{WORK}/plan.md`. Do not build. Role for your handoff file: planner.", "tlc-spec-lean"),
        ("02-build", f"{head}\n\nYour stage is the build. Read `{spec}/SKILL.md` and `{spec}/references/build.md`, then "
                     f"`{WORK}/plan.md`, `{WORK}/decisions.md` if it exists and `{WORK}/handoffs/planner-01.md`, and build the "
                     f"plan slice by slice, each slice committed. Do not run the review. Role for your handoff file: builder.", "tlc-spec-lean"),
        ("03-verify", f"{head}\n\nYour stage is the review of `{spec}/references/review.md`: you are the fresh reader who "
                      f"did not build it. Someone else implemented the request; the approved plan is `{WORK}/plan.md`; the "
                      f"work is every commit after {base}, plus anything uncommitted. Check whether everything the request "
                      f"and the plan ask for was implemented, and implemented correctly; decide yourself how to check it. "
                      f"For each rule the plan names, read its test and say whether it would fail if the rule were wrong. "
                      f"Do not change the code and do not commit. Write your verdict and each problem you find, with its "
                      f"evidence, to `{WORK}/review.md`. Role for your handoff file: verifier.", "tlc-spec-lean"),
        ("04-code-review", f"{head}\n\nYour stage is the code review. Read `.claude/skills/cdv-code-review/SKILL.md` and "
                           f"review the work (every commit after {base}) the way that skill says, looking for bugs and "
                           f"regressions. You have not seen the plan review and you do not read `{WORK}/review.md`. Do "
                           f"not change the code and do not commit. Write your findings, each with file, line and "
                           f"evidence, to `{WORK}/code-review.md`. Role for your handoff file: reviewer.", "cdv-code-review"),
        ("05-fix", f"{head}\n\nYour stage is the single fix pass. Read `{spec}/SKILL.md`, `{WORK}/plan.md`, `{WORK}/review.md` "
                   f"and `{WORK}/code-review.md`. Fix every finding of the two lists that is right, say for each one you "
                   f"leave why, run the tests of the files you touch, and commit. Record the pass on the plan's "
                   f"`**Fix pass:**` line. Role for your handoff file: fixer.", "tlc-spec-lean"),
    ]


def chain(t: dict, run_dir: pathlib.Path, harness: bool = True) -> list:
    ws = chain_workspace(t, run_dir, harness)
    base = lib.sh(["git", "-C", str(ws), "rev-parse", "--short", "HEAD"]).stdout.strip()
    return [lib.session(run_dir, name, prompt) for name, prompt, _ in chain_stages(t, base, harness)]


# 4 and 5. OpenBot: always-on Bots on a shared computer -------------------------------------------------------------

sys.path.insert(0, str(lib.ROOT / "scripts" / "openbot"))
import ob  # noqa: E402

OB_NOBODY = "Nobody is available to answer questions in this job: never call ask_person, decide what is unclear yourself."
OB_INFRA_RETRIES = 2


def ob_ready() -> None:
    """Mechanics before an OpenBot run: the model relay, no Automatic Learning, the upstream hosts unreachable."""
    ob.relay_up()
    if ob.learning()["settings"]["enabled"]:
        ob.learning(False)
    if len(ob.api("GET", "/model-catalogue")["models"]) < 2:
        raise RuntimeError("OpenBot did not read the model listing, so it does not know the model's context window: "
                           "run scripts/openbot/restart_with_relay.sh")
    if [a["id"] for a in ob.api("GET", "/apps")["apps"] if a["id"] in ("exa", "firecrawl", "parallel")]:
        raise RuntimeError("the web search apps are back: remove them (DELETE /apps/<id>) so a Bot cannot read the real fix")
    hosts = " ".join(h for h in lib.NO_UPSTREAM if h != "--add-host").replace(":0.0.0.0", "")
    res = ob.exec_in_computer(f"grep -q bench-block /etc/hosts || echo '0.0.0.0 {hosts} # bench-block' >> /etc/hosts; "
                              "git config --global --replace-all safe.directory '*'", cwd="/")
    if res["exit_code"] != 0:
        raise RuntimeError("computer setup failed: " + res["stderr"][-500:])


def ob_bot(name: str, role: str) -> dict:
    bot = ob.create_bot(name, role)
    ob.wake(bot)
    return bot


def ob_turn(run_dir: pathlib.Path, name: str, bot: dict, message: str, timeout: int) -> dict:
    """One conversation with a Bot, in the shape lib.session returns. Usage is what the relay saw during the turn."""
    (run_dir / "sessions").mkdir(exist_ok=True)
    (run_dir / "sessions" / f"{name}.prompt.md").write_text(message)
    infra = 0
    started = []

    def note(conversation: str, run: str) -> None:
        started.append((conversation, run))
        (run_dir / "sessions" / f"{name}.run.json").write_text(json.dumps(started))

    try:
        while True:
            r = ob.send(bot, message, timeout=timeout, on_start=note)
            # A turn that died before the Bot did anything is the deployment, not the Bot: start it again.
            if r["outcome"] == "failed" and not r["tool_calls"] and infra < OB_INFRA_RETRIES:
                infra += 1
                time.sleep(30)
                ob.relay_up()
                continue
            break
    finally:
        # A turn that is still going (a timeout, or this runner being stopped) would go on calling the model.
        for conversation, run in started:
            ob.stop_run(conversation, run)
    if r["outcome"] == "timeout":
        time.sleep(20)
    (run_dir / "sessions" / f"{name}.send.json").write_text(json.dumps(r, indent=1))
    u = r["usage"]
    errors = [json.dumps({"status": l.get("status"), "error": l.get("error")})[:500]
              for l in ob._usage_lines(time.time() - r["seconds"] - 60) if (l.get("status") or 0) >= 400]
    if r["outcome"] != "succeeded":
        errors.append("outcome: " + r["outcome"] + " " + json.dumps([x for x in r["replies"] if x.get("reason")])[:300])
    calls = r["tool_calls"]
    out = {"name": name, "seconds": r["seconds"], "exit": 0 if r["outcome"] == "succeeded" else 1,
           "timed_out": r["outcome"] == "timeout", "outcome": r["outcome"], "errors": errors,
           "final_text": r["answer"][-4000:], "input": u["prompt_tokens"] - u["cached_tokens"],
           "output": u["completion_tokens"] - u["reasoning_tokens"], "reasoning": u["reasoning_tokens"],
           "cache_read": u["cached_tokens"], "cache_write": 0, "steps": u["requests"],
           "tool_calls": len(calls), "infra_retries": infra,
           "handoffs": [c["arguments"].get("bot") if isinstance(c["arguments"], dict) else None for c in calls if c["name"] == "run_subagent"],
           "asked_person": len([c for c in calls if c["name"] == "ask_person"]), "conversation": r["conversation"]}
    (run_dir / "sessions" / f"{name}.result.json").write_text(json.dumps(out, indent=1))
    return out


def ob_put(run_dir: pathlib.Path, bot: dict) -> None:
    """The run's workspace becomes the Bot's workspace directory, so the repository is its current directory."""
    ob.copy_in(run_dir / "ws", ob.workspace(bot))


def ob_get(run_dir: pathlib.Path, bot: dict) -> None:
    lib.docker(run_dir, "rm -rf /work/ws")
    ob.copy_out(ob.workspace(bot), run_dir / "ws")


def ob_drop(*bots: dict) -> None:
    for bot in bots:
        try:
            ob.delete_bot(bot, purge_workspace=True)
        except Exception:
            pass


def openbot_role(t: dict, run_dir: pathlib.Path, harness: bool = True) -> list:
    """Three always-on Bots, one per role, with the persona files as their roles; the engineer hands to the others."""
    lib.new_workspace(t["id"], harness, run_dir)
    ob_ready()
    p = {n: (lib.B2 / "personas" / f"{n}.md").read_text().strip() for n in ("engineer", "reviewer", "qa")}
    tag = f"{t['id']}-{run_dir.name.split('-r', 1)[1]}-{uuid.uuid4().hex[:4]}"
    names = {"engineer": f"Engineer {tag}", "reviewer": f"Reviewer {tag}", "qa": f"QA {tag}"}
    helper = ("\n\nThe change you are asked to look at is in a git repository on the computer you share with the Bot "
              "that asks; it gives you the path. " + lib.FACTS[t["project"]] + " " + OB_NOBODY)
    reviewer = ob_bot(names["reviewer"], p["reviewer"] + helper)
    qa = ob_bot(names["qa"], p["qa"] + helper)
    engineer = ob_bot(names["engineer"], (
        f"{p['engineer']}\n\nThe repository you work on is your workspace directory. You work in a team with two other "
        f"Bots: \"{names['reviewer']}\", the code reviewer, and \"{names['qa']}\", the QA specialist. When you have built "
        f"and committed a change, hand it to each of them (run_subagent with `bot`), giving your summary of the change "
        f"and the absolute path of the repository, which is on the computer they share with you. Then address what "
        f"they raise, where they are right, and commit again. {OB_NOBODY}"))
    try:
        ob.grant_handoff(engineer, reviewer, qa)
        ob_put(run_dir, engineer)
        message = lib.common_rules(t) + repo_setup_note(t, harness) + "\n\nResolve this issue:\n\n" + lib.request_text(t)
        out = [ob_turn(run_dir, "01-team", engineer, message, 4 * lib.SESSION_TIMEOUT)]
        ob_get(run_dir, engineer)
    finally:
        ob_drop(engineer, reviewer, qa)
    return out


def openbot_skills(t: dict, run_dir: pathlib.Path, harness: bool = True) -> list:
    """One Bot holding the chain's skills; each stage is a new conversation that starts with the skill's command."""
    ws = chain_workspace(t, run_dir, harness)
    base = lib.sh(["git", "-C", str(ws), "rev-parse", "--short", "HEAD"]).stdout.strip()
    ob_ready()
    tag = f"{t['id']}-{run_dir.name.split('-r', 1)[1]}-{uuid.uuid4().hex[:4]}"
    bot = ob_bot(f"Developer {tag}", "You work on the software repository in your workspace directory, one stage of a job "
                                     "per conversation. " + OB_NOBODY)
    out = []
    try:
        slugs = {s: ob.add_skill(bot, ws / ".claude" / "skills" / s, copy_files=False)["slug"]
                 for s in ("tlc-spec-lean", "cdv-code-review")}
        ob_put(run_dir, bot)
        for name, prompt, skill in chain_stages(t, base, harness):
            out.append(ob_turn(run_dir, name, bot, f"/{slugs[skill]} {prompt}", lib.SESSION_TIMEOUT))
        ob_get(run_dir, bot)
    finally:
        ob_drop(bot)
    return out


RUN = {
    "plain": plain,
    "plain-nh": lambda t, d: plain(t, d, harness=False),
    "persona": persona,
    "chain": chain,
    "chain-nh": lambda t, d: chain(t, d, harness=False),
    "openbot-role": openbot_role,
    "openbot-skills": openbot_skills,
}
