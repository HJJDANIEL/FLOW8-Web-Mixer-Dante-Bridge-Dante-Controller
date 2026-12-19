import {linked,ui,st,hw,keys,rec,fx,midi,ble,bits,presets,esc,name} from './model.js'
import {tags,icon,btn,number,range,strip,flag} from './widgets.js'
import {library,recovery} from './desk.js'
export {effects,scenes}
function variation(i,p){
 if(p===13)return ['MOD SPEED','MONO','STEREO']
 if(p>13)return ['DENSITY','TREM OFF','TREM ON']
 if(i===13)return p<=4?['FEEDBACK','DULL','BRIGHT']:p<=8?['FILTER','SOFT','STRONG']:['FILTER','WIDE','NARROW']
 const pair=[2,3].includes(p)?['DULL','BRIGHT']:[4,5].includes(p)?['LESS BASS','MORE BASS']:[6,11,12].includes(p)?['PRE-D OFF','PRE-D ON']:p===10?['SMALL','LARGE']:['INSTRUMENT','VOCAL']
 return ['DECAY',...pair]
}
function effects(){
 return `<div class="effects">${[12,13].map(i=>{
  const f=fx(i),p=f.preset,[label,a,b]=variation(i,p),allow=p<=12
  return `<section class="fxbox" ${tags(i)}><div class="edhead"><strong>${keys[i]}</strong>${btn('rename:'+i,esc(name(i))+icon('pencil',15),'',ble())}<span class="spring"></span>${flag(i,'mute','MUTE','red')}${flag(i,'solo','CUE','cue')}</div>
  <div class="patches">${presets[i-12].map((t,n)=>btn(`preset:${i}:${n+1}`,`<small>${String(n+1).padStart(2,'0')}</small>${esc(t)}`,p===n+1?'chosen':'',midi())).join('')}</div>
  ${range(i,'p1',label)}
  <div class="pair">${[a,b].map((t,x)=>btn(`variant:${i}:${x}`,t,x===f.p2?'chosen':'',midi())).join('')}</div>
  ${range(i,'p3','参数 3')}
  ${i===13?`<div class="pair">${btn('tap','TAP','',allow&&midi())}${allow?range(i,'bpm','速度'):'调制预设不使用 TAP'}</div>`:range(12,'pan','平衡')}
  ${i===13?range(13,'pan','平衡'):''}
  <h4>效果返回${linked()?' · MON 1/2 LINK':''}</h4>
  ${[15,10,11].map((dest,j)=>`<div class="return">${btn(`setup:fx:${i}:${j}`,keys[dest],bits(f)&1<<j?'chosen':'',ble()&&f.p1!=null)}${range(i,j?'r'+(j-1):'level','电平')}</div>`).join('')}
  </section>`
 }).join('')}</div>`
}
function scenes(){
 const local=ui.lib==='local',list=library().map((l,i)=>({...l,id:i})),names=st.snap_names
 list.sort((a,b)=>ui.alpha?a.name.localeCompare(b.name):b.ts-a.ts)
 const editing=ui.editSnap&&hw.snapshot_write
 const grid=Array.from({length:15},(_,k)=>btn(`${editing?'slot':'recall'}:${k+1}`,`<strong>${String(k+1).padStart(2,'0')}</strong><span>${esc(names?.[k]||(names?'未命名':'等待名称'))}</span>`,k+1===(editing?ui.slot:st.last_snapshot)?'chosen':'',editing?ble()&&names?.[k]!=null:midi()&&(!hw.demo||!!names?.[k]))).join('')
 const edits=editing?`<div class="masks">槽位 ${ui.slot??'—'} ${[['save','保存到机内'],['rename','改名'],['delete','删除']].map(([op,t])=>btn('hwedit:'+op,t,'',!!ui.slot&&ble()&&(op==='save'||!!names?.[ui.slot-1]))).join('')}</div>`:''
 return `<div class="scenePage"><div class="edhead">${btn('lib:mixer','机内快照',local?'':'lit')}${btn('lib:local','服务器快照库',local?'lit':'')}<span class="spring"></span>
 ${local?(recovery()?btn('previous','上次运行备份','',midi()&&ble()):'')+btn('sort',ui.alpha?'按名称':'按时间')+btn('new',icon('plus',17)+' 保存快照','lit',hw.demo||!!hw.dump_ts):hw.snapshot_write?btn('editSnap',editing?'完成':'编辑','',ble()):''}</div>
 ${local?'':edits}
 ${local?`<div class="masks">保存与调用范围 ${Object.entries(ui.mask).map(([k,v])=>btn('mask:'+k,k,v?'lit':'')).join('')}</div>
 <p>快照保存在服务器，所有登录设备共享。调用时保留幻象电源、USB 采集模式和 CUE 状态。</p>
 ${list.map(x=>`<div class="libitem"><div><strong>${esc(x.name)}</strong><small>${x.ts?esc(new Date(x.ts).toLocaleString()):''}　${esc(Object.keys(x.mask).filter(k=>x.mask[k]).join(' · '))}</small></div>
 ${btn(`restore:${x.id}`,'调用','',midi()&&ble())}${btn('renameLib:'+x.id,'改名')}${btn('delete:'+x.id,'删除')}</div>`).join('')||'<p>快照库为空。完成回读后可保存当前混音。</p>'}`:
 `<p>调用机内快照将替换整台混音状态。分组保存和调用请使用服务器快照库。</p><div class="snapgrid">${grid}<div>16　RESET 已禁用</div></div>`}
 </div>`
}
