import {networkPage} from './network.js'
import {trendMessage} from './dante.js'
import {fitDesk} from './fit.js'
import {keys,busIds,channels,hues,$,esc,clamp,fxId,pref,ui,st,hw,rec,fx,ble,midi,name,title,visible,db,level,lanes,send,cc,message,mixerValue,scopeKey} from './model.js'
import {icon,btn,strip,rail,overview,selected,field,format,place,dBAt,drawEQ,meter,paint,chip,tags} from './widgets.js'
import {setupPage,setupMeters,setupAction,wakeRefresh} from './setup.js'
import {library,recovery,deskVersion,syncDesk,saveDesk} from './desk.js'
import {effects,scenes} from './pages.js'
import {createEdits} from './edits.js'
import {faderKey,linked,monitor,peer} from './model.js'
const nav={mix:'混音',fx:'效果',routing:'路由',scene:'快照',dante:'USB Dante',network:'Dante Controller',setup:'设置'}
const views={fader:'推子',strip:'通道条',selected:'单通道'}
const wakeMsg='蓝牙未连接 · 部分参数等待回读'
const sofMemory={}
let ws,gesture,dirty,timer,lastBackupError,lastVerify,seq=0,lastRender,lastDump
const pending=new Map()
const toast=(s)=>{clearTimeout(timer);$('notice').textContent=s;timer=setTimeout(()=>$('notice').textContent='',4200)}
const edits=createEdits({ack,redraw:render,notice:toast})
function ask(head,text,value,attrs=''){
 const d=$('ask')
 d.innerHTML=`<form method="dialog"><h3>${esc(head)}</h3><p>${esc(text)}</p>
 ${value!=null?`<input ${attrs} value="${esc(value)}" required>`:''}
 <div><button value="cancel" type="button">取消</button><button value="ok" class="lit">确认</button></div></form>`
 d.returnValue=''
 d.querySelector('button').onclick=()=>d.close()
 d.showModal()
 d.querySelector('input')?.select()
 return new Promise(resolve=>d.onclose=()=>resolve(d.returnValue==='ok'?(value!=null?d.querySelector('input').value:true):false))
}
function post(d){
 if(ui.locked){toast('控制已锁定');return false}
 if(!ui.online||ws?.readyState!==1){toast('服务已断开，操作未发送');return false}
 ws.send(JSON.stringify(d))
 return true
}
function ack(d,timeout=6000){
 return new Promise((ok,fail)=>{
  const rid=++seq
  if(!post({...d,rid})){fail(Error('控制不可用'));return}
  const t=setTimeout(()=>{pending.delete(rid);fail(Error('等待设备写入超时'))},timeout)
  pending.set(rid,(e,result)=>{clearTimeout(t);pending.delete(rid);e?fail(Error(e)):ok(result)})
 })
}
async function batch(items){
 if(ui.busy)return
 ui.busy=true;render()
 let n=0
 try{
  for(const d of items){await ack(d);n++}
  toast(`已提交 ${n} 项设置${hw.demo?'':'，请对照回读状态'}`)
 }catch(e){toast(`第 ${n+1} 项停止，已写入 ${n} 项。${e.message}`)}
 finally{ui.busy=false;render()}
}
function connect(){
 ws=new WebSocket((location.protocol==='https:'?'wss://':'ws://')+location.host+'/ws')
 ws.onclose=()=>{
  for(const f of pending.values())f('连接中断')
  edits.clear()
  ui.online=false;ui.meters=[];ui.confirmedInputs=null;gesture=null;lastRender=null;render()
  fetch('/web/app.js',{method:'HEAD',cache:'no-store'}).then(r=>{
   if(r.status===401)location.replace('/login')
   else setTimeout(connect,1500)
  }).catch(()=>setTimeout(connect,1800))
 }
 ws.onmessage=e=>{
  const d=JSON.parse(e.data)
  if(d.t==="trend"||d.point)trendMessage(d)
  if(d.t==='m'||d.t==='state'){
   const old=[hw.midi,hw.capture,hw.ble,hw.aes67?.state].join()
   if((d.s||d.status).dump_ts!==hw.dump_ts)lastDump=Date.now()
   Object.assign(hw,d.s||d.status)
   syncDesk(()=>{wakeRefresh().catch(()=>{});render()},toast)
   if(d.t==='state'){
    ui.online=true
    if(['ble','dump','demo'].includes(d.state.src))ui.confirmedInputs={...d.state.settings}
    edits.receive(d.state)
    const hash=JSON.stringify({...st,ts:0,ble:hw.ble,midi:hw.midi,mode:hw.aes67?.mode})
    if(lastRender!==hash||old!==[hw.midi,hw.capture,hw.ble,hw.aes67?.state].join())render()
    lastRender=hash
   }else{
    ui.meters=hw.capture==='run'?d.m:[]
    if(old!==[hw.midi,hw.capture,hw.ble,hw.aes67?.state].join())render()
    paint();setupMeters()
   }
   if(hw.backup_error&&hw.backup_error!==lastBackupError)toast(hw.backup_error)
   lastBackupError=hw.backup_error
   if(hw.verify_error&&lastVerify!==hw.verify_ts){toast(hw.verify_error);lastVerify=hw.verify_ts}
  }else if(d.t==='scan'){ui.devices=d.devices;render();if(d.err)toast(d.err)}
  else if(pending.has(d.rid))pending.get(d.rid)(d.error,d)
  else if(d.t==='error')toast(d.error)
 }
}
function render(){
 if(gesture){dirty=true;return}
 dirty=false
 const main=$('surface'),m=ui.page==='mix',active=ui.bus,view=ui.view
 const old=main.querySelector('.banks, .editor, .effects, .f8-setup, .scenePage')
 const pos=[old?.scrollTop||0,old?.scrollLeft||0]
 const patchScroll=old?.querySelector('.dp-scroll')?.scrollLeft
 const bandScroll=old?.querySelector('.bands')?.scrollLeft
 const mixerScroll=main.querySelector('.mixer.selected')?.scrollTop
 const focus=document.activeElement,focused=focus?.dataset?.action
 const logo=`<button class="logo" data-action="home">${icon('waveform',28)}<b>FLOW <i>8</i></b></button>`
 const ok=ui.online
 $('top').innerHTML=logo+`<nav>${Object.entries(nav).map(([id,label])=>btn('page:'+id,icon(id==='network'?'aes67':id)+`<span>${id==='network'?'<span class=net-prefix>Dante </span><span class=net-long>Controller</span><span class=net-short>分配</span>':label}</span>`,ui.page===id?'active':'',true,label)).join('')}</nav>
 <div class="spring"></div>${btn('device',`<i class="dot"></i>${!ok?'连接中':hw.demo?'模拟模式':'FLOW 8'}`,`status ${!ok?'bad':hw.demo?'demo':''}`)}
 ${btn('lock',icon(ui.locked?'lock':'open'),ui.locked?'lit':'plain',true,ui.locked?'解锁控制':'锁定控制')}${btn('expand',icon('expand'),'plain',true,'全屏')}`
 $('bar').innerHTML=`${btn('home',icon('home',17)+' HOME','home')}
 ${m?`<div class="views">${Object.entries(views).map(([v,label])=>btn('view:'+v,label,view===v?'selected':'')).join('')}</div>`:`<b>${nav[ui.page]}</b>`}
 <div class="spring"></div>
 ${!ok?'<span class="warn">连接已断开</span>':!ble()?btn('device',icon('bt',16)+' 连接蓝牙','connect',true,wakeMsg):''}
 ${m?`<div class="mixLabel" ${tags(active)}><small>${active===15?'MIX':'SEND TO'}</small>${monitor(active)&&linked()?'MON 1+2':keys[active]}</div>`:''}`
 $('bar').hidden=!m
 document.body.classList.toggle('mixmode',m)
 document.body.classList.toggle('no-db',!!pref.hideDb)
 document.body.style.setProperty('--bus',hues[active])
 const list=visible()
 if(m){
  const editor=view==='selected'
  const isFx=editor&&fxId(ui.sel)
  const bank=`<div class="banks ${view==='strip'?'compact':''} ${active!==15?'sof':''}" style="--count:${list.length+1}">${[...list,active].map(view==='strip'?overview:strip).join('')}</div>`
  main.innerHTML=`<div class="mixer ${view}">${editor?(isFx?effects():selected(ui.sel)):bank}</div>${rail()}`
 }else if(ui.page==='network')networkPage(main,ask,toast)
 else main.innerHTML=ui.page==='fx'?effects():ui.page==='scene'?scenes():setupPage()
 // Seed new meters before layout commits the empty CSS transition baseline.
 paint()
 if(ui.busy||ui.locked)main.inert=true
 else main.inert=false
 fitDesk()
 const tgt=main.querySelector('.banks, .editor, .effects, .f8-setup, .scenePage')
 if(old&&tgt&&tgt.className===old.className)tgt.scrollTo(pos[1],pos[0])
 if(patchScroll)tgt?.querySelector('.dp-scroll')?.scrollTo(patchScroll,0)
 if(bandScroll)tgt?.querySelector('.bands')?.scrollTo(bandScroll,0)
 if(mixerScroll)main.querySelector('.mixer.selected')?.scrollTo(0,mixerScroll)
 const cap=ok&&hw.capture==='run',a=hw.aes67||{}
 const lamp=(s,v,act)=>btn(act,`<i class="dot"></i>${s}`,v?'good':'dim')
 const usb=st.settings.usb_mode
 const dante=a.mode?.startsWith('inferno')
 $('bottom').innerHTML=lamp('USB '+(cap?'48 kHz':'—'),cap,'device')+lamp('MIDI',midi(),'device')+lamp('BLE',ble(),'device')+lamp('Dante '+(!dante?'—':a.state==='running'?'10×4':'等待'),ok&&dante&&a.state==='running','setup:page:dante')+
 `<span>${ui.busy?'正在写入…':ui.locked?'控制已锁定':!ok?'等待重连':hw.demo?'模拟设备':st.src==='shadow'?'写入值 · 待回读':ui.stale?'上次回读 · 已过期':st.src==='ble'?'蓝牙已回读':st.src==='dump'?'MIDI 已回读':'等待设备回读'}</span><span class="spring"></span>
 <span>${usb==null?'USB':usb?'STR':'REC'} · XRUN ${hw.xruns??'—'}</span><time></time>`
 if(focused)document.querySelector(`[data-action="${CSS.escape(focused)}"]`)?.focus({preventScroll:true})
 redraw();setupMeters();clock()
}
function redraw(){document.querySelectorAll('[data-eq]').forEach(el=>drawEQ(el))}
function clock(){const t=document.querySelector('time');if(t)t.textContent=new Date().toLocaleTimeString('zh-CN',{hour12:false})}
setInterval(()=>{
 clock()
 const stale=!!hw.read_source&&(!hw.dump_ts||!lastDump||Date.now()-lastDump>7500||hw.read_expired)
 if(stale!==ui.stale){ui.stale=stale;render()}
},1000)
window.addEventListener('resize',()=>{fitDesk();redraw()})
window.addEventListener('pageshow',e=>{if(e.persisted)location.reload()})
function view(v){
 ui.page='mix';ui.view=v
 if(v==='selected'&&fxId(ui.sel))ui.page='fx'
}
function target(i){
 ui.bus=i
 if(ui.sel>6)ui.sel=i
 if(pref.follow&&ble())post(send('output',i))
}
async function changeFlag(i,k){
 const old=rec(i)[k],v=old?0:1
 if(old==null)return toast('等待设备回读')
 if(k==='phantom'){
  if(!await ask(`${title(i)} · ${v?'开启':'关闭'} +48V`,'请先静音下游设备，确认话筒、连接线与幻象供电兼容。'))return
  if(old!==rec(i)[k]||!ble())return toast('设备状态已变化，请重新确认')
  post(send('phantom',i,{v,confirm:true}))
 }else post(message(i,k,v))
}
async function editNumber(i,k){
 const v=mixerValue(i,k),[l,h,s,u]=field(k)
 const label=k==='pan'?'声像　−1 左 / 0 中 / 1 右':k.startsWith('eq')?'EQ '+(+k.split('.')[1]+1):k==='level'?'主推子':k
 const val=await ask(`${title(i)} · ${label}`,`${l} 至 ${h} ${u}${l===-71?'，−71 代表 −∞':''}`,v==null?'':Math.max(l,Number(v.toFixed(3))),`type="number" min="${l}" max="${h}" step="${s===1?1:'any'}"`)
 if(val!==false&&val!==''){
  edits.put(i,k,+val);edits.flush();edits.compose();render()
 }
}
async function scenesClick(a,k){
 const revision=deskVersion(),list=library(),idx=+k,item=list[idx]
 if(a==='editSnap'){ui.editSnap=!ui.editSnap;ui.slot=null}
 if(a==='slot')ui.slot=idx
 if(a==='hwedit'){
  const slot=ui.slot,expected=st.snap_names?.[slot-1]
  const text=k==='delete'?'':await ask('写入机内快照 '+slot,'名称限 1–20 个 ASCII 字符',expected||'','maxlength="20" pattern="[ -~]+"')
  if(text===false||!await ask('确认修改机内槽位 '+slot,'此操作会更改设备存储，无法撤销。请确认槽位与名称。'))return
  await ack(send('snapshot',0,{edit:k,slot,text,expected,confirm:true}))
  toast('写入指令已发送，请核对机内名称')
 }
 if(a==='lib')ui.lib=k
 if(a==='mask')ui.mask[k]=!ui.mask[k]
 if(a==='sort')ui.alpha=!ui.alpha
 if(['lib','mask','sort'].includes(a))await saveDesk(render)
 if(a==='new'||a==='renameLib'){
  if(a==='new'&&!Object.values(ui.mask).some(Boolean))return toast('请先选择保存范围')
  const next=await ask(a==='new'?'新建服务器快照':'修改快照名','所有登录设备都能查看和调用',item?.name||'','maxlength="48"')
  if(!next||!next.trim())return
  if(item)item.name=next.trim()
  else{
   if(edits.active()||!hw.demo&&(ui.stale||!hw.dump_ts||!['ble','dump'].includes(st.src)))return toast('请等待完整设备回读后再保存')
   list.unshift({name:next.trim(),mask:{...ui.mask},data:st,ts:Date.now()})
  }
  await saveDesk(render,list,revision)
 }
 if(a==='delete'&&await ask('删除服务器快照',item.name)){list.splice(idx,1);await saveDesk(render,list,revision)}
 if(a==='restore'||a==='previous'&&recovery()){
  const previous=a==='previous'
  const mask=Object.fromEntries(Object.entries(ui.mask).map(([key,on])=>[key,!!(on&&(previous||item.mask[key]))]))
  const scope=Object.keys(mask).filter(key=>mask[key]).join(' · ')
  if(!scope)return toast('未选择此快照包含的分组')
  if(!await ask(previous?'恢复服务器上次运行备份':'调用 '+item.name,
    scope+'。只写入有差异的参数，完成后统一回读。音量和路由可能改变，请先静音下游设备。'))return
  if(edits.active()||ui.busy||deskVersion()!==revision)return toast('快照或编辑状态有变化，请重新确认')
  ui.busy=true;render()
  try{
   const result=await ack({cmd:'restore',rev:revision,mask,previous,index:idx,confirm:true},35000)
   toast((result.sent?'已提交 '+result.sent+' 条 · '+result.batches+' 批':'参数已一致，无需写入')+
    ' · 已核对 '+result.checked+' 项 · '+(result.elapsed_ms/1000).toFixed(2)+' 秒')
  }finally{ui.busy=false;render()}
 }
 if(a==='recall'&&await ask('调用机内快照 '+k,'当前混音和路由可能被替换。请先静音下游设备。')){
  await ack({cmd:'pc',ch:16,v:idx});toast('快照调用指令已发送')
 }
}
async function click(el){
 const action=el.dataset.action,[a,k,p]=action.split(':'),i=+k
 if(a==='lock'){ui.locked=!ui.locked;render();return}
 if(ui.locked)return toast('点击顶栏锁图标解锁')
 if(ui.busy)return toast('请等待批量写入完成')
 if(a==='setup')return setupAction(action,el,{render,post,toast,ask,ack})
 if(a==='expand'){
   if(document.fullscreenElement)await document.exitFullscreen()
   else await document.documentElement.requestFullscreen()
   return
 }
 if(a==='page'){ui.page=k;if(k==='mix'&&fxId(ui.sel))view('fader')}
 if(a==='device'){ui.page='setup';ui.setup='device'}
 if(a==='home'){
  if(ui.page==='mix'&&ui.bus===15)view(({fader:'strip',strip:'selected',selected:'fader'})[ui.view])
  else{if(ui.bus!==15)target(15);view('fader')}
 }
 if(a==='view')view(k)
 if(a==='bus'){target(i);if(ui.view==='selected')view('fader')}
 if(a==='select'){ui.sel=i;view('selected')}
 if(a==='next'||a==='prev'){
  const ids=[...visible(),15,10,11]
  ui.sel=ids[(ids.indexOf(ui.sel)+(a==='prev'?-1:1)+ids.length)%ids.length]
 }
 if(a==='rename'){
  const v=await ask('修改 '+title(i)+' 名称','最多 21 个 ASCII 字符',rec(i).name||'','maxlength="21" pattern="[ -~]+"')
  if(v)post(message(i,'name',v))
 }
 if(a==='number')return editNumber(i,p)
 if(a==='flag')return changeFlag(i,p)
 if(a==='on'){
  if(i>=7||ui.bus===15)return changeFlag(i,'mute')
  const key=i+'/'+(monitor(ui.bus)&&linked()?'linked':ui.bus),db=level(i)
  if(db>=-70){sofMemory[key]=db;post(message(i,scopeKey(i),-71))}
  else if(sofMemory[key]!=null)post(message(i,scopeKey(i),sofMemory[key]))
  else return editNumber(i,scopeKey(i))
 }
 if(a==='clear')for(const id of [...channels,...busIds])if(rec(id).solo&&(id<7||ble()))post(message(id,'solo',0))
 if(a==='fxmute')post(cc(16,1,st.settings.fx_mute?0:127))
 if(a==='preset')post(message(i,'preset',+p))
 if(a==='variant')post(message(i,'p2',+p))
 if(a==='tap'){post({cmd:'tap'});return}
 if(a==='flat'&&await ask('拉平均衡',`将 ${title(i)} 的全部频段增益设为 0 dB。`)){
  await batch(Array.from({length:i<7?4:9},(_,k)=>message(i,`eq.${k}.db`,0)))
 }
 if(ui.page==='scene')await scenesClick(a,k)
 render()
}
document.addEventListener('click',e=>{
 const b=e.target.closest('[data-action]')
 if(b&&!b.disabled&&!b.closest('[inert]'))click(b).catch(e=>toast(e.message))
})
function previewBand(i,bands,index){
 const d=bands[index]
 for(const cv of document.querySelectorAll('canvas[data-eq="'+i+'"]'))drawEQ(cv,bands)
 const row=document.querySelectorAll('.bands .band')[index]
 if(!row)return
 const slider=row.querySelector('input')
 slider.value=d.db
 slider.style.setProperty('--fill',100*(d.db+15)/30+'%')
 for(const p of ['db','hz']){
  const k='eq.'+index+'.'+p
  const number=row.querySelector('[data-action="number:'+i+':'+k+'"] b')
  if(number)number.textContent=format(k,d[p])
 }
}
const base=(node)=>{const [n,k]=node.closest('[data-param]').dataset.param.split(':');return [+n,k]}
document.addEventListener('pointerdown',e=>{
 if(gesture||e.button!==0||ui.locked||ui.busy)return
 const t=e.target.closest('.track,.knob,.range input,.big')
 if(!t||t.disabled||t.closest('[inert]'))return
 const act={t,p:e.pointerId,x:e.clientX,y:e.clientY}
 if(t.matches('.big')){
   if(!midi())return
   const i=+t.dataset.eq,r=rec(i),b=t.getBoundingClientRect()
   const bands=(r.peq||r.geq)?.map(x=>({...x}))
   let index=-1,nearest=e.pointerType==='touch'?27:18
   bands?.forEach((d,j)=>{
    const distance=Math.hypot(e.clientX-b.left-b.width*Math.log10(d.hz/20)/3,e.clientY-b.top-(b.height-20*b.height/t.clientHeight)*(.5-d.db/36))
    if(distance<nearest){nearest=distance;index=j}
   })
   if(index<0)return
   Object.assign(act,{i,bands,index,bounds:b,start:{...bands[index]}})
 }else{
   const [i,k]=base(t)
   if(!t.matches('input')&&!midi())return
   const v=mixerValue(i,k)
   if(!t.matches('input')&&v==null){toast('当前值未知，请先连接蓝牙回读，或点击数值直接输入');return}
   Object.assign(act,{i,k,v})
 }
 gesture=act
 if(!t.matches('input')){t.setPointerCapture(e.pointerId);e.preventDefault()}
})
document.addEventListener('pointermove',e=>{
 if(!gesture||gesture.p!==e.pointerId)return
 const {t,i,k,x,y,v,bounds:b,bands,index}=gesture
 const dx=e.clientX-x,dy=y-e.clientY
 if(bands){
   const d=bands[index],start=gesture.start,slow=e.shiftKey?.25:1
   const hz=pref.simple?start.hz:clamp(Math.round(start.hz*1000**(dx*slow/b.width)),20,20000)
   const gain=clamp(start.db+36*dy*slow/(b.height-20*b.height/t.clientHeight),-15,15)
   if(hz!==d.hz)edits.put(i,'eq.'+index+'.hz',hz)
   if(gain!==d.db)edits.put(i,'eq.'+index+'.db',gain)
   d.hz=hz;d.db=gain
   previewBand(i,bands,index)
   gesture.changed=true
 }else if(!t.matches('input')){
   const slow=(e.shiftKey||pref.fine)?.25:1
   let n
   if(k==='pan'){
    n=clamp(v+(dy+dx)/90*slow,-1,1)
    t.style.setProperty('--turn',n*138+'deg')
    t.parentNode.querySelector('.value b').textContent=format(k,n)
   }else{
    const p=clamp(place(v)+dy*100/t.firstElementChild.getBoundingClientRect().height*slow,0,100)
    n=dBAt(p)
    if(Math.abs(n)<=.25)n=0
    t.querySelector('.handle').style.bottom=(n===0?place(0):p)+'%'
    t.parentNode.querySelector('.readout b').textContent=db(n)
   }
   gesture.lastValue=n
   edits.put(i,k,n,true)
   gesture.changed=true
 }
})
function end(e){
 if(!gesture||e.pointerId!=null&&gesture.p!==e.pointerId)return
 if(gesture.lastValue===0&&(faderKey(gesture.k)||gesture.k==='gain'))
  edits.put(gesture.i,gesture.k,0)
 edits.flush()
 const changed=gesture.changed
 gesture=null
 if(changed)edits.compose()
 if(dirty||changed)render()
}
for(const k of ['pointerup','pointercancel','lostpointercapture'])document.addEventListener(k,end)
window.addEventListener('blur',end)
document.addEventListener('input',e=>{
 const t=e.target
 if(!t.matches('.range input'))return
 const [i,k]=base(t),n=+t.value
 t.style.setProperty('--fill',100*(n-t.min)/(t.max-t.min)+'%')
 t.parentNode.querySelector('.value b').textContent=format(k,n)
 const pair=peer(i,k)
 if(pair){
  const other=document.querySelector('.range[data-param="'+pair.join(':')+'"] input')
  if(other){
   other.value=t.value
   other.style.setProperty('--fill',t.style.getPropertyValue('--fill'))
   other.parentNode.querySelector('.value b').textContent=format(k,n)
  }
 }
 if(k.startsWith('eq.')){
  const r=rec(i),bands=(r.peq||r.geq)?.map(d=>({...d})),j=+k.split('.')[1]
  if(bands?.[j]){bands[j].db=n;previewBand(i,bands,j)}
 }
 edits.put(i,k,n,!!gesture)
 if(gesture){gesture.changed=true;gesture.lastValue=n}
 else {edits.flush();edits.compose()}
})
document.addEventListener('keydown',e=>{
 if($('ask').open||ui.locked||ui.busy)return
 if(e.key==='Escape'){view('fader');if(ui.bus!==15)target(15);render()}
 const t=e.target.closest('.handle,.knob')
 if(!t||!['ArrowDown','ArrowUp','ArrowLeft','ArrowRight'].includes(e.key))return
 e.preventDefault()
 const [i,k]=base(t),v=mixerValue(i,k)
 if(v==null||!midi())return
 const d=['ArrowUp','ArrowRight'].includes(e.key)?1:-1
 edits.put(i,k,k==='pan'?clamp(v+.02*d,-1,1):clamp(Math.max(-71,v)+.7*d,-71,10))
 edits.compose();render()
})
render();connect()
