function tree(rows){
  const byId=new Map(rows.map(i=>[i.id,i]))
  const parents=new Set()
  // A numeric goal field can reference an epic. Follow its own hierarchy within this scope.
  function epicLink(i){
    const ref=byId.get(i.goal)
    return ref?.scope===i.scope && ref.kind==='epic' && ref!==i?ref:null
  }
  function parentOf(i){
    const p=byId.get(i.parent)
    return p?.scope===i.scope?p:epicLink(i)
  }
  for(const i of rows) if(parentOf(i)) parents.add(parentOf(i).id)
  const groups=new Map()
  for(const i of rows){
    let goal,epic,label
    const seen=new Set()
    for(let p=i;p && p.scope===i.scope && !seen.has(p.id);p=parentOf(p)){
      seen.add(p.id)
      if(p.kind==='goal') goal=p
      if(p.kind==='epic') epic??=p
      if(!epicLink(p) && Number.isSafeInteger(p.goal)) label??=p.goal
    }
    const ref=byId.get(label)
    if(ref?.scope===i.scope && ref.kind==='goal') goal??=ref
    const title=label!=null?'Goal #'+label:'Unmapped work' // heads a group whose goal is not a listed item
    const key=JSON.stringify([i.scope,goal?.id||title])
    if(!groups.has(key)) groups.set(key,{title,scope:i.scope,id:goal?.id,members:[],items:[],epics:[]})
    const group=groups.get(key)
    let e=group.epics.find(x=>x.id===epic?.id)
    if(!e) group.epics.push(e={id:epic?.id,members:[],items:[]})
    group.members.push(i)
    if(parents.has(i.id)||i.kind==='goal'){
      if(i.kind!=='goal'&&i.kind!=='epic') e.members.push(i)
      continue
    }
    e.members.push(i)
    group.items.push(i)
    e.items.push(i)
  }
  for(const g of groups.values()) g.epics=g.epics.filter(e=>e.id||e.members.length)
  return [...groups.values()]
}

function verifyAsks(rows,open,entries,answered=[]){
  const ids=new Set(), changed=new Set()
  const byId=new Map(rows.map(i=>[i.id,i]))
  for(const q of open){
    const i=byId.get(q.id)
    const block=entries.find(b=>b.key===q.repo)
    const questions=open.filter(x=>x.repo===q.repo)
    if(i?.state==='needs-david' && i.scope===q.repo && i.scope!=='unidentified' &&
      !answered.some(x=>x.id===q.id) && !q.answer && !q.answered_at && !q.stale && Number.isInteger(i.updated) &&
      i.updated===q.updated &&
      open.filter(x=>x.id===q.id).length===1 &&
      block?.next_ask?.waiting===questions.length && questions.some(x=>x.id===block.next_ask.id) &&
      !entries.some(b=>b.running.some(x=>x.id===q.id))){
      ids.add(q.id)
    }else{
      changed.add(q.repo)
      if(i) changed.add(i.scope)
    }
  }
  for(const i of rows) if(i.updated&&!ids.has(i.id)) changed.add(i.scope)
  for(const b of entries){
    if(b.next_ask&&!ids.has(b.next_ask.id)) changed.add(b.key)
    for(const r of b.running){
      const i=byId.get(r.id)
      if(i?.scope!==b.key||i?.state!==r.state){
        changed.add(b.key)
        if(i) changed.add(i.scope)
      }
    }
  }
  return {ids,changed}
}

// The alarm that moves a running item out of 'moving'; po_observe raises at most one of these per item.
const runningAlarms={unowned_running:'no-owner',stale_running:'silent'}
// po_observe raises running alarms for work items only, so goals and epics belong to no group.
function runningSplit(rows,alarms){
  const flagged=new Map()
  for(const a of alarms) if(Object.hasOwn(runningAlarms,a.kind)) flagged.set(a.item_id,runningAlarms[a.kind])
  return new Map(rows.filter(i=>i.state==='running'&&i.kind!=='goal'&&i.kind!=='epic')
    .map(i=>[i.id,flagged.get(i.id)||'moving']))
}

// Scopes whose two feeds list different running work: one changed between the reads, so neither count is safe.
// Live entries carry no kind, so a goal or epic is told by its snapshot row.
function unsteadyScopes(rows,entries){
  const index=new Map(rows.map(i=>[i.id,i]))
  const work=i=>i?.kind!=='goal'&&i?.kind!=='epic'
  const listed=new Set(rows.filter(i=>i.state==='running'&&work(i)).map(i=>JSON.stringify([i.scope,i.id])))
  const live=new Set(entries.flatMap(b=>b.running
    .filter(r=>r.state==='running'&&work(index.get(r.id))).map(r=>JSON.stringify([b.key,r.id]))))
  return new Set([...listed].filter(k=>!live.has(k)).concat([...live].filter(k=>!listed.has(k)))
    .map(k=>JSON.parse(k)[0]))
}

const alarmsByKind={
  stale_running:[2,'No recent signal'],unowned_running:[2,'Running without an owner'],
  blocked_running:[2,'Blocked work'],repeated_rework:[4,'Repeated rework'],
  low_first_review_pass:[4,'Low first review pass rate'],idle_ready_work:[5,'Idle with ready work']
}
function rank(rows,asks,alarms,workers=[]){
  const index=new Map(rows.map(i=>[i.id,i]))
  const grouped=new Map()
  function add(id,priority,s){
    const item=index.get(id)
    if(!item) return
    if(!grouped.has(id)) grouped.set(id,{...item,priority,signals:[]})
    const issue=grouped.get(id)
    if(issue.signals.includes(s)) return
    if(priority<issue.priority) issue.signals.unshift(s)
    else issue.signals.push(s)
    issue.priority=Math.min(issue.priority,priority)
  }
  for(const q of asks) add(q.id,1,'Waiting on Owner')
  for(const a of alarms){
    const pair=Object.hasOwn(alarmsByKind,a.kind)&&alarmsByKind[a.kind]
    if(pair) add(a.item_id,...pair)
  }
  for(const w of workers) if(w.delivered) add(w.id,3,'Report delivered · attempt still open')
  for(const i of rows){
    if(i.pending) add(i.id,3,'Report handoff pending or uncertain')
    if(i.state==='blocked') add(i.id,6,'Blocked in ledger')
  }
  return [...grouped.values()].sort((a,b)=>a.priority-b.priority ||
    (a.at??Infinity)-(b.at??Infinity)||a.id-b.id)
}
if(typeof module!=='undefined') module.exports={tree,rank,verifyAsks,runningSplit,unsteadyScopes}
