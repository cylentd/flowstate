# Running skill trigger evals safely on this machine

Purpose: how to run trigger evals without the skill-creator script that breaks on Windows.

Last verified: 2026-09-10.

- skill-creator's `scripts/run_eval.py` uses `select()` on a pipe, which fails on Windows.
- A headless `claude -p` run has full tool access. On 2026-09-10 an eval prompt wandered into agent-config and committed a skill deletion on the checked-out branch, and another hit costco.com.

Procedure:
- Use a scratch script that spawns `claude -p <query> --output-format stream-json --verbose --max-turns 3 --disallowedTools Write,Edit,Bash,PowerShell,WebFetch,WebSearch`.
- Count a Skill tool_use naming the skill.
- One run per prompt first.
- Check `git status` in every repo afterwards.
