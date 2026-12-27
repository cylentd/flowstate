// Looks helpers: DOM building, ages and safe text. Never HTML: every string goes in as a text node.
(function () {
  "use strict";

  function el(tag, attrs, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (k === "class") n.className = v;
      else if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
      else if (v !== false && v != null) n.setAttribute(k, v === true ? "" : v);
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) n.append(kid);
    return n;
  }
  // The one rounding rule for an age, shared with the Timetable so one question reads alike in both: null under an
  // hour, then the nearest hour, then from a day the nearest day. The tenth is AGE_DIGITS in looks_api.py, taken
  // with toFixed because Math.round(1.45 * 10) goes up where the server's round(1.45, 1) goes down.
  function ageParts(hours) {
    const h = Number((Number(hours) || 0).toFixed(1));
    if (h < 1) return null;
    return h < 24 ? [Math.round(h), "h"] : [Math.round(h / 24), "d"];
  }
  const UNITS = { h: "hour", d: "day" };
  function age(hours) {
    const whole = ageParts(hours);
    return whole ? whole[0] + " " + UNITS[whole[1]] + (whole[0] === 1 ? "" : "s") : "just now";
  }
  function clock(iso) {
    const d = new Date(iso);
    return isNaN(d) ? "" : d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
  }

  // Only http(s) or root-relative URLs become links. "//host" and "/\host" leave this host, so they are dropped.
  function safeUrl(u) {
    const s = String(u || "").trim();
    if (/\s/.test(s)) return null; // browsers strip tabs, so "/\t/host" would become "//host"
    if (/^\/(?![\/\\])/.test(s)) return s;
    try { const p = new URL(s); return p.protocol === "http:" || p.protocol === "https:" ? p.href : null; } catch (e) { return null; }
  }
  function linksOf(item) {
    return (item.links || []).map((l) => Object.assign({}, l, { raw: l.url, url: safeUrl(l.url) })).filter((l) => l.url);
  }
  function shortLabel(url, links) {
    const hit = links.find((l) => l.raw === url || l.url === url);
    if (hit && hit.label) return String(hit.label);
    try { const p = new URL(url, location.origin); return p.pathname.split("/").filter(Boolean)[0] || p.hostname; } catch (e) { return "link"; }
  }

  const URL_RE = /https?:\/\/[^\s<>"]+|(?<=^|[\s("])\/(?![\/\\\s])[^\s<>"]+/g;
  // A commit id: 7 to 40 hex characters with at least one digit, so words like "defaced" stay words.
  const HEX_RE = /\b(?=[0-9a-f]*\d)[0-9a-f]{7,40}\b/g;

  function hexed(s) {
    const out = [];
    let at = 0;
    for (const m of s.matchAll(HEX_RE)) {
      out.push(s.slice(at, m.index), el("span", { class: "hex" }, m[0]));
      at = m.index + m[0].length;
    }
    out.push(s.slice(at));
    return out;
  }
  // The text as nodes: each URL swapped for its label in a muted span, each commit id set in mono.
  function shortText(text, links) {
    const s = String(text ?? ""), out = [];
    let at = 0;
    for (const m of s.matchAll(URL_RE)) {
      const url = m[0].replace(/[.,;:!?)]+$/, "");
      out.push(...hexed(s.slice(at, m.index)), el("span", { class: "url", title: url }, shortLabel(url, links)));
      at = m.index + url.length;
    }
    out.push(...hexed(s.slice(at)));
    return out;
  }

  // "#demo-app/plush-valley/464" -> {tab, game, id}. A trailing all-digit segment is the item id; project
  // and game names are never all digits. Old forms ("#464", "#demo-app", "#demo-app/plush-valley") read the same way.
  function parseHash(hash) {
    let parts = [];
    try { parts = String(hash || "").replace(/^#/, "").split("/").filter(Boolean).map(decodeURIComponent); } catch (e) { parts = []; }
    const id = parts.length && /^\d+$/.test(parts[parts.length - 1]) ? Number(parts.pop()) : null;
    return { tab: parts[0] || "", game: parts[1] || "", id };
  }
  // The inverse: "" for All with nothing open.
  function buildHash(tab, game, id) {
    const parts = tab ? [tab].concat(game ? [game] : []) : [];
    if (id != null) parts.push(String(id));
    return parts.length ? "#" + parts.map(encodeURIComponent).join("/") : "";
  }
  function idTag(id) { return el("span", { class: "q-id" }, `#${id}`); }

  // Sent rows, newest first: dot, title (2 lines), the answer, then "#id · [game ·] time".
  // `mark(i)` gives the dot; `named` adds the game name; the row whose id is `lit` is outlined.
  function sentRows(list, mark, opts) {
    const o = opts || {};
    const said = list.slice().sort((a, b) => String(b.answered_at).localeCompare(String(a.answered_at)));
    return said.map((i) => el("li", { class: "sent-row" + (i.id === o.lit ? " lit" : ""), "data-id": String(i.id) },
      el("span", { class: "q-mark" }, mark(i)),
      el("span", { class: "q-title" }, i.title),
      el("span", { class: "a" + (i.elsewhere ? " elsewhere" : "") }, i.elsewhere ? "Answered elsewhere" : i.answer),
      el("span", { class: "q-meta" }, idTag(i.id), [""].concat(o.named ? [o.named(i)] : [], [clock(i.answered_at)]).join(" · "))));
  }

  // An option button's body: its text with a Rec badge on the recommended one, then what Owner would see (effect),
  // what it costs, and why it is recommended. An option with none of these shows its text alone, as before.
  function optBody(o, links) {
    const line = (cls, name, text) => text ? el("span", { class: "opt-line " + cls }, el("b", {}, name), shortText(text, links)) : null;
    return el("span", { class: "opt-body" },
      el("span", { class: "opt-text" }, shortText(o.text, links), o.recommended ? el("span", { class: "rec" }, "Rec") : null),
      line("effect", "Effect ", o.effect), line("cost", "Cost ", o.cost), o.recommended ? line("why", "Why ", o.why) : null);
  }

  function playUrl(option) {
    const url = safeUrl(option.play);
    return url?.startsWith("https://") ? url : null;
  }
  function playBrief(option, named = false) {
    const b = option.brief;
    if (!b || !playUrl(option)) return null;
    const line = (label, value) => el("span", {}, el("b", {}, label + " "), value);
    return el("span", { class: "play-brief" },
      el("strong", {}, named ? option.text + " / " : "", b.environment, " / ", b.build),
      line("Baseline", b.baseline), line("Changed", b.changes),
      line("Excluded", b.excluded), line("Known issues", b.issues),
      line("Try on", b.device), line("Tested", b.tested),
      b.checks.map(check => line(check.action, check.expect)),
      el("span", {}, "Other feedback is welcome."));
  }
  function playLink(option) {
    const url = playUrl(option);
    return url ? el("a", {
      class: "go", href: url, target: "_blank", rel: "noopener", "aria-label": `Play ${option.text}`,
    }, "Play") : null;
  }
  // An item untouched past the server's STALE_DAYS: say so, with its age on hover, wherever it is listed.
  function staleFlag(i) { return el("span", { class: "stale", title: `Untouched for ${age(i.age_hours)}` }, "stale"); }

  // The note as bullets; a tagged point leads with a coloured chip (why, evidence, risk, cost), so its kind reads first.
  const TAG_NAMES = { why: "Why", evidence: "Evidence", risk: "Risk", cost: "Cost" };
  function pointList(points, links, cls) {
    return el("ul", { class: "points " + cls }, points.map((p) => el("li", { class: "point" },
      TAG_NAMES[p.tag] ? el("span", { class: "tag tag-" + p.tag }, TAG_NAMES[p.tag]) : null,
      el("span", { class: "point-text" }, shortText(p.text, links)))));
  }

  window.Looks = { el, age, ageParts, clock, safeUrl, linksOf, shortLabel, shortText, parseHash, buildHash, idTag, sentRows, optBody, staleFlag,
    playUrl, playLink, playBrief, pointList };
})();
