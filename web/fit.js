// Reflow only on layout or metadata changes, never on meter frames.
const pages=new Map()
const key=()=>document.querySelector('.f8-setup')?.dataset.page||'scenes'
const all=(root,q)=>Array.from(root.querySelectorAll(q))
function paginate(items,count,bar){
 const total=Math.ceil(items.length/count)
 if(total<2)return
 const id=key(),n=Math.min(pages.get(id)||0,total-1)
 const controls=document.createElement('div')
 controls.className='desk-pages'
 controls.innerHTML=`<button aria-label="上一页" ${n===0?'disabled':''}>‹</button><b>${n+1} / ${total}</b><button aria-label="下一页" ${n+1===total?'disabled':''}>›</button>`
 controls.querySelectorAll('button').forEach((b,i)=>b.onclick=()=>{
   pages.set(id,n+(i?1:-1))
   fitDesk()
 })
 bar.append(controls)
 items.forEach((el,i)=>el.classList.toggle('desk-hide',Math.floor(i/count)!==n))
}
function fit(el){
 el.style.zoom=''
 for(let i=0;i<5;i++){
  const h=el.clientHeight, need=el.scrollHeight
  if(!h||need<=h)break
  el.style.zoom=(Number(el.style.zoom)||1)*h/(need+5)
 }
}
export function fitDesk(){
 const root=document.getElementById('surface')
 all(root,'.desk-hide').forEach(el=>el.classList.remove('desk-hide'))
 all(root,'.desk-pages').forEach(el=>el.remove())
 const pane=root.querySelector('.f8-setup')
 if(pane){
  pane.style.zoom=''
  pane.classList.remove('desk-paged')
  const small=innerWidth<=915
  if(pane.scrollHeight>pane.clientHeight*(small?1.01:1.24)){
   const body=pane.querySelector('.fs-body'), bar=pane.querySelector('.fs-top')
   const dante=body.querySelector('.dp-grid')
   const groups=dante?Array.from(dante.children):all(body,'.fs-panel,.fs-socket')
   const count=dante?1:body.querySelector('.fs-inputs')?4:small?1:2
   if(groups.length>count){
    pane.classList.add('desk-paged')
    paginate(groups,count,bar)
   }
  }
  fit(pane)
  return
 }
 const scene=root.querySelector('.scenePage')
 if(scene){
  paginate(all(scene,'.libitem'),Math.max(1,Math.floor((root.clientHeight-225)/100)),scene.querySelector('.edhead'))
  fit(scene)
 }
 for(const el of all(root,'.effects,.editor,aside,.focusStrip,.banks'))fit(el)
 const strips=all(root,'.channelview')
 if(strips.length){
  strips.forEach(el=>el.style.zoom='')
  let scale=1
  for(let i=0;i<4;i++){
   const ratio=Math.max(...strips.map(el=>el.scrollHeight/Math.max(1,el.clientHeight)))
   if(ratio<=1)break
   scale/=ratio+.01
   strips.forEach(el=>el.style.zoom=scale)
  }
 }
}
