// The Timetable's lines. x is time, y is the row the HTML already laid out. Only numbers and known class names
// go into this SVG; no ledger text does.
(function () {
  'use strict'
  const { words, isHeld, PHONE } = window.Timetable
  const HEAD = { owner: 6, stuck: 5.5, moving: 4.5, filed: 5, dot: 3.5 } // radius of a mark, px
  const UNTOUCHED = 600 // seconds: an item whose last update is this close to its filing has no earlier path to draw
  const LANE = { height: 7, gap: 600, wide: 8, phone: 5 }      // px per lane, seconds between two runs in it, most lanes
  const AXIS = 24                      // px above the first band, for the hours; matches --axis in timetable.css
  const TICK = { wide: 3, phone: 6 }   // hours between two hour lines
  const NEAR_NOW = 44                  // px an hour label keeps clear of the "now" label
  const DOT_FOOT = 11                  // px from the foot of a phone band to its dots, clear of the band's name
  const HOUR = 3600
  const $ = id => document.getElementById(id)
  const chart = $('chart'), bands = $('bands'), boardEl = $('board')
  const size = limits => limits[PHONE.matches ? 'phone' : 'wide']
  const tone = band => isHeld(band) ? band : band === 'queued' ? 'queued' : 'moving'

  function scale(board) {
    const style = getComputedStyle(boardEl), px = name => parseFloat(style.getPropertyValue(name))
    const x0 = px('--names'), x1 = boardEl.clientWidth - px('--ends')
    const x = t => x0 + (Math.max(t, board.start) - board.start) / (board.at - board.start) * (x1 - x0)
    return { x0, x1, x }
  }
  const middle = node => {
    const box = node.getBoundingClientRect()
    return box.top + box.height / 2 - boardEl.getBoundingClientRect().top
  }

  // Worker runs share a lane when they do not overlap. Past the last lane, runs join the lane that frees up first.
  function pack(runs, at) {
    const ends = [], most = size(LANE)
    return runs.map(run => {
      let lane = ends.findIndex(end => end + LANE.gap < run.started)
      if (lane < 0) lane = ends.length < most ? ends.length : ends.indexOf(Math.min(...ends))
      ends[lane] = run.ended ?? at
      return { ...run, lane }
    })
  }
  function lanes(board) {
    const box = bands.querySelector('.lanes')
    const own = new Set(board.folded ? [] : board.bands.worker.map(item => item.id)) // their open run is their row's line
    const runs = pack(board.runs.filter(run => !(run.ended === null && own.has(run.id))), board.at)
    box.style.height = `${(Math.max(-1, ...runs.map(run => run.lane)) + 1) * LANE.height}px`
    const top = box.getBoundingClientRect().top - boardEl.getBoundingClientRect().top
    return runs.map(run => ({ ...run, y: top + (run.lane + .5) * LANE.height }))
  }

  function hours(board, { x0, x1, x }, height) {
    const first = new Date(board.start * 1000)
    first.setMinutes(0, 0, 0)
    let svg = ''
    for (let t = first.getTime() / 1000 + HOUR; t < board.at; t += HOUR) {
      if (new Date(t * 1000).getHours() % size(TICK) || x(t) < x0 + NEAR_NOW / 2 || x(t) > x1 - NEAR_NOW) continue
      svg += `<path class="hour" d="M${x(t)},${AXIS}V${height}"/><text class="hour-text" x="${x(t)}" y="16">${words.clock(t)}</text>`
    }
    return svg + `<path class="playhead" d="M${x1},${AXIS - 4}V${height}"/><text class="hour-text now" x="${x1}" y="16">${words.clock(board.at)}</text>`
  }
  const runBar = (run, board, { x }) => {
    const live = run.ended === null, end = x(run.ended ?? board.at)
    return `<path class="run${live ? ' live' : ''}" d="M${x(run.started)},${run.y}H${Math.max(end, x(run.started) + 2)}"/>` +
      (live ? `<circle class="end moving" cx="${end}" cy="${run.y}" r="${HEAD.dot}"/>` : '')
  }
  // One item's recorded times joined up in steps: a ring where it was filed, along its own row, out to each worker run
  // and back. An item filed before the drawn day has no ring; its line starts at its first run.
  function trail(item, y, runs, board, { x }) {
    if (item.since === null || item.since < board.start) return ''
    const filed = item.filed !== null && item.filed >= board.start ? x(item.filed) : null
    let d = filed === null ? '' : `M${filed},${y}`, last = item.filed ?? board.start
    for (const run of runs.filter(one => one.id === item.id && one.ended !== null)) {
      const end = Math.min(run.ended, item.since)
      if (run.started < last || end <= run.started) continue
      d += `${d ? `H${x(run.started)}V` : `M${x(run.started)},`}${run.y}H${x(end)}V${y}`
      last = end
    }
    if (!d || last > item.since || item.since - (item.filed ?? 0) <= UNTOUCHED) return ''
    const ring = filed === null ? '' : `<circle cx="${filed}" cy="${y}" r="${HEAD.filed}"/>`
    return `<g class="trail ${item.band}" data-id="${item.id}"><path d="${d}H${x(item.since)}"/>${ring}</g>`
  }
  function mark(kind, x, y) {
    const r = HEAD[kind] || HEAD.moving
    if (kind === 'stuck') return `<rect class="end stuck" x="${x - r}" y="${y - r}" width="${2 * r}" height="${2 * r}"/>`
    return (kind === 'owner' ? `<circle class="ping" cx="${x}" cy="${y}" r="${r}"/>` : '') +
      `<circle class="end ${kind}" cx="${x}" cy="${y}" r="${r}"/>`
  }
  function held(item, y, board, { x1, x }) {
    const kind = tone(item.band)
    const line = item.since === null ? '' : `<path class="hold ${kind}" d="M${Math.min(x(item.since), x1 - 1)},${y}H${x1}"/>`
    return line + mark(kind, x1, y)
  }
  // A band that shows a count: one dot per item, at its recorded time.
  function dots(band, y, board, { x }) {
    return board.bands[band].filter(item => item.since !== null && item.since >= board.start)
      .map(item => `<circle class="dot ${band}" cx="${x(item.since)}" cy="${y}" r="${HEAD.dot}"/>`).join('')
  }

  function drawChart(board) {
    const at = scale(board), runs = lanes(board), height = boardEl.clientHeight
    let trails = '', lines = runs.map(run => runBar(run, board, at)).join('')
    for (const [band, list] of Object.entries(board.bands)) {
      const box = bands.querySelector(`[data-band="${band}"]`)
      for (const item of list) {
        const node = box.querySelector(`.row[data-id="${item.id}"]`)
        if (!node) continue
        trails += trail(item, middle(node), runs, board, at)
        lines += held(item, middle(node), board, at)
      }
      if (!box.classList.contains('folded') || band === 'worker') continue
      const foot = box.getBoundingClientRect().bottom - boardEl.getBoundingClientRect().top - DOT_FOOT
      lines += dots(band, PHONE.matches ? foot : middle(box.querySelector('.row')), board, at)
    }
    chart.setAttribute('viewBox', `0 0 ${boardEl.clientWidth} ${height}`)
    chart.innerHTML = hours(board, at, height) + trails + lines
    relight()
  }
  // Why an item's thin line is drawn: its row is hovered or focused, or its dialog is open. Nothing else draws one.
  const lit = { hover: null, focus: null, open: null }
  function relight() {
    for (const line of chart.querySelectorAll('.trail')) line.classList.toggle('lit', Object.values(lit).includes(line.dataset.id))
  }
  function light(why, id) {
    lit[why] = id == null ? null : String(id)
    relight()
  }

  Object.assign(window.Timetable, { drawChart, light, middle, nowLine: board => scale(board).x1 })
})()
