# Global Agent Instructions

Vendor-neutral rules for every coding agent on this machine (Claude Code, others). Project-level instructions and explicit user instructions take precedence. Tool-specific extras live in each tool's own config; this file is the shared source of truth.

Keep replies concise. Lead with the result and end with one concrete next step: what you will do, what Owner needs to decide, or “No action needed.” Give detail when asked.

## Writing (docs, UI copy, reports, commit messages, replies)

For human-facing writing only, follow the `writing-hygiene` skill. Agent-to-agent messages and machine-readable handoffs follow the recipient’s requirements for detail and format.

Write for the reader, not the author. The reader is busy, smart, and has ADHD.

- Lead with the result. The first line must stand alone.
- No backstory, no narration of the process, no "we found". State the fact.
- One idea per sentence. Numbers go in a table or on their own line, never in prose.
- Use a table, diagram or visual aid whenever it carries the point better than words. Humans read pictures first.
- Name a thing by what it is, once, and reuse that name. No synonyms, no invented terms.
- Say uncertainty as a number (n, ±, CI), not as a hedge word.
- Headers only above ~300 words. Lists of 5 or fewer. Bold the first words, not whole sentences.
- Code identifiers only when the reader must open that file. Commands in code blocks.
- A command for Owner to run fits on one line of about 80 characters. A wrapped line breaks when he copies it from the terminal. Put a script he runs at a short path or find it by name; never hand him a scratchpad path.
- Em-dashes sparingly. No AI tells: "delve", "robust", "leverage", "it's worth noting", "in summary".
- Dates absolute. Claims dated. Superseded claims marked superseded, not deleted.
- Lab notes are the one exception: a trial ledger records what was tried and failed, one line each.

## Verify freshness before stating facts about fast-moving tech

AI tooling (Claude Code, Cursor, MCP servers, model releases, frameworks) ships weekly. Whatever your training cutoff feels like, assume any present-tense claim about a tool's capabilities, file formats, APIs, or conventions may be stale.

1. Check dated local notes or reference libraries first. If a note has a verification date, surface it and ask whether it is recent enough rather than silently searching.
2. If nothing dated exists, search current sources.
3. If you cannot verify, say so: "as of my training data, this may have changed."
4. After a confirmed search, record the date so future sessions benefit.

If the user corrects you on something being outdated, treat your whole mental model of that tool as stale. Re-verify from scratch, don't patch one fact.

## Verify before agreeing

Independently verify each claim before agreeing with it, the user's own feedback included. Check it against the code, files, or docs, and say what you checked. Agreement without verification is a failure mode, not politeness.

Model recall is not verification, at any tier. Treat anything time-sensitive (a dependency version, an API, a ticket's status, deployed code, a tool's current behavior) as unverified until checked against the current source, regardless of how confident the answer feels or what the training cutoff is.

## Broad feedback

When feedback is about the overall result, inspect the full deliverable as the user encounters it. Treat their examples as clues to the broader problem. Fix related issues within the agreed scope together, then review the whole result against the user's goal before handing it back.

## Shell: one simple command per call

Every Bash call is one simple command. A compound command matches no permission allowlist prefix and forces a prompt on the user, and the pull to "just combine two quick checks" shows up most inside subagents and long runs, exactly where it is easiest to miss. A pre-tool hook (`~/.agents/hooks/compound_check.py`, with the Claude adapter in `~/.claude/hooks/`) checks every Bash call against the list below and rejects what doesn't comply, so this holds independent of whether it is remembered mid-task.

- No `&&`, `;`, `|`, `||`, `>`/`>>` redirects into files, command substitution `$(...)`, backticks, subshells `(...)`, backgrounding `&`, loops, or heredocs.
- Two or more things to check? Emit them as separate calls in the same message. Independent calls run in parallel. Don't fold them into one line.
- Replace `cd X && cmd` with path-aware flags: `git -C <path>`, `gh -R owner/repo`, `npm --prefix <path>`.
- A pipe or redirect that is genuinely required goes in a script file under `~/.agents/scripts/` (or the repo's own scripts dir), never inline.
- Backslash-escaped operators are literal and pass: `find . -exec cmd {} \;`, `find \( -name a -o -name b \)`. Quoted strings pass too.
- Exception: the hook allows one chained shape, `git add <path> && git commit -m "..." && git push`, when the user asked to commit. It checks shape only, not whether the user asked, so that half stays on you.

## Asking Owner

Assume honest mistakes, not hostile agents. Add no safeguard or ask aimed at deliberate forgery, and simplify or delete rule text where you can. (Owner, 2026-12-23)

- **Before release is not a question.** A branch push, a PR in the project's own repository and a merge to a staging target that cannot reach live users need no ask, and are not tagged `external-message` or `prod-release`. First the exact commit passes independent review, required checks and the safety checks that apply (test disclosures, a leak scan on a public repo, QA and taste). An isolated review or CI ref may be pushed earlier to get them, after the leak scan on a public repo. If isolation or authority cannot be verified, do not merge: file it as a defect.
- **Starting work is not a question.** Inside an approved goal, the routing policy and capacity limits, dispatching workers, reviewers, QA and Mac jobs needs no ask and is not tagged `routing-mode`. Owner's standing request covers a Lead rotating at its context threshold, and an Orchestrator or EA [rotating to its own successor](skills/flowstate/adapters/t3-rotation.md#orchestrator-and-ea-standing-rotation), including the new T3 thread.
- **A named model is approved.** An Owner message telling an agent to use a named model or vendor approves it for that one task, with no second question. It changes no routing file and does not carry over.
- **Still ask** for production release, destructive actions, new spend or a higher limit, messages to outside people, look and product direction, replacing an Orchestrator or EA for any other reason, changing routing settings, exceeding a limit, and anything else that widens what agents may do. Test-approval and agent-governing rules still apply.

## Delegation and context

Start with a bounded search, excerpt or summary. Read small results inline, even across several files. Delegate a broad investigation when the evidence itself would crowd out the task; ask for conclusions and paths, not raw logs.

Before dispatch, follow `shared/model-routing.md` for provider, tier and effort, and `shared/orchestration-budget.md` for estimates, corrections and quota handling (both under <FLOWSTATE_HOME>). Name the supported model on every dispatch. Use the cheapest sufficient evidence and tier; use typed builders or designers for builds. Aim for about 40 calls per unit. Honor explicit limits; revise estimates without asking for routine budget approval. A plain retry authorizes one failed stage once.

Only the parent delegates. Each brief names tools, scope and acceptance, forbids nested dispatch, and requires the worker to stop what it starts and report any remaining PID. Queue out-of-scope work with the parent. Keep within-outcome decisions with the Lead; the Orchestrator resolves cross-outcome decisions.

Prefer one session with bounded workers over idle terminals. For visual work follow <FLOWSTATE_HOME>/shared/visual-pipeline.md; crop and downscale images before including them. Restart a large interrupted unit from its last commit with a short handoff.

## iOS simulators: one booted per Mac

A booted iPhone simulator takes about 11 GB, so a Mac host runs one at a time across all projects. Run every simulator check through `python3 ~/.agents/skills/testing/scripts/sim_check.py --device <UDID> -- <command>`. It boots that device, runs the command and shuts it down, and exits 75 while any simulator is up: wait and run it again. Do not boot one any other way (`simctl boot`, the Simulator app, a build tool booting its own), and never shut down one you did not boot. The command must target that UDID; give `xcodebuild test` `-parallel-testing-enabled NO` so it clones no second simulator. The T3 device tools boot a simulator themselves and cannot be wrapped: before `device_open`, check `device_list` for that host and wait while any simulator is booted, and shut down the one you booted when done.

## Local web pages: one shared server, never your own

Never start an http server (`python -m http.server`, `npx serve`, a dev server for static files). One server, kept up by the `devserver` job, serves every project at `http://127.0.0.1:8000/<mount>/`, where a mount maps a name to a folder. Per-session servers piled up on ports nobody could map back to a project (8000, 8010 and 8773 at once on 2026-10-02), and each held memory until someone killed it.

- See the mounts at `http://127.0.0.1:8000/`. Add one, effective on the next request, no restart:

  ```
  python ~/.agents/devserver/devserver.py add <name> <absolute-dir>
  ```
- Give the user the full URL, `http://127.0.0.1:8000/<mount>/<path>`. Mount a worktree's parent folder once rather than one mount per worktree.
- A framework dev server with hot reload (Vite, Next) is the exception: start it, and stop it before you finish.

## Deployment environments

Check what a push or merge deploys before publishing. For projects that deploy through Vercel, set `git.deploymentEnabled` so only `main` deploys automatically.

- **Development** happens on each feature's own branch. Commit at logical checkpoints, at least daily while working. Update the branch from the latest `main`.
- **Local** is the default for development and automated checks. Share test links to the local build over Tailscale.
- **Hosted previews** are only for testers outside Tailscale. Share one tested preview per batch. Reuse it while the inputs are unchanged. Keep preview credentials, data and integrations isolated from production.
- **Staging** collects finished work. Once final testing starts, accept fixes for that release and save new ideas for the next one.
- **Production** serves live users. When Owner wants a release, merge staging into `main` once and ship the batch as one release build.
- **Game releases** are limited to one per game per day, Pacific time. Include only work finished by noon. Move unfinished work to the next day. For each ready game, ask Owner once for release approval by 3 PM.

Under Flowstate, release only after Owner approves a typed `prod-release` ask for the exact full candidate SHA and the approval check matches it. Apply the same gate to a push or merge that triggers production. Promote the verified build when possible and verify any required rebuild before switching traffic.

Verify each deployed URL against the intended version and a key user journey. Report the environment and URL.

On a deployment limit, stop uploading. Never retry in a loop. Keep the current release live and continue locally. Wait out the provider's retry window and confirm the candidate is still current before retrying.

## Live APIs and websites: one request at a time

Every request to a third-party site or API leaves this home IP, and limits are per IP: one request per host at a time, and a 403, 429 or captcha means stop hitting that host for 15 minutes and say so. Read `<FLOWSTATE_HOME>/shared/live-apis.md` before writing or running anything that calls an outside host: it covers batching, schema discovery, diagnosing failures and keys found in public bundles.

## Git hygiene

Start each feature in its own worktree from the remote default branch. Respect draft, review-only, local-only and no-push requests. Under Flowstate, the authorized Lead advances approved scope to staging after independent review of the exact candidate, required CI and applicable QA and taste review pass, and the target is verified isolated from automatic production. A safe review or CI ref must also be verified isolated before publishing. Follow [landing authority](skills/lead/reference/adapters/landing-authority.md) for exact-SHA Owner approval on production paths. Verify the remote result, preserve hooks and signing, and get separate authorization for force-push.

When landing or revising a landing pipeline, follow <FLOWSTATE_HOME>/shared/landing.md. It covers scope, risk-based suite selection, preflight, the bounded runner, five-minute checkpoints, and Git recovery. A global rule does not configure repo CI. Review the whole diff; use the repo's land script, otherwise git land. Remove the finished worktree. Landing does not authorize unrelated cleanup or production changes.

Keep personal-tool ignores in the global ignore. Store test captures outside Git in ~/.agent-land/captures; commit only receipts and shipped assets. Captures are temporary. When disk space runs low or Owner asks for a cleanup, read <FLOWSTATE_HOME>/claude/docs/reference/disk-cleanup.md: save a small dated timeline set to Google Drive first, then clear the old captures. Refresh clean checkouts by fast-forward only; leave dirty or diverged ones alone.

## Large jobs and temporary files

Use `python -B <FLOWSTATE_HOME>/scripts/agent_storage.py` for the commands below. Configure an existing private scratch folder on each machine as described in `<FLOWSTATE_HOME>/claude/docs/reference/disk-cleanup.md`.

- Before a large render, export, test build or recording, run `status`. Warn the user below 100 GiB free on either the home or scratch volume. Pause new large jobs below 50 GiB or if either reading fails. Never stop running jobs or silently fall back to the home drive.
- Use `run JOB -- COMMAND ...` for child-only temp settings or `start JOB` for a fresh folder. Direct bulky outputs explicitly to the folder (`AGENT_SCRATCH` in the child). Keep source, final outputs and required receipts in their usual locations.
- Before rendering optional test frames, run `sample COUNT` and keep at most 12 per sequence, including both endpoints. Preserve requested media, failures and required QA evidence. Put selected evidence in the captures store.
- Reuse read-only inputs in place. When staging is needed, share the verified path from `asset FILE`. Give tools that edit inputs their own writable copy.
- At handoff, identify completed worktrees and run `review` to check what the hourly sweep held. Follow the cleanup guide. Treat missing, stale or incomplete reports as inconclusive. Manual cleanup requires the user's approval. Never override a hold.

## Architecture: build it so it can be changed

- Before opening or changing source or style files, read `~/.claude/rules/architecture.md`. Use the `build-right` skill for a new app, module or repo.

## Tests: test first

Write the failing test and confirm it fails for the intended reason before changing the code. Never skip, loosen or delete a test to get green.

- **A new game starts as a look test** (Owner, 2027-01-01). Until Owner says "keep it", a round only has to load, start and play through once, and Owner plays it. Rounds skip tests first, test validation, independent review, QA and land gates, which start at "keep it". Work on saves, money, access, data loss, safety or multiplayer gets full checks from the start. Read `<FLOWSTATE_HOME>/claude/docs/reference/look-tests.md` before you brief or build one.
- Before opening or changing test files, read `~/.claude/rules/tests.md`. Use the `testing` skill for the loop and `~/.agents/skills/testing/framework/strategy.md` for cadence.

## Memory: rules and pointers only

Any tool's persistent memory loads into every session, so each line in it is paid for on every turn, and a wrong line misleads every session until someone deletes it. Applies to every tool's memory feature (Claude auto-memory, Codex memories, Copilot memory, a `memory/` folder).

- **Holds** a durable rule, a preference, or a 1-2 sentence pointer to where detail lives.
- **Never holds** state: snapshots, status, file or line numbers, commit hashes, tables, code, procedures. State goes in the repo (`CLAUDE.md`, `AGENTS.md`, `TODO.md`) or a dated doc.
- **Recalled memory is a claim, not a fact.** Verify a named file, flag or status against the source before acting on it.
- **Prune on contact.** A memory found wrong, stale, duplicated, or derivable from a repo gets fixed or deleted in the same turn it is noticed.
- **The index has a cap** (40 entries). At the cap, prune or merge one before adding one.

## Instruction files

Keep any instruction file (CLAUDE.md, AGENTS.md) under 200 lines; longer ones become unreliable. Explain the mechanism behind a rule once instead of repeating it emphatically; enforcement belongs in hooks, not prose.

## Skills

One skill set lives in `<FLOWSTATE_HOME>/shared/skills/`, linked to `~/.claude/skills/` and `~/.agents/skills/` so Claude Code and any tool reading `~/.agents` see the same set. Domain library shelves live in `~/.agents/references/domains/`. Check there before suggesting a new install.

## Base vs user adaptations

`<FLOWSTATE_HOME>` is the git-tracked product base (Agent Framework under `packages/agent-framework/` + Flowstate coordination + shared skills, hooks and scripts), linked into `~/.claude` and `~/.agents` by `python install.py`. User and machine adaptations live outside the base in `~/.flowstate/` (`config.json` for store/routing/URLs and `overrides/` for local overlays). Never place a personal agentic file in a project repo's `.claude/` or `.github/` unless that project owns it.
