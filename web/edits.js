// The last server snapshot stays separate from what the operator is editing.
// A write acknowledgement means "sent", not "read back from the mixer".
import {peer,st,rec,fx,ble,mixerValue,message,faderKey} from './model.js'

function project(i,k,value) {
 const r=rec(i)
 if(k==='level')r.level_db=value
 else if(/^s\d$/.test(k))(r.sends??=[])[+k[1]]=value
 else if(/^r\d$/.test(k))(r.returns??=[])[+k[1]]=value
 else if(k==='phones')st.phones_db=value
 else if(k==='comp')r.comp=value/100
 else if(k==='delay'){r.delay_ms=value;r.delay_samples=Math.round(value*48)}
 else if(k==='bpm')st.settings.fx_bpm=value
 else if(/^p\d$/.test(k))fx(i)[k]=value
 else if(k.startsWith('eq.')){
  const [,band,prop]=k.split('.'),b=(r.peq||r.geq)?.[band]
  if(b)b[prop]=value
 }else r[k]=value
}

// Compare discrete controls in wire units. A point at e.g. 500 Hz is
// quantized to a MIDI step by the mixer, so strict float equality fails.
function matches(e,s){
 const v=mixerValue(e.i,e.k,s)
 if(!Number.isFinite(v))return false
 if(e.cmd.cmd==='cc'){
  if(e.k.endsWith('.hz'))return Math.abs(v-20*1000**(e.cmd.v/127))<=1.1
  if(s.src==='ble'){
   // BLE bins and MIDI steps have different boundaries. Always display the
   // returned value, but don't report in-bin quantization as a failed write.
   const n=e.cmd.v
   if(faderKey(e.k)&&n>0){
    const db=n*80/127-70
    return Math.abs(v-db)<=(db < -59?1.9:db < -20?.65:.34)
   }
   if(e.k==='gain')return Math.abs(v-(n*80/127-20))<=.51
   if(e.k==='limiter')return Math.abs(v-(n*30/127-30))<=.51
   if(e.k.endsWith('.q'))return Math.abs(v-n*19.7/127)<=(v>=10?.55:.16)
  }
  return message(e.i,e.k,v,s,true).v===e.cmd.v
 }
 if(e.cmd.db===-144)return v< -70
 return Math.abs(v-e.value)<=(e.k==='delay'?.012:e.k==='phones'||e.k[0]==='r'?1:.01)
}

export function createEdits({ack,redraw,notice}){
 const fields=new Map(),queued=new Set(),busy=new Set()
 let latest=null,flushTimer,expiryTimer
 function compose(){
  if(!latest)return
  for(const key of Object.keys(st))delete st[key]
  Object.assign(st,fields.size?structuredClone(latest):latest)
  for(const e of fields.values()){
   project(e.i,e.k,e.value)
   const pair=peer(e.i,e.k)
   if(pair)project(...pair,e.value)
  }
 }
 function clear(){
  clearTimeout(flushTimer);clearTimeout(expiryTimer)
  flushTimer=expiryTimer=null
  fields.clear();queued.clear();busy.clear();compose();latest=null
 }
 function expire(){
  expiryTimer=null
  let changed=false,unverified=false
  for(const [key,e] of fields){
   if(e.sent==null)continue
   const age=performance.now()-e.sent
   if(age>3000 || (age>350 && e.echo && !ble())){
    fields.delete(key);changed=true
    if(!e.echo||!matches(e,latest))unverified=true
   }
  }
  if(changed){compose();redraw()}
  if(unverified)notice('未确认最后一次调整，已显示服务器最新状态')
  if(fields.size)expiryTimer=setTimeout(expire,150)
 }
 function receive(s){
  latest=s
  let different=false
  for(const [key,e] of fields){
   if(e.sent==null)continue
   const match=matches(e,s)
   if(match){
    if(['demo','dump','ble'].includes(s.src))fields.delete(key)
    else {e.echo=true;e.value=mixerValue(e.i,e.k,s)}
   }else if((s.src==='ble'||s.src==='dump') && performance.now()-e.sent>250){
    // A fresh mixer reading takes priority over our local preview.
    fields.delete(key);different=true
   }
  }
  compose()
  if(different)notice('设备回读与调整值不同，已按设备更新')
 }
 function put(i,k,value,continuous=false){
  const key=i+':'+k,cmd=message(i,k,value,st,continuous),wire=JSON.stringify(cmd)
  if(!continuous&&value===0&&faderKey(k)&&cmd.cmd==='cc')
   notice('仅 MIDI 时最接近 0 dB 的档位是 −0.1 dB，连接蓝牙可精确归零')
  const previous=fields.get(key)
  if(previous?.wire===wire)return
  fields.set(key,{i,k,value,cmd,wire})
  queued.add(key)
  if(!flushTimer)flushTimer=setTimeout(flush,16)
 }
 function flush(){
  clearTimeout(flushTimer);flushTimer=null
  for(const key of queued){
   const e=fields.get(key)
   if(busy.has(key))continue
   queued.delete(key)
   // MIDI is coalesced by the server. Keep at most one slow GATT write
   // per control in flight so that a drag never builds a BLE backlog.
   const slow=e.cmd.cmd==='ble'
   if(slow)busy.add(key)
   ack(e.cmd).then(()=>{
    if(fields.get(key)!==e)return
    e.sent=performance.now()
    if(!expiryTimer)expiryTimer=setTimeout(expire,150)
   },error=>{
    if(fields.get(key)!==e)return
    fields.delete(key);compose();redraw();notice(error.message)
   }).finally(()=>{
    if(slow){busy.delete(key);if(queued.has(key))flush()}
   })
  }
 }
 return {put,flush,compose,receive,clear,active:()=>fields.size>0}
}
