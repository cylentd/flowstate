// Dashboard and Lead Status markup: a pure read of the state in looks-dash.js. Untrusted text goes through esc().
const esc=value=>String(value).replace(/[&<>"']/g,c=>`&#${c.charCodeAt(0)};`)
const button=(id,label,cls='',attrs='')=>`<button id="${id}" class="${cls}" ${attrs}>${label}</button>`
const heading=(title,note='')=>`<div class="heading"><h2>${title}</h2><small>${note}</small></div>`
const meter=n=>`<span class="track"><i style="width:${n}%"></i></span>`
const pt=(seconds,options={month:'short',day:'numeric',hour:'2-digit',minute:'2-digit',hourCycle:'h23',timeZoneName:'short'})=>
  seconds?new Date(seconds*1000).toLocaleString('en-US',options):'Unavailable'
const dateKey=s=>pt(s,{month:'short',day:'numeric',year:'numeric'})
// An item is its number, status and repo. No ledger text reaches this page (#1721).
const about=i=>`${labels[i.state]} · ${esc(i.scope)}`
const desc=i=>`#${i.id} · ${about(i)}`
const labels={landed:'Landed',running:'Running',queued:'Queued',blocked:'Blocked','needs-david':'Waiting on Owner'}
const leadState=s=>blocks.get(s)?.lead?.state
const recipient=s=>leadState(s)==='live'?(fresh(data.at)&&data.machines?.[s]==='PC'?'PC':'Machine unavailable'):leadState(s)==='none'?'No current recipient':
  leadState(s)==='stale'?'Stale Lead':'Lead unavailable'
const signal=i=>issues.find(x=>x.id===i.id)?.signals[0]||
  (i.state==='needs-david'?'Decision unavailable in Questions':labels[i.state])
const decision=i=>openIds.has(i.id)
function timing(i,compact=false){
  const stamp=`<span class="when">${pt(i.at)}</span>`
  const silent=signal(i)==='No recent signal'
  const since=silent?i.at:decision(i)?i.asked:null
  if(!since||since>now()) return stamp
  const minutes=Math.floor((now()-since)/60)
  const hours=Math.floor(minutes/60)
  const duration=hours>=24?Math.floor(hours/24)+'d '+hours%24+'h':
    hours?hours+'h '+minutes%60+'m':minutes+'m'
  return duration+(silent?' since update':' waiting')+(compact?'':' · '+stamp)
}
const statusLine=i=>`<span class="signal">${signal(i)}${decision(i)||signal(i)==='No recent signal'?' · '+timing(i,true):''}</span>`
function action(i,where){
  if(decision(i)||i.state==='needs-david') return !canAnswer(i)?button('paused-'+i.id+'-'+where,'Answer','solid','disabled'):
    `<a class="solid" id="answer-${i.id}-${where}" href="${location.pathname}#${i.id}">Answer</a>`
  const id='nudge-'+i.id+'-'+where
  const off=nudgeOff(i)
  if(!off) return button(id,'Nudge','outline')
  // The ranked list shares one reason under its heading. Elsewhere it sits beside the button.
  if(where==='rank') return button(id,'Nudge','outline','disabled aria-describedby="why-rank"')
  const why=`<small class="why" id="why-${id}">Nudge off: ${off}</small>`
  const control=button(id,'Nudge','outline',`disabled aria-describedby="why-${id}"`)
  return where==='lead'?why+control:control+why
}
function nudgeOff(i){
  if(loading) return 'refreshing'
  if(!liveReady()||!fresh(data.at)) return 'feeds out of date'
  if([...changed].some(included)) return 'ledger changed'
  const state=leadState(i.scope)
  return state==='live'?'':state==='none'?'no current Lead':state==='stale'?'Lead is stale':'Lead unavailable'
}
function header(){
  return `<header><div class="wrap"><strong><i></i>Flowstate</strong>
    <time>${loading?'Refreshing…':button('refresh',paused?'Retry':'Refresh')}<span>${liveAt?' · '+pt(liveAt):''}</span></time>
    <nav><a id="nav-questions" href="${location.pathname}">Questions</a>${['dashboard','status'].map(p=>
      `<a id="nav-${p}" href="#${p}" ${page()===p?'aria-current="page"':''}>${pages[p]}</a>`).join('')}</nav>
    <div class="page"><h1>${pages[page()]}</h1><label><select id="scope" aria-label="Scope">
    ${['All scopes',...scopes].map(s=>`<option ${s===scope?'selected':''}>${esc(s)}</option>`).join('')}
    </select></label></div></div></header>`
}
const titled=(text,id)=>(id?`<small>#${id}</small>`:'')+`<span class="clamp">${text}</span>`
function row(key,text,items,cls,id){
  const full=(id?'#'+id+' ':'')+text
  const name=titled(text,id)
  if(!items.length) return button(key,`<span class="name"><i class="chevron"></i>${name}</span>
    <small>No leaves in scope</small>`,'row '+cls+' empty',`title="${full}" aria-expanded="${expanded.has(key)}"`)
  const done=items.filter(i=>i.state==='landed').length
  const percent=Math.round(done/items.length*100)
  const leaf=cls==='leaf'
  const attrs=leaf?`aria-pressed="${selected===items[0].id}"`:`aria-expanded="${expanded.has(key)}"`
  const label=leaf?desc(items[0]):full
  return button(key,`<span class="name">${leaf?'':'<i class="chevron"></i>'}${name}</span>
    ${meter(percent)}<span>${done} / ${items.length}</span><strong>${percent}%</strong>`,'row '+cls,
    `${attrs} title="${label}" aria-label="${label}, ${done} of ${items.length} landed, ${percent}%"`)
}
function leaf(i,parent=false){
  const current=i.id===selected
  return `<article class="${current?'selected':''}${decision(i)?' decide':''}">
    ${parent?button('item-'+i.id,`<span class="name">${titled(about(i),i.id)}</span><small>Parent item</small>`,
      'row leaf parent',`title="${desc(i)}" aria-pressed="${current}"`):row('item-'+i.id,about(i),[i],'leaf',i.id)}
    ${current?`<div class="detail"><span>${signal(i)}</span><span>${timing(i)}</span>
      ${button('lead-'+i.id,esc(i.scope)+' Lead · '+recipient(i.scope)+' →','lead')}${action(i,'tree')}</div>`:''}</article>`
}
const receipt=i=>`<li>${desc(i)}<small>${pt(i.at)}</small></li>`
function limited(rows,key,render,n=4){
  return rows.slice(0,expanded.has(key)?rows.length:n).map(render).join('')+
    (rows.length>n?button(key,expanded.has(key)?'Show fewer':'Show '+(rows.length-n)+' more'):'')
}
const contains=x=>x.id===selected||x.epics?.some(e=>e.id===selected)||x.members.some(i=>i.id===selected)
const first=(a,b)=>Number(contains(b))-Number(contains(a))
// An epic renders in two parts: 'pin' is its row and the selected path, 'rest' is everything else.
function epic(e,part){
  const token=e.id||e.members[0].id
  const key='toggle-e'+token
  const group='toggle-d'+token
  const landed=e.items.filter(i=>i.state==='landed').reverse()
  const rest=e.members.filter(i=>!landed.includes(i)).sort((a,b)=>b.id-a.id)
  const pin=part!=='rest', others=part!=='pin'
  let html=pin&&e.id?row(key,about(index.get(e.id)),e.items,'epic',e.id):''
  if(e.id&&!expanded.has(key)) return html
  const path=[]
  for(let i=index.get(selected);i&&e.members.includes(i)&&!path.includes(i);i=index.get(i.parent)){
    path.unshift(i)
  }
  const renderItem=i=>leaf(i,!e.items.includes(i))
  if(pin){
    if(e.id===selected&&!e.items.some(i=>i.id===selected)) html+=parentDetail(index.get(selected))
    // A selected landed item is pinned too, since its landed list may be closed.
    html+=path.filter(i=>part==='pin'||rest.includes(i)).map(renderItem).join('')
  }
  if(!others) return html
  html+=limited(rest.filter(i=>!path.includes(i)),'toggle-l'+key,renderItem,Math.max(1,3-path.length))
  if(landed.length) html+=row(group,`${expanded.has(group)?'Hide':'Show'} ${landed.length} landed`,landed,'landed')+
    (expanded.has(group)?`<ul>${landed.filter(i=>part!=='rest'||i.id!==selected)
      .map(i=>i.id===selected?leaf(i):receipt(i)).join('')}</ul>`:'')
  return html
}
function parentDetail(i){
  return `<article class="selected${decision(i)?' decide':''}"><div class="detail" id="item-${i.id}" tabindex="-1">
    <span>${desc(i)}${statusLine(i)}</span>${button('lead-'+i.id,esc(i.scope)+' Lead · '+recipient(i.scope)+' →','lead')}${action(i,'tree')}</div></article>`
}
// Desktop keeps the selected work on screen and holds the rest of its goal behind one control.
function focused(g,key){
  const [pinned,...others]=[...g.epics].sort(first)
  const all='toggle-all'+key
  const open=expanded.has(all)
  const hidden=g.items.filter(i=>i.id!==selected).length
  return epic(pinned,'pin')+
    (hidden?button(all,open?'Show less of this goal':`Show ${hidden} more in this goal`,'',`aria-expanded="${open}"`):'')+
    (open?epic(pinned,'rest')+limited(others,'toggle-more'+key,e=>epic(e),2):'')
}
function goal(g,compact){
  const key='toggle-g'+g.members[0].id
  const name=g.id?desc(index.get(g.id)):(scope==='All scopes'?esc(g.scope)+' · ':'')+g.title
  const head=row(key,name,g.items,'goal')
  if(!expanded.has(key)) return head
  return head+(g.id===selected?parentDetail(index.get(selected)):'')+
    (compact&&contains(g)&&g.epics.length?focused(g,key):limited([...g.epics].sort(first),'toggle-more'+key,e=>epic(e),3))
}
function progress(){
  const [primary,...others]=groups.filter(g=>included(g.scope)).sort(first)
  // Desktop holds two rows beside the open goal. Phone lists every goal below it.
  const desktop=matchMedia(DESKTOP).matches
  return `<section class="progress">${heading('Goal progress','LANDED / TOTAL')}
    ${primary?goal(primary,desktop):'No work in scope'}${others.length?`<section class="other">
    ${heading('Other goals · '+others.length)}${limited(others,'toggle-other',g=>goal(g),desktop?2:others.length)}</section>`:''}</section>`
}
function bottlenecks(){
  const list=issues.filter(i=>included(i.scope))
  const off=[...new Set(list.filter(i=>!decision(i)&&i.state!=='needs-david').map(nudgeOff).filter(Boolean))]
  return `<section class="issues">${heading('Bottlenecks','By priority')}
    ${off.length?`<small class="why" id="why-rank">Nudge off: ${off.join('; ')}</small>`:''}<ol>
    ${limited(list,'toggle-issues',(i,n)=>`<li class="${decision(i)?'decide':''}">
    ${button('issue-'+i.id,`<span>${String(n+1).padStart(2,'0')}</span><span>#${i.id} · ${labels[i.state]}
    <small>${esc(i.scope)}<b>${i.signals[0]}&nbsp;· <time>${timing(i)}</time></b></small></span>`,'issue')}
    ${action(i,'rank')}${i.signals.length>1?`<details class="evidence"><summary>${i.signals.length} signals</summary>${i.signals.join('<br>')}</details>`:''}</li>`)
    ||(paused?'Evidence unavailable':'No bottlenecks')}</ol>${button('nav-statusMobile','View Lead Status →','mobile')}</section>`
}
function chart(s){
  const rows=leaves.filter(i=>i.scope===s&&i.state==='landed')
  const unknown=rows.some(i=>!i.at)
  const sets=days.map(d=>rows.filter(i=>i.at&&dateKey(i.at)===d))
  const bars=sets.map((set,n)=>{
    const key='bar-'+scopes.indexOf(s)+'-'+n
    return button(key,`<span>${unknown?'–':set.length}</span><i style="--units:${unknown?0:set.length/maximum*4}"></i>
      <small>${days[n].split(',')[0].split(' ')[1]}${n===days.length-1?'*':''}</small>`,'bar',
      `${unknown?'disabled':''} aria-pressed="${day===key}" aria-label="${esc(s)} ${days[n]}, ${unknown?'Unavailable':set.length+' landed'}"`)
  }).join('')
  const n=sets.findIndex((_,j)=>day==='bar-'+scopes.indexOf(s)+'-'+j)
  return `<div class="series"><div>${esc(s)}<small>${unknown?'Unavailable':sets.flat().length+' landed'}</small></div>
    <div class="bars">${bars}</div></div>${n<0||unknown?'':`<div class="receipts">${days[n]}<ul>${sets[n].map(receipt).join('')||'No items landed'}</ul></div>`}`
}
function quota(){
  const q=data.quota
  const windows=q?.windows.filter(w=>!w[1]||w[1]>Date.now()/1000).sort((a,b)=>a[0]-b[0])||[]
  const [left,reset]=windows[0]||[]
  return `<section class="quota">${heading('Quota remaining','Reset · local time')}
    ${windows.length?button('toggle-quota',`Codex ${meter(left)}<span>${left}%</span><small>${pt(reset)}</small>`,'',
      `aria-expanded="${expanded.has('toggle-quota')}"`):'<p>Codex · Unavailable</p>'}
    ${expanded.has('toggle-quota')?windows.map(([v,r,m])=>`<p>${m?m/60+'h':'Window'} · ${v}% left · Reset ${pt(r)}</p>`).join(''):''}
    ${q?`<small>Observed ${pt(q.at)}</small>`:''}<p>Claude · Unavailable</p><p>Antigravity · Unavailable</p></section>`
}
function dashboard(){
  const cutoff='*Partial through '+pt(data.at)
  return `<div class="tabs panel" role="tablist">${['Progress','Bottlenecks','Activity'].map(p=>
    button('panel-'+p,p,'',`role="tab" aria-selected="${panel===p}" tabindex="${panel===p?0:-1}"`)).join('')}</div>
    <div class="grid" data-panel="${panel}">${progress()}${bottlenecks()}
    <section class="activity">${heading('Items landed',days[0].split(',')[0]+' – '+days.at(-1).split(',')[0]+'<span> · '+cutoff+'</span>')}
    ${limited(scopes.filter(included),'toggle-scopes',chart,3)}<small class="mobile">${cutoff}</small></section>${quota()}</div>`
}
function lead(s){
  const b=blocks.get(s)
  const rows=data.items.filter(i=>i.scope===s)
  const target=rows.find(i=>i.id===selected)||choose(s)
  const asks=rows.filter(decision)
  const current=b?.running.filter(i=>i.state==='running').map(i=>index.get(i.id)).filter(i=>i?.scope===s)
  const queue=rows.filter(i=>i.state==='queued')
  let linked=false
  const back=target?button('return-'+target.id,'View goal progress →'):''
  const workers=b?.workers?.map((w,n)=>{
    const item=index.get(Number(w.task))
    const i=item?.scope===s?item:null
    const matches=data.workers.filter(x=>x.scope===s&&x.id===i?.id&&x.started===w.started)
    const local=fresh(data.at)&&matches.length===1&&matches[0].local
    // The first worker on the selected item carries its status and the way back.
    const here=!linked&&i&&i.id===target?.id
    linked||=here
    const since=i&&(decision(i)||signal(i)==='No recent signal')?' · '+timing(i,true):''
    return `<div class="worker" tabindex="-1" id="worker-${scopes.indexOf(s)}-${n}">
    <span>${['build','review','qa','design'].includes(w.stage)?esc(w.stage):'Worker'}</span>
    <span>${local?'PC · checkout':'Unavailable'}</span><strong ${here?`id="target-${i.id}" tabindex="-1"`:''}>${i?desc(i):'Item unavailable'}</strong>
    <span>Started ${pt(w.started)}</span>
    <span class="state">${i?signal(i)+since:'Unavailable'}</span>${here?back:''}</div>`
  })
  return `<section class="leadBlock ${s===activeScope?'current':''}">
    <div class="heading"><h2>${esc(s)} Lead</h2><span>${leadState(s)==='live'?'Live · ':''}${recipient(s)}</span>
    ${target&&!decision(target)?action(target,'lead'):''}</div>
    <div class="summary"><div><small>NOW</small>${!current||current.length!==b.running.filter(i=>i.state==='running').length?'Unavailable':
      limited(current,'toggle-now'+scopes.indexOf(s),i=>`<p>${desc(i)}${signal(i)!=='Running'?statusLine(i):''}</p>`,2)||'None'}</div>
    <div><small>QUEUED · ${esc(b?.queued_count??'Unavailable')}</small>${b?.queued_count===queue.length?limited(queue,'toggle-q'+scopes.indexOf(s),i=>'<p>'+desc(i)+'</p>',1)||'None':'Details unavailable'}</div>
    <div class="${asks.length?'rust':''}"><small>WAITING ON OWNER</small>${!b||changed.has(s)||!liveReady()?'Unavailable':asks.map(i=>`<p>${desc(i)}<span class="signal">${timing(i)}</span>${action(i,'lead')}</p>`).join('')||'None'}</div></div>
    <h3 class="mobile">Workers</h3><div class="columns"><small>WORKER</small><small>MACHINE</small><small>ITEM</small><small>START</small><small>STATUS</small></div>
    ${workers?workers.join('')||'No workers':'Workers unavailable'}
    ${target&&!linked?`<div class="tail"><span id="target-${target.id}" tabindex="-1"><small>Selected item</small>${desc(target)}${statusLine(target)}</span>
    ${back}</div>`:''}</section>`
}
function status(){
  if(!scopes.length) return '<p>No work in scope</p>'
  const order=[activeScope,...scopes.filter(s=>included(s)&&s!==activeScope)]
  return (order.length>1?`<div class="tabs machine" role="tablist">${scopes.map(s=>button('machine-'+scopes.indexOf(s),esc(s),'',
    `role="tab" aria-selected="${activeScope===s}" tabindex="${activeScope===s?0:-1}"`)).join('')}</div>`:'')+
    limited(order,'toggle-leads',lead,3)
}
