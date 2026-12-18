# Playbook — directions and non-boring moves

Two parts: a menu of aesthetic directions to commit to, and a catalog of concrete moves that make a
site feel alive. Pick one direction, then pull moves that serve it. Don't apply all moves at once —
a memorable site does two or three things boldly, not ten things timidly.

## Direction menu

Commit to one. Each has a distinct type, color, motion, and density signature.

- **Editorial / magazine** — large serif or display headers, tight multi-column body, bold inline
  pull-quotes, vertical rule dividers, generous margins. Feels printed and considered.
- **Brutalist / raw** — exposed structure, mono labels, hard edges, high-contrast black/white with
  one shock color, visible grid lines, near-zero rounding. Confident and blunt.
- **Neubrutalism** — solid 2px borders, hard offset shadows (not soft blur), bold flat accent blocks,
  chunky buttons, playful mono details.
- **Industrial / technical** — high data density, monospace, status badges, crisp structural grid,
  neutral surfaces with a single signal color. Reads like an instrument panel.
- **Luxe / refined** — restrained palette, lots of negative space, one exquisite serif, slow subtle
  motion, gold/deep-jewel or muted-neutral accents. Every detail deliberate.
- **Playful / toy** — rounded forms, saturated candy palette, bouncy spring motion, oversized
  friendly type, sticker-like elements. Fun and tactile.
- **Retro-futurist** — CRT/scanline texture, neon-on-dark, chrome or gradient type, grid horizons,
  glow. Nostalgic and loud.
- **Organic / natural** — soft blobs, hand-drawn or asymmetric shapes, earthy palette, gentle
  ease-in-out motion, textured paper backgrounds.

## Non-boring moves by axis

These moves are tuned for **Persuade** mode. In Read/Operate mode, use the type and color moves and
treat the motion and layout moves as feedback-only. Every move still passes the meaning test in SKILL.md.

### Bold color & type

- One display face at a genuinely large size (clamp to viewport, e.g. `clamp(3rem, 8vw, 9rem)`) used
  as a graphic element, not just a label.
- A palette that commits: one dominant hue over large areas + one sharp accent, rather than an even
  spread of timid grays.
- Type that overlaps or bleeds off the edge; headlines that break onto multiple lines intentionally.
- Mixed weights and styles in one headline (a light word next to a heavy one, or an italic serif
  dropped into a sans line).

### Playful motion

- One orchestrated page-load: elements reveal in a staggered sequence (`animation-delay` ramp), not
  all at once. This single moment does more for delight than any number of hover states.
- Scroll-triggered reveals and parallax that reward moving down the page.
- Hover states that *transform* — scale, rotate, color-shift, reveal hidden detail — not just fade.
- Spring/custom easing (`cubic-bezier`) so motion has character; press feedback on every interactive element.
- A signature interaction: a cursor-follower, a magnetic button, a draggable element, an animated
  number count-up.

### Unusual layout

- Asymmetric splits (60/40, 70/30) instead of equal columns; a sticky element beside a scrolling stream.
- Overlap and layering: cards that sit partly over an image, text over the edge of a block.
- A diagonal or broken grid; content that steps or offsets rather than aligning to one baseline.
- Oversized numbers as layout anchors when the number is the content (a score, a price, a count).
- Deliberate density contrast: a wall of dense data next to a huge empty callout.

### Personality & copy

- A voice consistent with the direction — terse and technical, warm and witty, grand and editorial.
- Real, specific microcopy on empty states, buttons, and errors, not "No data" / "Submit".
- A recurring motif — an icon style, a phrase, a running joke asset — that gives the product a signature.
- Small surprises: a fun 404, a hover easter egg, a loading message with character.
