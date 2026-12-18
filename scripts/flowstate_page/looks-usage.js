// Hourly provider telemetry and attempt receipts use separate denominators.
(function () {
  "use strict";

  const { el } = window.Looks;
  const panel = document.getElementById("token-usage");
  const content = document.getElementById("usage-content");
  const KINDS = [["input", "Uncached input"], ["cache_read", "Cache read"],
    ["cache_write", "Cache write"], ["output", "Output"]];
  const FILTERS = [["provider", "Provider"], ["model", "Model"], ["stage", "Stage"]];
  const PROVIDERS = { codex: "Codex", claude: "Claude", antigravity: "Antigravity" };
  const HOUR_MS = 60 * 60 * 1000;
  const POLL_MS = 1000; // Recheck the local scan while the usage panel is open.
  const PERCENT = 100;
  const ALL = "";
  const UNKNOWN = "(unknown)";
  const number = new Intl.NumberFormat("en-US");
  const short = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
  const percent = new Intl.NumberFormat("en-US", { style: "percent", maximumFractionDigits: 1 });
  const hourFormat = new Intl.DateTimeFormat("en-US", {
    timeZone: "UTC", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit", hourCycle: "h23",
  });
  const formatHour = (stamp) => hourFormat.format(new Date(stamp)).replace(" at ", ", ");
  const name = (key, value) => key === "provider" ? (PROVIDERS[value] || value) : value;
  const total = (row) => KINDS.reduce((sum, [key]) => sum + row[key], 0);
  const emptyKinds = () => Object.fromEntries(KINDS.map(([key]) => [key, 0]));
  const hourOf = (stamp) => Math.floor(Date.parse(stamp) / HOUR_MS) * HOUR_MS;
  const valueOf = (row, key) => row[key] || UNKNOWN;
  let pollTimer;

  function bins(data, rows) {
    const values = new Map();
    for (let hour = hourOf(data.from_time); hour <= hourOf(data.through); hour += HOUR_MS) {
      values.set(hour, { collected: false, ...emptyKinds() });
    }
    for (const row of rows) {
      const bin = values.get(hourOf(row.hour));
      if (!bin) continue;
      bin.collected = true;
      for (const [key] of KINDS) bin[key] += row[key];
    }
    return [...values];
  }

  function plot(buckets, max) {
    const bars = buckets.map(([hour, bin]) => {
      const label = bin.collected ? `${number.format(total(bin))} tokens` : "No usage recorded";
      return el("div", { class: "usage-hour", title: `${formatHour(hour)} UTC · ${label}` },
        KINDS.map(([key]) => el("span", { class: "usage-" + key,
          style: `height: ${bin[key] / max * PERCENT}%` })));
    });
    return el("div", { class: "usage-figure", role: "img", "aria-label": "Hourly token usage",
      "aria-describedby": "usage-range" }, el("div", { class: "usage-axis", "aria-hidden": "true" },
      el("span", {}, short.format(max)), el("span", {}, "0")), el("div", { class: "usage-plot" }, bars));
  }

  function table(label, headers, rows) {
    return el("div", { class: "usage-table" }, el("table", { "aria-label": label },
      el("thead", {}, el("tr", {}, headers.map((heading) => el("th", { scope: "col" }, heading)))),
      el("tbody", {}, rows.map((row) => el("tr", {}, row.map((cell) => el("td", {}, cell)))))));
  }

  function usageTotals(buckets, provider) {
    const counts = emptyKinds();
    for (const [, bin] of buckets) {
      for (const [key] of KINDS) counts[key] += bin[key];
    }
    const sum = total(counts);
    const heading = el("p", { class: "usage-total" }, el("strong", {}, `${number.format(sum)} tokens`),
      ` · ${provider} · last 24 hours`);
    const legend = el("ul", { class: "usage-legend" }, KINDS.map(([key, label]) =>
      el("li", {}, el("span", { class: "usage-swatch usage-" + key, "aria-hidden": "true" }),
        el("div", {}, label, " ", el("strong", {}, number.format(counts[key])),
          key === "cache_read" && sum ? el("small", {}, ` (${percent.format(counts[key] / sum)})`) : null))));
    return [heading, legend];
  }

  function hourly(data, rows, max, provider) {
    if (!rows.length) return el("p", { class: "usage-note" }, "No usage recorded for this selection.");
    const buckets = bins(data, rows);
    const first = formatHour(buckets[0][0]);
    const last = formatHour(buckets.at(-1)[0]);
    const range = el("p", { id: "usage-range", class: "usage-note" },
      `${first} to ${last} UTC. Edge hours may be partial. The scale stays fixed when you filter.`);
    const values = buckets.map(([hour, bin]) => [formatHour(hour),
      ...KINDS.map(([key]) => bin.collected ? number.format(bin[key]) : "—")]);
    const detail = el("details", {}, el("summary", {}, "Hourly counts"),
      table("Hourly token counts in UTC", ["Hour (UTC)", ...KINDS.map(([, label]) => label)], values));
    return [...usageTotals(buckets, provider), plot(buckets, max), range, detail];
  }

  function receiptCoverage(data) {
    const unknown = data.unknown_attempts;
    const recorded = data.recorded_attempts;
    if (recorded) {
      const providers = [...new Set([...Object.keys(recorded), ...Object.keys(unknown)])].sort();
      return providers.map((provider) => {
        const count = recorded[provider] || 0;
        const closed = count + (unknown[provider] || 0);
        return el("p", { class: "usage-note" }, `${number.format(count)} of ${number.format(closed)} closed `
          + `${name("provider", provider)} ${closed === 1 ? "attempt has" : "attempts have"} a token count.`);
      });
    }
    return Object.entries(unknown).sort().map(([provider, count]) => {
      const subject = `${number.format(count)} closed ${name("provider", provider)}`;
      return el("p", { class: "usage-note" }, count === 1 ? `${subject} attempt has no token count.`
        : `${subject} attempts have no token count.`);
    });
  }

  function outliers(data) {
    const rows = data.outliers.map((row) => [name("provider", row.provider), row.attempt,
      row.model || "Unknown", row.stage || "Unknown", number.format(row.tokens)]);
    return [el("h2", {}, "Attempt receipts"),
      el("p", { class: "usage-note" }, "Coverage is for all attempts closed in the last 24 hours."),
      ...receiptCoverage(data),
      rows.length ? table("Largest attempt receipts", ["Provider", "Attempt", "Model", "Stage", "Tokens"], rows)
        : el("p", { class: "usage-note" }, "No closed attempts with a recorded token count."),
    ];
  }

  function filters(rows, change) {
    return FILTERS.map(([key, label]) => {
      const values = [...new Set(rows.map((row) => valueOf(row, key)))].sort();
      const options = [el("option", { value: ALL }, "All"),
        ...values.map((value) => el("option", { value }, value === UNKNOWN ? "Unknown" : name(key, value)))];
      return el("label", {}, label, el("select", { "data-filter": key, onchange: change }, options));
    });
  }

  function render(data) {
    const chart = el("div", {});
    const max = Math.max(1, ...bins(data, data.hourly).map(([, bin]) => total(bin)));
    const update = () => {
      const selected = [...content.querySelectorAll("[data-filter]")].filter((select) => select.value !== ALL);
      const rows = data.hourly.filter((row) => selected.every((select) =>
        valueOf(row, select.dataset.filter) === select.value));
      const provider = selected.find((select) => select.dataset.filter === "provider");
      const providerLabel = provider ? provider.selectedOptions[0].textContent : "All providers";
      chart.replaceChildren(...[].concat(hourly(data, rows, max, providerLabel)));
    };
    const selected = new Map([...content.querySelectorAll("[data-filter]")]
      .map((select) => [select.dataset.filter, select.value]));
    const controls = filters(data.hourly, update);
    for (const control of controls) {
      const select = control.querySelector("select");
      const value = selected.get(select.dataset.filter);
      if ([...select.options].some((option) => option.value === value)) select.value = value;
    }
    content.replaceChildren(el("h2", {}, "Hourly tokens"),
      ...(data.native_status === "refreshing" ? usageMessage("Refreshing local token usage…") : []),
      el("div", { class: "usage-filters" }, controls), chart, ...outliers(data),
      el("p", { class: "usage-note" }, "Local Codex, Claude, and Antigravity logs cover the last 24 hours. Gaps mean no usage was recorded. "
        + "Unknown stage means no unique match to a recorded attempt. Attempt receipts are separate. "
        + "Quota points are unavailable without a matched, complete interval."));
    update();
  }

  function usageMessage(message, retry = false) {
    const status = el("p", { role: "status" }, message);
    return retry ? [status, el("button", { class: "chip", type: "button", onclick: load }, "Retry")] : [status];
  }

  function showingStatus() {
    return document.body.classList.contains("view-status");
  }

  async function load() {
    clearTimeout(pollTimer);
    if (!showingStatus() || !panel.open || content.dataset.loading) return;
    content.dataset.loading = "true";
    if (!content.hasChildNodes()) content.replaceChildren(...usageMessage("Loading token usage…"));
    try {
      const url = new URLSearchParams(location.search).has("mock") ? "usage-fixture.json" : "/__looks/usage";
      const response = await fetch(url, { cache: "no-store" });
      if (!response.ok) throw new Error(String(response.status));
      const data = await response.json();
      if (data.native_status === "pending" || data.native_status === "unavailable") {
        const pending = data.native_status === "pending";
        const message = pending ? "Reading local token usage…" : "Local token usage is unavailable.";
        content.replaceChildren(el("h2", {}, "Hourly tokens"), ...usageMessage(message, !pending), ...outliers(data));
      } else {
        render(data);
      }
      if (showingStatus() && panel.open && ["pending", "refreshing"].includes(data.native_status)) {
        pollTimer = setTimeout(load, POLL_MS);
      }
    } catch (error) {
      content.replaceChildren(...usageMessage("Token usage is unavailable.", true));
    } finally {
      delete content.dataset.loading;
    }
  }

  panel.addEventListener("toggle", load);
  let statusVisible = showingStatus();
  new MutationObserver(() => {
    const visible = showingStatus();
    if (visible === statusVisible) return;
    statusVisible = visible;
    load();
  }).observe(document.body, { attributes: true, attributeFilter: ["class"] });
})();
