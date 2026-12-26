// The Timetable's model: one /__looks/snapshot feed in, one board out. Pure; no page access.
// It holds only what the ledger records. A time or stage the feed lacks is left out, never guessed.
(function () {
  'use strict'
  const BANDS = ['owner', 'stuck', 'queued', 'progress', 'worker', 'landed'] // top to bottom
  const STATES = ['landed', 'running', 'queued', 'blocked', 'needs-david']   // the feed's, looks_public.STATES
  const STAGES = ['build', 'review', 'qa', 'design', ''] // the feed's, looks_public.CANONICAL_STAGES, or none
  const QUIET = ['silent', 'no-owner']                   // the feed's, looks_snapshot.QUIET
  const KINDS = ['epic', 'goal']                         // the only kinds the feed sends
  const MAX_TIME = 8.64e12       // seconds: the last moment a JavaScript Date holds (ECMA-262), so every time can be shown
  const MAX_HOURS = 7 * 24       // the feed draws 24 hours; past a week the hour lines have no room to be told apart
  const ASIDE = 48 * 3600        // seconds without an update before open work leaves the board (approved mock: two days)
  const NAME_ALL_UP_TO = 20      // open items; above this, work that is not held shows as a count per band (approved mock)
  const HOUR = 3600
  const FULL = 100               // percent; a quota reading above it is not one

  const moment = value => Number.isInteger(value) && Math.abs(value) <= MAX_TIME
  const time = value => value === null || moment(value)
  const absentOr = (value, known) => value === undefined || known.includes(value)
  const validItem = i => Number.isSafeInteger(i.id) && STATES.includes(i.state) && typeof i.title === 'string' &&
    typeof i.scope === 'string' && time(i.at) && time(i.filed) && time(i.asked ?? null) &&
    absentOr(i.quiet, QUIET) && absentOr(i.kind, KINDS)
  const validRun = r => Number.isSafeInteger(r.id) && STAGES.includes(r.stage) && time(r.started) && time(r.ended) &&
    typeof r.local === 'boolean'
  // Every row, card and dialog finds its item by ID, so two items cannot share one.
  const validItems = items => items.every(validItem) && new Set(items.map(item => item.id)).size === items.length
  // A window is [percent left, reset time, minutes]; null is unknown.
  const validWindow = w => Array.isArray(w) && (w[0] === null || Number.isFinite(w[0]) && w[0] >= 0 && w[0] <= FULL) && time(w[1])
  const validQuota = q => q === null || moment(q.at) && Array.isArray(q.windows) && q.windows.every(validWindow)
  const validHours = hours => Number.isInteger(hours) && hours > 0 && hours <= MAX_HOURS
  function check(feed) {
    if (!moment(feed.at) || !validHours(feed.hours) || !Array.isArray(feed.items) || !Array.isArray(feed.workers) ||
      !validItems(feed.items) || !feed.workers.every(validRun) || !validQuota(feed.quota)) {
      throw new Error('Unexpected snapshot shape')
    }
  }

  // [band, why, since]. `asked` is on a waiting row only while its question is unanswered; null is an unknown time.
  function placed(row, runs) {
    if (row.state === 'needs-david' && 'asked' in row) return ['owner', '', row.asked]
    if (row.kind) return null // a goal or epic is not a piece of work
    if (row.state === 'landed') return ['landed', '', row.at]
    if (row.state === 'blocked') return ['stuck', 'blocked', row.at]
    if (row.state === 'running' && row.quiet) return ['stuck', row.quiet, row.at]
    const live = runs.filter(run => run.ended === null && run.started !== null)
    if (row.state === 'running') return live.length ? ['worker', '', Math.min(...live.map(run => run.started))] : ['progress', '', row.at]
    return ['queued', row.state === 'needs-david' ? 'answered' : '', row.at]
  }

  function read(feed) {
    check(feed)
    const start = feed.at - feed.hours * HOUR
    const runs = feed.workers.filter(run => run.started !== null).sort((a, b) => a.started - b.started)
    const byItem = Map.groupBy(runs, run => run.id)
    const board = { at: feed.at, start, hours: feed.hours, quota: feed.quota, runs, aside: [], bands: {} }
    for (const band of BANDS) board.bands[band] = []
    for (const row of feed.items) {
      const own = byItem.get(row.id) || [], found = placed(row, own)
      if (!found) continue
      const [band, reason, since] = found
      const item = { id: row.id, title: row.title, scope: row.scope, filed: row.filed, band, reason, since, runs: own }
      if (band === 'landed') {
        if (since !== null && since >= start) board.bands.landed.push(item)
      } else if (band !== 'owner' && since !== null && feed.at - since > ASIDE) board.aside.push(item)
      else board.bands[band].push(item)
    }
    // Longest held first; an unknown time goes last.
    const older = (a, b) => (a.since ?? Infinity) - (b.since ?? Infinity) || a.id - b.id
    for (const list of [board.aside, ...Object.values(board.bands)]) list.sort(older)
    board.open = BANDS.filter(band => band !== 'landed').reduce((sum, band) => sum + board.bands[band].length, 0)
    board.folded = board.open > NAME_ALL_UP_TO
    return board
  }

  // The item as this board has it, set aside or not; undefined once it is on neither.
  const find = (board, id) => [...Object.values(board.bands).flat(), ...board.aside].find(item => item.id === id)

  // Items in another band than before, as { id, from, to }. An item seen for the first time has moved nowhere.
  function handoffs(before, after) {
    const was = new Map(BANDS.flatMap(band => before.bands[band].map(item => [item.id, band])))
    return BANDS.flatMap(band => after.bands[band].filter(item => was.has(item.id) && was.get(item.id) !== band)
      .map(item => ({ id: item.id, from: was.get(item.id), to: band })))
  }

  Object.assign(window.Timetable, { BANDS, read, find, handoffs })
})()
