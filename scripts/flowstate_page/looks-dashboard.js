// Project Dashboard view: Quota & Burn (24h / 7d), Goals burn-up, Throughput, Cycle, Review, Concurrency, Blockers.
(function () {
  "use strict";

  const PARAMS = new URLSearchParams(location.search);
  const MOCK = PARAMS.has("mock");
  const DASHBOARD_API = MOCK ? "dashboard-fixture.json" : "/__looks/dashboard";
  const USAGE_API = MOCK ? "usage-fixture.json" : "/__looks/usage";
  const REFRESH_MS = 60000;
  const USAGE_POLL_MS = 1000;
  const SVG_NS = "http://www.w3.org/2000/svg";
  const DAY_NAMES = ["Su", "Mo", "Tu", "We", "Th", "Fr", "Sa"];
  const STAGE_NAMES = { build: "Build", review: "Review", qa: "QA", design: "Design", other: "Other", unknown: "Unknown" };
  const PROVIDER_NAMES = { codex: "Codex", claude: "Claude", antigravity: "Antigravity", unknown: "Unknown" };
  const CYCLE_STAGES = [["build", "Build"], ["review", "Review"], ["qa", "QA"], ["owner_wait", "Owner wait"]];
  const USAGE_KINDS = ["input", "cache_read", "cache_write", "output"];

  const { el, clock } = window.Looks;
  const $ = (id) => document.getElementById(id);
  const numFmt = new Intl.NumberFormat("en-US");
  const shortFmt = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
  const dateFmt = new Intl.DateTimeFormat("en-US", { timeZone: "UTC", month: "short", day: "numeric" });

  let data = null;
  let failedAt = null;
  let usageData = null;
  let usageError = false;
  let usagePoll = null;
  let activeWindow = "24h";
  let selectedGoalKey = null;

  function showing() { return document.body.dataset.view === "dashboard"; }

  function svgEl(tag, attrs, ...kids) {
    const node = document.createElementNS(SVG_NS, tag);
    for (const [k, v] of Object.entries(attrs || {})) {
      if (v != null && v !== false) node.setAttribute(k, String(v));
    }
    for (const kid of kids.flat()) if (kid != null && kid !== false) node.append(kid);
    return node;
  }

  function fmtDate(isoDate) {
    const d = new Date(isoDate + "T00:00:00Z");
    return isNaN(d) ? String(isoDate || "") : dateFmt.format(d);
  }

  function fmtPct(rate) {
    return rate == null ? "Unavailable" : `${Math.round(rate * 100)}%`;
  }

  function fmtTokens(val, recordedRuns, unknownRuns) {
    if (val == null) return unknownRuns > 0 ? "Unknown" : "—";
    const base = numFmt.format(val);
    return unknownRuns > 0 ? `${base} (+${unknownRuns} unknown)` : base;
  }

  function fmtCoverage(recorded, total) {
    if (!total) return "No runs";
    return `${numFmt.format(recorded)} / ${numFmt.format(total)} recorded`;
  }

  function fmtHours(seconds) {
    if (seconds == null) return "Unavailable";
    const hrs = seconds / 3600;
    return `${hrs < 10 ? hrs.toFixed(1) : Math.round(hrs)} h`;
  }

  function providerLabel(p) { return PROVIDER_NAMES[p] || p || "Unknown"; }
  function stageLabel(s) { return STAGE_NAMES[s] || s || "Unknown"; }
  function keyName(key) { return (data && data.key_names && data.key_names[key]) || key; }

  function openBlockerAsk(id) {
    const href = "#" + id;
    if (window.Looks.setView) window.Looks.setView("questions");
    if (window.Looks.openStatusDecision) window.Looks.openStatusDecision(href);
  }

  // ---------- Quota & Burn (front-and-center) ----------
  function renderNativeStrip() {
    if (usageError) {
      return el("div", { class: "qb-native" },
        el("span", {}, "24h native telemetry: Local token usage is unavailable."),
        el("button", { class: "chip", type: "button", onclick: loadUsage }, "Retry"));
    }
    if (!usageData || usageData.native_status === "pending") {
      return el("div", { class: "qb-native" }, el("span", { role: "status" }, "24h native telemetry: Reading local token usage…"));
    }
    if (usageData.native_status === "unavailable") {
      return el("div", { class: "qb-native" },
        el("span", { role: "status" }, "24h native telemetry: Local token usage is unavailable."),
        el("button", { class: "chip", type: "button", onclick: loadUsage }, "Retry"));
    }
    const byProv = new Map();
    for (const row of usageData.hourly || []) {
      const sum = USAGE_KINDS.reduce((acc, k) => acc + (Number(row[k]) || 0), 0);
      byProv.set(row.provider, (byProv.get(row.provider) || 0) + sum);
    }
    const parts = [...byProv.entries()].sort((a, b) => b[1] - a[1])
      .map(([p, n]) => `${providerLabel(p)} ${shortFmt.format(n)}`);
    const summary = parts.length ? parts.join(" · ") : "No native tokens recorded in last 24h";
    const refreshing = usageData.native_status === "refreshing" ? " (refreshing…)" : "";
    return el("div", { class: "qb-native" },
      el("span", {}, el("strong", {}, "24h native telemetry: "), summary + refreshing),
      el("span", {}, "Separate from attempt receipts; quota points unavailable."));
  }

  function renderQuotaBurn(qb) {
    const win = qb && qb[activeWindow];
    const switcher = el("div", { class: "qb-windows", role: "group", "aria-label": "Quota and Burn window" },
      ["24h", "7d"].map((w) => el("button", {
        type: "button", "aria-pressed": String(activeWindow === w),
        onclick: () => { activeWindow = w; render(); },
      }, w)));

    if (!win) {
      return el("section", { class: "sheet desk-section", "aria-labelledby": "qb-heading" },
        el("div", { class: "qb-head" }, el("h2", { id: "qb-heading" }, "Quota & Burn"), switcher),
        el("p", { class: "desk-sub" }, "Quota and burn data is unavailable."));
    }

    const warnings = (win.warnings || []).length
      ? el("ul", { class: "qb-warnings", role: "alert" },
        win.warnings.map((w) => el("li", {}, w.message)))
      : null;

    const rps = win.runs_per_landed_story || {};
    const rpsVal = rps.value != null ? String(rps.value) : "Unavailable";
    const rpsSub = rps.verified_landed_stories > 0
      ? `${numFmt.format(rps.runs)} runs / ${numFmt.format(rps.verified_landed_stories)} verified landed`
        + (rps.undated_landed_stories ? ` (+${rps.undated_landed_stories} undated)` : "")
      : rps.undated_landed_stories > 0
        ? `0 verified landings (${rps.undated_landed_stories} undated)`
        : "0 verified landed stories in window";

    const rework = win.rework || {};
    const reworkVal = fmtPct(rework.rate);
    const reworkSub = rework.sample_count
      ? `${rework.count} / ${rework.sample_count} reviewed` + (rework.unknown_count ? ` · ${rework.unknown_count} unknown` : "")
      : rework.unknown_count ? `0 known · ${rework.unknown_count} unknown` : "No reviewed landings";

    const fail = win.failure || {};
    const failVal = fmtPct(fail.rate);
    const failSub = fail.sample_count
      ? `${fail.count} / ${fail.sample_count} settled` + (fail.unknown_count ? ` · ${fail.unknown_count} open/other` : "")
      : fail.unknown_count ? `0 settled · ${fail.unknown_count} open/other` : "No settled runs";

    const tokVal = win.total_recorded_tokens != null
      ? shortFmt.format(win.total_recorded_tokens)
      : win.total_runs > 0 ? "Unknown" : "No runs";
    const tokSub = win.total_runs > 0
      ? fmtCoverage(win.recorded_token_runs, win.total_runs)
      : "No attempt runs in window";

    const kpiCards = [
      kpi("Runs (" + activeWindow + ")", numFmt.format(win.total_runs),
        win.unknown_token_runs ? `${win.unknown_token_runs} without token count` : (win.total_runs ? "All token counts recorded" : "No runs recorded")),
      kpi("Recorded tokens", tokVal, tokSub),
    ];
    const unavailableKpis = [];
    if (rps.value != null || rps.verified_landed_stories > 0) {
      kpiCards.push(kpi("Runs / landed story", rpsVal, rpsSub));
    } else {
      unavailableKpis.push(`Runs / landed story (${rpsSub})`);
    }
    if (rework.rate != null || rework.sample_count > 0) {
      kpiCards.push(kpi("Rework rate", reworkVal, reworkSub));
    } else {
      unavailableKpis.push(`Rework rate (${reworkSub})`);
    }
    if (fail.rate != null || fail.sample_count > 0) {
      kpiCards.push(kpi("Failure rate", failVal, failSub));
    } else {
      unavailableKpis.push(`Failure rate (${failSub})`);
    }
    const kpis = el("div", { class: "qb-kpis" }, kpiCards);
    const unavailableNote = unavailableKpis.length
      ? el("p", { class: "qb-unavailable-note" }, "Unavailable: ", unavailableKpis.join(" · "))
      : null;

    const pmRows = (win.by_provider_model || []).map((r) => [
      providerLabel(r.provider),
      r.model || "Unknown",
      { text: numFmt.format(r.runs), num: true },
      { text: r.share != null ? `${Math.round(r.share * 100)}%` : "—", num: true },
      { text: fmtTokens(r.recorded_tokens, r.recorded_runs, r.unknown_token_runs), num: true },
      { text: fmtCoverage(r.recorded_runs, r.runs), num: true },
    ]);

    const stageRows = (win.by_stage || []).map((r) => [
      stageLabel(r.stage),
      { text: numFmt.format(r.runs), num: true },
      { text: fmtTokens(r.recorded_tokens, r.recorded_runs, r.unknown_token_runs), num: true },
      { text: fmtCoverage(r.recorded_runs, r.runs), num: true },
    ]);

    const grids = el("div", { class: "qb-grids" },
      el("div", {},
        el("h3", {}, "By provider and model"),
        pmRows.length
          ? makeTable("Runs and tokens by provider and model", ["Provider", "Model", "Runs", "Share", "Tokens", "Coverage"], pmRows)
          : el("p", { class: "desk-sub" }, `No runs recorded in the last ${activeWindow}.`)),
      el("div", {},
        el("h3", {}, "By stage"),
        makeTable("Runs and tokens by stage", ["Stage", "Runs", "Tokens", "Coverage"], stageRows)));

    return el("section", { class: "sheet desk-section", "aria-labelledby": "qb-heading" },
      el("div", { class: "qb-head" },
        el("div", {}, el("h2", { id: "qb-heading" }, "Quota & Burn"),
          el("p", { class: "desk-sub" }, `Attempt receipts over the last ${activeWindow}. Unknown token counts are never counted as zero.`)),
        switcher),
      warnings, kpis, unavailableNote, grids, renderNativeStrip());
  }

  function kpi(label, value, sub) {
    return el("div", { class: "qb-kpi" },
      el("p", { class: "qb-kpi-label" }, label),
      el("p", { class: "qb-kpi-value" }, value),
      el("p", { class: "qb-kpi-sub" }, sub));
  }

  function makeTable(ariaLabel, headers, rows) {
    return el("div", { class: "desk-table-wrap" },
      el("table", { class: "desk-table", "aria-label": ariaLabel },
        el("thead", {}, el("tr", {}, headers.map((h, idx) =>
          el("th", { scope: "col", class: idx >= 2 || (headers.length === 4 && idx >= 1) ? "num" : false }, h)))),
        el("tbody", {}, rows.map((row) => el("tr", {}, row.map((cell) => {
          const obj = typeof cell === "object" && cell !== null ? cell : { text: String(cell) };
          return el("td", { class: obj.num ? "num" : false }, obj.text);
        }))))));
  }

  // ---------- Goals burn-up ----------
  function flattenGoals(metrics) {
    const out = [];
    const goalsMap = (metrics && metrics.goals) || {};
    for (const [key, group] of Object.entries(goalsMap)) {
      if (!group || typeof group !== "object") continue;
      for (const [gid, burn] of Object.entries(group)) {
        const id = `${key}:${gid}`;
        const label = (data && data.goal_labels && data.goal_labels[id]) || gid;
        out.push({ id, key, gid, label, burn });
      }
    }
    return out;
  }

  function burnSvg(points, scope) {
    const W = 510, H = 148, left = 26, right = 488, top = 22, bottom = 130;
    const vals = points.map((p) => p.verified_cumulative || 0);
    const maxY = Math.max(1, scope || 0, ...vals);
    const yOf = (v) => Math.round(bottom - (v / maxY) * (bottom - top));
    const stepX = points.length > 1 ? (right - left) / (points.length - 1) : 0;

    let compPath = "";
    let lastX = left, lastY = yOf(vals[0] || 0);
    points.forEach((p, idx) => {
      const x = Math.round(left + idx * stepX);
      const y = yOf(p.verified_cumulative || 0);
      if (idx === 0) compPath = `M${x} ${y}`;
      else compPath += `H${x}V${y}`;
      lastX = x; lastY = y;
    });

    const scopeY = scope != null ? yOf(scope) : null;
    const midY = Math.round((top + bottom) / 2);
    const aria = `Verified completed stories reached ${vals[vals.length - 1] || 0}`
      + (scope != null ? ` of ${scope} in scope.` : " (scope unavailable).");

    return svgEl("svg", { class: "burn-svg", role: "img", "aria-label": aria, viewBox: `0 0 ${W} ${H}` },
      svgEl("g", { stroke: "var(--line)" },
        svgEl("path", { d: `M24 ${top}H${right} M24 ${midY}H${right} M24 ${bottom}H${right}` })),
      svgEl("g", { fill: "var(--muted)", "font-size": "12" },
        svgEl("text", { x: "0", y: String(top + 4) }, String(maxY)),
        svgEl("text", { x: "0", y: String(midY + 4) }, String(Math.round(maxY / 2))),
        svgEl("text", { x: "7", y: String(bottom + 4) }, "0")),
      scopeY != null ? svgEl("path", {
        fill: "none", stroke: "var(--muted)", "stroke-dasharray": "5 5", "stroke-width": "2",
        d: `M${left} ${scopeY}H${right}`,
      }) : null,
      compPath ? svgEl("path", {
        fill: "none", stroke: "var(--accent)", "stroke-linejoin": "round", "stroke-width": "4", d: compPath,
      }) : null,
      points.length ? svgEl("circle", { cx: String(lastX), cy: String(lastY), r: "4", fill: "var(--accent)" }) : null);
  }

  function renderGoals(metrics) {
    const goals = flattenGoals(metrics);
    if (!goals.length) {
      return el("section", { class: "sheet" },
        el("h2", {}, "Goals burn-up"),
        el("p", { class: "desk-sub" }, "No goals recorded in the ledger."));
    }
    const chosen = goals.find((g) => g.id === selectedGoalKey) || goals[0];
    selectedGoalKey = chosen.id;
    const burn = chosen.burn || {};
    const points = burn.points || [];
    const done = points.length ? (points[points.length - 1].verified_cumulative || 0) : 0;
    const scope = burn.scope_count;

    const tabs = goals.length > 1
      ? el("div", { class: "goal-tabs", role: "group", "aria-label": "Select goal" },
        goals.map((g) => el("button", {
          class: "chip", type: "button", "aria-pressed": String(g.id === chosen.id),
          onclick: () => { selectedGoalKey = g.id; render(); },
        }, g.label)))
      : el("p", { class: "desk-sub" }, `${keyName(chosen.key)} · ${chosen.label}`);

    const noteParts = [];
    if (burn.undated_landed_count > 0) noteParts.push(`${burn.undated_landed_count} landed without verified date`);
    if (scope == null) noteParts.push("Total scope incomplete");

    return el("section", { class: "sheet" },
      el("h2", {}, "Goals burn-up"),
      tabs,
      el("div", { class: "big" }, numFmt.format(done), " ",
        el("small", {}, scope != null ? `of ${numFmt.format(scope)} stories complete` : "verified complete (scope unavailable)")),
      points.length ? burnSvg(points, scope) : el("p", { class: "desk-sub" }, "No dated points in window."),
      points.length ? el("div", { class: "desk-axis" },
        el("span", {}, fmtDate(points[0].date)),
        el("span", {}, fmtDate(points[points.length - 1].date))) : null,
      el("div", { class: "desk-legend" }, el("span", {}, "Completed"), el("span", {}, "Scope")),
      noteParts.length ? el("p", { class: "desk-foot" }, noteParts.join(" · ")) : null);
  }

  // ---------- Throughput ----------
  function renderThroughput(metrics) {
    const tp = (metrics && metrics.throughput) || {};
    const daily = (data && data.daily_throughput) || [];
    const prev = data && data.previous_week;
    const week = tp.week || {};
    const maxDay = Math.max(1, ...daily.map((d) => d.verified_count || 0));

    const bars = daily.map((d) => {
      const dt = new Date(d.date + "T00:00:00Z");
      const label = isNaN(dt) ? d.date.slice(-2) : DAY_NAMES[dt.getUTCDay()];
      const v = d.verified_count || 0;
      const px = v ? Math.max(8, Math.round((v / maxDay) * 86)) : 2;
      return el("div", { class: "hist-col", title: `${fmtDate(d.date)}: ${v} verified` },
        el("b", {}, String(v)),
        el("i", { class: "hist-bar" + (v ? "" : " is-zero"), style: `height:${px}px` }),
        el("span", { class: "hist-day" }, label));
    });

    const weekCount = week.count != null ? week.count : week.verified_count;
    const weekSuffix = week.count != null ? "landings this week" : "verified landings this week";
    const footParts = [];
    if (prev) {
      const pVal = prev.count != null ? `${prev.count} landings` : `${prev.verified_count} verified`;
      footParts.push(`Previous week · ${pVal}`);
    }
    if (tp.undated_landed_count > 0) footParts.push(`${tp.undated_landed_count} undated`);
    if (tp.story_count === 0) footParts.push("No stories recorded");

    return el("section", { class: "sheet" },
      el("h2", {}, "Throughput"),
      el("div", { class: "big" }, tp.story_count ? numFmt.format(weekCount || 0) : "—", " ",
        el("small", {}, tp.story_count ? weekSuffix : "No stories recorded")),
      daily.length ? el("div", { class: "hist", role: "img", "aria-label": "Daily verified landings" }, bars) : null,
      footParts.length ? el("p", { class: "desk-foot" }, footParts.join(" · ")) : null);
  }

  // ---------- Cycle time, Review & Concurrency ----------
  function renderCycle(metrics) {
    const cycle = (metrics && metrics.cycle) || {};
    const stories = cycle.stories || [];
    const total = cycle.story_count || 0;

    if (!total) {
      return el("section", { class: "sheet" },
        el("h2", {}, "Cycle time"),
        el("p", { class: "desk-sub" }, "No verified landings in window."));
    }

    const rows = [];
    const missingStages = [];
    for (const [stage, label] of CYCLE_STAGES) {
      const vals = stories.map((s) => s.stage_seconds && s.stage_seconds[stage]).filter((v) => v != null);
      if (!vals.length) {
        missingStages.push(label);
        continue;
      }
      const mean = vals.reduce((a, b) => a + b, 0) / vals.length;
      rows.push(el("div", {},
        el("dt", {}, label, ` · ${vals.length}/${total}`),
        el("dd", {}, fmtHours(mean))));
    }

    return el("section", { class: "sheet" },
      el("h2", {}, "Cycle time"),
      el("p", { class: "desk-sub" },
        `Mean hours per landing · ${total} verified ${total === 1 ? "landing" : "landings"} in window`),
      rows.length ? el("dl", {}, rows) : el("p", { class: "desk-sub" }, "No stage durations recorded in window."),
      missingStages.length ? el("p", { class: "desk-foot" }, `No samples yet: ${missingStages.join(", ")}`) : null);
  }

  function renderReviewAndConcurrency(metrics) {
    const rev = (metrics && metrics.review) || {};
    const fp = rev.first_pass || {};
    const rw = rev.rework || {};
    const conc = (metrics && metrics.concurrency) || {};

    const rateText = (r) => r.rate != null
      ? `${r.count} / ${r.sample_count} · ${Math.round(r.rate * 100)}%`
      : r.unknown_count ? `Unavailable (${r.unknown_count} unknown)` : "Unavailable";

    const concRow = ([key, c]) => {
      const meta = [];
      if (c.sample_count) meta.push(`${c.sample_count} ${c.sample_count === 1 ? "worker" : "workers"}`);
      if (c.unmeasured_attempt_count) meta.push(`${c.unmeasured_attempt_count} unmeasured`);
      const val = c.average_workers != null ? `${c.average_workers.toFixed(2)} (peak ${c.peak_workers})` : "Unavailable";
      return el("div", {},
        el("dt", {}, keyName(key), meta.length ? ` · ${meta.join(", ")}` : ""),
        el("dd", { class: c.average_workers == null ? "is-unknown" : false }, val));
    };

    const entries = Object.entries(conc);
    const activeEntries = entries
      .filter(([, c]) => c.average_workers != null || c.sample_count > 0 || c.unmeasured_attempt_count > 0)
      .sort((a, b) => (b[1].average_workers || 0) - (a[1].average_workers || 0));
    const inactiveEntries = entries
      .filter(([, c]) => c.average_workers == null && !c.sample_count && !c.unmeasured_attempt_count);

    const inactiveFold = inactiveEntries.length
      ? el("details", { class: "inactive-repos" },
        el("summary", {}, `Inactive repos (${inactiveEntries.length})`),
        el("dl", {}, inactiveEntries.map(concRow)))
      : null;

    return el("section", { class: "sheet" },
      el("h2", {}, "Review and rework"),
      el("dl", {},
        el("div", {}, el("dt", {}, "First-pass review"), el("dd", { class: fp.rate == null ? "is-unknown" : false }, rateText(fp))),
        el("div", {}, el("dt", {}, "Returned for rework"), el("dd", { class: rw.rate == null ? "is-unknown" : false }, rateText(rw)))),
      el("h3", {}, "Average active workers per Lead"),
      activeEntries.length
        ? el("dl", {}, activeEntries.map(concRow))
        : el("p", { class: "desk-sub" }, entries.length ? "No active workers recorded in window." : "No Lead keys recorded."),
      inactiveFold);
  }

  // ---------- Launch blockers ----------
  function renderBlockers(metrics) {
    const list = metrics ? metrics.launch_blockers : null;
    const details = (data && data.blocker_details) || {};
    let body;
    if (list === null) {
      body = el("p", { class: "desk-sub" }, "Launch blockers unavailable.");
    } else if (!list.length) {
      body = el("p", { class: "desk-sub" }, "No launch blockers.");
    } else {
      body = el("ul", { class: "blocker-list" }, list.map((b) => {
        const info = details[String(b.item_id)] || {};
        const label = info.label || `Item #${b.item_id}`;
        const link = info.href
          ? el("a", {
            class: "ask", href: info.href,
            onclick: (e) => { e.preventDefault(); openBlockerAsk(b.item_id); },
          }, label)
          : el("span", {}, label);
        return el("li", {},
          el("strong", {}, keyName(b.key)),
          el("span", { class: "blocker-cat" }, b.category),
          link);
      }));
    }
    return el("section", { class: "sheet desk-section" },
      el("h2", {}, "Launch blockers"), body);
  }

  function statusLine() {
    if (failedAt && data) return `Refresh failed at ${clock(failedAt)}. Last good update ${clock(data.generated)}.`;
    if (failedAt) return "Can't reach the server. Trying again in a minute.";
    return data ? `Updated ${clock(data.generated)} · Checks every minute` : "Loading project dashboard…";
  }

  function render() {
    const root = $("dashboard");
    if (!root) return;
    if (!data && failedAt) {
      root.replaceChildren(
        el("header", { class: "desk-head" },
          el("div", {}, el("p", { class: "desk-eyebrow" }, "Flowstate"), el("h1", {}, "Project Dashboard")),
          el("span", { class: "desk-meta is-failed", role: "status" }, statusLine())),
        el("section", { class: "sheet" },
          el("p", { class: "desk-sub" }, "Project metrics are currently unavailable."),
          el("button", { class: "chip", type: "button", onclick: load }, "Retry")));
      return;
    }
    if (!data) {
      root.replaceChildren(
        el("header", { class: "desk-head" },
          el("div", {}, el("p", { class: "desk-eyebrow" }, "Flowstate"), el("h1", {}, "Project Dashboard")),
          el("span", { class: "desk-meta", role: "status" }, statusLine())));
      return;
    }

    const metrics = data.metrics || {};
    const daily = data.daily_throughput || [];
    const range = daily.length ? `${fmtDate(daily[0].date)} – ${fmtDate(daily[daily.length - 1].date)}` : "";

    root.replaceChildren(
      el("header", { class: "desk-head" },
        el("div", {}, el("p", { class: "desk-eyebrow" }, "Flowstate"), el("h1", {}, "Project Dashboard")),
        el("span", { class: "desk-meta" + (failedAt ? " is-failed" : "") }, [range, statusLine()].filter(Boolean).join(" · "))),
      renderQuotaBurn(data.quota_burn),
      el("div", { class: "desk-columns desk-section" }, renderGoals(metrics), renderThroughput(metrics)),
      el("div", { class: "desk-columns desk-lower" }, renderCycle(metrics), renderReviewAndConcurrency(metrics)),
      renderBlockers(metrics),
      el("footer", {},
        metrics.incomplete_item_count
          ? `${metrics.incomplete_item_count} incomplete ledger ${metrics.incomplete_item_count === 1 ? "record" : "records"} excluded from exact counts.`
          : "Counts use verified ledger evidence only; missing timestamps or verdicts stay unavailable."));
  }

  async function loadUsage() {
    clearTimeout(usagePoll);
    if (!showing()) return;
    try {
      const r = await fetch(USAGE_API, { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      usageData = await r.json();
      usageError = false;
      if (showing() && (usageData.native_status === "pending" || usageData.native_status === "refreshing")) {
        usagePoll = setTimeout(loadUsage, USAGE_POLL_MS);
      }
    } catch (e) {
      usageError = true;
    }
    render();
  }

  async function load() {
    if (!showing()) return;
    render();
    loadUsage();
    try {
      const r = await fetch(DASHBOARD_API, { cache: "no-store" });
      if (!r.ok) throw new Error(String(r.status));
      data = await r.json();
      failedAt = null;
    } catch (e) {
      failedAt = new Date().toISOString();
    }
    render();
  }

  window.Looks.loadDashboard = load;
  window.Looks.stopDashboardPolls = () => clearTimeout(usagePoll);

  let visible = showing();
  if (visible) load();
  new MutationObserver(() => {
    const nowShowing = showing();
    if (nowShowing === visible) return;
    visible = nowShowing;
    if (visible) load();
    else clearTimeout(usagePoll);
  }).observe(document.body, { attributes: true, attributeFilter: ["data-view"] });

  setInterval(() => { if (showing() && document.visibilityState === "visible") load(); }, REFRESH_MS);
  document.addEventListener("visibilitychange", () => { if (showing() && document.visibilityState === "visible") load(); });
})();
