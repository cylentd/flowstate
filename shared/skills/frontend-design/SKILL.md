---
name: frontend-design
description: 'Use when building a standalone UI — a dashboard, landing page, HTML artifact, mockup, report page, guide, or greenfield component — to make it look designed rather than generic AI-slop. Pins the product intent first, picks the mode (persuade or read/operate), commits to one direction, and runs a meaning test on every decoration and a scan test on every layout. Trigger on "build/design a UI/page/dashboard/landing page/guide", "make a mockup", "style this", "make it look good", or any greenfield frontend artifact. NOT for a project that already has PRODUCT.md or DESIGN.md, or for critique, audit, polish or other refinement requests: those go to impeccable where it is installed. NOT for nDP product frontend (dp-app-frontend) — that suite uses the OWC design system and library components; follow typescript-conventions.md there instead.'
---

# frontend-design — build sites that aren't boring

Two failure modes, equally real. **Boring:** technically correct, forgettable, no point of view.
**Slop:** decoration that says nothing — the colored side edge, the glow, the gradient headline, the
label above the title, the section number, the legend explaining a color code. Slop is not bold; it is
the default look of generated UI, and it fails the reader as surely as boring does.

Commit to one specific direction and push it all the way, whether maximalist or ruthlessly minimal.
Every element that carries the direction must also carry meaning.

Pairs with `design-kit` for the details pass (motion, typography, UX laws, a 20-point finish list) and
with `unslop` when an existing screen looks AI-made. Load design-kit once the direction is set.

## 0. Pin the intent before designing

A design built on a guessed audience gets rebuilt screenshot by screenshot. Before the first line of
markup, the brief must answer:

1. **Reader:** who uses it and what they already know.
2. **Job:** what they come to do or decide, and how often.
3. **Scope:** what it covers now and what it must grow into (one character today, many later).
4. **Voice and story:** the tone and any deliberate quirks to protect.
5. **Success:** what "this works" looks like to them.

If the conversation already answers all five, restate them in two lines and go. If not, ask the missing
ones in a single round, each with your recommended answer, and wait. For a new product or site, or when
the user asks to be grilled, run the `grilling` skill on them instead. A narrow fix to an existing page skips this step.

## 1. Pick the mode

The mode decides what the direction is allowed to cost.

- **Persuade** (landing, marketing, pitch): the visitor decides and acts. Expression leads — a signature
  load moment, oversized type, layout that breaks the grid.
- **Read / Operate** (guides, reference, dashboards, tools): the visitor scans, compares, acts, and
  returns. Scan speed and legibility lead; the direction lives in type, palette, surfaces, and precise
  details. Motion is feedback, not show.

## 2. Commit to a direction

Decide and write down:

1. **A direction with a name** — editorial, brutalist, industrial, luxe, playful/toy, retro-futurist,
   organic. One point of view, not a blend. `references/playbook.md` has the menu and the moves.
2. **The one memorable thing** — the element someone remembers. In Read/Operate mode it must also
   help the scan (a type voice, a color system, a signature component), never fight it.
3. **Type + palette + anchor** — a characterful display face, a CSS-variable palette, and a written
   color map: one meaning per color, and a neutral grey only for disabled or dimmed.

If the page holds any prose, labels or summaries, load the `writing-hygiene` skill before writing
them. This skill governs how the page looks; that one governs what the words say and where they sit.

Vary all of this project to project. Converging on the same "distinctive" font or palette every time
just relocates the slop.

## 3. The meaning test

For every decoration, answer: **what does this tell the reader that nothing else already does?** If the
answer is "nothing" or "it looks designed", cut it. These fail the test by default; the direction can
earn one back only by naming what it communicates:

- gradient or glowing text, and colored glow halos
- a colored border thicker than 1px on one side of a card, row, or callout
- a small label or eyebrow stacked above a heading
- section numbers, unless the order itself is information
- all-caps set in a script or blackletter face
- emoji or Unicode glyphs standing in for icons
- a legend paragraph explaining a color or border code — encode it in a label instead

## 4. The floor

- **Typography** — characterful display face + clean body, a real scale jump, no Inter/Roboto/system.
  Test the display face on the hardest real word (proper nouns, J/I/D/O) at its real size before committing.
- **Color** — follow the color map. One accent carries the primary signal.
- **Motion** — Persuade: one orchestrated moment beats scattered effects. Read/Operate: feedback only
  (press, hover, reveal), and nothing that moves content the reader is looking at. Custom easing either way.
  Before adding a motion or graphics library, read `references/motion-libraries.md`.
- **Layout** — Persuade: break the grid with intent. Read/Operate: a grid the eye can follow; density
  where data lives, air between groups.
- **Mobile first** — design and verify at a 360px phone before any desktop width; desktop is the
  enlargement, never the other way round. Most readers (about 90% of them) are on a phone even when
  the author works on a desktop. A block that fits only by shrinking the phone's content, a control
  row with no room for its slider, or a box whose height depends on a pixel guess about wrapping is
  not done. Fixed-height reservations are measured in the reader's browser at load, not hard-coded.
- **Surfaces** — depth from surface shifts and borders, atmosphere from texture. Glow and hard offset
  shadows only when the chosen direction is built on them (retro-futurist, neubrutalism).

## 5. Finish checklist

After every change, screenshot the changed section and its neighbors at phone width first (360px),
then desktop (`webapp-testing` or `agent-browser`) — a fix to one element routinely breaks the one
beside it. Then check:

- **Scan path** — labels sit next to what they label. Ranked content follows `writing-hygiene` check 5.
- **Nothing reflows under the reader** — expanding, hovering, or loading never moves unrelated elements sideways.
- **No redundancy with context** — don't repeat what the user already selected or what the heading says.
- **Siblings align** (Read/Operate) — equivalent elements share baselines and rows across cards.
- **Edge states styled** — empty, loading, error in the theme's own surfaces and type.
- **Browser surfaces themed** — scrollbars, selection, focus rings.
- **Hidden content** — follows `writing-hygiene` check 6: only generic reference hides, with a tap path.
