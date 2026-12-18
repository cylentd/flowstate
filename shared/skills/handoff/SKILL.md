---
name: handoff
description: Record resumable project context in the existing TODO or plan without committing, pushing, deploying or cleaning up. Use for /handoff, prepare a handoff, leave notes for the next session, or handoff-only. Use wrap-up when the user also wants the session committed, backed up on its feature branch and closed.
---

# Leave a resumable handoff

Let another session resume from project files without this conversation. This can happen mid-session; it does not close the current session.

## Boundaries

- Write only the requested handoff and its TODO/plan pointer. Do not change implementation or tests, stage or commit files, push, land, deploy, start or stop services, or remove branches, worktrees, stashes or artifacts.
- Preserve the existing Git index and unrelated changes. Dry-run reports the proposed handoff without writing files. If writing would violate default-branch or worktree rules, return the proposed note and explain it was not persisted; do not create a branch or move work as a side effect.
- Follow repository instructions. Do not expand the task into finishing code, rerunning costly suites or obtaining new reviews. Report unknowns and missing approvals instead.

## Establish current state

Check the active repository, branch, worktree, Git status and relevant existing TODO/plan. Confirm claimed progress against current files or receipts; conversation history alone is reported evidence, not fresh verification. Identify staged, unstaged and untracked work so the reader knows what is saved in Git versus only on disk.

Inspect only enough relevant code, decisions and results to make the handoff accurate. Do not turn a context transfer into an unrelated audit.

## Write one discoverable record

Update the existing TODO or plan in the active feature worktree. For a larger task, link a focused handoff document from that entry point. Update an existing handoff rather than creating a second status ledger. Leave incomplete checklist items open.

Include what the next session needs:

- **State and location:** repository, branch, worktree, latest relevant commit and whether local changes remain. Distinguish implemented, previewed, reviewed, committed, pushed, landed and deployed. Never imply committed means backed up remotely.
- **Delivered and remaining:** implemented behavior, known defects, exclusions and the exact next action.
- **Evidence:** relevant commands, outcomes and receipt paths. Distinguish checks run now, previously recorded checks and conversation-only reports. Reuse results only for unchanged inputs; mark stale evidence and unknowns explicitly. Missing review is not a pass.
- **Approval:** decisions already approved, remaining gates and exhausted reviewer allowances. Do not invent a verdict or start another reviewer.
- **Runtime when relevant:** actual URL, serving checkout, status, restart command, required host allowlists, dependencies and generated-asset prerequisites. Verify a URL before calling it live; a local response does not prove access from another device. A dev server is not durable deployment. Avoid relying on a PID alone.
- **Preserved work:** valuable ignored assets, unfinished or dependent worktrees and other context that makes cleanup unsafe. Do not store credentials.

VISION holds durable product decisions, not session logs, test totals or PIDs. Update it only when an actual product decision needs recording. Use the date when evidence was checked, not an assumed current status from an older session.

## Verify and report

Check that the TODO link resolves and that the note accurately labels saved versus unsaved work. Inspect the documentation diff; implementation, tests, index and Git history must remain unchanged.

Reply with the handoff path, next action, and anything not verified or not persisted. Say that documentation edits remain uncommitted. Do not imply the session was closed or cleaned up.

## Test this skill

Acceptance cases live in `evals/evals.json`. They describe observable boundaries and expected records; authored cases are not executed evaluations.
