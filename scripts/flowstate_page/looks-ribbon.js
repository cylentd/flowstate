// One silent Horizon clip per page. Keep the same playhead across dashboard renders.
const mountRibbon = (() => {
  const still = matchMedia('(prefers-reduced-motion: reduce), (forced-colors: active), (prefers-reduced-transparency: reduce)')
  const film = document.createElement('video')
  film.muted = true
  film.playsInline = true
  film.setAttribute('aria-hidden', 'true')
  const toggle = document.createElement('button')
  toggle.id = 'ribbon-motion'
  toggle.type = 'button'
  let host, visible = false, paused = false, settled = false

  function finish(){
    if(settled) return
    settled = true
    observer.disconnect()
    dialogs.disconnect()
    document.removeEventListener('visibilitychange', sync)
    still.removeEventListener('change', sync)
    film.pause()
    film.removeAttribute('src')
    film.load()
    film.remove()
    if(document.activeElement === toggle) host?.parentElement.querySelector('select')?.focus({preventScroll:true})
    toggle.remove()
    host = null
  }

  function sync(){
    if(settled) return
    if(still.matches) return finish()
    if(!visible || paused || document.hidden || document.body.dataset.view !== 'dashboard' ||
       document.querySelector('dialog[open]')){
      film.pause()
      return
    }
    if(!film.src) film.src = 'ribbon.webm'
    if(film.paused) film.play().catch(error => {
      if(error.name !== 'AbortError') finish()
    })
  }

  function label(){
    toggle.setAttribute('aria-label', paused ? 'Play Ribbon' : 'Pause Ribbon')
    toggle.title = toggle.getAttribute('aria-label')
    toggle.textContent = paused ? '▶' : 'Ⅱ'
  }
  toggle.onclick = event => {
    event.stopPropagation()
    paused = !paused
    label()
    sync()
  }
  film.onended = film.onerror = finish
  film.onplaying = () => film.classList.add('playing')
  const observer = new IntersectionObserver(entries => {
    for(const entry of entries) if(entry.target === host) visible = entry.isIntersecting
    sync()
  })
  const dialogs = new MutationObserver(sync)
  return next => {
    if(settled || next === host) return
    if(still.matches) return finish()
    observer.disconnect()
    visible = false
    host = next
    film.pause()
    if(!host) return
    label()
    host.append(film, toggle)
    observer.observe(host)
    dialogs.observe(document.body, {subtree:true, attributes:true, attributeFilter:['open','data-view']})
    document.addEventListener('visibilitychange', sync)
    still.addEventListener('change', sync)
  }
})()
