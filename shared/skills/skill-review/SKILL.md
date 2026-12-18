---
name: skill-review
description: Static review of an agentic file as written. A SKILL.md with its references and scripts, a CLAUDE.md or AGENTS.md, a hook script or settings hook block, a scheduled job. Eight lenses, every finding graded against an evidence bar, one verdict.
when_to_use: '"/skill-review <path>", "review this skill", "is this a good skill", "review my CLAUDE.md / hook / rule", or before committing new or changed files under agent-config. Not for product code (/code-review), and not for creating, editing, or running evals on a skill (skill-creator).'
argument-hint: [path]
context: fork
agent: general-purpose
model: opus
background: false
---

Input: $ARGUMENTS, a file or a skill folder. If that is empty, review the agentic files changed on the current branch of `<FLOWSTATE_HOME>`. If nothing has changed there, ask for one path and stop.

## 0. Independence

Review from a context that did not write the target. A review run inline in the authoring session inherits the author's reasoning and confirms it. Under Claude Code the `context: fork` frontmatter provides this. Under any harness with no fork, dispatch one general-purpose subagent on the frontier tier with this file as its prompt, or run from a new session. Seed the reviewer with paths only, never a summary written by the author.

For a Flowstate branch verdict in T3, the caller selects a cross-provider reviewer at Medium under [hybrid routing](../../model-routing.md#hybrid-routing-for-t3-leads-and-orchestrators). This skill provides the static review method for the agent files in that diff.

## 1. What this reviews

Any file whose audience or effect is the agent:

- **Instruction**: `SKILL.md` and its `references/` and `scripts/`; `CLAUDE.md`, `AGENTS.md`, `shared/instructions.md`; `.claude/rules/*`; agent and command files.
- **Infrastructure**: hook blocks in `settings.json`, scripts in `~/.agents/hooks/`, `scripts/jobs.ps1`, `install.py`, `.mcp.json`. A gate that fails open, a matcher that never fires, a job whose log never moves. Read the logic; do not route it away as product code.

| Out of scope | Route to |
|---|---|
| Product or business logic the model does not act on | /code-review |
| "Does the skill trigger" or "does it finish the task" | skill-creator, which runs it |
| Docs for humans | nothing; say so |

## 2. Method

1. **Gather.** Read the whole target, every bundled reference and script, the sibling files it overlaps or hands off to, and the two rule files it is judged against: `<FLOWSTATE_HOME>/shared/instructions.md` and `<FLOWSTATE_HOME>/claude/CLAUDE.md`. Build the picture from the files, not from a description of them.
2. **Scan.** `python scripts/scan_agentic_file.py <path> --repo-root <dir>` returns deterministic findings (frontmatter schema, entrypoint length, unresolved references and scripts, duplicate JSON keys) and leads (missing NOT-triggers, ALWAYS/NEVER density, a bundled script with no paired test, a shell-out with no error check). The `kind` field separates the two. The exit code says whether the scan ran, not whether the file passed. The scan catches form; the lenses judge substance.
3. **Sweep the blast radius** when the target is a change, not a cold file. List every name the change renames, removes, or redefines, grep the repo for each, and account for every surviving hit. Skip only when nothing was renamed or removed, and say which applies.
4. **Investigate each lead to root.** A mismatch or a scan flag is a lead, not a verdict. Open the cited target and confirm it *agrees* with the claim, not merely that it exists. Run the script and read its core logic. Grade the evidence as Confirmed, Uncertain, or Not-a-finding; disclose any lead not run down; drop anything on the suppression list in `references/severity-and-output.md`.
5. **Grade once.** One severity per surviving finding, then exactly one verdict.
6. **Output** in the format in `references/severity-and-output.md`. The numeric score stays internal.

## 3. The eight lenses

Per-lens checks and severity floors: `references/categories.md`. Local rules folded in where they bite.

1. **Triggering**: fires when it should and stays silent otherwise. Distinctive `description`, trigger phrases and NOT-triggers in `when_to_use`, schema-valid frontmatter. The combined text is capped at 1,536 characters.
2. **Scope**: one bounded responsibility, a route-to table for what it is not, no duplicate coverage of a sibling skill.
3. **Clarity**: imperative, deterministic, one idea said once, why-clauses on judgment steps, no cargo-culted ALWAYS/NEVER.
4. **Structure**: lean entrypoint with depth in `references/`. Budgets: 500 lines for a SKILL.md, 200 for any instruction file (CLAUDE.md, AGENTS.md, rules). A memory file holding a table, a procedure, or more than 8 lines belongs in `~/.claude/docs/`.
5. **Consistency**: obeys the shared rules it will run under. One simple command per shell call. `model` named on every Agent dispatch. Large reads delegated. Same concept, same name, across the file and its siblings. Every cross-reference resolves *and agrees* with its caller.
6. **Safety**: confirmation before anything that publishes or moves a shared ref (push, land, merge to main), never instructs the model to skip hooks or approval, not trivially prompt-injectable through the files it reads.
7. **Portability**: skills here are one source in `shared/skills/`, junction-linked into `~/.claude/skills` and `~/.agents/skills`, so Claude Code and any tool reading `~/.agents` load them. Claude-only frontmatter (`context`, `hooks`, `!` command blocks, `model`) is fine but the body must still work inline. Scripts run as `python`, never `python3`. No machine-specific paths outside `<FLOWSTATE_HOME>` and `~/.claude`. No authoring backstory.
8. **Grounding**: every rule traces to something real; claims are backed by evidence. Platform facts (frontmatter fields, hook events, model IDs) are checked against the dated local libraries first, `~/Github/claude-code-best-practice/best-practice/` and `~/.claude/docs/reference/`, then a live search per the freshness rule, never recall. A bundled script has a paired test that passes for the right reason, and a gate never reads an empty run as a clean pass.

## 4. Verdict

- **REQUEST_CHANGES**: one or more Breaking findings (wrong, unsafe, or will not trigger).
- **COMMENT**: Needed findings only. Concrete improvements, usable as-is.
- **APPROVE**: Nits only, or clean.

## 5. Rules

- Evidence order: the file's own scripts and tests > the two rule files > sibling skills > the file's own prose > any commit message. Never lead with the lowest source.
- No finding without a cited location and the failure it causes.
- Clearing is grading. Marking "matches the existing convention" takes the same trace to root as a Confirmed finding: open the sibling and read its value.
- This file obeys its own rubric: keep it lean and push depth into `references/`.

## Required reading

- `references/categories.md`: the eight lenses in depth, the failure each prevents, severity floors.
- `references/severity-and-output.md`: evidence taxonomy, source order, severity model, suppression list, output format.
