// Which of the two views is on screen: Questions or the Timetable. The view lives in ?view=; Questions is the default
// and owns the hash. Runs before looks.js reads the hash as a project.
(function () {
  'use strict'
  const VIEWS = ['questions', 'timetable']
  const OLD = ['dashboard', 'status'] // the two views the Timetable replaced; their links still work
  // ?mock answers Questions from a fixture, so the live Timetable stays off beside it.
  const mocked = new URLSearchParams(location.search).has('mock')
  const $ = id => document.getElementById(id)
  let questionsHash = ''
  let leftFrom = '' // the key of the Timetable row or card that opened a question, for Back

  const viewNow = () => !mocked && new URLSearchParams(location.search).get('view') === 'timetable' ? 'timetable' : 'questions'
  function address(view, hash) {
    const query = new URLSearchParams(location.search)
    if (view === 'questions') query.delete('view')
    else query.set('view', view)
    const search = query.toString()
    return location.pathname + (search ? '?' + search : '') + hash
  }
  // An old ?view= or #hash link becomes the Timetable's own address.
  function adoptOldLink() {
    const view = new URLSearchParams(location.search).get('view')
    if (!mocked && (OLD.includes(view) || OLD.includes(location.hash.slice(1)))) {
      history.replaceState(null, '', address('timetable', ''))
    }
  }
  // Each view keeps its DOM while the other shows. Only one view's styles apply at a time.
  function apply() {
    const view = viewNow(), wasHidden = $('timetable').hidden
    document.body.dataset.view = view
    $('timetable').hidden = view !== 'timetable'
    for (const sheet of document.querySelectorAll('link[data-view]')) sheet.media = sheet.dataset.view === view ? 'all' : 'not all'
    if (view === 'timetable' && wasHidden) window.Timetable.shown()
    if (view !== 'timetable') window.Timetable.closeSheet()
    window.Looks.viewChanged?.() // looks.js loads after this file and reads data-view itself on boot
  }
  function navigate(to) {
    if (viewNow() === to) return
    if (to === 'timetable') questionsHash = location.hash
    history.pushState(null, '', address(to, to === 'questions' ? questionsHash : ''))
    apply()
    scrollTo(0, 0)
    $((to === 'questions' ? 'view-' : 'nav-') + to).focus()
  }
  // Opens one waiting item's own card.
  window.Timetable.answer = id => {
    leftFrom = document.activeElement?.dataset.key || `item-${id}`
    history.pushState(null, '', address('questions', ''))
    apply()
    window.Looks.openStatusDecision('#' + id)
  }

  for (const name of VIEWS) {
    $('view-' + name).hidden = mocked
    for (const control of [$('view-' + name), $('nav-' + name)]) control.onclick = () => navigate(name)
  }
  addEventListener('popstate', () => {
    const wasHidden = $('timetable').hidden
    apply()
    if (wasHidden && viewNow() === 'timetable') window.Timetable.refocus(leftFrom)
  })
  addEventListener('hashchange', () => { adoptOldLink(); apply() })
  adoptOldLink()
  apply()
})()
