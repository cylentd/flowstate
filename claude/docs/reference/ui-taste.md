# Owner's UI rules and taste notes

Purpose: read before any UI, page, game-screen or design work. The first section holds rules Owner stated after a miss; the sections after it are observations, not rules.

Last verified: 2026-10-29 (rules moved here from memory). Observations: 2026-09-09.

## Rules (each from a stated correction)

- **Mobile first.** About 90% of readers are on phones (2026-09-21). Screenshot at 360px before desktop. Dock tappable controls near the bottom edge and check each control's height at 390px. Cut headlines that repeat the selected nav tab (2026-09-17). Never hard-code a pixel height that depends on text wrapping; measure it.
- **Show, don't tell.** Delete every sentence, label and badge the picture or its position already says. No small text explaining rules; a gap is a small signed number beside the value. One meaning per colour or mark; icons small and flat. When a mechanic doesn't read, change the visual, not the caption. Applies to game UI. ("UI design should show not tell", 2026-09-30.)
- **No jargon.** Every chip, tag and label uses words a casual fan knows, or defines the term on screen. If the owner has to ask, readers can't decode it (UPSET and SOLID, 2026-09-29).
- **Design process.** Pin intent first: grill if reader, job or scope is unknown. Spec the whole component, build once, one batched desktop + phone screenshot check, stop. Name any cost of his feedback in one line. Re-screenshot the whole section after every fix (2026-09-04).
- **Storyboard first.** For a redesign, publish one artifact first: phone frames of the current view plus 2-4 options, today's numbers measured in a browser, a recommended option. Build only what he picks. Any visual choice goes side by side in one labelled HTML page, never loose PNGs (2026-09-25, 2026-10-07).
- **No copying competitors.** A competitor named as a reference ("too busy compared to Underdog") is a bar for calm or density, never a layout to copy. In each option, name what is borrowed and what is ours (2026-09-29).
- **Native tech first.** When Owner names a technology family (HTML5/CSS), it is a constraint. Check native CSS (`modern-css-motion.md`) before any library, and run the freshness rule before the first line, not after a rewrite (Three.js reel, 2026-09-21).
- **Show a clickable link.** Every designer or QA hand-off ends with the `http://127.0.0.1:8000/<mount>/` URL of the exact build, plus the live URL for comparison. Never only screenshot paths (2026-10-09).
- **Blind review before Owner plays.** A fresh agent that reads no code, spec or rules plays it from the screens and keeps a confusion log. Ask testers for a final report only, never per-step narration. A UX failure is not a bug: fix it with flow and feedback on every tap, not explainer text (2026-10-01).
- **Describe visual bugs first.** For a visual or motion bug, ask what he does, what moves and where, and when, and offer a one-step test that separates suspects, before touching code. A headless test that passes while he still sees it measured the hypothesis, not the symptom (2026-10-03).
- **Small designer units.** Give a designer one or two visual items per dispatch with screenshots at named widths, and look at the after-shots yourself before presenting or landing. Designers hit the 50-turn limit three times and once reported a fix never looked at (2026-10-07).
- **example.org: playful touch.** Calm motion by shrinking size, speed or frequency, never by removing a gesture. Ask before removing any. He loves spinning the helix on his phone (2026-10-03).

Owner, 2026-07-20: "I don't really have a preference, I just like good aesthetic designs. Don't create hard rules for designs because it really depends." Judge each design on its own screenshot. Two earlier entries were over-generalised and retired that day: "never dim text for hierarchy" and "flat surfaces over gradients".

## Web pages (seat-scout redesign, 2026-07-19)

- Prefers info-dense coloured pills over minimal dot+text for key data.
- Icons sit next to the data they describe. A standalone icon column reads as decoration.
- Monochrome inline SVG over emoji (emoji break palette and cross-platform rendering).
- Liked: real poster or product art in the hero.
- Keep the accent colour budget disciplined: colour means something.

## Discord bot cards (sample-api news pushes, 2026-09-09)

- Emoji is not formatting. Swapping labels for emoji got "it's not any better formatted". Lines, chips, blank lines and blockquotes are what he reads as design. An inline-code chip (`OUT`) is a fine stand-in for a pill.
- One full-width line per item on a phone. A 3-across field grid wrapped every value to 3-4 lines.
- Short beats complete. A 3-4 sentence AI paragraph was "one giant wall of text". One takeaway line plus per-player lines carried the same insight.
- He compares live screenshots to the mockup he approved and names the gap. Iterate from his screenshot, not from theory.

## Process (Draft War Room board 2026-09-04, Jotunn Forge retro 2026-09-12)

- Small incremental edits without a whole-component design read as thrashing. Spec the row or component first (columns, sizes, lines, phone behaviour), build once, one batched desktop + phone screenshot check, stop.
- Every stat on a card earns its place. Hover only where meaning is not obvious.
- Pin intent first: if reader, job, scope, voice and success are unknown, grill before building.
- When applying his design feedback, name any cost in one line.
- After every fix, re-screenshot the whole section. Three fixes in one session broke a neighbour.
- The slop patterns live as a meaning test in the `frontend-design` skill.
