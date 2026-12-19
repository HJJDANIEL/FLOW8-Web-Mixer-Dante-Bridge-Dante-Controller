import {esc,ui} from './model.js'
import {icon} from './widgets.js'

const equal=(a,b)=>JSON.stringify(a)===JSON.stringify(b)
const format=s=>s?s[0]+' · '+s[1]:'未分配'
const flag=r=>!r.source?'empty':[9,10].includes(r.status)?'live':[0,1,8].includes(r.status)?'wait':'fault'
const words={live:'接收中',wait:'等待连接',fault:'订阅异常',empty:'未分配',edit:'待应用'}
const channel=n=>String(n).padStart(2,'0')
const disabled=b=>b?'disabled':''
const draft=new Map()
const folded={tx:new Set(),rx:new Set()}
const key=(device,r)=>device.ip+'/'+r.id
const total=(list,axis)=>list.reduce((n,d)=>n+d[axis].length,0)
let span=1,writing=false,fetching=false,view,ask,toast,data,error='',timer,version=0

function axes(){
 const list=data?.devices||[]
 return {tx:list.filter(d=>d.tx.length),rx:list.filter(d=>d.rx.length)}
}
function route(device,r){
 const id=key(device,r),changed=draft.has(id)
 return {r,changed,source:changed?draft.get(id):r.source,state:changed?'edit':flag(r)}
}
function axisTools(axis,list){
 const name=axis==='tx'?'发送设备':'接收设备'
 const all=expand=>`<button data-all="${axis}" data-open="${+expand}" title="${expand?'展开':'收起'}全部${name}" aria-label="${expand?'展开':'收起'}全部${name}">${expand?'+':'−'}</button>`
 return `<div class="nr-axis ${axis}"><b>${name} ${axis.toUpperCase()}</b><small>${total(list,axis)}</small>${all(true)}${all(false)}</div>`
}
function deviceButton(device,axis){
 const closed=folded[axis].has(device.name)
 const label=`${closed?'展开':'收起'} ${device.name} · ${axis.toUpperCase()} · ${device.ip}`
 return `<button class="nr-device ${axis}" data-fold="${axis}" data-device="${esc(device.ip)}" aria-expanded="${!closed}" aria-label="${esc(label)}" title="${esc(label)}">
 <span class="nr-toggle">${closed?'+':'−'}</span><b>${esc(device.name)}</b><small>${device[axis].length}</small></button>`
}
function group(device){
 const closed=folded.tx.has(device.name)
 return {device,closed,n:closed?1:device.tx.length}
}
function headings(tx,rx,groups){
 const corner=`<th class="nr-corner" rowspan="2">${axisTools('tx',tx)}${axisTools('rx',rx)}</th>`
 const heads=groups.map(({device,n,closed})=>`<th scope="colgroup" colspan="${n}" class="nr-tx-group ${closed?'closed':''}">${deviceButton(device,'tx')}</th>`).join('')
 const names=groups.map(({device,closed})=>closed?`<th class="nr-end">已收起</th>`:
  device.tx.map((c,j)=>`<th scope="col" data-col="${device.ip}-${c.id}" class="${j===device.tx.length-1?'nr-end':''}" title="${esc(device.name+' · TX '+c.id+' · '+c.label)}"><span>${esc(c.label)}</span></th>`).join('')).join('')
 return `<thead><tr>${corner}${heads}</tr><tr>${names}</tr></thead>`
}
function breakdown(routes,device){
 const links=routes.filter(a=>a.source?.[0]===device.name)
 const changing=routes.some(a=>a.changed&&(a.source?.[0]===device.name||a.r.source?.[0]===device.name))
 if(!links.length&&!changing)return ''
 const state=changing?'edit':links.some(a=>a.state==='fault')?'fault':links.some(a=>a.state==='wait')?'wait':'live'
 const title=links.map(a=>`${a.source[1]} → RX ${a.r.id} · ${words[a.state]}`).join('\n')||'待断开'
 return `<span class="nr-summary ${state}" title="${esc(title)}"><i></i>${links.length} 路</span>`
}
function groupRow(rx,routes,groups){
 const summary=groups.map(({device,n})=>`<td colspan="${n}" class="nr-end">${rx===device?'':breakdown(routes,device)}</td>`).join('')
 return `<tr class="nr-rx-group"><th scope="rowgroup">${deviceButton(rx,'rx')}</th>${summary}</tr>`
}
function cells(rx,a,{device:tx,closed,n}){
 const {r,source,state,changed}=a
 if(rx===tx)return `<td class="nr-self nr-end" colspan="${n}" aria-label="同一设备"></td>`
 if(closed){
  const linked=source?.[0]===tx.name
  return `<td class="nr-folded nr-end"><span class="${state}">${linked?'<i></i>'+esc(source[1]):''}</span></td>`
 }
 return tx.tx.map((c,j)=>{
  const on=source?.[0]===tx.name&&source[1]===c.label
  const before=r.source?.[0]===tx.name&&r.source[1]===c.label
  const mark=on?changed?'+':state==='live'?'✓':state==='wait'?'…':'!':before?'−':''
  const action=before!==on?'还原':on?'断开':'分配'
  const tip=`${action} · ${tx.name} / ${c.label} → ${rx.name} / RX ${r.id}`
  return `<td class="${j===n-1?'nr-end':''}"><button type="button" class="nr-cell ${on?state:before?'cut':''}" data-sender="${tx.ip}" data-tx="${c.id}" aria-label="${esc(tip)}" aria-pressed="${on}" title="${esc(tip)}">${mark}</button></td>`
 }).join('')
}
function row(rx,a,groups){
 const {r,changed,source,state}=a
 const title=words[state]+(state==='fault'?' · '+r.status:'')
 const name=r.label===channel(r.id)||r.label==='RX '+r.id?'RX '+channel(r.id):r.label
 const details=source?`<strong>${esc(source[1])}</strong> · ${esc(source[0])}`:changed?'待断开':'未分配'
 return `<tr data-rx="${r.id}"><th scope="row"><div class="nr-route">
 <b title="${esc(rx.name)} · RX ${r.id} · ${esc(r.label)}">${esc(name)}</b>
 <span class="${state}" title="${esc(title+' · '+format(source))}"><i></i>${details}</span>
 ${changed||source?`<button class="nr-clear" data-clear aria-label="${changed?'撤销':'断开'} ${esc(rx.name)} RX ${r.id}" title="${changed?'撤销修改':'断开订阅'}">${changed?'↶':icon('close',14)}</button>`:''}
 </div></th>${groups.map(g=>cells(rx,a,g)).join('')}</tr>`
}
function matrix(tx,rx){
 const groups=tx.map(group)
 const columns=groups.map(({n})=>`<colgroup span="${n}" ${n<5?`style="width:calc(var(--closed) / ${n})"`:''}></colgroup>`).join('')
 const width=groups.reduce((sum,g)=>sum+(g.n<5?0:g.n),0)
 const compact=groups.filter(g=>g.n<5).length
 const rows=rx.map(device=>{
  const routes=device.rx.map(r=>route(device,r))
  const body=folded.rx.has(device.name)?'':routes.map(a=>row(device,a,groups)).join('')
  return `<tbody data-receiver="${device.ip}">${groupRow(device,routes,groups)}${body}</tbody>`
 }).join('')
 return `<div class="nr-scroll" ${writing?'inert':''}>
 <table aria-label="Dante 网络路由矩阵" style="--nt:${width};--nc:${compact}" data-compact="${!width}">
 <colgroup class="nr-first"></colgroup>${columns}
 ${headings(tx,rx,groups)}${rows}</table></div>`
}
function draw(){
 if(!view?.isConnected)return
 const {tx,rx}=axes()
 const old=view.querySelector('.nr-scroll')
 const errors=error||data?.errors.join(' · ')
 const count=draft.size
 const sizes=[1,2,4,8,16,32].filter(n=>n===1||tx.some(t=>t.tx.length>=n&&rx.some(d=>d!==t&&d.rx.length>=n)))
 if(!sizes.includes(span))span=1
 const status=writing?'正在写入并回读…':count?`待应用 ${count} 路`:data?`${data.devices.length} 台设备`:'正在发现设备…'
 view.innerHTML=`<div class="nr-top">
 <h2>Dante Controller</h2><span class="nr-count" role="status">${status}</span>
 <div class="spring"></div>
 <button data-net="refresh" ${disabled(count||writing)}>刷新</button>
 <button data-net="reset" ${disabled(!count||writing)}>撤销</button>
 <button class="lit" data-net="save" ${disabled(!count||writing||!!error)}>应用${count?' ('+count+')':''}</button></div>
 ${errors?`<div class="nr-error" role="alert">${esc(errors)}</div>`:''}
 ${rx.length||tx.length?`<div class="nr-key"><label>连续分配 <select data-choose="span" aria-label="连续分配" ${disabled(writing)}>${sizes.map(n=>`<option value="${n}" ${n===span?'selected':''}>${n} 路</option>`).join('')}</select></label>
 <div class="spring"></div><span class="live"><i></i>接收中</span><span class="wait"><i></i>等待</span><span class="fault"><i></i>异常</span><span class="edit"><i></i>待应用</span></div>
 ${matrix(tx,rx)}`:`<div class="nr-empty">${data?'未发现 Dante 设备':error?'暂时无法读取路由':'正在读取 Dante 网络…'}</div>`}`
 if(old)view.querySelector('.nr-scroll')?.scrollTo(old.scrollLeft,old.scrollTop)
}
async function request(path,body){
 const res=await fetch('/network-routes'+path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{cache:'no-store'})
 if(!res.ok)throw Error(res.status===401?'请重新登录':(await res.text()).slice(0,120))
 return res.json()
}
async function refresh(force=false){
 if(fetching||writing||draft.size||!view?.isConnected||document.hidden)return
 fetching=true
 const started=version
 try{
  const next=await request(force?'?refresh=1':'')
  if(writing||draft.size||started!==version)return
  const changed=!equal(data,next)||error
  data=next;error=''
  if(changed)draw()
  if(force)toast('已刷新网络路由')
 }catch(e){
  if(!writing&&!draft.size&&started===version){error=e.message;data=null;draw()}
 }finally{fetching=false}
}
function stage(rx,r,source){
 const id=key(rx,r)
 if(equal(r.source,source))draft.delete(id)
 else draft.set(id,source)
}
function pending(){
 return axes().rx.map(rx=>({
  receiver:rx.name,ip:rx.ip,confirm:true,
  changes:rx.rx.filter(r=>draft.has(key(rx,r))).map(r=>({rx:r.id,base:r.source,source:draft.get(key(rx,r))}))
 })).filter(g=>g.changes.length)
}
async function save(){
 const groups=pending(),count=draft.size
 const lines=groups.map(g=>[g.receiver,...g.changes.map(c=>`RX ${c.rx}　${format(c.base)} → ${c.source?format(c.source):'断开'}`)].join('\n'))
 const modal=document.getElementById('ask')
 modal.classList.add('nr-confirm')
 let ok
 try{ok=await ask('应用 '+count+' 路订阅',lines.join('\n\n'))}
 finally{modal.classList.remove('nr-confirm')}
 if(!ok||!ui.online||ui.locked||writing||!view.isConnected)return
 writing=true;version++;draw()
 let confirmed=0
 try{
  // One receiver per request. Stop at the first conflict or unverified response.
  for(const group of groups){
   const result=await request('',group)
   const {verified,warnings,...next}=result
   confirmed+=verified.length
   const current=data.devices.find(d=>d.ip===group.ip)
   const actual=next.devices.find(d=>d.ip===group.ip&&d.name===group.receiver)
   for(const n of verified){
    draft.delete(group.ip+'/'+n)
    const row=actual?.rx.find(r=>r.id===n)
    if(row)Object.assign(current.rx.find(r=>r.id===n),row)
   }
   if(warnings.length||verified.length!==group.changes.length)
    throw Error(group.receiver+' · '+(warnings.join(' · ')||'回读不完整'))
   if(!draft.size)data=next
  }
  toast(`回读已确认 ${confirmed} / ${count} 路`)
 }catch(e){
  error=`回读已确认 ${confirmed} / ${count} 路 · ${e.message} · ${draft.size?'请撤销剩余草稿并刷新核对':'请刷新核对'}`
  toast(error)
 }finally{writing=false;draw()}
}
function fold(axis,device,closed){
 if(closed)folded[axis].add(device.name)
 else folded[axis].delete(device.name)
}
function click(e){
 const el=e.target.closest('button')
 if(!el||el.disabled||writing||ui.locked||ui.busy)return
 const {net,all,open,fold:axis,device,sender}=el.dataset
 if(net==='refresh')return refresh(true)
 if(net==='save'){
  if(!ui.online)return toast('服务已断开')
  return save()
 }
 if(net==='reset'){draft.clear();error='';refresh(true)}
 else if(all){
  for(const d of axes()[all])fold(all,d,open==='0')
 }else if(axis){
  const d=data.devices.find(d=>d.ip===device)
  fold(axis,d,!folded[axis].has(d.name))
 }else{
  const rx=data.devices.find(d=>d.ip===el.closest('tbody')?.dataset.receiver)
  const id=Number(el.closest('tr')?.dataset.rx)
  const i=rx?.rx.findIndex(r=>r.id===id)
  if(!rx||i<0)return
  const r=rx.rx[i],a=route(rx,r)
  const before=new Map(draft)
  if(el.hasAttribute('data-clear'))stage(rx,r,a.changed?r.source:null)
  else{
   const tx=data.devices.find(d=>d.ip===sender)
   if(!tx||rx===tx)return
   const j=tx.tx.findIndex(c=>c.id===Number(el.dataset.tx))
   if(j<0)return
   const target=[tx.name,tx.tx[j].label]
   if(span===1&&equal(a.source,target)){
    stage(rx,r,a.changed?r.source:null)
   }else{
    if(i+span>rx.rx.length||j+span>tx.tx.length)return toast('连续分配超出当前设备通道范围')
    for(let k=0;k<span;k++)stage(rx,rx.rx[i+k],[tx.name,tx.tx[j+k].label])
   }
  }
  if(draft.size>32){
   draft.clear();before.forEach((v,k)=>draft.set(k,v))
   return toast('每次最多应用 32 路')
  }
  if(!draft.size)error=''
 }
 draw()
}
export function networkPage(main,confirm,notify){
 if(view?.isConnected)return
 ask=confirm;toast=notify
 view=document.createElement('section')
 view.className='nr'
 main.replaceChildren(view)
 view.onclick=click
 view.onchange=e=>{if(e.target.dataset.choose==='span')span=Number(e.target.value)}
 view.onpointerover=e=>{
  const cell=e.target.closest('.nr-cell')
  const head=cell&&view.querySelector(`[data-col="${cell.dataset.sender}-${cell.dataset.tx}"]`)
  view.querySelector('.nr-highlight')?.classList.remove('nr-highlight')
  head?.classList.add('nr-highlight')
 }
 draw();refresh()
 clearInterval(timer)
 timer=setInterval(()=>{
  if(!view.isConnected)clearInterval(timer)
  else refresh()
 },4000)
}
