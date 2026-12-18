---
name: writing-hygiene
description: Load before writing the first line of any human-facing page, report, doc, README, guide, deck or dashboard that holds prose, labels or summaries, and before reviewing existing copy in one. Calibrates the copy to its reader, moves bookkeeping out of the way, keeps layout in reading order, and strips AI-slop patterns. Eleven checks plus a phrase scanner.
when_to_use: Drafting new copy ("build me a page/guide", "draft the report", "write up the doc", "fill in the README", "write the summaries") and reviewing existing copy ("review the copy", "tighten the text", "does this read like AI", "clean up the wording"). Load it before the first Write or Edit of the artifact, alongside frontend-design when building a page. Only for text a person reads. Not for text an agent reads (subagent briefs and prompts, handoff or TODO notes, CLAUDE.md, AGENTS.md, skill and hook files, review verdicts). Not for commit messages, code comments or the assistant's chat replies. Not for visual styling (frontend-design), co-writing a doc section by section (doc-coauthoring), or button, form and error microcopy inside an app's interface (impeccable clarify).
---

# writing-hygiene

Catches copy that is correct but still needs rework: aimed at the wrong reader, placed in the wrong spot, or generic enough to have come from a template.

## 0. Name the reader

Before drafting or reviewing, write two lines in your working notes (not in the artifact):

- **Who** reads it, and what they already know.
- **What decision** the artifact helps them make.

Default to a domain expert unless told otherwise. The exception is a portfolio, landing page or showcase: a stranger reads it (a recruiter, a client, a visitor) and knows none of the jargon. There each item's summary is a pitch: what it does in the user's terms, plus one true, specific detail. The showcase is the proof, so its copy never argues for itself: no backtest odds, no "only ships if", no "a failed API is skipped". A "how it's built" section is plain facts (the tech, the data, the approach), one short line each. Each line describes the engineering, not the product's rules: "drag progress drives CSS variables that peel the foil" stays, "cards deal worst to best" goes. Test: could a developer who has never used this domain picture how it was made? Every check below is judged against this reader, so a wrong guess here fails every check at once.

## 1. The pass

Each check can fail. Fix every failure before the draft is shown.

### Audience and placement

1. **Known material.** Cut any sentence that restates something this reader already knows: what a mechanic is, how a basic rule works. Why: a reader skims past the known and misses the notable thing hidden next to it.
   - Bad, for a developer: "A pull request lets you propose changes to a repository."
   - Good: "This repo squashes on merge, so the PR title becomes the commit message."
2. **Bookkeeping lives at the bottom.** Dates, versions, sources, "last tested on", data provenance. Put them in one footer or metadata zone, never in titles, headers or hero copy. Claims still carry dates; only where the date sits changes. Why: bookkeeping in the hero pushes the content down and reads as the point.
3. **A title and its summary are separate elements.** The title names the thing. The summary states its intent in the reader's terms. Never merge them into one styled line that does both.
   - Bad: `<h2>Release checklist: what to run before tagging, updated for v2.3</h2>`
   - Good: `<h2>Release checklist</h2><p>Run top to bottom before tagging.</p>`
4. **A number stays only if it changes a decision.** Cut stats that repeat what the label or icon already says. Why: every number asks to be read, and a redundant one teaches the reader to skip numbers. A rate that stays needs its baseline: "14% title odds" means nothing until it sits next to "an average team wins 8%".
5. **Ranked content keeps reading order.** For a numbered or ranked list in a grid or columns, check that the visual order matches the list order. Pick the direction by height. A list that fits on one screen reads down each column: CSS grid fills rows first, so use `grid-auto-flow: column` with explicit rows. A list taller than one screen reads left to right in rows, because down-then-up forces the reader to scroll to the bottom and back to the top.
6. **Generic reference goes behind a disclosure.** Visible text says what is notable about *this* instance. Descriptions of the mechanic itself go in a tooltip or `<details>`. Give every tooltip a tap and keyboard path (a focusable trigger or `<details>`), because hover-only content is invisible on touch.

### AI-slop patterns

7. **Swap test.** Replace the subject with a competitor or a different item. If the sentence stays true, cut it or make it specific.
   - Bad: "A powerful tool for teams who want to ship faster."
   - Good: "Caches Docker layers between CI runs, so an unchanged image never rebuilds."
8. **Headings state the point.** Replace "Overview", "Key Features", "Why it matters" and "Introduction" with the claim the section makes.
9. **No unsourced numbers.** Every stat traces to a source listed in the footer (check 2). Never write a placeholder or estimated figure as if it were measured. If no source exists, cut the number or mark it as an estimate with its basis. The same holds for what a thing does: check a behaviour claim ("only alerts when the price is fair") against the code or config before it ships, including one the user dictated.
10. **Content sets the shape.** Group items by what they are, not in threes. Let cards differ in length when their content does. No "not just X, but Y", no "it's not X, it's Y", no emoji bullets, no bolding whole sentences.
    - Read sibling items side by side. When every card follows one template (a claim, a list of three, a punchy closer), the set reads as generated even if each sentence passes. Vary the shapes. No inline labels ("Highlights: Claude picks…") and no colon reveals ("follows your finger: drag progress…"); write the sentence plainly. Cut closers like "Next: beating the bots" and sentence-final contrasts like "tested, not argued". Why: the scanner sees phrases, not rhythm, so this is the check that catches it.

### Independent read

11. **Fresh-reader test.** Dispatch one subagent with no conversation context, on the small/fast tier. Give it the artifact path, the line "Do not dispatch other agents", and two questions only: what is this for, and what should the reader do next? If an answer is wrong or vague, the copy failed. Fix the copy, not the prompt. Why: the author's own review confirms what the author meant, not what the page says. Don't ask it whether the copy sounds like AI: a small-tier reader called a page clean whose owner found it plainly AI-written.
    - If you are a subagent, or the harness cannot dispatch one, do not run this check. Report it as "not run" with the artifact path, so the main thread or the user runs it.

## 2. Scanner

Run the phrase scanner on the artifact after the pass. `$HOME` expands in both PowerShell and Bash; `~` does not expand in PowerShell.

```
python $FLOWSTATE_HOME/shared/skills/writing-hygiene/scripts/slop_scan.py <file> [<file> ...]
```

It reads HTML, Markdown and plain text. It skips code, scripts, styles, frontmatter, comments and link targets, and matches phrases across inline tags and line wraps. It reports `file:line` for each banned phrase, one line for em-dash density over the limit, and ends with the number of words scanned.

| Exit | Meaning |
|---|---|
| 0 | No banned phrases, provided the word count matches the copy you expect. Not proof the copy reads human (check 10) |
| 1 | Findings |
| 2 | Could not run |

An HTML file with under 50 visible words gets a `low-copy` finding: its copy is likely rendered by JavaScript. Pass the file that holds that copy too (a `.js` or `.json` file is scanned as plain text).

A hit is a lead, not a verdict. Rewrite the sentence when the phrase is filler; keep it when it is the literal, specific word (a "robust" statistical estimator). Add new tells and limits to `scripts/slop_patterns.json`, not to the script. A space in a pattern matches any run of whitespace.

## 3. Output

- **Drafting:** run the pass and the scanner, fix what fails, then run the `humanizer` skill on the draft in embedded mode. Show the fixed draft with one line naming the reader you assumed. Why: the scanner matches phrases; humanizer catches the structural tells (staged contrasts, closers, triads) that pass it.
- **Reviewing existing copy:** list each failure as `check # · location · current text → rewrite`, most damaging first. End with the scanner's exit code, its word count, and whether check 11 ran.
