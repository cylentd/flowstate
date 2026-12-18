# Lessons

Failure lessons and reusable checks for the agent-config key, one line each. Format and rules: the Lead skill's `reference/lessons.md`.

- 2026-12-03 [shared/skills/testing/scripts] A fixture signature change in a shared test module ran only the edited test files; 5 importers broke and the land suite ejected the branch. Rule: after changing a shared test module or fixture, run every test file that imports it. (#1107)
- 2026-12-03 [briefs] A Codex worker's first command used `~/...`; PowerShell passed the tilde to Python literally and the attempt failed before any work. Rule: write absolute paths in every command a worker brief contains. (#1108)
- 2026-12-03 [land] A fix round committed on top of a build branch ejected at land with "not one commit". Rule: squash a multi-commit branch to one commit (tree unchanged, verdict still matches) before land.ps1. (#1118)
- 2026-12-05 [land] Direct landing detached the task worktree before post-land hooks, and installed-main refresh could mask a checkout change. Rule: carry the verified branch and head through landing, check both after refreshing installed main, then run hooks before detaching. (#1329)
