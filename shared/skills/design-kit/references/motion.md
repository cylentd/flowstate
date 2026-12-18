# Motion

Motion earns its place by giving feedback or showing where something went. If it does neither, cut it. Durations and the easing curve come from unslop's tokens when unslop is in play: one curve, 120–180 ms for press and hover, 300–500 ms for entrances.

Always wrap non-essential motion in `@media (prefers-reduced-motion: no-preference)`, or swap movement for an opacity fade under `reduce`.

## Ten techniques

1. **Enter from 0.97, not 0.** Popovers and dialogs scale from `0.97` plus opacity. Scaling from 0 looks like a zoom effect, not an object appearing.
   ```css
   .pop { transform: scale(.97); opacity: 0; transition: transform .18s, opacity .18s; }
   .pop[data-open] { transform: none; opacity: 1; }
   ```
2. **Press feedback.** Buttons shrink slightly on press so the tap registers before the result arrives.
   ```css
   button:active { transform: scale(.97); }
   ```
3. **Shake on error.** A short horizontal shake on a rejected input says "no" without a modal. 3 swings, about 300 ms, under 8 px.
4. **Directional slides.** Content moves the way the user navigated: next slides in from the right, back from the left. A tab to the right of the current one enters from the right.
5. **Smooth `height: auto`.** Animate open/close without measuring in JS. Check support (Chromium only as of 2026-11); elsewhere it snaps, which is fine.
   ```css
   :root { interpolate-size: allow-keywords; }
   details::details-content { height: 0; overflow: clip; transition: height .3s, content-visibility .3s allow-discrete; }
   details[open]::details-content { height: auto; }
   ```
   Fallback with wide support: a grid row from `0fr` to `1fr`.
6. **Transform, not `left`.** Animate `transform` and `opacity` only. `left`, `top`, `width` and `margin` force layout on every frame and stutter.
7. **Instant theme switch.** Turn transitions off while the theme flips, or every element fades at its own speed.
   ```js
   root.classList.add('no-transitions');   /* .no-transitions * { transition: none !important } */
   root.dataset.theme = next;
   requestAnimationFrame(() => root.classList.remove('no-transitions'));
   ```
8. **Tooltip skip delay.** The first tooltip waits (~500 ms). Once one is open, moving to a neighbour shows it instantly, until the pointer has been away ~300 ms.
9. **Velocity springs.** On release of a drag or swipe, hand the release velocity to a spring so the element keeps its momentum instead of restarting from rest. Most spring libraries take an initial `velocity`.
10. **Rubber banding.** Past an edge, resistance grows the further you pull, then springs back on release.
    ```js
    const over = Math.max(0, pull - 12);        // 12 px of free travel
    offset = 64 * (over / (over + 150));        // approaches 64 px, never passes it
    // on release, spring offset back to 0
    ```

## The 12 animation principles, for UI

The classic Disney principles, as rules for interface motion.

| Principle | In UI |
| --- | --- |
| Squash and stretch | A pressed button compresses; a dropped item settles. Keep it subtle (≤3%). |
| Anticipation | A tiny wind-up before a big move, like a card lifting before it flies off. |
| Staging | Animate one thing at a time so the eye knows where to look. |
| Pose to pose | Define start and end states; let the browser tween. Avoid hand-made keyframe soup. |
| Follow through | Parts settle at slightly different times (a sheet's content lags its frame by ~40 ms). |
| Slow in, slow out | Ease out for entering, ease in for leaving. Never `linear` for movement. |
| Arcs | Things that travel far curve slightly rather than sliding on a ruler line. |
| Secondary action | A small supporting motion, like an icon tick after the button press. Never competes with the main one. |
| Timing | Snappy: most UI motion is 150–300 ms. Slow motion feels like lag. |
| Exaggeration | Feedback can be a little bigger than life so it reads at a glance, like the error shake. |
| Solid drawing | Keep depth consistent: one light source, shadows that agree, 3D tilt that respects perspective. |
| Appeal | The sum of the above. If a motion is not pleasant on the tenth view, cut it. |
