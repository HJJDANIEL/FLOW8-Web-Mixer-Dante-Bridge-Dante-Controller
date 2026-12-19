import {read,pref,ui,hw,enabled,visible} from './model.js'

let current=null, loading=false, saving=false, retry=0
const maskDefaults={...ui.mask}
export const library=()=>structuredClone(current?.library||[])
export const recovery=()=>current?.recovery
export const deskVersion=()=>current?.rev

function apply(data){
  current=data
  for(const k of Object.keys(pref))delete pref[k]
  Object.assign(pref,data.pref)
  ui.mask={...maskDefaults,...pref.mask}
  ui.lib=pref.lib||'mixer'
  ui.alpha=!!pref.alpha
  if(ui.sel<7&&!enabled(ui.sel))ui.sel=visible()[0]
}
async function request(data){
  const r=await fetch('/desk',data?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(data)}:{cache:'no-store'})
  if(!r.ok)throw Error(r.status===413?'快照库过大，未保存':r.status===409?'其他控制端已修改配置，请重试':'服务器配置读写失败')
  return r.json()
}

// Read old browser data once, leaving the originals available as a backup.
async function migrate(data){
  if(hw.demo||read('flow8.migrated',false))return data
  const old=read('flow8.desk',{}),items=read('flow8lib_v1',[])
  const extra=Array.isArray(items)?items.filter(x=>!data.library.some(y=>y.ts===x.ts)):[]
  const legacy=Object.fromEntries(Object.entries(old||{}).filter(([k])=>['fine','hideDb','simple','follow','awake','hidden'].includes(k)))
  if(extra.length||Object.keys(legacy).some(k=>!(k in data.pref))){
    data=await request({rev:data.rev,pref:{...legacy,...data.pref},library:[...data.library,...extra]})
  }
  try{localStorage.setItem('flow8.migrated','true')}catch{}
  return data
}
export async function syncDesk(render,toast){
  if(loading||saving||current?.rev>=hw.desk_rev||Date.now()<retry)return
  loading=true
  try{
    const data=await request()
    apply(data)
    try{apply(await migrate(data))}catch(e){toast('旧配置未导入，浏览器原件已保留。'+e.message)}
    render()
  }catch(e){retry=Date.now()+5000;toast(e.message)}
  finally{loading=false}
}
export async function saveDesk(render,list=current?.library,revision=current?.rev){
  if(!current||loading||saving||!ui.online||revision!==current.rev){
    if(current)apply(current)
    render()
    throw Error('配置已变化或正在同步，请重试')
  }
  saving=true
  try{
    const data={rev:revision,pref:{...pref,mask:ui.mask,alpha:!!ui.alpha,lib:ui.lib},library:list}
    apply(await request(data))
  }catch(e){
    apply(current)
    throw e
  }finally{saving=false;render()}
}
