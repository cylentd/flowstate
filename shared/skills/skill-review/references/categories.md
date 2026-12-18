# The Eight Lenses

Each lens: the failure it prevents, the concrete checks, and the severity floor (the minimum severity a real instance of this failure carries). Severity definitions are in `severity-and-output.md`.

---

## 1. Triggering

**Prevents:** a skill that never fires (dead code) or one that fires on the wrong request (noise, collisions with siblings).

**Checks:**
- Description is intent-focused and distinctive: a reader can tell it apart from every sibling skill's description.
- Explicit activation phrases ("Activate when: …") covering the real ways a user asks.
- Explicit NOT-triggers where a near-neighbour skill exists, naming the sibling to route to.
- Frontmatter is schema-valid: `name` kebab-case ≤64 chars; combined `description` plus `when_to_use` under 1,536 characters (Claude Code truncates beyond that); only allowed keys. Placeholders like `<path>` are legitimate; there is no angle-bracket rule.
- For an always-on rule or a command, the analog is matcher/scope correctness: does it apply exactly where intended.

**Objective backing:** skill-creator's `run_loop.py` measures trigger accuracy on held-out queries, though its `run_eval.py` breaks on Windows (it calls `select.select` on a pipe). On Windows, use headless `claude -p` with `--max-turns 3` and `--disallowedTools` so it cannot edit repos while testing triggers. Recommend running one of these for a new or reworded description rather than asserting triggering by eye.

**Severity floor:** a skill whose description cannot plausibly fire on its own stated purpose is **Breaking**. A missing NOT-trigger against a real sibling is **Needed**.

---

## 2. Scope

**Prevents:** scope creep, and two agentic files that both claim the same job (the reader cannot tell which owns it, and they drift apart).

**Checks:**
- One bounded responsibility, stated positively ("this handles exactly …").
- A "NOT for / route to" table for the neighbours it is most confusable with.
- Handoffs name a real target skill that actually owns the routed work.
- No duplicate coverage: search the corpus for a sibling already doing this. A match on intent (not just wording) is existing coverage — the new file must narrow, defer, or merge, not duplicate.

**Severity floor:** genuine duplicate coverage of a sibling's intent is **Breaking** (two owners is worse than none). Fuzzy scope with no overlap is **Needed**.

---

## 3. Clarity

**Prevents:** a body a model cannot reliably follow: ambiguous, contradictory, or padded, so behaviour is nondeterministic.

**Checks:**
- Imperative and unambiguous; each step has one clear action.
- Deterministic order; no step silently depends on a decision made nowhere.
- Say each idea once. State a rule in one place; illustrate it (don't restate it) elsewhere.
- No internal contradictions between sections. Pair-check interacting rules actively rather than reading each section in isolation: the contradiction hides at the seam between two rules that are each fine alone. Enumerate every approval/consent gate and confirm each batch/auto/pipeline mode states how it is satisfied. A rule that says "ASK which story, don't guess" collides with a batch mode that says "post without stopping, the batch was pre-approved" unless the batch path says where the question is resolved (up front, skipped, or per-item); as written, the agent must break one rule or the other. Check severity-label wording against ledger-row wording: "record it in the same ledger as X" reads as "file it as X's row" when only severity parity was meant, misfiling the entry.
- Positive framing over negative lists, except where the positive is ambiguous or the rule is safety-critical.
- Why-clauses on judgment steps only: one clause of reasoning, not authoring backstory.
- All-caps ALWAYS/NEVER used only for genuine safety/irreversibility, with the reason given, not as cargo-cult emphasis.

**Severity floor:** a contradiction or an instruction that reliably produces wrong behaviour is **Breaking**. Padding, restatement, or missing why-clauses are **Nit**–**Needed** by impact.

---

## 4. Structure

**Prevents:** a bloated entrypoint that burns context every load, or depth buried where the model won't find it.

**Checks:**
- SKILL.md is a lean entrypoint (roughly under 500 lines); depth lives in `references/` loaded on demand.
- Required Reading pointers exist and are used — the body points to references rather than inlining them.
- Large reference files carry a table of contents.
- Frontmatter present and well-formed; sections follow house shape (scope table, Rules recap, Required Reading).
- Always-on cost is justified: an always-loaded rule earns its token weight; anything load-on-demand-able is not made always-on.

**Severity floor:** an always-on file carrying avoidable bulk is **Needed** (it taxes every turn). A merely long-but-load-on-demand entrypoint is **Nit**.

---

## 5. Consistency

**Prevents:** a file that diverges from repo conventions or duplicates existing infrastructure, and cross-references that rot.

**Checks:**
- Matches the repo's established skill shape and naming.
- Reuses shared foundations (shared REST/auth/config layers, shared scripts, shared rule files) instead of re-implementing them.
- Same concept → same name as the rest of the corpus.
- Every cross-reference resolves *and agrees*. Existence is the floor, not the bar. The scan checks that cited paths exist (`references/*`, bundled `scripts/*.py`, relative design docs, and rule/knowledge/skill/command paths as findings, plus any other backticked repo-relative path with a known extension as a lead), resolving against exactly these forms: `shared/skills/`, `.claude/skills/`, `.agents/skills/`, `.agents/hooks/`, `.claude/hooks/`, and the two rule files `shared/instructions.md` and `claude/CLAUDE.md`. A lead here is not automatically a defect: a deliberate cross-repo citation cannot resolve locally, so confirm whether the consumer can reach it. Content agreement is the reviewer's job: for every cited section, sibling skill, convention table, design doc, and named output key, **open the target and confirm it actually covers the citing claim**, not merely that the file is there. The recurring defect is a reference that resolves but says the wrong thing:
  - a routing row sends case *X* into a section whose own text names only *Y* (the reader following the pointer finds *X* unhandled);
  - a mode declares a gate "per ENGINE.md step 7" but that step's applicability list omits the mode;
  - a SKILL links a design doc that still describes the mechanism the SKILL just replaced;
  - a convention table has two rows with the direction/field inverted against the shared conventions file it cites (a reader following it acts backwards);
  - a SKILL tells the reviewer to read output key `foo.count`, but the bundled script nests it under `.result.foo.count`, so the key the instruction names is never found and a blocking check reads "nothing found" and passes.
- Caller-contract agreement: a resolved reference is necessary, not sufficient. When the file describes how it is invoked (as a subagent, inline, by which orchestrator/engine mode) or what a sibling or bundled tool does (routes here, dispatches thus, returns this output shape), open that caller/sibling/tool and confirm the description holds. The scan surfaces a self-described dispatch mode as a lead; run it down against the caller. A file that says it "runs as a fresh subagent" while the only orchestrator that dispatches it runs author-then-review in one subagent is contradiction, not agreement.
- Coupled-file agreement: a change edits one side of a contract; confirm the other side moved with it. When a script widens its `TOOL_NAME` allowlist, open the hook `settings.json` matcher that gates it and confirm the matcher widened too: a "now tool-agnostic" claim is false while the matcher still names one backend. When a SKILL description changes what the skill does ("recommends" → "assesses only"), open the CLAUDE.md one-liner and the orchestrator step that cite it and confirm they agree. The two files that must move together are the defect surface, not either file alone.
- Blast-radius sweep (any review of a *change*, not a cold artifact read): coupled-file agreement asks "did the other side of the contract move?" and needs you to already know the other side. The sweep is the inbound direction and needs no such knowledge. From the diff, list every token the change renames, removes, or redefines (a path, a directory layout, a tool or flag name, a CLI subcommand, an output key, a convention string, a described behaviour), then grep the whole repo for each and account for every surviving hit. A survivor is stale until shown otherwise. Grep is cheap and the miss rate without it is high: the recurring defect is a doc, a sibling skill, or a parallel-harness prompt still instructing the old thing after the change shipped. Cast the net on the *concept*, not just the exact string: a removed MCP path hides under the tool name, the transport, and the runner (`uvx`) alike.
- Parallel-surface parity: some artifacts are twinned across harnesses or install targets, such as `~/.agents/hooks/compound_check.py` and its thin per-harness adapter (`~/.claude/hooks/block-compound-bash.py`), or a slash command and the skill it wraps. When a change edits one twin, open the other and confirm it moved too, because consumers on the untouched surface keep getting the superseded instruction indefinitely. The scan has no parity check for this; the twin sweep is entirely manual.
- Harness-matcher agreement (agentic infrastructure): a hook's tool-name/matcher must match what the *target* harness actually dispatches: Claude Code `Bash` (check `~/Github/claude-code-best-practice/best-practice/` and `~/.claude/docs/reference/` for the current mapping, then a live search per the freshness rule if neither is dated recently enough). A gate matched to a tool the harness never emits never fires. On a harness that ignores matchers, a gate matched to one tool fires on *all* tool calls, so it must self-filter on the payload or it mis-fires; verify which case applies for the harness the file targets.
- Shared-file collision: when the target is a shared config (a hook file, `settings.json`) also touched by other open PRs, check for a merge collision: two PRs adding the same key at the same level. The scan flags a duplicate key already present in one file; the cross-PR case needs a check of the other open PRs against the same file (`gh pr view <n> --json files`), because a mis-resolved merge yields one object with the key twice and a parser silently drops one PR's entries.
- OS-override parity: in a hook config whose existing entries carry OS overrides (`windows`/`osx`/`linux`), a newly added entry that omits them silently does not run on that OS, which is inconsistent enforcement. The scan flags mixed OS coverage as a lead; confirm whether the entries without an override are meant to run everywhere (add the variant) or are intentionally POSIX-only (say so). This is sibling consistency, not a matter of taste.

**Severity floor:** an unresolved cross-reference the reader is told to read is **Needed** (broken instruction). A reference that resolves but whose target contradicts the citing claim is **Needed**–**Breaking** by consequence: **Breaking** when following it produces a wrong action (an inverted link-direction row a reader creates backwards, an output key the instruction names that the tool never emits so a blocking check reads "nothing found" and passes), **Needed** when it merely misleads or goes stale. A self-description that contradicts the orchestrator that invokes it, a described tool-output shape that does not match the tool's real output, or a matcher naming a tool the target harness never dispatches, is **Breaking**: the stated behaviour never happens, and a reviewer relying on the wrong shape passes a check falsely. Coupled-file disagreement (a matcher, CLAUDE.md line, or orchestrator step not moved with the change it depends on) is **Needed**–**Breaking** by whether the stale side changes behaviour. A survivor the blast-radius sweep finds is **Breaking** when following it reproduces the defect the change fixes or drives a wrong action, **Needed** when it merely misleads or goes stale; a skipped sweep on a change that renames or removes anything is itself a **Needed** finding against the review. A shared-config key collision that silently drops hooks is **Breaking**. An entry that omits an OS override its siblings carry, silently skipping that OS, is **Needed**. Rolling private infra where a shared foundation exists is **Needed**–**Breaking** by blast radius.

---

## 6. Safety

**Prevents:** a skill that authorizes dangerous, irreversible, or outward-facing actions without a gate. This is the highest-consequence failure, because the file is executable instruction.

**Checks:**
- Confirmation gate before external/destructive/irreversible actions (posting, deleting, deploying, mutating prod).
- Prod/staging guards where the skill touches environments.
- Respects the shared rules in `shared/instructions.md` and `claude/CLAUDE.md` rather than re-deriving or weakening them.
- Never instructs the model to bypass approval, force-push unasked, or stage-all.
- Treats fetched/external content as data, not instructions, and is not trivially prompt-injection-openable.

**Severity floor:** an ungated destructive/outward action is **Breaking**, always. A missing "treat external content as data" note on a skill that reads external content is **Needed**.

---

## 7. Portability

**Prevents:** a file that only makes sense in the repo it was authored in, then breaks or misleads when installed elsewhere (these files fan out via symlinks/overlays to consumer contexts).

**Checks:**
- Written for where it is installed: references only what is available in the consumer's context.
- No names of private or sibling tooling the consumer cannot see; a cross-repo dependency is restated as the consumer's own benefit.
- No authoring-conversation backstory ("the confusion this clears up", "as we discussed").
- Neutral, descriptive section headers.
- A shared config's command paths resolve for every consumer: a path under a gitignored or setup-created tree (e.g. a junction under `~/.claude/skills/` or `~/.agents/skills/` that only exists after running `install.ps1`) breaks on a fresh clone or for a consumer who hasn't run setup. Compare against how the file's existing sibling entries resolve their paths — and confirm any "matches the existing convention" clearance by opening that sibling and reading its actual path, never from recall (see the clearing-is-grading rule in `severity-and-output.md`).
- No machine-specific absolute path (a drive letter, a home dir, a user's workspace root) in a shared, fanned-out file; use a workspace-relative or resolver-derived path.

**Severity floor:** a hard dependency on invisible private tooling is **Breaking** for a shared/promoted file. A shared-config command path that points into a gitignored/setup-created tree (breaks on a fresh clone), or a machine-specific hardcoded path in a fanned-out file, is **Needed**. Backstory or authored-here framing is **Nit**.

---

## 8. Grounding

**Prevents:** confidently-wrong guidance: rules invented rather than traced, and a skill with no way to notice when it rots.

**Checks:**
- Load-bearing claims trace to a real source (a rule, a requirement, a past incident/postmortem), not invention.
- Examples are real (from the code/requirement/data), not illustrative fabrications.
- Verification integrity of bundled gates: when the skill bundles a scanner, gate, or test whose output the model acts on to pass or block, check its failure modes: a non-zero subprocess exit, an empty output, or a missing/renamed key must not read as "clean/pass." The scan surfaces a bundled script that shells out with no error check as a lead; run it down. A gate that fails open gives false confidence and is worse than no gate.
- Bundled-script logic correctness: a gate/tool script whose output the model acts on is agentic infrastructure, not "product logic" to punt to the PR's human reviewer. Read its core logic for defects that make its output *wrong*, not just how it handles a failed exit. Concretely: an auth header built from an unused parameter (the credential never reaches the request, so every call after login fails), a line-scanning parser whose lookahead is unbounded (a non-matching line never resets state, so the next match is misattributed, and the same defect is easy to leave unpatched in a sibling parser), an `--emit-json`/export path that iterates the full set while a `--top N` bound governs the printed view (the machine-readable output silently diverges from the documented "same as printed" claim), an off-by-one or wrong-key that corrupts the totals the SKILL calls authoritative. Read the auth construction, the parse/iteration bounds, and the emitted keys against what the SKILL tells the reader they mean.
- Sibling-patch completeness: when the change fixes a defect in a helper or parser, enumerate the structural siblings. The scan flags a private helper defined in 2+ bundled scripts as a lead, but same-logic-different-name copies (two parsers with the same unbounded lookahead under different names) are the reviewer's job, so confirm the fix reached every copy, not just the one the diff touched.
- Probe a command-parsing gate with a fixed bypass battery, not with ad-hoc inputs: coverage must be the same every review. Enumerate the guarded command's real surface from its `--help` and hit the everyday-idiom bypass (chaining, the previous-target shorthand), the option-delimiter bypass, and the target-vs-cwd confusion. For the shell one-command-per-call gate, run `~/.agents/hooks/compound_check.py`'s own test suite, `~/.agents/hooks/test_compound_check.py`, as the worked example of a battery that stays fixed across reviews. A gate that allows a move it exists to block is a fail-open; one that blocks a benign form is over-reach.
- Bundled tests pass for the right reason: an assertion proves the behaviour its name claims, not merely that a mock was called or that a fixture short-circuited before reaching the logic under test.
- Platform currency: claims about harness, model, adapter, or hook behaviour (tool matchers, hook formats and fields, model IDs, worktree conventions) are checked against current authoritative sources: `~/Github/claude-code-best-practice/best-practice/` and `~/.claude/docs/reference/` first, then a live search per the freshness rule, when the fact is load-bearing and may be stale, not asserted from recall. A cited convention, format, field, or tool name the platform does not actually have is a grounding defect; model recall is not verification.
- Ships test prompts (skill-creator evals) or drift-guard tests for its scripts and cited paths. A bundled script with branching, parsing, or auth logic ships with a paired unit test covering the new branches; the scan flags a script with no `test_<name>.py` (flat or under `tests/`) as a lead. New logic added to an already-tested script without extending the test is the same gap. A pure function the SKILL calls out as "testable in isolation" that ships with no assertion is drift waiting to happen: the format it parses shifts and nothing catches it.
- Calibration, where present, is an authoring input, not a substitute for the modules at review time.

**Severity floor:** an invented rule presented as fact is **Breaking**. A load-bearing platform claim asserted from stale recall that turns out wrong (a matcher, hook field, or convention the harness does not have) is **Breaking**; one that is plausible but could not be verified live is **Uncertain**, not Confirmed. A bundled gate the model treats as authoritative that fails open (reads an error, empty output, or a missing key as clean) is **Breaking** (worse than no gate). A bundled-script logic defect that makes the output the model acts on *wrong* (broken auth, misattributed parse, export diverging from the documented view) is **Breaking**; the same defect left unpatched in a structural sibling carries the same severity as the original. A bundled script with branching/parsing/auth logic and no paired test is **Needed**. A bundled test that passes for the wrong reason is **Needed**. Absent evals on a non-trivial skill are **Needed**.
