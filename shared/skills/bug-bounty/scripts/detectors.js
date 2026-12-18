// Generic UI detectors. One function expression, run with page.evaluate(source, options).
// They know no control by name: they hit-test what the page shows, the way a finger would.
//   options: {minOverlapPx, maxSamples, scrimShare, nameMax, moveZoneName, moveSpreadPx, rule?, controls?,
//             move?: {selector?, at?: [x, y] viewport fractions, surface?}}
// Returns [{rule, controls: [a, b], measured, boxes: [{rect: [l, t, r, b], label}]}].
(options) => {
  const INTERACTIVE = 'button, a[href], summary, [role="button"], input:not([type="hidden"]), select, textarea';
  // Where a drawn move zone is sampled, as fractions of its box: the centre, then the four quarter points.
  const FALLBACK_POINTS = [[0.5, 0.5], [0.25, 0.25], [0.75, 0.25], [0.25, 0.75], [0.75, 0.75]];
  const view = {w: innerWidth, h: innerHeight};

  const shows = (el) => el.isConnected && el.checkVisibility() && el.getBoundingClientRect().width > 0
    && el.getBoundingClientRect().height > 0;

  const nameOf = (el) => {
    const text = (el.innerText || '').trim();
    const short = text && text.length <= options.nameMax && !text.includes('\n') ? text : '';
    return el.id || el.getAttribute('data-testid') || el.getAttribute('aria-label') || short
      || el.classList[0] || el.tagName.toLowerCase();
  };

  const rectOf = (el) => {
    const r = el.getBoundingClientRect();
    return [r.left, r.top, r.right, r.bottom].map(Math.round);
  };

  const inside = (point, r) => point[0] >= r.left && point[0] <= r.right && point[1] >= r.top && point[1] <= r.bottom;

  // The outermost thing that covers `el` at `hit`: climb while the parent still does not hold `el` and is no page root.
  const coverOf = (hit, el) => {
    let cover = hit;
    while (cover.parentElement && cover.parentElement !== document.body && cover.parentElement !== document.documentElement
           && !cover.parentElement.contains(el)) cover = cover.parentElement;
    return cover;
  };

  const isScrim = (cover) => {
    const r = cover.getBoundingClientRect();
    return (r.width * r.height) / (view.w * view.h) >= options.scrimShare;
  };

  const ownsPoint = (el, hit) => el.contains(hit) || hit.contains(el)
    || (el.labels && [...el.labels].some((label) => label.contains(hit)));

  // Sample the visible part of `el` on a grid; each sample says who is on top there.
  const coveredBy = (el) => {
    const r = el.getBoundingClientRect();
    const box = {left: Math.max(r.left, 0), top: Math.max(r.top, 0), right: Math.min(r.right, view.w), bottom: Math.min(r.bottom, view.h)};
    const step = Math.max(options.minOverlapPx / 2, Math.ceil(Math.sqrt(((box.right - box.left) * (box.bottom - box.top)) / options.maxSamples)));
    const hits = new Map();
    for (let y = box.top + step / 2; y < box.bottom; y += step) {
      for (let x = box.left + step / 2; x < box.right; x += step) {
        const hit = document.elementFromPoint(x, y);
        if (!hit || ownsPoint(el, hit) || !inside([x, y], hit.getBoundingClientRect())) continue;  // a backdrop is not a card
        const cover = coverOf(hit, el);
        if (isScrim(cover)) continue;
        const seen = hits.get(cover) || {points: 0, left: x, top: y, right: x, bottom: y};
        hits.set(cover, {points: seen.points + 1, left: Math.min(seen.left, x), top: Math.min(seen.top, y),
                         right: Math.max(seen.right, x), bottom: Math.max(seen.bottom, y)});
      }
    }
    return [...hits].map(([cover, seen]) => ({cover, width: seen.right - seen.left + step, height: seen.bottom - seen.top + step}));
  };

  const partialCovers = () => {
    const found = [];
    for (const el of document.querySelectorAll(INTERACTIVE)) {
      if (!shows(el)) continue;
      for (const hit of coveredBy(el)) {
        if (hit.width < options.minOverlapPx || hit.height < options.minOverlapPx) continue;
        const r = el.getBoundingClientRect(), c = hit.cover.getBoundingClientRect();
        const shared = [Math.min(r.right, c.right) - Math.max(r.left, c.left), Math.min(r.bottom, c.bottom) - Math.max(r.top, c.top)];
        found.push({
          rule: 'partial-cover', controls: [nameOf(el), nameOf(hit.cover)],
          measured: {coveredPx: `${Math.round(shared[0])}x${Math.round(shared[1])}`,
                     control: rectOf(el), cover: rectOf(hit.cover)},
          boxes: [{rect: rectOf(el), label: nameOf(el)}, {rect: rectOf(hit.cover), label: nameOf(hit.cover)}],
        });
      }
    }
    return found;
  };

  // The move zone must hand its own touches to the zone or the surface behind it, never to another control.
  // Where a thumb starts the move gesture: a drawn zone (its rect) or, for a pad drawn nowhere, `at` as viewport fractions.
  const moveZone = (move) => {
    if (move.at) {
      const [x, y] = [move.at[0] * view.w, move.at[1] * view.h], s = options.moveSpreadPx;
      return {name: options.moveZoneName, rect: [x - s, y - s, x + s, y + s].map(Math.round), holds: () => false,
              points: [[x, y], [x - s, y - s], [x + s, y - s], [x - s, y + s], [x + s, y + s]]};
    }
    const zone = move.selector && document.querySelector(move.selector);
    if (!zone || !shows(zone)) return null;
    const r = zone.getBoundingClientRect();
    return {name: nameOf(zone), rect: rectOf(zone), holds: (hit) => zone.contains(hit),
            points: FALLBACK_POINTS.map(([u, v]) => [r.left + r.width * u, r.top + r.height * v])};
  };

  const interceptedInput = () => {
    const zone = options.move && moveZone(options.move);
    if (!zone) return [];
    const surface = options.move.surface && document.querySelector(options.move.surface);
    for (const [x, y] of zone.points) {
      const hit = document.elementFromPoint(x, y);
      if (!hit || zone.holds(hit) || (surface && surface.contains(hit))) continue;
      const taker = hit.closest(INTERACTIVE) || hit;
      return [{
        rule: 'input-intercepted', controls: [zone.name, nameOf(taker)],
        measured: {point: [Math.round(x), Math.round(y)], hit: hit.tagName.toLowerCase(), zone: zone.rect, taker: rectOf(taker)},
        boxes: [{rect: zone.rect, label: zone.name}, {rect: rectOf(taker), label: nameOf(taker)}],
      }];
    }
    return [];
  };

  const all = [...partialCovers(), ...interceptedInput()];
  const same = (a, b) => a.length === b.length && a.every((value, index) => value === b[index]);
  return all.filter((item) => (!options.rule || item.rule === options.rule)
    && (!options.controls || same(item.controls, options.controls)));
}
