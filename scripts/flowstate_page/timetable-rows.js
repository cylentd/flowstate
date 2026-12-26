// The Timetable's words: header, bands and rows. HTML lays them out; timetable-chart.js then reads where they are.
(function () {
  'use strict'
  const { BANDS, words, find } = window.Timetable
  const { el } = window.Looks
  const PHONE = matchMedia('(max-width: 760px)') // matches timetable-phone.css
  const SHOWN = { wide: 10, phone: 4 }  // named rows per held band before the rest fold into one row
  const CARDS = 3                       // question cards in the header, as in the approved mockup; every waiting item also has a row
  const QUOTA_FRESH = 30 * 60           // seconds before a quota reading says when it was seen
  const size = limits => limits[PHONE.matches ? 'phone' : 'wide']
  const isHeld = band => band === 'owner' || band === 'stuck'
  const $ = id => document.getElementById(id)

  const age = (item, board) => item.since === null ? '' : words.span(board.at - item.since)
  function meta(item) {
    const { place } = words.label(item)
    return item.reason ? `${words.REASONS[item.reason]} ${place}` : place
  }

  // key: how a redraw or a closed dialog finds this row again.
  function row(kind, key, texts, more) {
    const [title, small, time] = texts
    return el('button', { type: 'button', class: `row ${kind}`, 'data-key': key, ...more },
      el('b', {}, title), el('small', {}, small), el('time', {}, time))
  }
  function named(item, board) {
    const { title } = words.label(item)
    return row(item.band, `item-${item.id}`, [title, meta(item), age(item, board)], { 'data-id': String(item.id), title })
  }
  function counted(band, list, board) {
    if (!list.length) return row('count none', `list-${band}`, [words.none, '', ''], { disabled: true })
    const landed = band === 'landed'
    return row(`count ${band}`, `list-${band}`, [words.counted[band](list.length), landed ? words.inDay(board.hours) : words.longest,
      landed ? '' : age(list[0], board)], { 'data-list': band })
  }
  // One item over the limit keeps its row: a row that says "1 more" would take the same space.
  function held(band, list, board) {
    const limit = size(SHOWN), cut = list.length > limit + 1 ? limit : list.length, rest = list.slice(cut)
    const rows = list.slice(0, cut).map(item => named(item, board))
    if (rest.length) rows.push(row(`count more ${band}`, `list-${band}`,
      [words.more[band](rest.length), words.longest, age(rest[0], board)], { 'data-list': band }))
    return rows
  }
  function bandOf(band, board) {
    const list = board.bands[band], folds = band === 'landed' || !isHeld(band) && board.folded
    const rows = !list.length || folds ? [counted(band, list, board)]
      : isHeld(band) ? held(band, list, board) : list.map(item => named(item, board))
    return el('section', { class: `band ${band}${folds || !list.length ? ' folded' : ''}`, 'data-band': band },
      el('h2', { class: 'band-name' }, words.BANDS[band], list.length && !folds ? el('small', {}, String(list.length)) : null),
      el('div', { class: 'rows' }, rows), band === 'worker' ? el('div', { class: 'lanes' }) : null)
  }

  function card(item, board) {
    const { title, place } = words.label(item)
    return el('li', {}, el('a', { class: 'decision', href: `${location.pathname}#${item.id}`, 'data-answer': String(item.id),
      'data-key': `card-${item.id}` },
      el('b', {}, title), el('small', {}, [place, age(item, board)].filter(Boolean).join(', '))))
  }
  // The rest are never left unsaid: a button counts the questions past the cards and lists them all.
  function moreCards(rest) {
    return el('li', { class: 'more-cards' }, el('button', { type: 'button', class: 'decision', 'data-key': 'more-cards',
      'data-list': 'owner' }, words.moreCards(rest)))
  }
  function headline(...counts) {
    $('headline').replaceChildren(...words.headline(...counts).flatMap(([text, tone], at) =>
      [at ? ' ' : '', tone ? el('span', { class: tone }, text) : text]))
  }
  function quotaLine(board) {
    $('quota').textContent = words.quota(board.quota, Date.now() / 1000, QUOTA_FRESH)
  }
  function header(board) {
    const { owner, stuck, progress, worker } = board.bands
    headline(owner.length, stuck.length, progress.length + worker.length)
    const rest = owner.length - CARDS
    $('decisions').replaceChildren(...owner.slice(0, CARDS).map(item => card(item, board)),
      ...(rest > 0 ? [moreCards(rest)] : []))
    $('updated').textContent = words.updated(board.at)
    quotaLine(board)
    $('aside').hidden = !board.aside.length
    $('aside').textContent = words.aside(board.aside.length)
  }

  // Focuses the row or card with this key. When it is gone, the item's other place on the page, then the row that
  // counts its band, then the view's own button: focus never drops to the page body.
  function focusOn(key, board) {
    const id = key.split('-')[1], item = board && find(board, Number(id))
    const keys = item ? [key, `item-${id}`, `card-${id}`, `list-${item.band}`] : [key]
    const shown = keys.map(one => document.querySelector(`#timetable [data-key="${one}"]`))
      .find(node => node && !node.disabled && node.getClientRects().length)
    const target = shown || $('nav-timetable')
    target.focus({ preventScroll: true })
  }

  // Draws all words, keeping keyboard focus on the row or card that had it.
  function rows(board) {
    const focused = document.activeElement?.dataset.key
    header(board)
    $('bands').replaceChildren(...BANDS.map(band => bandOf(band, board)))
    if (focused) focusOn(focused, board)
  }

  Object.assign(window.Timetable, { rows, quotaLine, focusOn, meta, age, isHeld, PHONE })
})()
