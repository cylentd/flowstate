// The Timetable's state and wiring: reads the snapshot, draws it, and answers clicks. Read-only.
(function () {
  'use strict'
  const T = window.Timetable, { words } = T
  const POLL = 60_000    // ms between reads while the Timetable is on screen
  const TICK = 5_000     // ms between checks that a quota window is still open; the feed need not answer for one to end
  const TIMEOUT = 30_000 // ms before a read counts as failed; the feed answers in about half a second
  const $ = id => document.getElementById(id)
  const root = $('timetable')
  // board: the newest read that passed its checks. drawn: the last one that reached the page whole.
  let board = null, drawn = null, places = new Map(), loading = false

  function paint(moves) {
    T.handoff.stop()
    T.rows(board)
    T.drawChart(board)
    T.handoff.play(moves, places, board)
    places = T.handoff.positions(board)
    T.syncSheet(board)
  }
  // A board that cannot be drawn gives way to the last that was, whether it was read on screen or behind Questions.
  function draw(moves = []) {
    try {
      paint(moves)
      drawn = board
    } catch {
      board = drawn
      if (board) paint([])
      fail()
    }
  }
  function fail() {
    if (!board) $('headline').textContent = words.name
    $('alert').textContent = board ? words.failedLater(board.at) : words.failedFirst
    $('alert').hidden = false
  }
  async function refresh() {
    if (loading) return
    loading = true
    if (!board) $('headline').textContent = words.loading
    try {
      const reply = await fetch('/__looks/snapshot', { cache: 'no-store', redirect: 'error', signal: AbortSignal.timeout(TIMEOUT) })
      if (!reply.ok) throw new Error(`Snapshot answered ${reply.status}`)
      const next = T.read(await reply.json()), moves = board ? T.handoffs(board, next) : []
      root.classList.toggle('opening', !board)
      board = next
      $('alert').hidden = true
      if (!root.hidden) draw(moves)
    } catch {
      fail()
    } finally {
      loading = false
    }
  }

  function open({ dataset }) {
    if (dataset.id) T.openItem(Number(dataset.id), board)
    else T.openList(dataset.list, board)
  }
  root.addEventListener('click', event => {
    const link = event.target.closest('[data-answer]'), row = event.target.closest('#bands .row, #decisions [data-list]')
    if (link && !(event.ctrlKey || event.metaKey || event.shiftKey)) {
      event.preventDefault()
      T.answer(Number(link.dataset.answer))
    }
    if (row) open(row)
  })
  for (const [why, on, off] of [['hover', 'pointerover', 'pointerout'], ['focus', 'focusin', 'focusout']]) {
    $('bands').addEventListener(on, event => T.light(why, event.target.closest('.row')?.dataset.id))
    $('bands').addEventListener(off, () => T.light(why, null))
  }
  $('refresh').onclick = refresh
  $('ask-ea').onclick = () => T.copy(words.askAll, $('said'))
  $('aside').onclick = () => T.openList('aside', board)

  const showing = () => !root.hidden && document.visibilityState === 'visible'
  addEventListener('resize', () => { if (board && !root.hidden) draw() })
  document.addEventListener('visibilitychange', () => { if (showing()) refresh() })
  setInterval(() => { if (showing()) refresh() }, POLL)
  setInterval(() => { if (board && showing()) T.quotaLine(board) }, TICK)

  // looks-views.js calls this each time the Timetable comes on screen.
  T.shown = () => { if (board) draw(); refresh() }
  T.refocus = key => T.focusOn(key, board)
})()
