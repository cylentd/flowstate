# Architecture that survives a second month

Long form behind the **Architecture** section of `shared/instructions.md`. That file carries the rules; this one carries the reason each exists, what it looks like when it is ignored, and the check that enforces it.

Every example is real, from `~/Github/worker-app` as it stood on 2026-09-09 — a page that started as one HTML mock and reached 3,101 lines before anyone called it an app. Nothing here is theoretical.

**Scope.** Anything meant to outlive a month or pass ~1,000 lines. A one-off script is exempt. The exemption is real: applying all of this to a 40-line scraper is the same mistake in the other direction.

**When to apply it.** At the start, or at the first moment a rule is broken twice. The rules are cheap on day one and expensive on day ninety, which is the whole problem — the cost of skipping them is invisible until it is a refactor nobody scheduled.

---

## Budgets, not vibes

> A file over 500 lines or a function over 60 is a split trigger, not a preference.

"Does this have a single responsibility?" is unanswerable in the moment — every file feels cohesive to the person who just wrote it. A line count is checkable by a machine and by a tired human at 1am, which is when it matters.

**Ignored:** `design/template.html`, 3,101 lines: 967 CSS, 2,094 JS, ~40 lines of actual markup. `wireBuilder()` at 143 lines wires two unrelated surfaces in one function body, so parlay code and DFS code share a local scope for no reason other than that they were written on the same afternoon.

**Enforce:** print the worst offenders in the build, or as a pre-commit warning.

```bash
git ls-files '*.py' '*.js' '*.css' '*.html' | xargs wc -l | sort -rn | head -20
```

A budget is a trigger to look, not a hard fail — a 520-line file that is one honest table is fine. Two 900-line files that each do four things are not. For commit size, `land_gate.py` (`size` check) logs a soft warning at 1,200 handwritten added lines and enforces a hard cap at 2,500 handwritten added lines so 2D/3D craft is not forced into mechanical splits while runaway mega-commits are still stopped (#1687). New player-facing features, UI surfaces, and minigames also follow the 5-Stage Feature Pipeline in `shared/visual-pipeline.md`.

## Five kinds of file, never mixed

> structure · style · behaviour · copy · data

A file holding two of these is the next thing to split. A file holding all five is why the refactor keeps getting postponed: there is no small first move.

**Ignored:** the same `template.html` holds markup, CSS, JS, every user-facing sentence, and the sample data. Changing a tooltip means opening the file that also contains the scatter-plot maths.

**Why it compounds:** merge conflicts scale with file size, not with change size. Two people editing unrelated features conflict because they edited the same file. This is what finally forced the issue — two Claude sessions in one checkout, colliding all night.

**Enforce:** structure, not tooling. Give each kind a directory. A build step reassembles them if the deliverable must be one file — concatenation is a solved problem and does not require a bundler.

## Tokens or nothing

> Colour, spacing, type and motion are defined once as variables.

**Ignored:** `template.html` defines a clean `:root` token block at lines 14–34 — and then hardcodes `#0b0d05` five times as "ink on lime" (179, 336, 636, 656, 657), plus one-off hexes at 261, 262, 273, 881, 882. There is no spacing scale at all: every padding and gap is a raw px, so "make the cards a bit tighter" is a 400-site edit instead of one.

**The tell:** you cannot answer "what would it take to theme this?" without opening the file.

**Enforce:** a grep that fails the build. Colour literals outside the token file are the easy case:

```python
# in the build, before anything else
BAD = re.compile(r"#[0-9a-fA-F]{3,8}\b")
for part in css_parts_except_tokens:
    if BAD.search(part.read_text()):
        raise SystemExit(f"{part}: colour literal outside tokens.css")
```

Spacing needs a scale first (`--s0…--s11`), then the same check over `padding|margin|gap`. Keep an explicit exceptions file rather than a way to disable the check — an exception someone had to type is a decision; a `--skip` flag is a habit.

## Copy is data

> User-facing prose lives in a keyed content file; code references keys.

**Ignored:** every sentence in `worker-app` lives inside a JS template literal — explainer paragraphs, twelve `title=` tooltips, empty states, the footer. Reviewing the app's voice means reading 2,094 lines of JS, and rewording a sentence risks breaking the code around it.

**Why it is worth the indirection:** copy changes ten times more often than the logic around it, is edited by the least code-confident person in the room (often you, tired), and is the thing most worth reviewing in one pass for consistency.

**Shape that works:** flat, dotted keys, one string per line — `dfs.tag.line.title`, `parlay.empty.tds`. Flat beats nested because one string per line auto-merges when two branches edit different copy. Key scheme mirrors the file tree so a grep finds the call site from the key and back.

**The trap:** injecting a hand-edited prose blob into an inline `<script>` means one `</script>` in a sentence blanks the page with no build error. Escape `</` as `<\/` in the injected JSON. This bug is already latent anywhere data is injected that way.

## State has one home

> Declare it in one module. Render is a pure function of state. Wiring is separate.

**Ignored:** ~20 mutable globals scattered through `template.html` at lines 1336, 1340, 1644, 1649, 1676, 1711, 1760, 1875, 2025, 2149, 2557, 2625. Nothing stops any function from reaching any of them, and nothing tells you which ones a given surface depends on except reading all of it.

**Enforce:** module boundaries with real scope (modules, namespaces, closures) — files alone give SRP on paper and no enforcement. Note the ordering hazard when you get there: a top-level `const` that runs at load and depends on another module's `const` is a temporal-dead-zone blank page, not an error banner.

## Rule of three

> No abstraction until the third occurrence.

Two similar things are a coincidence. The premature abstraction is worse than the duplication because it is load-bearing and wrong.

**The other half, which matters more:** a third occurrence is not automatic permission either. In `worker-app` there are four player-row builders and unifying them would be a mistake — they render four genuinely different things (lineup slot + sparkline + rank; usage delta + verdict; salary + projection + five badge types; line + edge + expandable game log). One function taking four prop bags reads worse than four functions. What *should* be extracted there is the small verbatim stuff: the same headshot-or-initials ternary copied eight times, the same "last N games" button markup copied three times, byte for byte.

Extract what is identical. Leave what is merely similar.

## One direction of dependency

> model → contract → view.

**Ignored:** `design/build.py` — a presentation builder — contains the Yahoo half-PPR scoring formula (`:586-604`) and the model's staleness calibration constants (`:86-96`, complete with a comment recording which week's medians they came from). The model repo next door owns both concepts. The week the model changes, the page disagrees with it and nothing fails.

**The test:** if the model changed, would this file be wrong? Then it belongs on the other side of the line.

## Never hand-mirror logic across repos

> A comment saying "mirrors X" is a scheduled bug with no due date.

**Ignored:** `build.py` carries four functions whose docstrings say they mirror `sample-api` — `norm_name` ("matches… exactly"), `sleeper_flag`, `slugify`, plus the `BACKUP_DEPTH` table. They are correct today because someone kept them in sync by hand, which is a maintenance promise nobody made in writing.

**Options, in order:** import it · publish the shared piece as data the other side reads (a JSON contract file both consume) · generate one from the other · accept the duplication *and* add a test that fails when they diverge. A comment is not on this list.

## Generated files are not source

> Marked in `.gitattributes`, never hand-edited, rebuilt at land time.

**Ignored:** `worker-app` commits two ~1.4 MB generated HTML files on every feature commit — 15 of the last 15 commits touched both. Every parallel branch therefore conflicts on a million-line blob that cannot be merged, only chosen.

**Enforce, three lines and a config:**

```
# .gitattributes
index.html         -diff merge=ours
design/index.html  -diff merge=ours
```

```bash
git config --local merge.ours.driver true   # without this the attribute is silently ignored
```

Then the convention: feature branches do not commit build output at all; the land step rebuilds once. On conflict, never merge — take either side and rebuild.

## Contracts fail the build

> Injected or external data gets a shape check where it enters.

**Ignored:** `build.py` reads a dozen JSON files from a sibling repo and reshapes them. A renamed field produces a page with a blank panel, not a failed build, and it is discovered by looking at the site.

**Cheapest version that works:** assert the fields you actually use, at the boundary, with the file name in the message.

```python
def need(d, *keys, src):
    missing = [k for k in keys if k not in d]
    if missing:
        raise SystemExit(f"{src}: missing {', '.join(missing)}")
```

One line per loader. It converts a silent visual bug into a build failure that names the file.

---

## The ten-minute setup for a new app

Do this before the first feature, when it is free:

1. Directories for the five kinds of file, even if three are nearly empty.
2. A token file, and a colour literal check in the build that fails.
3. A content file with the first three strings in it.
4. `.gitattributes` for anything generated, plus the merge driver config.
5. One build command that runs the checks and refuses to produce output when they fail.

Retrofitting these five costs a weekend each. Cost now: ten minutes, and none of the interest.
