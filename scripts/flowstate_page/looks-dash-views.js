// Dashboard and Lead Status markup: a pure read of the state in looks-dash.js. Untrusted text goes through esc().
const esc=value=>String(value).replace(/[&<>"']/g,c=>`&#${c.charCodeAt(0)};`)
const button=(id,label,cls='',attrs='')=>`<button id="${id}" class="${cls}" ${attrs}>${label}</button>`
// The 'needs-david' state draws the needs-owner symbol: the public-tree scan refuses the name inside an id.
const glyph=name=>`<svg class="glyph" aria-hidden="true"><use href="#glyph-${name==='needs-david'?'needs-owner':name}"/></svg>`
const iconLabel=(name,label)=>glyph(name)+`<span class="hint-label">${label}</span>`
const heading=(title,name,note='')=>`<div class="heading"><h2>${glyph(name)}${title}</h2><small>${note}</small></div>`
const meter=n=>`<span class="track"><i style="width:${n}%"></i></span>`
function localZone(){
  const format=new Intl.DateTimeFormat('en-US',{timeZoneName:'short'})
  const zone=format.resolvedOptions().timeZone
  const short=format.formatToParts().find(p=>p.type==='timeZoneName')?.value
  return `<span class="local-zone" title="${esc(zone)}">Local · ${esc(short||zone)}</span>`
}
const shortDate={month:'short',day:'numeric'}
const dateKey=s=>new Date(s*1000).toLocaleString('en-US',{...shortDate,year:'numeric'})
function pt(seconds){
  if(!seconds) return 'Unavailable'
  const date=new Date(seconds*1000)
  if(!Number.isFinite(date.getTime())) return 'Unavailable'
  // Keep the offset visible on transition days and when it differs from today's.
  const offset=date.getTimezoneOffset()
  const showZone=[Date.now(),date.getTime()-86400000,date.getTime()+86400000]
    .some(ms=>new Date(ms).getTimezoneOffset()!==offset)
  return date.toLocaleString('en-US',{...shortDate,hour:'numeric',minute:'2-digit',hour12:true,
    timeZoneName:showZone?'short':undefined})
}
// An item is its number, status and repo. No ledger text reaches this page (#1721).
const about=(i,word)=>`${word} · ${esc(i.scope)}`
const kind=i=>i.kind==='goal'?'Goal':i.kind==='epic'?'Epic':'Item'
const desc=(i,word=quietWord(i)||labels[i.state])=>`${kind(i)} #${i.id} · ${about(i,word)}`
function context(i){
  const ref=index.get(i.goal)
  const parent=index.get(i.parent)??(ref?.kind==='epic'?ref:null)
  const path=[]
  if(parent?.scope===i.scope && parent.id!==i.id) path.push(`${kind(parent)} #${parent.id}`)
  const group=groups.find(g=>g.members.includes(index.get(i.id)))
  if(group && !group.id && group.title==='Unmapped work') path.push('No goal link')
  else if(group && group.id!==i.id && (!group.id||group.id!==parent?.id)) path.push(group.id?'Goal #'+group.id:esc(group.title))
  return path.length?`<span class="context">${path.join(' · ')}</span>`:''
}
const work=i=>desc(i)+context(i)
const labels={landed:'Landed',running:'Running',queued:'Queued',blocked:'Blocked','needs-david':'Waiting on Owner'}
const leadState=s=>blocks.get(s)?.lead?.state
const BLOCK_WORDS=['rotation pending','retired','checkpoint not restored','cannot dispatch']
const blockedWords=s=>(blocks.get(s)?.lead?.blocked||[]).filter(w=>BLOCK_WORDS.includes(w))
// [key, word, glyph]: only moving work wears the running glyph.
const GROUPS=[['moving','Moving','running'],['silent','Silent','clock'],['no-owner','No owner','no-owner']]
const warns=key=>key==='silent'||key==='no-owner'?' warn':''
// Alarms arrive with the live feed; before it has, the split is unknown rather than all moving.
const grouped=()=>Boolean(liveAt)
function splitCounts(rows){
  return GROUPS.map(([key,title,icon])=>({key,icon,n:rows.filter(i=>split.get(i.id)===key).length,title}))
    .filter(g=>g.n).map(g=>({...g,words:g.n+' '+g.title.toLowerCase()}))
}
const groupOf=i=>grouped()?GROUPS.find(g=>g[0]===split.get(i.id)):undefined
// Silent or No owner says more than Running; moving work keeps the ledger's word.
const quietWord=i=>warns(groupOf(i)?.[0])?groupOf(i)[1]:''
const stateWord=i=>quietWord(i)||labels[i.state]+(groupOf(i)?' · moving':'')
const recipient=s=>leadState(s)==='live'?(fresh(data.at)&&data.machines?.[s]==='PC'?'PC':'Machine unavailable'):leadState(s)==='none'?'No current recipient':
  leadState(s)==='stale'?'Stale Lead':'Lead unavailable'
const signal=i=>issues.find(x=>x.id===i.id)?.signals[0]||
  (i.state==='needs-david'?'Decision unavailable in Questions':labels[i.state])
const decision=i=>openIds.has(i.id)
function duration(since){
  const minutes=Math.floor((now()-since)/60)
  const hours=Math.floor(minutes/60)
  return hours>=24?Math.floor(hours/24)+'d '+hours%24+'h':
    hours?hours+'h'+(minutes%60?' '+minutes%60+'m':''):minutes+'m'
}
function timing(i,compact=false){
  const stamp=`<span class="when">${pt(i.at)}</span>`
  const silent=signal(i)==='No recent signal'
  const since=silent?i.at:decision(i)?i.asked:null
  if(!since||since>now()) return stamp
  return duration(since)+(silent?' since update':' waiting')+(compact?'':' · '+stamp)
}
const statusLine=i=>`<span class="signal">${guidance(signal(i))}${decision(i)||signal(i)==='No recent signal'?' · '+timing(i,true):''}</span>`
function action(i,where){
  if(decision(i)||i.state==='needs-david') return !canAnswer(i)?button('paused-'+i.id+'-'+where,'Answer','solid','disabled'):
    `<a class="solid" aria-label="Answer question #${i.id}" id="answer-${i.id}-${where}" href="${location.pathname}#${i.id}">${glyph('answer')}Answer</a>`
  const id='nudge-'+i.id+'-'+where
  const off=nudgeOff(i)
  const label=`aria-label="Nudge ${esc(i.scope)} Lead about item #${i.id}"`
  const nudge=attrs=>button(id,iconLabel('nudge','Nudge'),'outline icon-only',label+' '+attrs)
  if(!off) return nudge('')
  // The ranked list shares one reason under its heading. Elsewhere it sits beside the button.
  if(where==='rank') return nudge('disabled aria-describedby="why-rank"')
  const why=`<small class="why" id="why-${id}">Nudge off: ${off}</small>`
  const control=nudge(`disabled aria-describedby="why-${id}"`)
  return where==='lead'?why+control:control+why
}
function nudgeOff(i){
  if(loading) return 'refreshing'
  if(!liveReady()||!fresh(data.at)) return 'feeds out of date'
  if([...changed].some(included)) return 'ledger changed'
  const state=leadState(i.scope)
  return state==='live'?'':state==='none'?'no current Lead':state==='stale'?'Lead is stale':'Lead unavailable'
}
function scopePicker(){
  const dashboard=page()==='dashboard'
  return `<label class="${dashboard?'dashboard-filter':''}">${dashboard?'Dashboard scope':''}
    <select id="scope"${dashboard?'':' aria-label="Scope"'}>
    ${['All scopes',...scopes].map(s=>`<option ${s===scope?'selected':''}>${esc(s)}</option>`).join('')}
    </select></label>`
}
function header(stamp){
  const compact=page()==='dashboard'&&matchMedia(DESKTOP).matches&&data
  return `<header><div class="wrap"><strong><i></i>Flowstate</strong>
    <time>${compact?stamp:''}${loading?'Refreshing…':paused?button('refresh','Retry'):button('refresh',iconLabel('refresh','Refresh'),'icon-only','aria-label="Refresh"')}</time>
    <nav aria-label="View"><a id="nav-questions" href="${location.pathname}">${glyph('questions')}Questions</a>${['dashboard','status'].map(p=>
      `<a id="nav-${p}" href="#${p}" ${page()===p?'aria-current="page"':''}>${glyph(p)}${pages[p]}</a>`).join('')}</nav>
    <div class="${page()==='dashboard'?'sr':'page'}"><h1>${pages[page()]}</h1>${page()==='dashboard'?'':scopePicker()}</div></div></header>`
}
function fraction(items){
  const done=items.filter(i=>i.state==='landed').length
  return {done,total:items.length,percent:items.length?Math.round(done/items.length*100):null}
}
function goalContents(g){
  const {done,total,percent}=fraction(g.items)
  const name=g.id?'Goal #'+g.id:esc(g.title)
  const leaves=new Set(g.items)
  const rows=g.epics.map(e=>{
    const stats=fraction(e.items)
    const summary=stats.total?` · ${stats.done} / ${stats.total} landed · ${stats.percent}%`:''
    const members=e.id?[index.get(e.id),...e.members.filter(i=>i.id!==e.id)]:e.members
    return members.slice().sort((a,b)=>Number(a.state==='landed')-Number(b.state==='landed')).map(i=>{
      const parent=index.get(i.parent)
      const linked=parent?.scope===i.scope?parent:(i.id!==e.id&&index.get(e.id))
      const link=linked&&linked.id!==g.id?' · '+kind(linked)+' #'+linked.id:''
      const note=i.id===e.id?summary:!leaves.has(i)?' · Parent item':''
      return button('item-'+i.id,`<span>${kind(i)} #${i.id}${link}${note}</span><span>${stateWord(i)}</span><small>${pt(i.at)}</small>`,'work-line')
    }).join('')
  }).join('')
  return `<div class="dialog-top"><h2 id="group-title">${name} · ${esc(g.scope)}</h2>
    <button id="close-goal" autofocus>Close</button></div>
    <p>${total?done+' of '+total+' landed · '+percent+'%':'No items to count'} · ${localZone()}</p>
    ${rows||'<p>No linked items</p>'}`
}
const receipt=i=>`<li>${work(i)}<small>${pt(i.at)}</small></li>`
function limited(rows,key,render,n=4){
  return rows.slice(0,expanded.has(key)?rows.length:n).map(render).join('')+
    (rows.length>n?button(key,expanded.has(key)?'Show fewer':'Show '+(rows.length-n)+' more'):'')
}
const contains=x=>x.id===selected||x.epics?.some(e=>e.id===selected)||x.members.some(i=>i.id===selected)
const first=(a,b)=>Number(contains(b))-Number(contains(a))
function picked(){
  const i=inspected&&index.get(selected)
  if(!i||!included(i.scope)) return ''
  const extra=signal(i)===labels[i.state]?timing(i):statusLine(i)
  return `<section class="picked"><article class="selected"><div class="detail" id="selected-${i.id}" tabindex="-1">
    <span>${desc(i)} · ${extra}</span>${button('lead-'+i.id,esc(i.scope)+' Lead · '+recipient(i.scope)+' →','lead')}${action(i,'tree')}</div></article></section>`
}
const states=['running','needs-david','queued','blocked']
const stateKey=()=>`<div class="state-key">${states.map(s=>`<span>${glyph(s)}${labels[s]}</span>`).join('')}</div>`
function goal(g){
  const key='toggle-g'+g.members[0].id
  const name=g.id?'Goal #'+g.id+' · '+labels[index.get(g.id).state]:esc(g.title)
  const counts=[], icons=[]
  const count=(icon,label,shown,cls='')=>{
    counts.push(label)
    icons.push(`<span class="state-count${cls}" title="${label}">${glyph(icon)}<span aria-hidden="true">${shown}</span><span class="sr">${label}</span></span>`)
  }
  for(const state of states){
    // The split counts every work item in the goal, parents included, as the Lead row and bottlenecks do.
    if(state==='running'&&grouped()){
      if(unsteady.has(g.scope)&&g.members.some(i=>i.state==='running')) count(state,'Running unavailable','Running unavailable')
      for(const s of splitCounts(g.members)) count(s.icon,s.words,s.words,warns(s.key))
      continue
    }
    const n=g.items.filter(i=>i.state===state).length
    if(n) count(state,n+' '+(state==='needs-david'?'waiting on Owner':labels[state].toLowerCase()),n)
  }
  if(!g.id){
    const reason=g.title==='Unmapped work'?'No goal link':'Goal record unavailable'
    counts.unshift(reason)
    icons.unshift(reason)
  }
  const {done,total,percent}=fraction(g.items)
  const summary=total?`${done} of ${total} landed, ${percent}%`:'No items to count'
  const label=[name,esc(g.scope),...counts,summary].join(' · ')
  const stats=total?`${meter(percent)}<span>${done} / ${total}</span><strong>${percent}%</strong>`:'<small>No items to count</small>'
  return button(key,`<span class="name"><span class="clamp"><b>${name}</b> · <span class="goal-scope">${esc(g.scope)}</span>
    <span class="context">${icons.join(' ')}</span></span>${glyph('arrow')}</span>${stats}`,'row goal'+(total?'':' empty'),
    `aria-haspopup="dialog" aria-controls="goal-modal" aria-label="View details for ${label}" title="${label}"`)
}
function progress(){
  const ordered=groups.filter(g=>included(g.scope)).sort((a,b)=>first(a,b)||
    Number(a.title==='Unmapped work'&&!a.id)-Number(b.title==='Unmapped work'&&!b.id))
  const help='toggle-guide', open=expanded.has(help)
  const info=button(help,glyph('info'),'info',`aria-label="How goal progress is counted" aria-expanded="${open}" aria-controls="count-guide"`)
  return `<section class="progress">${heading('Goal progress','goal','Landed / total'+info)}
    <p class="guide" id="count-guide" ${open?'':'hidden'}>Counts items without children, excluding goals.</p>
    ${stateKey()}${ordered.map(goal).join('')||'No work in scope'}</section>`
}
function guidance(s){
  if(s==='Waiting on Owner') return 'Review in Questions'
  if(s==='Running without an owner') return s+' on record\u00a0· Assign an owner or requeue'
  return s
}
function issueRow(i){
  const unowned=i.state==='running'&&i.signals.includes('Running without an owner')
  const state=quietWord(i)||(unowned?'Running without an owner':labels[i.state])
  const repo=scope==='All scopes'?' · '+esc(i.scope):''
  const notes=i.signals.filter(s=>s!=='Blocked in ledger'&&s!=='Waiting on Owner')
    .map(s=>unowned&&s==='Running without an owner'?'Assign an owner or requeue':guidance(s))
  if(!notes.length||decision(i)||signal(i)==='No recent signal'){
    const prefix=i.state==='blocked'&&i.at?glyph('clock')+'<span class="sr">Updated </span>':''
    notes.push('<time>'+prefix+timing(i,true)+'</time>')
  }
  const name=`<span class="identity">${kind(i)} #${i.id} · ${state}${repo}${context(i)}</span>`
  return `<li class="${decision(i)?'decide':''}">
    ${button('issue-'+i.id,name+'<small>'+notes.join(' · ')+'</small>','issue')}
    ${action(i,'rank')}</li>`
}
const stuckScopes=()=>grouped()?[...blocks.keys()].filter(s=>included(s)&&blockedWords(s).length):[]
// A Lead that cannot take more work holds up its whole scope, so it has its own row.
function stuckRow(s){
  const why=blockedWords(s).filter(w=>w!=='cannot dispatch').join(' · ')
  const n=scopes.indexOf(s)
  return `<li class="stuck"><span class="issue"><span class="identity">${glyph('warning')}${esc(s)} Lead\u00a0· Cannot dispatch</span>
    ${why?`<small>${why}</small>`:''}</span>
    ${n<0?'':button('stuck-'+n,'Lead Status'+glyph('arrow'),'outline',`aria-label="Open ${esc(s)} Lead Status"`)}</li>`
}
function bottlenecks(){
  const stuck=stuckScopes().map(stuckRow).join('')
  const list=issues.filter(i=>included(i.scope))
  const off=[...new Set(list.filter(i=>!decision(i)&&i.state!=='needs-david').map(nudgeOff).filter(Boolean))]
  return `<section class="issues" id="bottlenecks" tabindex="-1" aria-label="Bottlenecks">${heading('Bottlenecks','issues')}
    ${runningLine()}${fleetLine()}
    ${off.length?`<small class="why" id="why-rank">Nudge off: ${off.join('; ')}</small>`:''}<ol>
    ${stuck}${limited(list,'toggle-issues',issueRow)
    ||(stuck?'':paused?'Evidence unavailable':'No bottlenecks')}</ol>${button('nav-statusMobile','Lead Status'+glyph('arrow'),'mobile')}</section>`
}
function runningLine(){
  if(!grouped()) return ''
  const words=[...unsteady].some(included)?['unavailable while the feeds differ']:
    splitCounts(data.items.filter(i=>included(i.scope))).map(s=>`<span class="${warns(s.key).trim()}">${s.words}</span>`)
  return words.length?`<small class="running-split">Running: ${words.join(' · ')}</small>`:''
}
// Open workers away from this PC.
function fleetLine(){
  if(!grouped()) return ''
  const shown=[...blocks.values()].filter(b=>included(b.key))
  const names=shown.flatMap(b=>(b.workers||[]).map(machineName))
  const count=name=>names.filter(n=>n===name).length
  const workers=[[count('Mac'),' on Mac'],[count(MACHINE_UNKNOWN),' machine unknown']]
    .filter(([n])=>n).map(([n,words])=>n+words)
  return workers.length?`<small class="fleet">Workers: ${workers.join(' · ')}</small>`:''
}
function chart(s){
  const rows=leaves.filter(i=>i.scope===s&&i.state==='landed')
  const unknown=rows.some(i=>!i.at)
  const sets=days.map(d=>rows.filter(i=>i.at&&dateKey(i.at)===d))
  const bars=sets.map((set,n)=>{
    const key='bar-'+scopes.indexOf(s)+'-'+n
    const partial=n===days.length-1
    return button(key,`<span>${unknown?'–':set.length}</span><i style="--units:${unknown?0:set.length/maximum*4}"></i>
      <small>${days[n].split(',')[0]}</small>`,partial?'bar partial':'bar',
      `${unknown?'disabled':''} aria-pressed="${day===key}" aria-label="${esc(s)} ${days[n]}, ${unknown?'Unavailable':set.length+' landed'}${partial?', partial day':''}"`)
  }).join('')
  const latest=rows.reduce((a,b)=>!a||b.at>a.at?b:a,null)
  const recent=!unknown&&latest?`<small title="Last landed">${glyph('landed')}<span class="sr">Last landed </span>#${latest.id} · ${pt(latest.at)}</small>`:''
  const n=sets.findIndex((_,j)=>day==='bar-'+scopes.indexOf(s)+'-'+j)
  return `<div class="series"><div>${scope==='All scopes'?esc(s):''}<small>${unknown?'Unavailable':sets.flat().length+' landed'}</small></div>
    <div class="bars">${bars}</div></div>${n<0||unknown?'':`<div class="receipts">${days[n]}<ul>${sets[n].map(receipt).join('')||'No items landed'}</ul></div>`}${recent}`
}
function quotaWindows(){
  return data.quota?.windows.filter(w=>!w[1]||w[1]>now()).sort((a,b)=>a[0]-b[0])||[]
}
// This is the time fraction at the reading, never a projection from a single sample.
function quotaWindow([left,reset,minutes],at){
  const seconds=reset-at
  const valid=!paused&&Number.isSafeInteger(at)&&fresh(at)&&Number.isSafeInteger(minutes)&&minutes>0&&
    Number.isSafeInteger(reset)&&seconds>0&&seconds<=minutes*60
  const pace=valid?seconds/(minutes*60)*100:null
  const label=minutes===7*24*60?'Weekly':
    Number.isSafeInteger(minutes)&&minutes>0?(minutes%60?minutes+' min':minutes/60+'h'):'Window'
  const note=valid?Number(pace.toFixed(1))+'% of window left at observation':'Pace unavailable'
  const text=left+'% quota left · '+note
  return `<div class="window"><span>${label}</span>
    <span class="track" role="img" aria-label="${text}" title="${text}"><i style="width:${left}%"></i>
    ${valid?`<span class="tick" style="left:${pace}%"></span>`:''}</span>
    <b>${left}%</b><span class="reset">Reset ${pt(reset)}</span>${valid?'':'<small>Pace unavailable</small>'}</div>`
}
function quota(windows){
  const q=data.quota
  const observed=q?`<span>Observed ${pt(q.at)}</span>`:''
  const unavailable=name=>`<div class="unavailable"><b>${name}</b><span><span class="sr"> · </span>Unavailable</span></div>`
  return `<section class="quota">${heading('Quota remaining','quota')}
    ${windows.length?`<div class="source"><b>Codex</b>${observed}</div>
    ${windows.map(w=>quotaWindow(w,q.at)).join('')}
    <div class="pace-key">Even pace · time left at observation</div>
    <div class="pace-off">Pace unavailable</div>`:unavailable('Codex')+observed}
    ${unavailable('Claude')}${unavailable('Antigravity')}</section>`
}
function overview(){
  const rows=data.items.filter(i=>included(i.scope))
  if(!rows.length) return ''
  const decisions=rows.filter(decision).length
  const blocked=rows.filter(i=>i.state==='blocked').length
  const verified=liveReady()&&fresh(data.at)&&![...changed].some(included)
  const asks=verified?decisions+' decision'+(decisions===1?'':'s')+' for Owner':'Decisions unavailable'
  return `<div class="overview">${asks} · ${blocked} blocked</div>`
}
function activitySummary(windows){
  const landed=leaves.filter(i=>included(i.scope)&&i.state==='landed')
  const total=landed.filter(i=>i.at&&days.includes(dateKey(i.at))).length
  const count=landed.some(i=>!i.at)?'Landings unavailable':total+' landed in 7 days'
  const age=windows.length&&!fresh(data.quota.at)?' · Stale':''
  const quota=windows.length?'Codex '+windows[0][0]+'% left'+age:'Codex unavailable'
  return button('activity-summary',`<span>${glyph('quota')}${quota}</span><span>${glyph('landed')}${count}</span>${glyph('arrow')}`,'mobile')
}
function dashboard(){
  const desktop=matchMedia(DESKTOP).matches
  const windows=quotaWindows()
  const cutoff=`<bdi class="cutoff">${days.at(-1).split(',')[0]} · Partial day</bdi>`
  const count=issues.filter(i=>included(i.scope)).length+stuckScopes().length
  const jump=button('jump-issues','Bottlenecks · '+(paused?'Check status':count)+glyph('arrow'),'','aria-controls="bottlenecks"')
  return `<div class="scope-tools">${scopePicker()}<div class="ribbon"><span aria-hidden="true"></span></div>${desktop?jump:''}</div>
    ${desktop?'':overview()+activitySummary(windows)}<div class="tabs panel" role="group" aria-label="Jump to section">${['Progress','Bottlenecks','Activity'].map(p=>
    button('panel-'+p,p,'',`aria-label="Jump to ${p}"`)).join('')}</div>
    <div class="grid"><div class="left-stack">${progress()}${picked()}${bottlenecks()}</div><div class="right-stack">${quota(windows)}
    <section class="activity">${heading('Items landed','landed',cutoff)}
    ${limited(scopes.filter(included),'toggle-scopes',chart,3)}</section></div></div>`
}
const MACHINE_UNKNOWN='Machine unknown'
// A recorded environment wins; without one, only the row's own checkout on this PC names a machine.
function machineName(w){
  if(w.machine) return w.machine==='unknown'?MACHINE_UNKNOWN:esc(w.machine)
  return w.local===true&&fresh(liveAt)?'PC · checkout':MACHINE_UNKNOWN
}
function inProgress(s,current){
  const line=i=>`<p>${work(i)}${signal(i)!=='Running'?statusLine(i):''}</p>`
  const key='toggle-now'+scopes.indexOf(s)
  if(!grouped()) return limited(current,key,line,2)
  const sections=GROUPS.map(([group,title,icon])=>{
    const rows=current.filter(i=>split.get(i.id)===group)
    return rows.length?`<div class="run-${group}"><h4 class="${warns(group).trim()}">${warns(group)?glyph(icon):''}${title} · ${rows.length}</h4>${limited(rows,key+group,line,2)}</div>`:''
  }).join('')
  const rest=current.filter(i=>!split.has(i.id))
  return sections+(rest.length?`<div><h4>Goals and epics · ${rest.length}</h4>${limited(rest,key+'rest',line,1)}</div>`:'')
}
function lead(s){
  const b=blocks.get(s)
  const rows=data.items.filter(i=>i.scope===s)
  const target=rows.find(i=>i.id===selected)||choose(s)
  const asks=rows.filter(decision)
  // The snapshot is the one membership set, as for goals and bottlenecks; a live read that differs voids it.
  const current=b&&!unsteady.has(s)?rows.filter(i=>i.state==='running'):null
  const queue=rows.filter(i=>i.state==='queued')
  let linked=false
  const back=target?button('return-'+target.id,'Goal progress'+glyph('arrow')):''
  const workers=b?.workers?.map((w,n)=>{
    const item=index.get(Number(w.task))
    const i=item?.scope===s?item:null
    // The first worker on the selected item carries its status and the way back.
    const here=!linked&&i&&i.id===target?.id
    linked||=here
    const since=i&&(decision(i)||signal(i)==='No recent signal')?' · '+timing(i,true):''
    return `<div class="worker" tabindex="-1" id="worker-${scopes.indexOf(s)}-${n}">
    <span>${['build','review','qa','design'].includes(w.stage)?esc(w.stage):'Worker'}</span>
    <span class="machine-name">${machineName(w)}</span><strong ${here?`id="target-${i.id}" tabindex="-1"`:''}>${i?desc(i,labels[i.state])+context(i):'Item unavailable'}</strong>
    <span class="started">Started ${pt(w.started)}</span>
    <span class="state">${w.delivered?'Report delivered':i?signal(i)+since:'Unavailable'}</span>${here?back:''}</div>`
  })
  const why=blockedWords(s).map(w=>`<span class="cannot">${glyph('warning')}Cannot dispatch${w==='cannot dispatch'?'':' · '+w}</span>`).join('')
  const to=recipient(s)
  const where=leadState(s)!=='live'?to:to==='PC'?'Lead on PC':'Live · '+to
  return `<section class="leadBlock ${s===activeScope?'current':''}" id="block-${scopes.indexOf(s)}" tabindex="-1">
    <div class="heading"><h2>${esc(s)} Lead</h2><span class="lead-where">${where}</span>${why}
    ${target&&!decision(target)?action(target,'lead'):''}</div>
    <div class="summary"><div><small>In progress</small>${current?inProgress(s,current)||'None':'Unavailable'}</div>
    <div><small>Queued · ${esc(b?.queued_count??'Unavailable')}</small>${b?.queued_count===queue.length?limited(queue,'toggle-q'+scopes.indexOf(s),i=>'<p>'+work(i)+'</p>',1)||'None':'Details unavailable'}</div>
    <div class="${asks.length?'rust':''}"><small>Waiting on Owner</small>${!b||changed.has(s)||!liveReady()?'Unavailable':asks.map(i=>`<p>${work(i)}<span class="signal">${timing(i,true)}</span>${action(i,'lead')}</p>`).join('')||'None'}</div></div>
    <h3 class="mobile">Workers</h3><div class="columns"><small>WORKER</small><small>MACHINE</small><small>ITEM</small><small>START</small><small>STATUS</small></div>
    ${workers?workers.join('')||'No workers':'Workers unavailable'}
    ${target&&!linked?`<div class="tail"><span id="target-${target.id}" tabindex="-1"><small>Selected item</small>${work(target)}${signal(target)===labels[target.state]?'':statusLine(target)}</span>
    ${back}</div>`:''}</section>`
}
function status(){
  if(!scopes.length) return '<p>No work in scope</p>'
  const order=[activeScope,...scopes.filter(s=>included(s)&&s!==activeScope)]
  return (order.length>1?`<div class="tabs machine" role="tablist">${scopes.map(s=>button('machine-'+scopes.indexOf(s),esc(s),'',
    `role="tab" aria-selected="${activeScope===s}" tabindex="${activeScope===s?0:-1}"`)).join('')}</div>`:'')+
    limited(order,'toggle-leads',lead,3)
}
