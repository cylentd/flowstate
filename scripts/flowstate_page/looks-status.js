// Looks Status view: each Lead's work at a glance, one block per ledger key. Read-only; nothing is posted.
(function () {
  "use strict";

  const PARAMS = new URLSearchParams(location.search);
  const MOCK = PARAMS.has("mock");
  const API = MOCK ? "status-fixture.json" : "/__looks/status";
  const REFRESH_MS = 60000;      // brief: the same 60 s refresh as the questions, while visible
  const ITEM_CAP = 4;            // rows shown per key before "N more"; a block stays one phone screen or less
  const VIEW = "view", STATUS = "status", DASHBOARD = "dashboard", QUESTIONS = "questions";
  const VALID_VIEWS = new Set([DASHBOARD, STATUS, QUESTIONS]);
  const GAME_COLOURS = 6;        // --game-0 ... --game-5 in looks.css
  const STATE_WORD = { running: "Running", blocked: "Blocked" };
  const ACTIVITY_WORD = { running: "Running", idle: "Idle" };
  const SEVERITY_WORD = { urgent: "Urgent", warning: "Check soon" };
  const LEAD_WORD = { live: "Lead live", stale: "Lead stale", none: "No Lead" };

  const { el, age, clock } = window.Looks;
  const $ = (id) => document.getElementById(id);
  let data = null, failedAt = null;   // failedAt: when the latest refresh failed, null after a good one

  function showing() { return document.body.dataset.view === STATUS; }

  // The view lives in ?view=status or ?view=dashboard; Questions is the default and owns the hash.
  function setView(target, opts) {
    const view = target === true ? STATUS : target === false ? QUESTIONS
      : VALID_VIEWS.has(target) ? target : QUESTIONS;
    document.body.dataset.view = view;
    document.body.classList.toggle("view-status", view === STATUS);
    $("view-dashboard").setAttribute("aria-pressed", String(view === DASHBOARD));
    $("view-status").setAttribute("aria-pressed", String(view === STATUS));
    $("view-questions").setAttribute("aria-pressed", String(view === QUESTIONS));
    const q = new URLSearchParams(location.search);
    if (view === QUESTIONS) q.delete(VIEW); else q.set(VIEW, view);
    const search = q.toString() ? "?" + q.toString() : "";
    history.replaceState(null, "", location.pathname + search + location.hash);
    if (view === STATUS) {
      load();
      if (opts && opts.focusView) $("status").focus({ preventScroll: true });
    }
  }

  // po_observe's STALE_HOURS, sent with the payload: a running item silent this long has probably stalled.
  function quiet() { return data && data.stale_hours ? `${data.stale_hours}+ hours` : "a while"; }
  // The project tab's own label: "sample-ui" -> "Team lock".
  function title(key) { const s = String(key).replace(/-/g, " "); return s.charAt(0).toUpperCase() + s.slice(1); }

  function fmtK(tokens) {
    return tokens >= 1000 ? `${Math.round(tokens / 1000)}k` : String(tokens);
  }

  function leadLine(lead, telem) {
    const seen = lead.state !== "none" && lead.seen_hours != null ? ` · seen ${age(lead.seen_hours)}${lead.seen_hours < 1 ? "" : " ago"}` : "";
    const updated = telem && telem.updated_at ? ` · ${clock(telem.updated_at)}` : "";
    const act = telem && telem.activity
      ? el("span", { class: "lead-activity is-" + telem.activity }, ACTIVITY_WORD[telem.activity] || telem.activity)
      : null;
    const model = lead.model ? el("span", { class: "lead-model" }, lead.model) : null;
    return el("span", { class: "lead-meta" },
      act, model,
      el("span", { class: "lead-state is-" + lead.state },
        LEAD_WORD[lead.state] || lead.state, el("span", { class: "seen" }, seen || updated)));
  }

  function contextLine(telem) {
    if (!telem || telem.context_tokens == null) return null;
    const used = Number(telem.context_tokens);
    const warn = Number(telem.warn_tokens) || 150000;
    const rotate = Number(telem.rotate_tokens) || 190000;
    const level = used >= rotate ? "is-rotate" : used >= warn ? "is-warn" : "is-ok";
    const pct = Math.min(100, Math.round((used / rotate) * 100));
    return el("div", { class: "lead-context " + level },
      el("span", { class: "lead-context-text" },
        `Context ${fmtK(used)} / ${fmtK(warn)} warn · ${fmtK(rotate)} rotate`),
      el("span", { class: "lead-context-bar", "aria-hidden": "true" },
        el("span", { style: `width:${pct}%` })));
  }

  function workerList(workers) {
    if (!Array.isArray(workers) || !workers.length) return null;
    return el("ul", { class: "worker-list" }, workers.slice(0, ITEM_CAP).map((w) => el("li", {},
      w.task ? el("span", { class: "worker-task" }, `#${w.task}`) : null,
      w.stage ? el("span", { class: "worker-stage" }, w.stage) : null,
      el("span", { class: "worker-title" }, w.title || w.attempt),
      w.model ? el("span", { class: "worker-model" }, w.model) : null)));
  }

  function workRow(r) {
    return el("li", { class: "work-row" },
      el("span", { class: "work-state " + r.state }, STATE_WORD[r.state] || r.state),
      el("span", { class: "work-title" }, r.title, r.stale ? el("span", { class: "stale" }, ` · quiet ${quiet()}`) : null),
      r.blocker ? el("span", { class: "work-why" }, r.blocker) : null);
  }

  function workList(rows) {
    if (!rows.length) return el("p", { class: "none" }, "Nothing running");
    const shown = rows.slice(0, ITEM_CAP), rest = rows.slice(ITEM_CAP);
    return [el("ul", { class: "work" }, shown.map(workRow)),
      rest.length ? el("details", { class: "more" }, el("summary", {}, `Show ${rest.length} more`),
        el("ul", { class: "work" }, rest.map(workRow))) : null];
  }

  // The Questions loader resolves the link against its next snapshot.
  function decisionLink(id, label) {
    const href = "#" + id;
    const open = (e) => {
      e.preventDefault();
      setView(false);
      window.Looks.openStatusDecision(href);
    };
    return el("a", { class: "ask", href, onclick: open }, label);
  }

  function askLine(ask) {
    if (!ask) return el("p", { class: "line" }, el("b", {}, "Next ask "), el("span", { class: "none" }, "none"));
    return el("p", { class: "line" }, el("b", {}, "Next ask "), decisionLink(ask.id, ask.title),
      ask.waiting > 1 ? el("span", { class: "none" }, ` · ${ask.waiting} waiting`) : null);
  }

  // Flags arrive as po_observe's own words, already cleaned, so a new flag shows with no page change.
  function flagLine(flags) {
    const text = flags.filter(Boolean).join(" · ");
    return el("p", { class: "line" }, el("b", {}, "Flags "),
      text ? el("span", { class: "flag" }, text) : el("span", { class: "none" }, "none"));
  }

  function capacityLine(b) {
    if (b.active_workers == null && b.queued_count == null) return null;
    const workers = Number(b.active_workers) || 0;
    const queued = Number(b.queued_count) || 0;
    return el("p", { class: "key-capacity" },
      `${workers} active ${workers === 1 ? "worker" : "workers"} · ${queued} queued`);
  }

  function block(b) {
    const style = `--game: var(--game-${(Number(b.slot) || 0) % GAME_COLOURS})`;
    return el("article", { class: "key-block", style, "data-key": b.key },
      el("header", { class: "key-head" }, el("span", { class: "g-dot", "aria-hidden": "true" }),
        el("h3", {}, b.name), leadLine(b.lead, b.lead_telemetry)),
      contextLine(b.lead_telemetry), capacityLine(b), workerList(b.workers),
      workList(b.running), askLine(b.next_ask), flagLine(b.flags));
  }

  function recentLandingsSection(list) {
    if (!Array.isArray(list) || !list.length) return null;
    return el("section", { class: "recent-landings" },
      el("h2", {}, "Recent landings"),
      el("ul", {}, list.map((r) => el("li", {},
        el("span", {}, `${r.name} · ${r.title}`),
        el("span", { class: "landing-time" }, clock(r.landed_at))))));
  }

  // Prioritized Lead alarms from po_observe, most urgent first. Computed on request; nothing here is a timer.
  function alarmRow(a) {
    return el("li", { class: "alarm is-" + a.severity },
      el("span", { class: "alarm-sev" }, SEVERITY_WORD[a.severity] || a.severity),
      el("span", { class: "alarm-scope" }, a.name || a.key),
      el("span", { class: "alarm-summary" }, a.summary),
      el("span", { class: "alarm-next" }, el("b", {}, "Next "), a.next_action));
  }

  function alarmSection(list) {
    if (!Array.isArray(list)) return null;   // an older payload without alarms shows no alarm noise
    return el("section", { class: "alarms", "aria-labelledby": "alarms-heading" },
      el("h2", { id: "alarms-heading" }, "Needs attention"),
      list.length ? el("ul", {}, list.map(alarmRow)) : el("p", { class: "none" }, "All clear. No Lead needs a nudge."));
  }

  function when() {
    if (failedAt && data) return `Refresh failed at ${clock(failedAt)}. Last good update ${clock(data.generated)}. Trying again in a minute.`;
    if (failedAt) return "Can't reach the server. Trying again in a minute.";
    return data ? `Updated ${clock(data.generated)}. Checks every minute.` : "Loading";
  }

  function projectSection(p, many) {
    return el("section", { class: "project-status" }, many ? el("h2", {}, title(p.project)) : null,
      el("div", { class: "key-grid" }, p.keys.map(block)));
  }

  // Keys whose Lead has been stale for the server's quiet days fold under one closed line at the end.
  function render() {
    const projects = (data && data.projects) || [];
    const active = projects.map((p) => ({ ...p, keys: p.keys.filter((b) => !b.quiet) })).filter((p) => p.keys.length);
    const quietKeys = projects.flatMap((p) => p.keys.filter((b) => b.quiet));
    const many = active.length > 1;
    const empty = data && !projects.length ? [el("p", { class: "none" }, "No Lead is registered and nothing is open.")] : [];
    const wasOpen = Boolean($("status").querySelector(".quiet-keys[open]"));  // a refresh keeps the fold as Owner left it
    const fold = quietKeys.length ? el("details", { class: "quiet-keys", open: wasOpen },
      el("summary", {}, `Quiet keys (${quietKeys.length})`), el("div", { class: "key-grid" }, quietKeys.map(block))) : null;
    const landings = recentLandingsSection(data && data.recent_landings);
    const alarms = alarmSection(data && data.alarms);
    $("status-work").replaceChildren(el("p", { class: "count" + (failedAt ? " is-failed" : "") }, when()),
      ...(alarms ? [alarms] : []), ...empty,
      ...active.map((p) => projectSection(p, many)), ...(landings ? [landings] : []), ...(fold ? [fold] : []));
  }

  async function load() {
    if (!data) render();
    try {
      const r = await fetch(API, { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      const next = await r.json();
      if (Array.isArray(next.decisions) && JSON.stringify(next.decisions) !== JSON.stringify(data?.decisions)) {
        const list = $("owner-list");
        const focused = list.contains(document.activeElement) && document.activeElement.hash;
        list.replaceChildren(next.decisions.length ? el("ul", {}, next.decisions.map((d) =>
          el("li", {}, decisionLink(d.id, d.question), (d.impact || []).map((s) => el("p", {}, s))))) :
          el("p", { class: "none" }, "No decisions waiting"));
        if (focused) (Array.from(list.querySelectorAll("a")).find((a) => a.hash === focused) || $("view-status")).focus();
      }
      data = next; failedAt = null;
    } catch (e) {
      failedAt = new Date().toISOString();
    }
    render();
  }

  window.Looks.setView = setView;
  $("view-dashboard").onclick = () => setView(DASHBOARD);
  $("view-status").onclick = () => setView(STATUS, { focusView: true });
  $("view-questions").onclick = () => setView(QUESTIONS);
  const initialView = PARAMS.get(VIEW);
  setView(initialView === STATUS ? STATUS : initialView === DASHBOARD ? DASHBOARD : QUESTIONS);
  setInterval(() => { if (showing() && document.visibilityState === "visible") load(); }, REFRESH_MS);
  document.addEventListener("visibilitychange", () => { if (showing() && document.visibilityState === "visible") load(); });
})();
