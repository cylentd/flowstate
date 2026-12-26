// A handoff: an item that changed band since the last refresh falls down the now line, then its row lights up.
// Only the drop moves, and only on the line, so it never covers a row.
(function () {
  'use strict'
  const { middle, nowLine, words } = window.Timetable
  const { el } = window.Looks
  const FALL = 1100    // ms from one band to the next
  const STAGGER = 260  // ms between two drops
  const HOT = 3000     // ms a landed row stays lit; matches the .hot animation in timetable.css
  const MOST = 6       // drops in one refresh; a busier refresh shows the first six and simply redraws the rest
  const still = matchMedia('(prefers-reduced-motion: reduce)')
  const boardEl = document.getElementById('board'), bands = document.getElementById('bands')
  let running = []

  // The item's own row, or the row that counts its band.
  const rowOf = (id, band) => bands.querySelector(`[data-band="${band}"] .row[data-id="${id}"]`) ||
    bands.querySelector(`[data-band="${band}"] .row.count`)
  // Where each item is now, so the next refresh knows where it fell from.
  function positions(board) {
    const places = new Map()
    for (const [band, list] of Object.entries(board.bands)) for (const item of list) {
      const row = rowOf(item.id, band)
      if (row) places.set(item.id, middle(row))
    }
    return places
  }

  function stop() {
    for (const { animation, drop, land } of running) { animation.cancel(); drop.remove(); land() }
    running = []
  }
  // A counted band has no row for the item, so its count shows the title for a moment.
  function light(row, item) {
    const name = row.querySelector('b'), count = name.textContent
    row.classList.add('hot')
    if (!row.dataset.id) name.textContent = words.label(item).title
    setTimeout(() => {
      row.classList.remove('hot')
      if (!row.dataset.id) name.textContent = count
    }, HOT)
  }
  function fall({ id, to }, n, item, from, board) {
    const row = rowOf(id, to), goal = middle(row), own = Boolean(row.dataset.id)
    const drop = el('i', { class: `drop ${to}${goal < from ? ' up' : ''}` })
    drop.style.left = `${nowLine(board)}px`
    if (own) row.style.visibility = 'hidden'
    boardEl.append(drop)
    const animation = drop.animate([{ transform: `translateY(${from}px)` }, { transform: `translateY(${goal}px)` }],
      { duration: FALL, delay: n * STAGGER, fill: 'both', easing: 'cubic-bezier(.45, 0, .3, 1)' })
    const land = () => { row.style.visibility = '' }
    running.push({ animation, drop, land })
    animation.onfinish = () => {
      drop.remove()
      land()
      if (row.isConnected && !row.classList.contains('hot')) light(row, item)
    }
  }
  function play(moves, places, board) {
    if (still.matches) return
    const items = new Map(Object.values(board.bands).flat().map(item => [item.id, item]))
    moves.filter(move => places.has(move.id) && rowOf(move.id, move.to)).slice(0, MOST)
      .forEach((move, n) => fall(move, n, items.get(move.id), places.get(move.id), board))
  }

  window.Timetable.handoff = { positions, play, stop }
})()
