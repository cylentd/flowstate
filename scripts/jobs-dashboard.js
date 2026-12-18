// Renders the baked-in snapshot D. Order on the page follows the reader's questions:
// is anything broken and why, what is running now, then every job by group.

const esc = (s) => String(s ?? '').replace(/[&<>"]/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;'}[c]));
const MIN = 60000, HOUR = 60 * MIN, DAY = 24 * HOUR;
const LOCALE = 'en-US';

// ---------------------------------------------------------------- time words
function span(ms){
  const m = Math.abs(ms) / MIN;
  if (m < 1) return 'under a minute';
  if (m < 90) return `${Math.round(m)} min`;
  const h = m / 60;
  if (h < 36) return `${Math.round(h)} h`;
  const d = h / 24;
  return `${d < 10 ? d.toFixed(1) : Math.round(d)} days`;
}
const ago = (iso) => `${span(Date.now() - new Date(iso))} ago`;
function until(iso){
  const ms = new Date(iso) - Date.now();
  return ms <= 0 ? 'due now' : `in ${span(ms)}`;
}
// "Today 5:50 AM", "Tomorrow 2:30 PM", "Tue 5:30 PM", "Sep 8 10:43 PM"
function at(iso){
  const d = new Date(iso);
  const midnight = new Date(); midnight.setHours(0, 0, 0, 0);
  const diff = Math.floor((d - midnight) / DAY);
  const day = diff === 0 ? 'Today' : diff === 1 ? 'Tomorrow' : diff === -1 ? 'Yesterday'
    : Math.abs(diff) < 7 ? d.toLocaleDateString(LOCALE, {weekday: 'short'})
    : d.toLocaleDateString(LOCALE, {month: 'short', day: 'numeric'});
  return `${day} ${d.toLocaleTimeString(LOCALE, {hour: 'numeric', minute: '2-digit'})}`;
}

// ---------------------------------------------------------------- verdicts
const pill = (cls, word) => `<span class="pill ${cls}">${esc(word)}</span>`;
const anchor = (name) => 'issue-' + String(name).toLowerCase().replace(/[^a-z0-9]+/g, '-');

function jobStatus(j){
  if (j.faults.length) return ['bad', j.failed ? 'Failed' : 'Problem'];
  if (j.state === 'Running') return ['run', 'Running'];
  if (!j.lastRunIso) return ['off', 'Not run yet'];
  return ['ok', 'OK'];
}

function collectIssues(){
  const issues = [];
  for (const j of D.jobs) {
    if (j.faults.length) issues.push({name: j.name, group: j.group, status: jobStatus(j), why: j.faults, tail: j.tail});
  }
  return issues;
}

// ---------------------------------------------------------------- header
function header(issues){
  const age = Date.now() - new Date(D.generated);
  const snapCls = age < 20 * MIN ? '' : age < HOUR ? 'warn' : 'bad';
  const verdict = issues.length
    ? `<p class="verdict bad">${issues.length} ${issues.length === 1 ? 'thing needs' : 'things need'} attention</p>`
    : `<p class="verdict ok">All ${D.jobs.length} jobs healthy</p>`;
  return `<header class="top">
    <h1>Scheduled jobs</h1>
    ${verdict}
    <p class="snap ${snapCls}">Checked ${esc(ago(D.generated))} · rechecks every 15 min${snapCls ? '. Times below may be out of date.' : ''}</p>
  </header>`;
}

function attention(issues){
  if (!issues.length) return '';
  const cards = issues.map(i => {
    const t = i.tail;
    const log = t ? `<div class="log">
        <div class="log-head"><span>${t.lines.length === t.total ? `Whole log, ${t.total} ${t.total === 1 ? 'line' : 'lines'}` : `Last ${t.lines.length} of ${t.total} log lines`}</span>
          <span class="mono">${esc(t.path)}</span></div>
        <pre>${esc(t.lines.join('\n'))}</pre>
      </div>` : '';
    return `<article class="issue" id="${anchor(i.name)}">
      <div class="issue-head">${pill(...i.status)}<h3>${esc(i.name)}</h3><span class="issue-group">${esc(i.group)}</span></div>
      <ul class="why">${i.why.map(w => `<li>${esc(w)}</li>`).join('')}</ul>
      ${log}
    </article>`;
  }).join('');
  return `<section class="section"><div class="section-head"><h2>Needs attention</h2></div>${cards}</section>`;
}

function runningNow(){
  const running = D.jobs.filter(j => j.state === 'Running').map(j =>
    `<li>${pill('run', 'Running')}<span class="what">${esc(j.name)}</span>
      <span class="when">${j.lastRunIso ? `since ${esc(at(j.lastRunIso).replace(/^(Today|Tomorrow|Yesterday)/, w => w.toLowerCase()))}` : ''}</span></li>`);
  for (const p of D.ports || []) {
    running.push(`<li>${pill('run', 'Serving')}<span class="what"><a href="http://localhost:${p.port}" target="_blank" rel="noopener">localhost:${p.port}</a></span>
      <span class="when">${esc(p.name)}, pid ${esc(p.pid_)}</span></li>`);
  }
  const next = D.jobs.filter(j => j.nextRunIso).sort((a, b) => new Date(a.nextRunIso) - new Date(b.nextRunIso)).slice(0, 4)
    .map(j => `<li><span class="what">${esc(j.name)}</span><span class="when">${esc(until(j.nextRunIso))} · ${esc(at(j.nextRunIso))}</span></li>`);
  return `<section class="section">
    <div class="section-head"><h2>Right now</h2></div>
    <div class="now">
      <div class="box"><h3>Running</h3><ul class="list">${running.join('') || '<li class="empty">Nothing is running.</li>'}</ul></div>
      <div class="box"><h3>Starting next</h3><ul class="list">${next.join('') || '<li class="empty">Nothing scheduled.</li>'}</ul></div>
    </div>
  </section>`;
}

// ---------------------------------------------------------------- job table
function lastRunCell(j){
  if (!j.lastRunIso) return `<div class="t1 dim">Never</div>`;
  if (j.state === 'Running' && !j.nextRunIso) return `<div class="t1">${esc(at(j.lastRunIso))}</div><div class="t2">started, up ${esc(span(Date.now() - new Date(j.lastRunIso)))}</div>`;
  return `<div class="t1">${esc(at(j.lastRunIso))}</div>
    <div class="t2 ${j.failed ? 'bad' : ''}">${esc(ago(j.lastRunIso))}${j.failed ? ' · failed' : ''}</div>`;
}
function nextRunCell(j){
  if (!j.nextRunIso) return j.schedule === 'Always on'
    ? `<div class="t1 dim">None</div><div class="t2">runs nonstop</div>`
    : `<div class="t1 dim">Not scheduled</div>`;
  return `<div class="t1">${esc(until(j.nextRunIso))}</div><div class="t2">${esc(at(j.nextRunIso))}</div>`;
}
const rowId = (name) => 'job-' + slug(name);
function jobRow(j){
  const [cls, word] = jobStatus(j);
  return `<div class="row" id="${rowId(j.name)}">
    <div class="cell">${pill(cls, word)}</div>
    <div class="cell">
      <div class="name">${esc(j.name)}${j.owner !== 'agent-config' ? `<span class="owner">from ${esc(j.owner)}</span>` : ''}</div>
      <div class="blurb">${esc(j.blurb)}</div>
      ${j.faults.length ? `<a class="flag" href="#${anchor(j.name)}">What went wrong</a>` : ''}
    </div>
    <div class="cell" data-k="Last run">${lastRunCell(j)}</div>
    <div class="cell" data-k="Next run">${nextRunCell(j)}</div>
    <div class="cell" data-k="Schedule"><div class="t1">${esc(j.schedule)}</div>${j.expires ? `<div class="t2">until ${esc(j.expires)}</div>` : ''}</div>
  </div>`;
}

function groups(issues){
  const order = [];
  for (const j of D.jobs) if (!order.includes(j.group)) order.push(j.group);
  const hurt = (g) => issues.some(i => i.group === g);
  order.sort((a, b) => hurt(b) - hurt(a));   // stable: groups with problems first, else declared order
  return order.map(g => {
    const jobs = D.jobs.filter(j => j.group === g);
    const n = issues.filter(i => i.group === g).length;
    // The tab already names the group, so the panel opens on the summary, not a repeat of it.
    return {id: slug(g), label: g, problems: n, html: `<section class="section">
      <p class="section-sum">${jobs.length} ${jobs.length === 1 ? 'job' : 'jobs'} · ${n ? `<span class="bad">${n} ${n === 1 ? 'problem' : 'problems'}</span>` : 'all healthy'}</p>
      <div class="box jobs" role="table">
        <div class="row head" role="row"><div class="cell">Status</div><div class="cell">Job</div><div class="cell">Last run</div><div class="cell">Next run</div><div class="cell">Schedule</div></div>
        ${jobs.map(jobRow).join('')}
      </div>
    </section>`};
  });
}

// ---------------------------------------------------------------- work tab
// What every Lead and branch is doing, in the order Owner asks: what waits on him,
// what is running, what branches are open, how long lands take. A source that does not
// exist yet reads "none yet"; one that exists and holds nothing reads as a plain fact.
const arr = (v) => v == null ? [] : Array.isArray(v) ? v : [v];
const repoPill = (r) => `<span class="pill off repo">${esc(r)}</span>`;
const NEEDS = {'needs-david': ['warn', 'Needs Owner'], blocked: ['bad', 'Blocked']};
const BRANCH_STATE = {ready: ['ok', 'Ready'], dirty: ['warn', 'Dirty'], 'base dirty': ['warn', 'Base dirty'], parked: ['off', 'Parked'], empty: ['off', 'Empty']};
const LAND_MIN_N = 5;     // fewer lands than this and a median says nothing
const NONE_YET = '<li class="empty">none yet</li>';
const workBox = (title, lis, sum) => `<section class="section work">
  <div class="section-head"><h2>${title}</h2>${sum ? `<span class="section-sum">${sum}</span>` : ''}</div>
  <div class="box"><ul class="list">${lis}</ul></div>
</section>`;

// A ledger that exists but cannot be parsed is not "none yet": say so.
const LEDGER_BAD = '<li class="empty">ledger unreadable</li>';
const ledgerGap = (led) => led.error ? LEDGER_BAD : NONE_YET;

function needsOwner(items, known, gap){
  const rows = items.filter(i => NEEDS[i.state])
    .sort((a, b) => (a.state === b.state ? 0 : a.state === 'needs-david' ? -1 : 1) || new Date(a.updated) - new Date(b.updated));
  const lis = !known ? gap : rows.map(i => `<li>${repoPill(i.repo)}${pill(...NEEDS[i.state])}
    <span class="what">${esc(i.title)}</span><span class="when">${esc(i.note || (i.updated ? `updated ${ago(i.updated)}` : ''))}</span></li>`).join('')
    || '<li class="empty">Nothing needs Owner.</li>';
  return {count: rows.length, html: workBox('Needs Owner', lis)};
}

function runningWork(items, conductors, known, gap){
  const running = items.filter(i => i.state === 'running');
  const repos = [...new Set([...conductors.map(c => c.repo), ...running.map(i => i.repo)])].sort();
  const lis = !known ? gap : repos.map(r => {
    const c = conductors.find(x => x.repo === r);
    const head = `<li class="work-repo">${repoPill(r)}${c
      ? `${pill('run', 'Lead')}<span class="when">${c.session ? `${esc(c.session)}, ` : ''}seen ${esc(ago(c.seen))}</span>`
      : `${pill('off', 'No Lead')}`}</li>`;
    const rows = running.filter(i => i.repo === r).map(i => `<li class="work-item">${pill('run', 'Running')}
      <span class="what">${esc(i.title)}</span><span class="when">${esc(i.owner || 'unowned')} · ${esc(i.started ? span(Date.now() - new Date(i.started)) : 'age unknown')}</span></li>`);
    return head + rows.join('');
  }).join('') || '<li class="empty">Nothing is running.</li>';
  return workBox('Running', lis);
}

function openBranches(b){
  if (b.error) return workBox('Open branches', `<li class="empty">Could not read branches: ${esc(b.error)}</li>`);
  const lis = arr(b.rows).map(r => {
    const waits = r.state.startsWith('waits');
    const [cls, word] = waits ? ['warn', 'Waits'] : BRANCH_STATE[r.state] || ['off', r.state];
    return `<li>${repoPill(r.repo)}${pill(cls, word)}<span class="what mono">${esc(r.branch)}</span>
      <span class="when">${esc([waits ? r.state : '', r.where !== '-' ? r.where : '', r.age].filter(Boolean).join(' · '))}</span></li>`;
  }).join('') || '<li class="empty">No open branches.</li>';
  const c = b.counts || {};
  const sum = ['ready', 'dirty', 'waits', 'empty', 'parked'].map(k => `${c[k] || 0} ${k}`).join(' · ');
  return workBox('Open branches', lis, esc(sum));
}

function landTimes(l){
  const lis = arr(l.groups).map(g => `<li>${repoPill(g.repo)}<span class="what">${esc(g.kind)}</span>
    <span class="when">${g.n < LAND_MIN_N ? `${esc(g.n)} of ${LAND_MIN_N} lands, no data yet` : `${esc(g.n)} lands · median ${esc(g.median)} min`}</span></li>`).join('')
    || NONE_YET;
  return workBox('Land times', lis, 'median of the last 10 lands');
}

function workTab(){
  const w = D.work || {};
  const led = w.ledger || {};
  const items = arr(led.items), conductors = arr(led.conductors);
  const known = led.present && !led.error, gap = ledgerGap(led);
  const need = needsOwner(items, known, gap);
  return {id: 'work', label: 'Work', problems: need.count, html: need.html +
    runningWork(items, conductors, known, gap) +openBranches(w.branches || {rows: []}) + landTimes(w.lands || {})};
}

// ---------------------------------------------------------------- tabs
// Overview plus one tab per group, so a group is a click away instead of a scroll.
// The open tab lives in the URL hash, which the page's 5-minute self-reload keeps.
const slug = (s) => String(s).toLowerCase().replace(/[^a-z0-9]+/g, '-');

function tabs(panels){
  const bar = panels.map(p => `<button class="tab" role="tab" id="tab-${p.id}" aria-controls="panel-${p.id}" data-tab="${p.id}">${esc(p.label)}${p.problems ? `<span class="tab-count">${p.problems}</span>` : ''}</button>`).join('');
  const bodies = panels.map(p => `<div class="panel" role="tabpanel" id="panel-${p.id}" aria-labelledby="tab-${p.id}">${p.html}</div>`).join('');
  return `<nav class="tabs" role="tablist" aria-label="Job groups">${bar}</nav>${bodies}`;
}

function openTab(id, focus){
  const all = [...document.querySelectorAll('.tab')];
  const target = all.find(t => t.dataset.tab === id) || all[0];
  for (const t of all) {
    const on = t === target;
    t.setAttribute('aria-selected', String(on));
    t.tabIndex = on ? 0 : -1;
    document.getElementById(`panel-${t.dataset.tab}`).hidden = !on;
  }
  if (focus) target.focus();
  history.replaceState(null, '', '#' + target.dataset.tab);
}

function wireTabs(){
  const bar = document.querySelector('.tabs');
  bar.addEventListener('click', e => { const t = e.target.closest('.tab'); if (t) openTab(t.dataset.tab); });
  bar.addEventListener('keydown', e => {
    const all = [...bar.querySelectorAll('.tab')];
    const i = all.indexOf(document.activeElement);
    const step = {ArrowRight: 1, ArrowLeft: -1}[e.key];
    if (i < 0 || !step) return;
    e.preventDefault();
    openTab(all[(i + step + all.length) % all.length].dataset.tab, true);
  });
  // "What went wrong" points at a card on Overview: switch there, then scroll to it.
  document.addEventListener('click', e => {
    const a = e.target.closest('a.flag');
    if (!a) return;
    e.preventDefault();
    openTab('overview');
    document.querySelector(a.getAttribute('href')).scrollIntoView({block: 'start'});
  });
  // A run in the week view points at its job's row in the same tab. Scrolled by hand
  // so the URL hash keeps naming the tab, which is what a reload reopens.
  document.addEventListener('click', e => {
    const a = e.target.closest('a.cal-run, a.cal-every');
    if (!a) return;
    e.preventDefault();
    const row = document.querySelector(a.getAttribute('href'));
    row.firstElementChild.scrollIntoView({block: 'center'});   // the row itself is display:contents, no box
    row.classList.remove('lit'); void row.offsetWidth; row.classList.add('lit');
  });
  openTab(location.hash.slice(1) || 'overview');
}

// ---------------------------------------------------------------- page
function render(){
  const app = document.getElementById('app');
  if (!D) { app.innerHTML = '<header class="top"><h1>Scheduled jobs</h1><p class="verdict bad">No data. Run jobs-dashboard.ps1.</p></header>'; return; }
  const issues = collectIssues();
  document.title = issues.length ? `(${issues.length}) Scheduled Jobs` : 'Scheduled Jobs';
  // No count on Overview: the headline above the tabs already gives the total.
  const overview = {id: 'overview', label: 'Overview', problems: 0, html: attention(issues) + runningNow()};
  app.innerHTML = header(issues) + tabs([overview, workTab(), ...groups(issues)]) +
    `<footer class="foot">Snapshot from ${esc(D.host)}, written by the agent-jobs-dashboard job. Regenerate now:
      <code>powershell -File $env:FLOWSTATE_HOME\\scripts\\jobs-dashboard.ps1 -Open</code></footer>`;
  wireTabs();
}
render();
