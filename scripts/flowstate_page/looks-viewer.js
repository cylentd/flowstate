// Looks viewer: a card's captures as a 2-column grid of whole images, and one capture full screen.
// Desktop captures hide behind one toggle, remembered for every card. The full-screen view owns its own state.
(function () {
  "use strict";

  const SWIPE_PX = 40;           // horizontal travel that counts as a swipe
  const PAN_KEY_PX = 48;         // one arrow press covers roughly one touch target
  const ZOOM_STEP = 1.5;        // a visible step from fit without jumping to the limit
  const MAX_ZOOM = 5;           // maximum magnification relative to fit
  const PAIR_COLS = 3;           // labelled captures per row: now, a, b side by side still fit a phone
  const DESKTOP_KEY = "looks.showDesktop";
  const $ = (id) => document.getElementById(id);
  const { el } = window.Looks;
  let view = null;               // {caps, n, tapped, back} while open; back(k) finds grid button k to refocus
  const contacts = new Map();
  let pinch = null, suppressClick = false;
  const fit = () => ({ scale: 1, x: 0, y: 0 });

  // The capture's label ("Oak close round 4 vs round 5"), else its file name.
  function label(c) { return String(c.label || c.name || ""); }
  function isDesktop(c) { return c.viewport === "desktop"; }
  function showDesktop() { return localStorage.getItem(DESKTOP_KEY) === "1"; }
  function counter(n, total) { return total > 1 ? `${n + 1} of ${total}` : ""; }

  // The captures the grid shows: phone and landscape, plus desktop when the toggle is on or nothing else exists.
  function visible(caps) {
    const others = caps.filter((c) => !isDesktop(c));
    return showDesktop() || !others.length ? caps : others;
  }

  // One grid cell: the whole image, then its label on two lines. data-n is the index in `caps`, stable across toggles.
  function cell(c, n, open) {
    return el("li", { class: "shot-cell" },
      el("button", { class: "shot", type: "button", "data-n": String(n), "aria-label": `Open ${label(c)} full size`, onclick: open },
        el("span", { class: "shot-frame" }, el("img", { src: c.url, alt: "", loading: "lazy" })),
        el("span", { class: "shot-cap", "aria-hidden": "true" }, label(c))));
  }

  // The grid, and "Show desktop (n)" / "Hide desktop" when the card has both kinds; `redraw()` re-renders the card.
  function shots(caps, redraw) {
    const shown = visible(caps);
    const desktop = caps.filter(isDesktop).length;
    const box = el("div", { class: "shots" });
    // Search the live card, not `box`: the 60 s refresh may re-render the card while the viewer is open.
    const back = (k) => $("focus").querySelector(`.shot-grid .shot[data-n="${caps.indexOf(shown[k])}"]`);
    box.append(el("ul", { class: "shot-grid" }, shown.map((c, k) => cell(c, caps.indexOf(c), () => open(shown, k, back)))));
    if (desktop && desktop < caps.length) {
      box.append(el("button", { class: "desktop-toggle", type: "button", onclick: () => toggle(redraw) },
        showDesktop() ? "Hide desktop" : `Show desktop (${desktop})`));
    }
    return box;
  }
  // Labelled captures (now, a, b) in one row, side by side, the label under each; at most PAIR_COLS to a row.
  function pair(caps) {
    const back = (k) => $("focus").querySelector(`.pair-grid .shot[data-n="${k}"]`);
    return el("div", { class: "pair" }, el("ul", { class: "pair-grid", style: `--pair-cols: ${Math.min(caps.length, PAIR_COLS)}` },
      caps.map((c, k) => cell(c, k, () => open(caps, k, back)))));
  }
  function toggle(redraw) {
    localStorage.setItem(DESKTOP_KEY, showDesktop() ? "0" : "1");
    redraw();
    const t = document.querySelector(".desktop-toggle");
    if (t) t.focus({ preventScroll: true });
  }

  function open(caps, n, back) {
    view = { caps, n, tapped: n, back };
    $("viewer").hidden = false; document.body.classList.add("viewing");
    show();
    $("viewer-close").focus({ preventScroll: true });
  }
  function show() {
    const c = view.caps[view.n];
    const k = counter(view.n, view.caps.length);
    $("viewer-img").src = c.url; $("viewer-img").alt = label(c);
    $("viewer-cap").replaceChildren(el("span", { class: "cap-label" }, label(c)), k ? el("span", { class: "cap-n" }, k) : "");
    $("viewer-prev").hidden = $("viewer-next").hidden = view.caps.length < 2;
    resetGesture();
    view.transform = fit();
    fitImage();
  }
  function move(d) {
    if (!view) return;
    view.n = (view.n + d + view.caps.length) % view.caps.length;
    show();
  }
  // Focus returns to the tapped image's grid button, found again in case the card re-rendered meanwhile.
  function close() {
    if (!view) return;
    const btn = view.back(view.tapped);
    resetGesture();
    view = null; $("viewer").hidden = true; document.body.classList.remove("viewing");
    if (btn) btn.focus({ preventScroll: true });
  }
  // Close and forget the captions, which are item text.
  function clear() {
    close();
    $("viewer-img").removeAttribute("src"); $("viewer-img").alt = "";
    $("viewer-cap").replaceChildren();
  }
  function fitImage() {
    const stage = $("viewer-stage"), img = $("viewer-img");
    const ratio = img.naturalWidth && Math.min(stage.clientWidth / img.naturalWidth, stage.clientHeight / img.naturalHeight);
    img.style.width = `${img.naturalWidth * ratio}px`;
    img.style.height = `${img.naturalHeight * ratio}px`;
    setTransform(view.transform);
  }
  function setTransform({ scale, x, y }) {
    const stage = $("viewer-stage"), img = $("viewer-img");
    const maxX = Math.max(0, (parseFloat(img.style.width) * scale - stage.clientWidth) / 2);
    const maxY = Math.max(0, (parseFloat(img.style.height) * scale - stage.clientHeight) / 2);
    x = Math.max(-maxX, Math.min(maxX, x));
    y = Math.max(-maxY, Math.min(maxY, y));
    view.transform = { scale, x, y };
    img.style.transform = scale === 1 ? "" : `translate(${x}px, ${y}px) scale(${scale})`;
    $("viewer-zoom-out").setAttribute("aria-disabled", scale === 1);
    $("viewer-reset").setAttribute("aria-disabled", scale === 1);
    $("viewer-zoom-in").setAttribute("aria-disabled", scale === MAX_ZOOM);
  }
  function zoom(from, ratio, start = { x: 0, y: 0 }, end = start) {
    const scale = Math.max(1, Math.min(MAX_ZOOM, from.scale * ratio));
    if (scale === 1) return setTransform(fit());
    const factor = scale / from.scale;
    setTransform({ scale, x: end.x - (start.x - from.x) * factor, y: end.y - (start.y - from.y) * factor });
  }
  function pan(dx, dy) {
    const { scale, x, y } = view.transform;
    setTransform({ scale, x: x + dx, y: y + dy });
  }
  function arrow(key) {
    if (view.transform.scale > 1) {
      const offsets = {
        ArrowRight: [-PAN_KEY_PX, 0], ArrowLeft: [PAN_KEY_PX, 0],
        ArrowDown: [0, -PAN_KEY_PX], ArrowUp: [0, PAN_KEY_PX],
      };
      pan(...offsets[key]);
    } else if (key === "ArrowRight" || key === "ArrowLeft") move(key === "ArrowRight" ? 1 : -1);
  }
  // Keep modal keyboard commands separate from the underlying card's shortcuts.
  function key(e) {
    if (!view) return false;
    if (e.ctrlKey || e.metaKey || e.altKey) return true;
    if (e.key === "Escape") close();
    else if (["ArrowRight", "ArrowLeft", "ArrowDown", "ArrowUp"].includes(e.key)) arrow(e.key);
    else if (e.key === "+" || e.key === "=") zoom(view.transform, ZOOM_STEP);
    else if (e.key === "-") zoom(view.transform, 1 / ZOOM_STEP);
    else if (e.key === "0") setTransform(fit());
    else if (e.key === "Tab") {
      const buttons = [...$("viewer").querySelectorAll("button:not([hidden])")];
      const index = buttons.indexOf(document.activeElement);
      buttons[(index + (e.shiftKey ? -1 : 1) + buttons.length) % buttons.length].focus();
    } else return true;
    e.preventDefault();
    return true;
  }
  function resetGesture() {
    contacts.clear();
    pinch = null;
  }
  function position(e) { return { x: e.clientX, y: e.clientY }; }
  function measurePinch() {
    const [a, b] = contacts.values();
    const stage = $("viewer-stage").getBoundingClientRect();
    return {
      center: { x: (a.x + b.x - stage.left - stage.right) / 2, y: (a.y + b.y - stage.top - stage.bottom) / 2 },
      distance: Math.hypot(a.x - b.x, a.y - b.y),
    };
  }
  function pointerDown(e) {
    if (e.button !== 0 || contacts.size >= 2 || e.target.closest("button")) return;
    const point = position(e);
    contacts.set(e.pointerId, { ...point, start: point, swipe: !contacts.size && view.transform.scale === 1 });
    const surface = e.target.closest(".viewer-stage") || e.target;
    surface.setPointerCapture(e.pointerId);
    if (contacts.size === 2) {
      for (const contact of contacts.values()) contact.swipe = false;
      pinch = { ...measurePinch(), transform: view.transform };
      suppressClick = true;
    }
  }
  function pointerMove(e) {
    const contact = contacts.get(e.pointerId);
    if (!contact) return;
    const { x, y } = position(e);
    const dx = x - contact.x, dy = y - contact.y;
    Object.assign(contact, { x, y });
    if (pinch) {
      const current = measurePinch();
      if (pinch.distance) zoom(pinch.transform, current.distance / pinch.distance, pinch.center, current.center);
    } else if (view.transform.scale > 1) {
      if (dx || dy) suppressClick = true;
      pan(dx, dy);
    }
  }
  function pointerEnd(e) {
    const contact = contacts.get(e.pointerId);
    if (!contact) return;
    contacts.delete(e.pointerId);
    pinch = null;
    if (e.type !== "pointerup") return;
    const dx = e.clientX - contact.start.x, dy = e.clientY - contact.start.y;
    if (Math.hypot(dx, dy) > SWIPE_PX) suppressClick = true;
    if (contact.swipe && Math.abs(dx) > Math.max(SWIPE_PX, Math.abs(dy))) move(dx < 0 ? 1 : -1);
  }
  function wire() {
    const v = $("viewer");
    $("viewer-close").onclick = close;
    $("viewer-prev").onclick = () => move(-1);
    $("viewer-next").onclick = () => move(1);
    $("viewer-zoom-in").onclick = () => zoom(view.transform, ZOOM_STEP);
    $("viewer-zoom-out").onclick = () => zoom(view.transform, 1 / ZOOM_STEP);
    $("viewer-reset").onclick = () => setTransform(fit());
    v.addEventListener("click", (e) => {
      if (suppressClick && e.detail) return;
      if (e.target === v || e.target.classList.contains("viewer-frame")) close();
    });
    v.addEventListener("pointerdown", () => { if (!contacts.size) suppressClick = false; }, true);
    v.addEventListener("pointerdown", pointerDown);
    v.addEventListener("pointermove", pointerMove);
    v.addEventListener("pointerup", pointerEnd);
    v.addEventListener("pointercancel", pointerEnd);
    v.addEventListener("lostpointercapture", pointerEnd);
    $("viewer-img").addEventListener("load", () => { if (view) fitImage(); });
    window.addEventListener("resize", () => { if (view) fitImage(); });
  }

  window.LooksViewer = { shots, pair, open, key, wire, clear, isOpen: () => view != null };
})();
