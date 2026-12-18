---
name: wrap-up
description: Close a coding session by committing scoped work and pushing its feature branch for backup, using handoff to record resumable state, and reconciling eligible cleanup. Use for /wrap-up or wrap up this session. For notes without commits, pushes or cleanup, use handoff.
---

# Wrap up a session

Leave the next session able to resume from files and Git, without this conversation. Ending a session does not make a feature ready to land.

## Scope and permissions

- Follow repository instructions and existing testing, landing and deployment workflows. This skill does not replace them.
- An explicit wrap-up invocation authorizes task-scoped commits, progress-document updates and pushing the feature branch to its existing project remote for backup. A casual goodbye does not invoke this skill. Honor local-only, no-push, no-commit and dry-run restrictions; no-commit also prevents a push unless separately requested. Dry-run only reports proposed actions. Route handoff-only requests to the handoff skill and stop this workflow.
- Landing, deployment, sharing changes and destructive cleanup retain their existing approval gates; wrapping up grants none of them. A feature-branch backup is not permission to push to main.
- Do not finish pending feature implementation while closing the session. Record unfinished work and the next action instead.

## Inspect before saving

1. Identify repository, active worktree, branch, base, staged and unstaged changes, untracked files, and commits not yet upstream. Inspect the full feature diff, not just the last commit.
2. Read the existing TODO or plan and relevant product decisions. Separate owned changes from pre-existing or concurrent work. Leave uncertain files untouched and name the ambiguity.
3. Check for secrets, generated outputs, transient artifacts and valuable ignored files before staging or removing anything. Generated files follow the repository rebuild policy.
4. Inventory session-owned processes and requested previews. Verify a live URL before claiming it works, and identify its serving checkout. Localhost success alone does not prove another device can reach it.

If owned work is on the default branch, preserve it and move it into an isolated feature worktree before editing or committing. Do not reset or stash unrelated changes.

## Record a resumable handoff

Read and follow [handoff](../handoff/SKILL.md) to write the resumable state. Keep its format and evidence rules there, not duplicated here. If unavailable, report the missing dependency instead of claiming a durable handoff was written.

Then return here to save the owned changes. Handoff does not commit or clean; those actions belong to this workflow. Record the resulting commit in the final receipt without repeatedly amending to embed a document self-hash.

## Save and reconcile

- Stage explicit owned paths. Inspect the staged diff and run appropriate cheap checks. Never broadly add unrelated files, weaken tests, bypass hooks or label unverified WIP complete.
- Commit on the feature branch. Incomplete work gets a clear WIP message and outstanding checks in the handoff. If a hook blocks saving, preserve the files and report the blocker; do not bypass it.
- Push the scoped feature branch by default, including when it was already committed. Verify the project remote and name the feature destination explicitly; never rely on an upstream that may still point at main. Set the feature upstream when needed. Never force-push, create a new remote, bypass hooks or fall back to main.
- Verify that the remote feature ref matches the saved local commit before calling the work backed up. If no remote exists, authentication fails or the push is rejected, preserve the local commit and worktree and report that remote backup is incomplete. Do not claim success from a local commit alone. If pushing is forbidden by the user or project policy, state that it was intentionally omitted.
- For multiple repositories, keep separate branches, commits and receipts. Save each scoped change independently.
- When landing is authorized, follow `<FLOWSTATE_HOME>/shared/landing.md`: freeze the approved scope, preflight before expensive checks, then wrap the repository command in the shared bounded runner. Preserve all required gates and report the blocker at five minutes. Otherwise preserve the branch and state the blocker. A commit is not a successful land.
- Deploy only when complete and authorized under the existing workflow. Preserve the audience and verify the production result. A dev server is not a deployment.

## Clean without losing work

- Stop disposable session-owned processes. Intentionally retain a user-requested preview and document how to restart it. Do not promise a terminal job survives reboot or session closure.
- Remove a finished session-owned worktree only after verifying preserved work, clean Git state, no active process or installed tool pointing into it, and no needed ignored files. Leave the worktree before removing it. Follow cleanup approval requirements.
- Delete a branch only when its work landed or is otherwise preserved and deletion is authorized. Never force-remove a dirty worktree. Keep unfinished worktrees.
- Unrelated stale branches, worktrees, stashes and processes are findings, not permission to delete them.

## Final receipt

Report saved branch and commit; remote feature branch and verified backup status; whether landed; handoff path; preview or deployment URL and verification limits; cleanup and intentional leftovers; next action or approval. Explicitly report failures.

## Test this skill

Use the scenarios in `evals/evals.json` to check decisions and observable repository state. They are acceptance cases, not proof a model followed them. A direct walkthrough is not an independent evaluation.
