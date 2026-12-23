// Dashboard and Lead Status state, feeds and wiring (#1721). Read-only: Nudge only ever writes a draft.
const pages={dashboard:'Project Dashboard',status:'Lead Status'}
const VIEWS=['questions','dashboard','status']
// The view lives in ?view=; Questions is the default and owns the hash. #dashboard and #status are old links.
// ?mock answers Questions from a fixture, so the live dashboard stays off beside it.
const mocked=new URLSearchParams(location.search).has('mock')
const viewNow=()=>{
  if(mocked) return 'questions'
  const view=new URLSearchParams(location.search).get('view')
  return VIEWS.includes(view)?view:'questions'
}
const page=()=>viewNow()==='status'?'status':'dashboard'
// Matches the 1000px breakpoint in looks-dash-phone.css.
const DESKTOP='(min-width: 1001px)'
const el=id=>document.getElementById(id)
const root=el('dash')
const dialog=root.querySelector('dialog[aria-labelledby="preview"]')
const goalModal=el('goal-modal')
let goalTrigger
goalModal.addEventListener('close',()=>{
  if(goalModal.open) return
  goalModal.replaceChildren()
  // A re-render replaces the button that opened it, so the browser cannot hand focus back.
  if(document.activeElement===document.body) el(goalTrigger)?.focus({preventScroll:true})
})
function openGoal(trigger){
  goalTrigger=trigger.id
  const g=groups.find(group=>'toggle-g'+group.members[0].id===trigger.id)
  if(!g||!included(g.scope)) return
  trigger.focus({preventScroll:true})
  goalModal.innerHTML=goalContents(g)
  goalModal.showModal()
  goalModal.scrollTop=0
}
function jumpSection(name){
  const target=root.querySelector({Progress:'.progress',Bottlenecks:'.issues',Activity:'.quota'}[name])
  target.tabIndex=-1
  target.focus({preventScroll:true})
  target.scrollIntoView({block:'start'})
}
let questionsHash=''
const expanded=new Set(), drafts=new Map(), positions={}, focus={}
const included=s=>scope==='All scopes'||s===scope
const choose=s=>issues.find(i=>i.scope===s&&i.priority===1)||
  data.items.findLast(i=>i.scope===s&&i.state==='running')||issues.find(i=>i.scope===s)||
  data.items.findLast(i=>i.scope===s)
let scope='flowstate', activeScope=scope, selected, data, index, groups, leaves
let scopes=[], blocks=new Map(), issues=[], openIds=new Set(), days=[], maximum, day, liveAt
let loading=false, paused=true, failure='', draftId, review, apiAt, expiry
let changed=new Set()
let split=new Map() // running item id -> moving, silent or no-owner
let unsteady=new Set() // scopes whose feeds disagree on running work
let inspected=false
// How old a feed may be before actions pause, in seconds (the approved prototype's budget).
const FRESH=30*60
const now=()=>Date.now()/1000
function reveal(id){
  selected=id
  activeScope=index.get(id).scope
}
function selectScope(value){
  inspected=false
  scope=value
  day=null
  activeScope=scope==='All scopes'?issues[0]?.scope||scopes[0]:scope
  const i=choose(activeScope)
  if(i) reveal(i.id)
  else selected=null
}
function activity(){
  // Step back seven calendar days from the snapshot date, counting in UTC so daylight-saving shifts cannot skip a day.
  const end=new Date(dateKey(data.at)+' UTC')
  days=Array.from({length:7},(_,n)=>{
    const d=new Date(end)
    d.setUTCDate(d.getUTCDate()+n-6)
    return d.toLocaleString('en-US',{timeZone:'UTC',month:'short',day:'numeric',year:'numeric'})
  })
  const counts=new Map()
  for(const i of leaves.filter(i=>i.state==='landed'&&i.at)){
    const d=dateKey(i.at)
    if(!days.includes(d)) continue
    const key=i.scope+d
    counts.set(key,(counts.get(key)||0)+1)
  }
  maximum=Math.max(1,...counts.values())
}
// live is /__looks/live: ids, states, counts and repo names, like the snapshot. Neither carries ledger text.
function install(snapshot,live){
  const entries=live.keys
  const rows=snapshot.items
  if(!Number.isInteger(snapshot.at)||!Array.isArray(rows)||rows.some(i=>
    !Number.isSafeInteger(i.id)||i.id<=0||!Object.hasOwn(labels,i.state)||typeof i.scope!=='string'||!i.scope||
    i.at!=null&&!Number.isInteger(i.at))||
    !Array.isArray(snapshot.workers)||!Array.isArray(live.alarms)||!Array.isArray(entries)||
    !Array.isArray(live.open)||!Array.isArray(live.answered)||
    entries.some(b=>!Array.isArray(b.running))||snapshot.quota?.windows.some(w=>
      !Number.isFinite(w[0])||w[0]<0||w[0]>100)) throw Error()
  const nextGroups=tree(rows)
  const verified=verifyAsks(rows,live.open,entries,live.answered)
  const ranked=rank(rows,live.open.filter(q=>verified.ids.has(q.id)),live.alarms,snapshot.workers)
  goalModal.close() // It may have been opened from the rows being replaced.
  data=snapshot
  apiAt=liveAt=Date.parse(live.generated)/1000
  const stats=live.review
  review=stats&&[stats.count,stats.sample_count,stats.unknown_count].every(Number.isSafeInteger)?stats:null
  index=new Map(rows.map(i=>[i.id,i]))
  blocks=new Map(entries.map(b=>[b.key,b]))
  openIds=verified.ids
  groups=nextGroups
  leaves=groups.flatMap(g=>g.items)
  issues=ranked
  unsteady=unsteadyScopes(rows,entries)
  split=runningSplit(rows.filter(i=>!unsteady.has(i.scope)),live.alarms)
  scopes=[...new Set(rows.map(i=>i.scope))].sort()
  activity()
  if(!index.has(selected)||!included(index.get(selected).scope)) selectScope(scopes.includes(scope)?scope:'All scopes')
  changed=verified.changed
  if(selected) reveal(selected)
  return null
}
async function get(url){
  const r=await fetch(url,{cache:'no-store',redirect:'error',signal:AbortSignal.timeout(60000)})
  if(!r.ok) throw Error()
  return r.json()
}
async function refresh(){
  if(loading) return
  const held=document.activeElement?.id
  loading=paused=true
  failure=''
  render()
  try{
    const snapshot=await get('/__looks/snapshot')
    if(!data){
      install(snapshot,{keys:[],alarms:[],open:[],answered:[],review:null})
      changed.clear()
      render()
    }
    const live=await get('/__looks/live')
    if(!liveAt) selected=null
    failure=install(snapshot,live)
  }catch{
    failure=data?'Refresh failed · Showing stale data':'Snapshot or live feeds unavailable'
  }
  loading=false
  render(document.activeElement?.id||held)
}
const fresh=at=>Number.isFinite(at)&&at<=now()&&now()-at<FRESH
const liveReady=()=>!loading&&!failure&&fresh(liveAt)&&fresh(apiAt)
const canAnswer=i=>liveReady()&&!changed.has(i.scope)&&openIds.has(i.id)
function render(id,move=false){
  if(viewNow()==='questions') return
  if(goalModal.open&&(loading||failure||!fresh(data?.at)||!liveReady())){
    goalModal.close()
    goalModal.replaceChildren()
    id=document.activeElement.id
  }
  const stale=data&&!loading&&!fresh(data.at)
  const mismatch=[...changed].some(included)
  paused=!!(!liveReady()||stale||mismatch)
  // The header button is the one Retry control; the alert only names the problem.
  const alert=failure||(!loading&&!liveReady()?'Live feeds stale':
    mismatch?'Ledger changed':stale?'Stale snapshot · Nudge paused':'')
  const times=pt(data?.at)===pt(liveAt)?glyph('clock')+'<span class="sr">Updated </span>'+pt(liveAt):
    `Snapshot ${pt(data?.at)} · Lead & Questions ${pt(liveAt)}`
  const note=data?`<span class="stamp">${times} · ${localZone()}</span>`:''
  clearTimeout(expiry)
  const deadlines=[data?.at,apiAt,liveAt,data?.quota?.at].filter(fresh).map(at=>at+FRESH)
  for(const [,reset] of data?.quota?.windows||[]){
    if(Number.isSafeInteger(reset)&&reset>now()&&reset<=now()+FRESH) deadlines.push(reset)
  }
  if(deadlines.length) expiry=setTimeout(()=>render(document.activeElement.id),Math.ceil((Math.min(...deadlines)-now())*1000))
  el('app').innerHTML=header(note)+`<main class="wrap ${page()}"><div class="notes">${page()==='dashboard'&&matchMedia(DESKTOP).matches?'':note}
    ${alert?`<aside role="alert">${alert}</aside>`:''}</div>
    ${data?(page()==='status'?status():dashboard()):loading?'Loading ledger…':''}
    ${data?`<small class="privacy">${glyph('lock')}Titles stay private</small>`:''}
    ${scope==='All scopes'&&Number.isInteger(review?.count)?`<footer>${scope} · First review passes ${review.count} / ${review.sample_count} · ${review.unknown_count} unknown</footer>`:''}</main>`
  mountRibbon(root.querySelector('.ribbon'))
  // Keep one Answer action when the same decision is already ranked.
  if(el('answer-'+selected+'-rank')) el('answer-'+selected+'-tree')?.classList.add('also-ranked')
  el(id)?.focus({preventScroll:true})
  if(move) el(id)?.scrollIntoView({block:'nearest'})
}
// Show one view. The other keeps its DOM, so drafts and the open card survive the switch.
function apply(){
  const view=viewNow(), dash=view!=='questions'
  document.body.dataset.view=view
  document.body.classList.toggle('live',dash)
  root.hidden=!dash
  for(const sheet of document.querySelectorAll('link[data-dash]')) sheet.media=dash?'all':'not all'
  // The two pages share class names (.bar, .count), so only one page's styles apply at a time.
  for(const sheet of document.querySelectorAll('link[data-questions]')) sheet.media=dash?'not all':'all'
  for(const name of VIEWS) el('view-'+name).setAttribute('aria-pressed',String(name===view))
  window.Looks.viewChanged?.()  // looks.js loads after this file and reads data-view itself on boot
}
function address(view,hash){
  const query=new URLSearchParams(location.search)
  if(view==='questions') query.delete('view')
  else query.set('view',view)
  const search=query.toString()
  return location.pathname+(search?'?'+search:'')+hash
}
function remember(){
  if(viewNow()==='questions') questionsHash=location.hash
  else positions[page()]=scrollY
}
function navigate(to,id){
  remember()
  if(viewNow()!==to) history.pushState(null,'',address(to,to==='questions'?questionsHash:''))
  apply()
  if(to==='questions') return el('view-questions').focus()
  render(id||focus[to]||'nav-'+to)
  scrollTo(0,positions[to]||0)
  if(id) el(id)?.scrollIntoView({block:'nearest'})
  if(!id) refresh(el(id)?.id)
}
// Answer lands on the exact card through the Questions view's own route.
function answerInQuestions(id){
  remember()
  history.pushState(null,'',address('questions',''))
  apply()
  window.Looks.openStatusDecision('#'+id)
}
function showItem(id){
  inspected=true
  reveal(id)
  navigate('dashboard','selected-'+id)
  el('selected-'+id)?.parentElement.scrollIntoView({block:'nearest'})
}
function draft(i){
  if(paused||!fresh(data.at)||!liveReady()||leadState(i.scope)!=='live') return
  draftId=i.id
  dialog.innerHTML=`<h2 id="preview">Nudge ${esc(i.scope)} Lead</h2><p>${recipient(i.scope)}</p>
    <p>${desc(i)} · ${signal(i)}</p><label for="draft">Draft only · Copy to the current Lead</label>
    <textarea id="draft"></textarea><p role="status" id="copyState"></p><div>
    ${button('cancel','Close')}${button('copy','Copy draft','solid')}</div>`
  el('draft').value=drafts.get(i.id)??`${i.scope} Lead, please check #${i.id} (${signal(i)}) and report the next step.`
  dialog.showModal()
}
dialog.oninput=()=>drafts.set(draftId,el('draft').value)
dialog.onclose=()=>dialog.replaceChildren()
root.addEventListener('focusin',e=>{if(e.target.closest('main')&&e.target.id) focus[page()]=e.target.id})

root.addEventListener('change',e=>{
  if(e.target.id!=='scope'||!data) return
  selectScope(e.target.value)
  render('scope')
  scrollTo(0,0)
})
root.addEventListener('click',async e=>{
  const answer=e.target.closest('a[id^="answer-"]')
  if(answer){
    const id=+answer.id.split('-')[1]
    if(!canAnswer(index.get(id))){
      e.preventDefault()
      return render('refresh')
    }
    if(e.ctrlKey||e.metaKey||e.shiftKey) return
    e.preventDefault()
    return answerInQuestions(id)
  }
  const b=e.target.closest('button,a[id^="nav-"]')
  if(!b||e.ctrlKey||e.metaKey) return
  e.preventDefault()
  const key=b.id
  const [command,value]=key.split('-')
  if(command==='refresh') return refresh()
  if(key==='jump-issues') return jumpSection('Bottlenecks')
  if(b.matches('.goal')) return openGoal(b)
  if(goalModal.contains(b)){
    goalModal.close()
    goalModal.replaceChildren()
    if(key==='close-goal') return
  }
  if(command==='nav') return navigate(value==='statusMobile'?'status':value)
  if(command==='cancel') return dialog.close()
  if(command==='copy'){
    try{
      await navigator.clipboard.writeText(el('draft').value)
      el('copyState').textContent='Copied · Not sent'
    }catch{el('draft')?.select();if(el('copyState')) el('copyState').textContent='Copy manually'}
    return
  }
  if(command==='nudge') return draft(index.get(+value))
  if(command==='stuck'){
    activeScope=scopes[+value]
    return navigate('status','block-'+value)
  }
  if(command==='lead') return navigate('status','target-'+value)
  if(['item','issue','return'].includes(command)) return showItem(+value)
  if(command==='toggle') expanded.has(key)?expanded.delete(key):expanded.add(key)
  if(key==='activity-summary') return el('panel-Activity').click()
  if(command==='panel') return jumpSection(value)
  if(command==='machine') activeScope=scopes[+value]
  if(command==='bar') day=day===key?null:key
  render(key)
  if(command==='bar') document.querySelector('.receipts')?.scrollIntoView({block:'nearest'})
})
root.addEventListener('keydown',e=>{
  if(goalModal.open) return
  if(e.key==='Escape'&&day&&!dialog.open) return el(day)?.click()
  const tab=e.target.closest('[role=tab]')
  if(!tab||!['ArrowLeft','ArrowRight'].includes(e.key)) return
  e.preventDefault()
  const group=tab.parentElement
  const next=e.key==='ArrowRight'?tab.nextElementSibling||group.firstElementChild:tab.previousElementSibling||group.lastElementChild
  next.click()
  el(next.id)?.scrollIntoView({block:'nearest'})
})
// A view or an old #dashboard / #status link. Runs before looks.js reads the hash as a project.
function adoptAlias(){
  const alias=location.hash.slice(1)
  if(mocked||(alias!=='dashboard'&&alias!=='status')) return false
  history.replaceState(null,'',address(alias,''))
  return true
}
function show(){
  apply()
  if(viewNow()==='questions') return
  render(focus[page()])
  scrollTo(0,positions[page()]||0)
}
for(const name of VIEWS){
  el('view-'+name).onclick=()=>navigate(name)
  el('view-'+name).hidden=mocked
}
window.addEventListener('popstate',()=>{goalModal.close();dialog.close();show()})
// An old link followed in place changes only the hash, so it renders and fetches here.
window.addEventListener('hashchange',()=>{
  const aliased=adoptAlias()
  apply()
  if(aliased){ show(); refresh() }
})
matchMedia(DESKTOP).addEventListener('change',()=>render(document.activeElement?.id))
document.addEventListener('visibilitychange',()=>{
  if(document.visibilityState==='visible'&&viewNow()!=='questions') refresh()
})
adoptAlias()
apply()
if(viewNow()!=='questions') refresh()
