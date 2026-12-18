# Stacked branches: GitHub stacked PRs vs `git rebase --update-refs`

Purpose: which stacking tool fits Owner's no-PR land workflow.

Last verified: 2026-09-10.

**GitHub stacked pull requests** (docs.github.com/en/pull-requests/how-tos/stacked-pull-requests, public preview as of 2026-09-10):
- A stack is 2+ PRs, each targeting the branch below. GitHub retargets and rebases the rest when a lower PR merges.
- Supports merge, squash, rebase and the merge queue. Same-repo only. Needs the repo feature enabled (gh exit code 9 otherwise).
- Tooling is the `gh stack` extension (`gh extension install github/gh-stack`; `init <branches...>`, `submit`, `sync`, `rebase`, `merge`). PR-centric: the merge happens on GitHub.

**Why it does not fit worker-app as-is:** `scripts/land.ps1` rebuilds the generated page at land time and folds it into the commit before pushing. A GitHub-side merge has no build step. Adopting it means building in CI or Vercel instead, a separate decision.

**What solves the same pain with nothing new:** `git rebase --update-refs` (git 2.38 or later; Owner has 2.47). Rebasing the top branch of a local stack moves every intermediate branch ref with it, so the six `rebase --onto` steps of 2026-09-10 become one. Use the flag per rebase, not `git config --global rebase.updateRefs true`.

**Superseded 2026-12-02:** the global setting is no longer advised. With it on, every automated rebase also moved other local branches stacked on the same commits. The testsched batch rebase and the pre-squash rebase in `shared/landing.md` now pass `--no-update-refs` at the call site (ledger #1006), so a global setting left on is harmless there, but a manual rebase still inherits it.
