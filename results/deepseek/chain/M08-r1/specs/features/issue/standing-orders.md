# Standing orders of this run

This run is unattended. The developer is away for the whole run and no question dialog exists.

1. One piece per session: this session does one stage and stops. It ends by committing its work (when the stage
   changes code) and writing its handoff file `.specs/features/issue/handoffs/<role>-01.md`: the state checked by command (HEAD, clean
   tree or not, which tests ran and their result), what is next, and what was not done.
2. No question is asked. Where a skill says to ask the developer a product decision, take the option you would
   recommend, and log it in `.specs/features/issue/decisions.md` as one numbered line with the reason. Where a skill needs the
   developer's approval of the plan, the approval line reads `**Approved**: unattended run - no developer available`.
3. Tests: before a commit, only the tests of the files touched, plus the formatter on changed files.
4. No card, no ticket, no pull request, no push, no deploy, no browser: this repository has no ticket system and no
   running app in this run. Skip any step of a skill that needs one, and say so in the handoff file.
5. The review and the code review never change the code. The fix pass is one pass.
6. Stay inside this repository. Conventional Commits in English with a scope, no `Co-Authored-By` trailer.
