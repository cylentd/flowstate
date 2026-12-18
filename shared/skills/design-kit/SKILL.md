---
name: design-kit
description: Craft details for any UI work. Motion that gives feedback, typography fixes, UX laws for hit areas and choice, and a 20-point finish list. Use alongside frontend-design (new screens) and unslop (fixing AI-looking screens) whenever you build, style, polish or review a page, component, dashboard, report page or HTML artifact.
when_to_use: Building or styling any UI, adding animation or hover/press states, tuning type on a page, reviewing a screen before it ships, or after frontend-design or unslop sets the direction and the details come next. Not for backend work or chart colour choices (dataviz).
---

# Design kit

The details pass that comes after the direction is set. frontend-design picks what a new screen is; unslop strips AI tells from an existing one; this kit holds the small, exact moves that make either feel finished.

Sources: the four lists here come from short videos by @charles.unemployed ("10 Niche Animation Hacks", "20 Ways to Unslop AI Designs", "10 Niche Typography Hacks", "20 Principles of UX & Animation"). The wording and code below are this kit's own.

## How it pairs

| Situation | Run first | Then this kit |
| --- | --- | --- |
| New page, dashboard, artifact | `frontend-design` (intent, mode, direction) | finish list, then the reference for each layer you touch |
| Existing screen looks AI-made | `unslop` (audit, direction, nine passes) | its motion and type passes use [motion.md](references/motion.md) and [typography.md](references/typography.md) |
| Small UI tweak or review | nothing | the finish list below |

Where unslop already sets a value (spacing scale, easing curve, durations, nested radius), unslop's value wins. This kit adds techniques, not a second token set.

## Finish list (20)

Check each before calling a screen done. Most need no code, only deletion.

**Cut**
1. Filler badges ("New", "Beta", "AI") unless the product needs them.
2. Labels that repeat what the content already says.
3. Italics on random words, and mono outside code, figures and IDs.
4. Embellishments: glows, blobs, decorative lines with no meaning.

**Structure**
5. One design system: tokens for colour, space, type, radius, motion.
6. Show the real product with real data, not an abstract illustration.
7. The main feature is the biggest thing on screen.
8. Group with space, not boxes and dividers.
9. Headlines say something only this product could say.
10. One CTA that clearly leads; everything else is quieter.

**Polish**
11. One accent colour, used rarely.
12. One icon set, one size, one stroke.
13. Inner radius = outer radius − padding.
14. Body text at 4.5:1 contrast or better.
15. Headlines wrap in balanced lines (`text-wrap: balance`), no orphan word.
16. Align by eye: optical centring for icons, play triangles, round shapes.
17. `font-variant-numeric: tabular-nums` on any number that changes or stacks.

**Behaviour**
18. Loading states (skeleton or spinner after ~300 ms), never a blank pane.
19. Motion only where it gives feedback or shows where something went. See [motion.md](references/motion.md).
20. Every interactive element has hover, press, focus-visible and disabled states.

## References

Load the one that matches the layer in hand. Each is short.

- [references/motion.md](references/motion.md): 10 animation techniques with code, and the 12 animation principles applied to UI.
- [references/typography.md](references/typography.md): 10 typography techniques with CSS.
- [references/ux-laws.md](references/ux-laws.md): 8 UX laws, each as a rule you can check.

## Browser support

Some techniques use newer CSS (`text-box-trim`, `interpolate-size`, `text-wrap: pretty`). Check caniuse.com before relying on one, and ship it as progressive enhancement: the page must still read correctly where it is unsupported. Each such item is marked "check support" in its reference.
