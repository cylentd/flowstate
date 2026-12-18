# Evidence, Severity, and Output

## Evidence bar

Investigate before you grade. A source conflict or a load-bearing claim is traced to the authoritative source: run the script, read the downstream code it describes, follow the reference, before it earns a grade. A surface mismatch is a lead that usually resolves one level down. Do not stop at "the doc and the code disagree"; find which is right and why.

Grade every candidate finding before it survives:

- **Confirmed**: the artifact demonstrably has the defect; a specific location and the behaviour it causes can be cited, after the lead was traced to root.
- **Uncertain**: traced as far as static inspection allows but not settled, or blocked by a wall you cannot pass (needs a running system, missing access, external state). Report as a question, never as a Breaking finding, and record the wall: state what you ruled in and out and the one observation that would settle it.
- **Not a finding**: no evidence, or contradicted by the file once traced. Drop it.

When uncertain, the burden of proof is on the finding, not on the file. An unreached lead is disclosed as a gap, never silently dropped and never inflated to Confirmed. Silence on it reads as a clean pass it did not earn.

**Clearing is grading too.** Marking something a non-finding, or asserting that a value "matches the existing convention / path / format / shape," takes the same trace to root as a Confirmed finding: open the sibling (the existing hook entry, the referenced script, the caller) and read its actual value before you clear. A verified-clean asserted from recall is the false-clean failure this reviewer exists to prevent, for example clearing a hook command's path as "matches the Stop-hook convention" without opening the Stop hook to see it uses a different, tracked path.

## Source-authority order (agentic files)

Resolve any conflict by the stronger source. Highest first:

1. The file's own scripts and tests (executable truth).
2. The repo's rules, conventions, and the shared rules in `shared/instructions.md` and `claude/CLAUDE.md`.
3. Sibling agentic files (for scope, naming, handoffs).
4. The skill's own prose claims.
5. Any PR body or commit message.

Never lead a verdict from source 4 or 5. A doc/prose claim is the weakest evidence; verify it against the code and rules before repeating it.

## Severity model

| Severity | Meaning | Verdict event |
|---|---|---|
| **Breaking** | Wrong, unsafe, or won't trigger — must fix before merge | REQUEST_CHANGES |
| **Needed** | Concrete improvement; usable as-is but should land | COMMENT |
| **Nit** | Optional polish | APPROVE |

A lens can raise a floor for a concrete risk (see `categories.md`); it cannot weaken a core safety finding.

**Internal score (never shown in posted output):** start at 10; subtract 2 per Breaking, 1 per Needed, 0.25 per Nit; floor 1, round to one decimal. Use it for triage only.

## False-positive suppression list

Do not raise these unless the extra condition is met:

- "No tests" on a pure prose rule file with nothing executable: suppress unless it bundles a script.
- "Description too long" when the combined `description` plus `when_to_use` is under 1,536 characters and every clause adds a distinct trigger. Length in service of triggering is not a defect.
- "Uses ALWAYS/NEVER" when it guards a genuinely irreversible or safety-critical action and gives the reason: that is correct use, not cargo-cult.
- "Duplicates sibling X" when the two differ on intent (one narrows, defers, or handles a different layer): overlap of topic is not overlap of intent.
- "Not portable" for a repo-scoped overlay file that is never promoted: portability binds hardest on shared/global files.
- "Missing why-clause" on a mechanical step: why-clauses belong on judgment steps, not every line.
- The scan's **dispatch-mode lead** when the caller actually agrees, or the skill self-enforces its own dispatch (its independence mandate binds the invoker) with no orchestrator hardcoding a contradicting mode: the lead is a confirmed non-issue once traced, not a finding.
- The scan's **fail-open-gate lead** when the bundled script's error handling lives elsewhere (a wrapper inspects the exit code, or the empty/error case is explicitly handled): a shell-out with no inline `check=` is not fail-open if the outcome is checked downstream.
- The scan's **"does not parse as strict JSON" nit** on a file whose consumer accepts JSONC (comments/trailing commas), e.g. a VS Code `settings.json` or a `.jsonc` config; check by hand for duplicate keys instead, don't grade the comment as a defect.
- The scan's **"no paired test" lead** on a script with no branching, parsing, or auth logic (a thin wrapper, a constants module, a pure re-export) has nothing a unit test would meaningfully guard; suppress unless the script has real logic. It stays a finding for a script with branches/parsers/auth or one that just gained new logic.
- The scan's **"duplicate helper across bundled scripts" lead** when the helper is a trivial shared utility (a one-line formatter, `main`) or is already imported from one module rather than copy-pasted: name-identical is a lead, not proof of divergent copies; confirm two real copies before grading.

## Output format

```
## Agentic File Review — <path or skill name>

**Verdict: APPROVE | COMMENT | REQUEST_CHANGES**  (one line, no score)

| # | Lens | Severity | Finding | Location | Fix |
|---|------|----------|---------|----------|-----|
| 1 | Scope | Breaking | duplicates <sibling> on intent | SKILL.md desc | defer to <sibling>; narrow to … |
| 2 | Clarity | Needed | rule restated in §2 and §5 | §5 | keep in §2, cross-reference from §5 |

**Uncertain (needs author input):**
- <question, with what would resolve it>

<one or two sentences of summary; findings first, no recitation of what passed>
```

Lead with findings that need action. Do not list what passed. Keep the numeric score out of any posted artifact.
