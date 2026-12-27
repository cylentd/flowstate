// Looks: answer every waiting decision, one at a time.
(function () {
  "use strict";

  const PARAMS = new URLSearchParams(location.search);
  const MOCK = PARAMS.has("mock");
  // ?mock reads fixture.json; ?mock=<name>.json reads a payload snapshot saved beside the page. Nothing is posted.
  const MOCK_FILE = /^[\w-]+\.json$/.test(PARAMS.get("mock") || "") ? PARAMS.get("mock") : "fixture.json";
  const API = MOCK ? MOCK_FILE : "/__looks/api";
  const ANSWER_URL = "/__looks/answer";
  const REFRESH_MS = 60000;      // brief: refresh every 60 s while visible
  const TOAST_MS = 2600;
  const SKIP_KEY = "looks.skipped";
  const KEYS = "abcdefghi";
  const ALL = "";                // the All tab: no project filter, no hash
  const GAME_COLOURS = 6;        // --game-0 ... --game-5 in looks.css
  const TITLE_LONG = 60;         // coordinator brief: titles over ~60 chars step down a size (never clamped)

  const state = {
    open: [], answered: [], currentId: null,
    skipped: new Set(JSON.parse(sessionStorage.getItem(SKIP_KEY) || "[]")),
    sending: false, otherOpen: false, typing: "", error: "",
    tab: ALL, game: ALL, loaded: false, selection: null,
    lit: null,                  // the Sent row a hash with a sent id outlines
    drafts: window.LooksCart.load(), sendErrors: {}, mockGone: new Map(),
  };
  const $ = (id) => document.getElementById(id);

  const { el, age, linksOf, shortLabel, shortText, parseHash, buildHash, idTag, sentRows, optBody, staleFlag, playUrl, playLink, playBrief,
    pointList } = window.Looks;
  const Cart = window.LooksCart;
  const Viewer = window.LooksViewer;
  const Notices = window.LooksNotices;
  // The Timetable (body data-view) may hold no Questions text, so this view reads and draws only while it shows.
  const onQuestions = () => (document.body.dataset.view || "questions") === "questions";
  function draftOf(i) { return state.drafts[i.id] || null; }
  function saveSkips() { sessionStorage.setItem(SKIP_KEY, JSON.stringify([...state.skipped])); }

  // ---------- projects ----------
  function group(i) { return i.project || i.repo; }
  function title(key) { const s = String(key).replace(/-/g, " "); return s.charAt(0).toUpperCase() + s.slice(1); }
  // A game is one conductor's part of a project; its slot picks its colour (slot mod GAME_COLOURS).
  function gameOf(i) { return i.game && i.game.key ? i.game : { key: i.repo, name: i.repo, slot: 0 }; }
  function gameVar(g) { return `--game: var(--game-${(Number(g.slot) || 0) % GAME_COLOURS})`; }
  function inProject(i) { return state.tab === ALL || group(i) === state.tab; }
  function inTab(i) { return inProject(i) && (state.game === ALL || gameOf(i).key === state.game); }
  function projects() {
    const counts = new Map();
    state.open.forEach((i) => counts.set(group(i), (counts.get(group(i)) || 0) + 1));
    return [...counts].sort((a, b) => b[1] - a[1] || a[0].localeCompare(b[0]));
  }
  // Games with open items on the current project tab, in slot order: [{key, name, slot, n}].
  function games() {
    if (state.tab === ALL) return [];
    const by = new Map();
    state.open.filter(inProject).forEach((i) => {
      const g = gameOf(i);
      const row = by.get(g.key) || Object.assign({}, g, { n: 0 });
      row.n += 1; by.set(g.key, row);
    });
    return [...by.values()].sort((a, b) => (a.slot - b.slot) || a.name.localeCompare(b.name));
  }
  // The hash follows the view and the card: #project/game/id, #project/id, #id, or the view alone when nothing is open.
  // Replace, never push, so Back leaves the page instead of walking through cards.
  function viewHash(id) { return buildHash(state.tab, state.tab === ALL ? ALL : state.game, id); }
  function writeHash() {
    if (state.selection) return;
    const url = location.pathname + location.search + viewHash(current() ? state.currentId : null);
    if (url !== location.pathname + location.search + location.hash) history.replaceState(null, "", url);
  }
  // A tab with nothing open: a stale link falls back to All; a project just emptied moves on.
  // A game with nothing open (or a one-game project) falls back to the project's All games.
  function fixTab(moveOn) {
    const list = projects();
    if (state.tab !== ALL && !list.some(([k]) => k === state.tab)) state.tab = moveOn && list.length ? list[0][0] : ALL;
    const gs = games();
    if (state.game !== ALL && (gs.length < 2 || !gs.some((g) => g.key === state.game))) state.game = ALL;
  }
  function setView(tab, game) {
    if (!state.selection && tab === state.tab && game === state.game) {
      if (state.lit != null) { state.lit = null; render(); }
      return;
    }
    state.selection = null;
    state.tab = tab; state.game = game; state.otherOpen = false; state.typing = ""; state.error = "";
    state.lit = null;
    fixTab(false);
    state.currentId = (ordered()[0] || {}).id ?? null;
    render();
  }
  function setTab(key) { setView(key, ALL); }
  function stepTab(d) {
    const keys = [ALL].concat(projects().map(([k]) => k));
    const n = keys.indexOf(state.tab) + d;
    if (n >= 0 && n < keys.length) setTab(keys[n]);
  }

  function ordered() {
    const open = state.open.filter(inTab);
    const fresh = open.filter((i) => !state.skipped.has(i.id));
    const later = open.filter((i) => state.skipped.has(i.id));
    return fresh.concat(later);
  }
  function current() { return state.selection ? null : state.open.find((i) => i.id === state.currentId) || null; }
  function typedText() { const t = document.querySelector(".other textarea"); return t ? t.value : ""; }

  // ---------- render ----------
  function tabButton(key, label, n) {
    const on = key === state.tab;
    return el("button", { class: "tab", type: "button", "aria-current": on ? "true" : false, onclick: () => setTab(key) },
    el("span", {}, label), n != null ? el("span", { class: "tab-n" }, String(n)) : null);
  }

  function gameDot(g) { return el("span", { class: "g-dot", style: gameVar(g), "aria-hidden": "true" }); }
  function gameChip(g) {
    const key = g ? g.key : ALL;
    const on = key === state.game;
    return el("button", { class: "chip", type: "button", "aria-current": on ? "true" : false, onclick: () => setView(state.tab, key) },
      g ? gameDot(g) : null, el("span", {}, g ? g.name : "All games"), g ? el("span", { class: "tab-n" }, String(g.n)) : null);
  }

  function renderTabs() {
    const list = projects();
    const box = $("tabs");
    box.hidden = !list.length;
    box.replaceChildren(tabButton(ALL, "All", null), ...list.map(([k, n]) => tabButton(k, title(k), n)));
    showCurrent(box);
    const gs = games();
    const row = $("games");
    row.hidden = gs.length < 2;
    row.replaceChildren(...(row.hidden ? [] : [gameChip(null)].concat(gs.map(gameChip))));
    showCurrent(row);
  }

  function showCurrent(box) {
    const on = box.querySelector('[aria-current="true"]');
    if (!on || box.hidden) return;
    // Scroll only the tab row sideways; scrollIntoView would also jump the page.
    const left = on.offsetLeft, right = left + on.offsetWidth;
    if (left < box.scrollLeft) box.scrollLeft = left;
    else if (right > box.scrollLeft + box.clientWidth) box.scrollLeft = right - box.clientWidth;
  }

  function renderTop() {
    renderTabs();
    const open = state.open.filter(inTab);
    const left = open.filter((i) => !draftOf(i)).length;    // counts items still without a draft
    const total = open.length + state.answered.filter(inTab).length;
    const line = left ? [el("b", {}, `${left} of ${total}`), " left"]
      : open.length ? [`All ${total} answered or drafted`] : [`All ${total} answered today`];
    const skipped = ordered().filter((i) => state.skipped.has(i.id));   // skipped sort last, so [0] is the first
    if (skipped.length) line.push(" · ", el("button", { class: "skips", type: "button", onclick: () => go(skipped[0].id) },
      `${skipped.length} skipped`));
    $("count").replaceChildren(...line);
    $("bar-done").style.width = total ? `${((total - left) / total) * 100}%` : "0";
    renderCart();
    Notices.render($("notices"), state.answered);
  }

  // The send bar: fixed to the bottom while any draft exists. The page pads by its measured height.
  function renderCart() {
    const n = Object.keys(state.drafts).length;
    const bar = $("cart");
    bar.hidden = !n;
    document.body.classList.toggle("has-cart", !!n);
    if (!n) { document.body.style.removeProperty("--cart-h"); return; }
    $("cart-text").textContent = Cart.readyLine(state.drafts, Date.now());
    const btn = $("cart-send");
    btn.disabled = state.sending;
    btn.textContent = state.sending ? "Sending…" : "Send";
    document.body.style.setProperty("--cart-h", `${bar.offsetHeight}px`);
  }

  function renderQueue() {
    const list = ordered();
    $("queue-box").hidden = list.length < 2;
    $("queue-title").textContent = `All waiting (${list.length})`;
    const sameAge = new Set(list.map((i) => age(i.age_hours))).size < 2;   // one shared age says nothing
    $("queue").replaceChildren(...list.map((i) => el("li", {
      class: (i.id === state.currentId ? "now " : "") + (state.skipped.has(i.id) ? "skipped" : ""),
    }, el("button", { type: "button", onclick: () => go(i.id), "aria-current": i.id === state.currentId ? "true" : false },
      el("span", { class: "q-mark" }, gameDot(gameOf(i)),
        draftOf(i) ? el("span", { class: "q-check", role: "img", "aria-label": "drafted" }) : null),
      el("span", { class: "q-title" }, i.title),
      el("span", { class: "q-meta" }, idTag(i.id), [""].concat([gameOf(i).name], i.goal ? [i.goal] : [],
        sameAge ? [] : [age(i.age_hours)], state.skipped.has(i.id) ? ["skipped"] : []).join(" · "),
        i.stale ? [" · ", staleFlag(i)] : null)))));
  }

  // Sent today, below All waiting: folded, filtered like the queue. The done screen shows its own list instead.
  function renderSent() {
    const list = current() ? state.answered.filter(inTab) : [];
    const box = $("sent-box");
    box.hidden = !list.length;
    $("sent-title").textContent = `Sent today (${list.length})`;
    $("sent").replaceChildren(...sentRows(list, (i) => gameDot(gameOf(i)), { lit: state.lit }));
    $("queue-wrap").hidden = box.hidden && $("queue-box").hidden;
  }

  // Labelled captures (now, a, b) side by side first, then every other capture in a grid; a tap opens one full screen.
  function renderShots(item) {
    const caps = item.captures || [];
    const paired = caps.filter((c) => c.labelled), rest = caps.filter((c) => !c.labelled);
    return [paired.length ? Viewer.pair(paired) : null, rest.length ? Viewer.shots(rest, renderCard) : null];
  }

  function sharedBriefs(options) {
    if (!options) return null;
    const unique = new Map();
    const identities = new Set();
    for (const option of options) {
      const b = option.brief;
      if (!b) continue;
      identities.add(JSON.stringify([b.environment, b.build]));
      const key = JSON.stringify(b, [...Object.keys(b).sort(), "action", "expect"]);
      if (!unique.has(key)) unique.set(key, { ...option, text: [] });
      unique.get(key).text.push(option.text);
    }
    if (identities.size > 1) {
      return el("strong", { class: "play-brief" }, "Conflicting playtest details. Confirm the build before testing.");
    }
    return [...unique.values()].map(o => playBrief({ ...o, text: o.text.join(" / ") }, unique.size > 1));
  }

  function previewLinks(links, options) {
    const groups = new Map();
    for (const option of options) {
      const url = playUrl(option);
      if (!url) continue;
      if (!groups.has(url)) groups.set(url, []);
      groups.get(url).push(option);
    }
    const shared = new Map([...groups].filter(([, choices]) => groups.size === 1 || choices.length > 1));
    const missing = new Set(shared.keys());
    const cardLinks = links.filter(link => !groups.has(link.url) || missing.delete(link.url));
    for (const url of missing) cardLinks.push({ url, raw: url });
    return { cardLinks, shared };
  }

  function renderLinks(links, shared) {
    if (!links.length) return null;
    return el("div", { class: "links" }, links.map((l) => el("span", { class: "link" },
      el("a", { class: "go", href: l.url, target: "_blank", rel: "noopener" }, `Open ${l.label || shortLabel(l.raw, [])}`),
      l.local_only ? el("span", { class: "pc" }, "PC only") : null,
      sharedBriefs(shared.get(l.url)))));
  }

  function renderOptions(item, links, shared) {
    const box = el("div", { class: "answers" });
    const opts = item.options || [];
    const chosen = (draftOf(item) || {}).text;
    const fixed = opts.length ? opts.map(optText) : ["Approve"];
    const optBtn = (text, ...kids) => el("button", { class: "opt", type: "button", "aria-pressed": chosen === text ? "true" : "false",
      onclick: () => pick(item, text) }, ...kids);
    if (opts.length) {
      box.append(el("ul", { class: "answer-list" }, opts.map((o) => el("li", {},
        el("div", { class: "answer-choice" }, optBtn(optText(o), el("kbd", {}, o.key), optBody(o, links)), shared.has(playUrl(o)) ? null : [playLink(o), playBrief(o)])))));
    } else box.append(optBtn("Approve", el("span", {}, "Approve")));
    const own = chosen != null && !fixed.includes(chosen) ? chosen : null;   // a typed answer, shown in the box
    if (!state.otherOpen) {
      box.append(el("button", { class: "field" + (own ? " filled" : ""), type: "button", "aria-pressed": own ? "true" : false,
        onclick: () => openOther(own) }, own || (opts.length ? "Something else…" : "Not yet, change…")));
    } else box.append(renderOther(item, opts.length ? "What instead?" : "What should change?"));
    return box;
  }
  function optText(o) { return `${o.key}: ${o.text}`; }

  function renderOther(item, label) {
    const ta = el("textarea", { "aria-label": label, placeholder: label, rows: "3" });
    ta.value = state.typing || "";
    ta.addEventListener("input", () => { state.typing = ta.value; });
    return el("div", { class: "other" }, ta, el("div", { class: "other-row" },
      el("button", { class: "opt quiet", type: "button", onclick: () => { state.otherOpen = false; state.typing = ""; renderCard(); } }, "Cancel"),
      el("button", { class: "opt", type: "button", onclick: () => submitOther(item, ta) }, "Save answer")));
  }

  // "Draft, not sent" and a quiet Clear, or the error from the last Send.
  function renderDraftLine(item) {
    const err = state.sendErrors[item.id];
    if (!draftOf(item)) return null;
    return el("p", { class: "draft-line" + (err ? " bad" : ""), role: err ? "alert" : false },
      el("span", {}, err || "Draft, not sent"),
      el("button", { class: "clear", type: "button", onclick: () => clearDraft(item) }, "Clear"));
  }

  function renderSteps(list, pos) {
    return el("nav", { class: "steps", "aria-label": "Move between decisions" },
      el("button", { class: "step", type: "button", disabled: pos <= 0, onclick: () => step(-1) }, "‹ Back"),
      el("span", { class: "hint" }, "Keys: a b c to pick, j k to move, s to skip, [ ] project, Ctrl+Enter to send"),
      el("button", { class: "step", type: "button", onclick: skip }, list.length > 1 ? "Skip for now ›" : "Skip"));
  }

  function renderCard() {
    if (!onQuestions()) return;   // a late image or click must not redraw a blanked view
    const focus = $("focus");
    const item = current();
    if (!item) return renderDone();
    const list = ordered();
    const pos = list.indexOf(item);
    const g = gameOf(item);
    const links = linksOf(item);
    const { cardLinks, shared } = previewLinks(links, item.options || []);
    const long = String(item.title || "").length > TITLE_LONG;
    const q = String(item.question_text ?? item.question ?? "").trim();
    const ask = q && q !== String(item.title || "").trim();
    focus.replaceChildren(el("article", { class: "card", "data-id": item.id, style: gameVar(g) },
      el("p", { class: "meta" },
        state.tab === ALL && group(item) !== g.key ? el("span", { class: "project" }, title(group(item))) : null,
        el("span", { class: "game" }, gameDot(g), g.name),
        el("span", {}, item.age_hours < 1 ? "asked just now" : `asked ${age(item.age_hours)} ago`),
        item.stale ? staleFlag(item) : null,
        item.goal ? el("span", { class: "goal" }, item.goal) : null,
        el("a", { class: "q-id", href: viewHash(item.id), "aria-label": `Link to item ${item.id}` }, `#${item.id}`)),
      el("h1", { class: long ? "long" : false }, shortText(item.title, links)),
      ask ? el("p", { class: "question" }, shortText(q, links)) : null,
      renderLinks(cardLinks, shared),   // above the choices: Owner plays the build before he picks (2026-11-21)
      item.lead_points?.length ? pointList(item.lead_points, links, "lead") : null,
      renderShots(item),
      item.approve_hint ? el("p", { class: "approve-hint" }, item.approve_hint) : null,
      renderOptions(item, links, shared),
      Notices.lines(item),
      renderDraftLine(item),
      state.error ? el("p", { class: "error", role: "alert" }, state.error) : null,
      renderSteps(list, pos)));
    if (state.otherOpen) { const t = focus.querySelector("textarea"); if (t && document.activeElement !== t) t.focus(); }
    if (state.error) focus.querySelector(".error").scrollIntoView({ block: "nearest" });
  }

  function renderDone() {
    const said = state.answered;
    $("focus").replaceChildren(el("div", { class: "done" },
      el("h1", {}, "Nothing is waiting on you."),
      el("p", {}, "This page checks again every minute."),
      said.length ? el("section", { class: "said" },
        el("h2", {}, "Sent today"),
        el("ul", { class: "queue-list sent-list" }, sentRows(said, (i) => gameDot(gameOf(i)),
          { lit: state.lit, named: (i) => gameOf(i).name }))) : null));
  }

  // Opening a skipped card clears its skip, whatever opened it; a card never reads "skipped".
  function render() {
    if (!onQuestions()) return;
    const c = current();
    if (c && state.skipped.delete(c.id)) saveSkips();
    writeHash(); paint();
  }
  // Draw without touching the hash, which a Back or Forward has just set.
  function paint() {
    renderTop();
    if (state.selection) {
      $("queue-wrap").hidden = true;
      $("focus").replaceChildren(el("div", { class: "done" }, el("p", {}, state.selection.message)));
      return;
    }
    renderQueue(); renderSent(); renderCard();
  }

  // Leaving Questions empties everything drawn from its feed; drafts and typed text stay in state.
  function blank() {
    Viewer.clear();
    ["notices", "tabs", "games", "count", "focus", "queue-title", "queue", "sent-title", "sent"].forEach((id) => $(id).replaceChildren());
    ["notices", "tabs", "games", "queue-wrap", "cart", "toast"].forEach((id) => { $(id).hidden = true; });
    document.body.classList.remove("has-cart");
  }
  let shown = onQuestions();
  function viewChanged() {
    if (shown === onQuestions()) return;
    shown = !shown;
    if (!shown) return blank();
    if (state.loaded) paint();
    load();
  }

  // ---------- navigation ----------
  function go(id) {
    if (id === state.currentId) return;
    state.currentId = id; state.otherOpen = false; state.typing = ""; state.error = "";
    state.lit = null;
    render();
    toTop();
  }
  function toTop() { window.scrollTo({ top: 0, behavior: matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth" }); }

  function openStatusDecision(href) {
    const route = parseHash(href);
    state.selection = { route, message: `Checking decision #${route.id}…` };
    state.currentId = null;
    history.replaceState(null, "", location.pathname + location.search + href);
    render();
    $("focus").focus();
    load();
  }

  // A hash: its project and game pick the view, its id the card. An open card outside that view moves to its own
  // project; a sent id is outlined in Sent today; an unknown id gets a toast. The view stands either way.
  function openHash(h) {
    const item = h.id == null ? null : state.open.find((i) => i.id === h.id);
    const sent = h.id == null || item ? null : state.answered.find((i) => i.id === h.id);
    state.tab = h.tab || ALL; state.game = h.game || ALL;
    fixTab(false);
    if (item && !inTab(item)) {
      state.tab = group(item); state.game = ALL;
      if (games().length > 1) state.game = gameOf(item).key;
    }
    state.otherOpen = false; state.typing = ""; state.error = "";
    if (item) state.currentId = item.id;
    else if (!(current() && inTab(current()))) state.currentId = (ordered()[0] || {}).id ?? null;
    state.lit = sent ? sent.id : null;
    render();
    if (h.id != null && !item && !sent) return toast(`#${h.id} is no longer waiting`);
    if (!sent) return toTop();
    $("sent-box").open = true;
    const row = document.querySelector(`.sent-row[data-id="${sent.id}"]`);
    if (row) row.scrollIntoView({ block: "center" });
  }
  function step(d) {
    const list = ordered();
    const n = list.findIndex((i) => i.id === state.currentId) + d;
    if (n >= 0 && n < list.length) go(list[n].id);
  }
  function skip() {
    const item = current();
    if (!item) return;
    const list = ordered();
    const next = list[list.indexOf(item) + 1] || list.find((i) => i.id !== item.id);
    state.skipped.add(item.id); saveSkips();
    if (next) go(next.id); else render();
  }
  function openOther(text) { state.otherOpen = true; if (text && !state.typing) state.typing = text; renderCard(); }

  // ---------- answering ----------
  function submitOther(item, ta) {
    const text = ta.value.trim();
    if (!text) { state.error = "Type what you want first."; renderCard(); return; }
    pick(item, text);
  }

  // A pick saves a draft and moves to the next card still without one. Nothing is posted.
  function pick(item, text) {
    if (!Cart.put(state.drafts, item.id, text)) return;
    Cart.save(state.drafts); delete state.sendErrors[item.id];
    const list = ordered();
    const pos = list.indexOf(item);
    const rest = list.slice(pos + 1).concat(list.slice(0, Math.max(pos, 0)));
    const next = rest.find((i) => !draftOf(i));
    state.otherOpen = false; state.typing = ""; state.error = "";
    if (next) go(next.id); else render();
  }

  function clearDraft(item) {
    delete state.drafts[item.id]; delete state.sendErrors[item.id]; Cart.save(state.drafts);
    state.otherOpen = false; state.typing = ""; render();
  }

  function post(answers) {
    if (!MOCK) return Cart.postReal(ANSWER_URL, answers);
    return Cart.mockPost(answers, (id) => (state.open.find((i) => i.id === id) || {}).repo);
  }

  async function sendDrafts() {
    if (state.sending || !Object.keys(state.drafts).length) return;
    state.sending = true; state.sendErrors = {};
    renderCart();
    const out = await Cart.sendAll(state.drafts, post);
    state.sending = false;
    const now = new Date().toISOString();
    out.sent.forEach((a) => moveToSent(a.id, { answer: a.text, answered_at: now }));
    out.elsewhere.forEach((a) => moveToSent(a.id, { elsewhere: true, answer: "", answered_at: now }));
    Object.assign(state.sendErrors, out.failed);
    Cart.save(state.drafts);
    if (!(current() && inTab(current()))) { fixTab(true); state.currentId = (ordered()[0] || {}).id ?? null; }
    render();
    toast(...Cart.sentToast(out, Object.keys(state.drafts).length));
    if (!MOCK) load();   // the server says what arrived
  }

  // Drop the draft and move the item from open to the Sent list.
  function moveToSent(id, extra) {
    const item = state.open.find((i) => i.id === id);
    delete state.drafts[id];
    if (!item) return;
    const done = Object.assign({}, item, { answered_via: "page" }, extra);
    state.open = state.open.filter((i) => i.id !== id);
    state.answered.push(done);
    state.skipped.delete(id); saveSkips();
    if (MOCK) state.mockGone.set(id, done);
  }

  let toastTimer = 0;
  function toast(text, warn) {
    const t = $("toast");
    t.textContent = text; t.className = "toast" + (warn ? " bad" : ""); t.hidden = false;
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => { t.hidden = true; }, TOAST_MS);
  }

  // ---------- data ----------
  let latestLoad = 0;
  async function load() {
    if (!onQuestions()) return;
    const request = ++latestLoad;
    let data;
    try {
      const r = await fetch(API, { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      data = await r.json();
    } catch (e) {
      if (request !== latestLoad || !onQuestions()) return;
      if (state.selection) {
        state.selection.message = `Can't check decision #${state.selection.route.id}. Trying again in a minute.`;
        render();
      } else if (!state.open.length && !state.answered.length) {
        $("count").textContent = "Can't reach the server. Trying again in a minute.";
      }
      return;
    }
    if (request === latestLoad && onQuestions()) merge(data);
  }

  function merge(data) {
    const typing = typedText().trim() !== "" && current();
    state.open = (data.open || []).map(normal);
    state.answered = (data.answered || []).map(normal);
    if (MOCK) {   // the fixture never changes, so keep what this page sent
      state.open = state.open.filter((i) => !state.mockGone.has(i.id));
      state.answered = state.answered.concat([...state.mockGone.values()]);
    }
    const ids = new Set(state.open.map((i) => i.id));
    if (Cart.prune(state.drafts, ids)) Cart.save(state.drafts);   // answered elsewhere or dropped
    state.skipped = new Set([...state.skipped].filter((id) => ids.has(id))); saveSkips();
    if (state.selection) {
      const { route } = state.selection;
      state.loaded = true;
      if (ids.has(route.id)) {
        state.selection = null;
        return openHash(route);
      }
      state.selection.message = `#${route.id} is no longer waiting`;
      return render();
    }
    if (typing && !ids.has(state.currentId)) state.open.push(typing);   // keep the card being typed in
    if (!state.loaded) { state.loaded = true; return openHash(parseHash(location.hash)); }
    fixTab(true);
    if (!typing && !(current() && inTab(current()))) state.currentId = (ordered()[0] || {}).id ?? null;
    if (typing) { writeHash(); renderTop(); renderQueue(); renderSent(); } else render();
  }

  function normal(i) { return Object.assign({}, i, { id: Number(i.id) }); }

  // ---------- keys ----------
  function onKey(e) {
    if (document.body.dataset.view && document.body.dataset.view !== "questions") return;
    if (e.key === "Enter" && (e.ctrlKey || e.metaKey) && !Viewer.isOpen()) {
      e.preventDefault();
      const ta = e.target.tagName === "TEXTAREA" ? e.target : null;
      const item = current();
      if (ta && item && ta.value.trim()) pick(item, ta.value.trim());   // save what is typed, then send it with the rest
      return sendDrafts();
    }
    if (e.ctrlKey || e.metaKey || e.altKey) return;
    if (Viewer.key(e)) return;
    const tag = (e.target.tagName || "").toLowerCase();
    if (tag === "textarea" || tag === "input") { if (e.key === "Escape") e.target.blur(); return; }
    const item = current();
    if (!item) return;
    const k = e.key.toLowerCase();
    if (k === "j") return step(1);
    if (k === "k") return step(-1);
    if (k === "s") return skip();
    if (k === "[") return stepTab(-1);
    if (k === "]") return stepTab(1);
    const opts = item.options || [];
    const n = /^[1-9]$/.test(k) ? Number(k) - 1 : KEYS.indexOf(k);
    const opt = opts.find((o) => o.key === k) || (n >= 0 ? opts[n] : null);
    if (opt) { e.preventDefault(); pick(item, optText(opt)); }
  }

  // ---------- boot ----------
  window.Looks.openStatusDecision = openStatusDecision;
  window.Looks.viewChanged = viewChanged;
  document.addEventListener("keydown", onKey);
  window.addEventListener("hashchange", () => {
    state.selection = null;
    if (state.loaded) openHash(parseHash(location.hash));
  });
  Viewer.wire();
  $("cart-send").onclick = sendDrafts;
  $("queue-box").open = matchMedia("(min-width: 960px)").matches;   // phone: queue folded, the card leads
  load();
  setInterval(() => { if (document.visibilityState === "visible") load(); }, REFRESH_MS);
  document.addEventListener("visibilitychange", () => { if (document.visibilityState === "visible") load(); });
})();
