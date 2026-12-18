// Looks cart: a tap saves a draft on this device; one Send posts every draft together.
// No DOM here: drafts in localStorage, the batch POST, and how each result lands.
(function () {
  "use strict";

  const MOCK = new URLSearchParams(location.search).has("mock");
  const DRAFT_KEY = MOCK ? "looks.drafts.mock" : "looks.drafts";  // {id: {text, at}}; mock never wipes real drafts
  const DRAFT_STALE_MS = 24 * 60 * 60 * 1000;  // brief: older than a day reads "not sent since yesterday"
  const CHUNK = 20;                            // the server's cap on answers per request
  const MOCK_MS = 400;                         // mock latency, so "Sending" shows for a beat

  function load() {
    try {
      const raw = JSON.parse(localStorage.getItem(DRAFT_KEY) || "{}");
      const out = {};
      for (const [id, d] of Object.entries(raw || {})) {
        if (d && typeof d.text === "string" && d.text.trim()) out[id] = { text: d.text, at: Number(d.at) || Date.now() };
      }
      return out;
    } catch (e) { return {}; }
  }
  function save(drafts) { localStorage.setItem(DRAFT_KEY, JSON.stringify(drafts)); }

  // Drop drafts whose item is no longer open. Returns true when anything went.
  function prune(drafts, openIds) {
    let gone = false;
    for (const id of Object.keys(drafts)) if (!openIds.has(Number(id))) { delete drafts[id]; gone = true; }
    return gone;
  }

  function put(drafts, id, text) {
    const t = String(text ?? "");
    if (!t.trim()) return false;                // never an empty or whitespace-only draft
    drafts[id] = { text: t, at: Date.now() };
    return true;
  }

  function stale(drafts, now) { return Object.values(drafts).some((d) => now - d.at > DRAFT_STALE_MS); }

  function readyLine(drafts, now) {
    const n = Object.keys(drafts).length;
    return `${n} ${n === 1 ? "answer" : "answers"} ready` + (stale(drafts, now) ? ", not sent since yesterday" : "");
  }

  function chunks(list) {
    const out = [];
    for (let i = 0; i < list.length; i += CHUNK) out.push(list.slice(i, i + CHUNK));
    return out;
  }

  async function postReal(url, answers) {
    const r = await fetch(url, {
      method: "POST", headers: { "Content-Type": "application/json", "X-Looks": "1" },
      body: JSON.stringify({ answers }),
    });
    let body = {};
    try { body = await r.json(); } catch (e) { /* non-JSON error page */ }
    return { status: r.status, body };
  }

  // Mock: every answer lands; the woken repos are the sent items' repos.
  function mockPost(answers, repoOf) {
    return new Promise((res) => setTimeout(() => res({ status: 200, body: {
      results: answers.map((a) => ({ id: a.id, status: 200 })),
      woken: [...new Set(answers.map((a) => repoOf(a.id)).filter(Boolean))],
    } }), MOCK_MS));
  }

  // Post every draft in chunks. Returns {sent, elsewhere, failed: {id: error}, woken, fatal, network}.
  // A chunk with no `results` (a whole-request refusal or a dead network) keeps every draft in it.
  async function sendAll(drafts, post) {
    const out = { sent: [], elsewhere: [], failed: {}, woken: new Set(), fatal: "", network: false };
    const list = Object.entries(drafts).map(([id, d]) => ({ id: Number(id), text: d.text }));
    for (const part of chunks(list)) {
      let res;
      try { res = await post(part); } catch (e) { out.network = true; continue; }
      const results = res.body && Array.isArray(res.body.results) ? res.body.results : null;
      if (!results) { out.fatal = (res.body && res.body.error) || `the server answered ${res.status}`; continue; }
      (res.body.woken || []).forEach((w) => out.woken.add(String(w)));
      for (const r of results) settleOne(out, part, r);
    }
    return out;
  }

  function settleOne(out, part, r) {
    const a = part.find((p) => p.id === Number(r.id));
    if (!a) return;
    const status = Number(r.status);
    if (status === 200) out.sent.push(a);
    else if (status === 409) out.elsewhere.push(a);
    else out.failed[a.id] = `Not sent (${status || "error"}).` + (r.error ? ` ${r.error}` : "");
  }

  // The toast after a Send: [text, warn]. `left` is how many drafts are still waiting.
  function sentToast(out, left) {
    const n = out.sent.length, kept = Object.keys(out.failed).length;
    if (!n && !out.elsewhere.length) {
      if (out.fatal) return [`Not sent: ${out.fatal}`, true];
      if (out.network) return ["Not sent, try again", true];
      if (kept) return [`Not sent: ${kept} ${kept === 1 ? "answer" : "answers"} refused, see the card`, true];
    }
    const woken = [...out.woken];
    let msg = `Sent ${n}` + (woken.length ? `. Notified ${woken.join(", ")}` : "");
    if (out.elsewhere.length) msg += `. ${out.elsewhere.length} answered elsewhere`;
    if (out.fatal) msg += `. Not sent: ${out.fatal}`;
    else if (left > 0) msg += `. ${left} not sent`;
    return [msg, left > 0];
  }

  window.LooksCart = { DRAFT_STALE_MS, load, save, prune, put, stale, readyLine, sendAll, sentToast, postReal, mockPost };
})();
