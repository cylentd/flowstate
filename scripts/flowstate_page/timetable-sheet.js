// The Timetable's one dialog: an item's recorded times, or the list behind a count. Its buttons sit in a footer
// outside the scrolling part, so Close is always on screen.
(function () {
  'use strict'
  const { words, meta, age, find } = window.Timetable
  const { el } = window.Looks
  const sheet = document.getElementById('sheet')
  const END = 2 // px of slack when deciding that a list is scrolled to its end
  let opener = ''
  let shown = null // what the open dialog shows: { source: board => its data, seen: as last drawn, again: board => redraw }

  async function copy(text, status) {
    try {
      await navigator.clipboard.writeText(text)
      status.textContent = words.copied
    } catch {
      status.textContent = words.byHand + text
    }
  }

  // data-part: how a redraw finds the control that had keyboard focus.
  const button = (part, text, onclick, name) => el('button', { type: 'button', class: name, 'data-part': part, onclick }, text)
  function show(kind, top, body, actions) {
    const held = sheet.contains(document.activeElement) ? document.activeElement.dataset.part : ''
    const close = button('close', words.close, () => sheet.close())
    const scroll = el('div', { class: 'scroll', tabindex: '0', 'data-part': 'scroll' }, body)
    const fade = () => scroll.classList.toggle('more', scroll.scrollTop + scroll.clientHeight < scroll.scrollHeight - END)
    scroll.addEventListener('scroll', fade)
    sheet.className = `sheet ${kind}`
    sheet.replaceChildren(el('header', {}, top), scroll,
      el('footer', {}, actions, close))
    if (sheet.open) {
      const again = sheet.querySelector(`[data-part="${held}"]`) || close
      again.focus({ preventScroll: true })
    } else {
      opener = document.activeElement?.dataset.key || ''
      sheet.showModal()
    }
    fade()
  }
  // The read's own time is part of it: elapsed times count up to it, even when the item itself has not changed.
  const seenAs = (source, board) => JSON.stringify([board.at, source(board)])
  function track(source, board, again) {
    shown = { source, seen: seenAs(source, board), again }
  }
  // After a refresh: redraws an open dialog, so its times are current and it never offers an action that is over.
  function syncSheet(board) {
    if (!sheet.open || seenAs(shown.source, board) === shown.seen) return
    const status = () => sheet.querySelector('[role="status"]')
    const top = sheet.querySelector('.scroll').scrollTop, said = status()?.textContent
    shown.again(board)
    sheet.querySelector('.scroll').scrollTop = top
    if (said && status()) status().textContent = said
  }

  function times(item, board) {
    const when = t => words.moment(t, board.at), line = (name, text, length = '') =>
      el('li', {}, el('b', {}, name), el('span', {}, text), el('time', {}, length))
    const list = item.filed === null ? [] : [line(words.trail.filed, when(item.filed))]
    for (const run of item.runs) list.push(line(words.STAGES[run.stage] + (run.local ? words.trail.here : ''),
      `${when(run.started)} to ${run.ended === null ? words.trail.running : when(run.ended)}`,
      words.span((run.ended ?? board.at) - run.started)))
    if (item.band !== 'worker' && item.since !== null) {
      list.push(line(words.trail[item.band] || words.trail.other, when(item.since), age(item, board)))
    }
    return list
  }
  const heading = (state, item) => [el('p', { class: 'sheet-state' }, state), el('h2', { id: 'sheet-title' }, words.label(item).title),
    el('p', {}, meta(item))]
  // last: the item as last seen, for a dialog whose item has left the board.
  function openItem(id, board, last) {
    const item = find(board, id)
    track(now => find(now, id), board, now => openItem(id, now, item || last))
    window.Timetable.light('open', id)
    if (!item) return show('gone', heading(words.gone, last), null, null)
    const said = el('p', { role: 'status' })
    const answer = () => { sheet.close(); window.Timetable.answer(id) }
    const actions = [said, item.band === 'owner' ? button('answer', words.answer, answer, 'primary') : null,
      item.band === 'landed' ? null : button('copy', words.copy, () => copy(words.askOne(item), said))]
    show(item.band, heading(words.BANDS[item.band], item), el('ul', { class: 'times' }, times(item, board)), actions)
  }
  // name: a band, or 'aside' for the items set aside.
  function openList(name, board) {
    const aside = name === 'aside', source = now => aside ? now.aside : now.bands[name], items = source(board)
    track(source, board, now => openList(name, now))
    window.Timetable.light('open', null)
    show(aside ? 'stuck' : name, el('h2', { id: 'sheet-title' }, aside ? words.asideTitle : words.counted[name](items.length)),
      el('ul', { class: 'inside' }, items.length ? items.map(item => el('li', {},
        el('button', { type: 'button', 'data-part': `inside-${item.id}`, onclick: () => openItem(item.id, board, item) },
          el('b', {}, words.label(item).title), el('small', {}, meta(item)), el('time', {}, age(item, board))))) : el('li', {}, words.none)))
  }

  sheet.addEventListener('click', event => { if (event.target === sheet) sheet.close() })
  sheet.addEventListener('close', () => {
    window.Timetable.light('open', null)
    // A redraw can remove the opener. Restore it by key only if focus is still
    // stranded when the queued close event runs. Another control may already have it.
    if (opener && (document.activeElement === document.body || sheet.contains(document.activeElement))) {
      window.Timetable.refocus(opener)
    }
    sheet.replaceChildren()
  })

  Object.assign(window.Timetable, { openItem, openList, syncSheet, copy, closeSheet: () => sheet.close() })
})()
