import {monitor,linked,keys,busIds,ports,hues,presets,esc,clamp,fxId,pref,ui,st,hw,rec,fx,ble,midi,name,title,db,pan,level,lanes,mixerValue,scopeKey,stereo,stereoSource,stereoLanes,usbPair,laneMeter} from './model.js'
export {icon,btn,strip,rail,overview,selected,number,range,field,format,place,dBAt,drawEQ,meter,paint,chip,tags,flag}
const paths={
 mix:'M5 3v9m0 4v5m7-18v3m0 4v11m7-18v11m0 4v3M2 12h6v4H2zM9 6h6v4H9zm7 8h6v4h-6z',
 fx:'M2 12h3l2-7 4 14 3-16 3 13 2-4h3',
 scene:'M4 5h16v16H4zM7 2h10M8 10h8m-8 5h5',
 routing:'M2 4h6v5H2zm14 11h6v5h-6zM8 6.5h9a3 3 0 010 6H7a2.5 2.5 0 000 5h9',
 dante:'M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7zM5 6l1 1 2-2M16 17l1 1 2-2',
 aes67:'M9 2h6v6H9zm-7 14h7v6H2zm13 0h7v6h-7zM12 8v4m-7 4v-4h14v4',
 setup:'M10 2H14L15 5 18 5 21 9 19 12 21 15 18 19 15 19 14 22H10L9 19 6 19 3 15 5 12 3 9 6 5 9 5z M16 12a4 4 0 11-8 0 4 4 0 018 0',
 expand:'M3 9V3h6m6 0h6v6M3 15v6h6m6 0h6v-6',
 home:'M2 11 12 3 22 11M5 9v12h5v-7h4v7h5V9',
 phones:'M3 16v-4a9 9 0 0118 0v4M3 14h4v7H5a2 2 0 01-2-2zm18 0h-4v7h2a2 2 0 002-2z',
 mic:'M9 5a3 3 0 016 0v6a3 3 0 01-6 0zM5 10v1a7 7 0 0014 0v-1M12 18v4m-4 0h8',
 line:'M3 5h18v14H3zM9 6v7H7V6m10 0v7h-2V6m-7 7v6m8-6v6m-4-14v14',
 guitar:'M14 8l5-6 3 3-6 5 1 2q1 3-3 4l-1 3q-4 6-9 1t1-9l3-1q1-4 4-3zM12 14a2 2 0 11-4 0 2 2 0 014 0m-1-1 6-6',
 usb:'M12 21V3m-3 3 3-4 3 4m-3 11-6-5V9m6 6 6-4V8m-2-1h4v3h-4zM7 9a1.5 1.5 0 11-3 0 1.5 1.5 0 013 0M14 20a2 2 0 11-4 0 2 2 0 014 0',
 speaker:'M5 2h14v20H5zM16 14a4 4 0 11-8 0 4 4 0 018 0M13 6a1 1 0 11-2 0 1 1 0 012 0',
 bt:'M5 6l13 11-6 5V2l6 5L5 18',
 arrow:'M6 18 18 6M8 6h10v10',close:'M5 5l14 14M5 19 19 5',pencil:'M3 21l1-5L17 3l4 4L8 20zM14 6l4 4',
 arrowL:'M15 5l-7 7 7 7',arrowR:'M9 5l7 7-7 7', lock:'M4 10h16v11H4zM7 10V7a5 5 0 0110 0v3',open:'M4 10h16v11H4zM7 10V7a5 5 0 0110 0',
 check:'M3 12l6 6L21 6',plus:'M12 4v16M4 12h16', waveform:'M3 10v4m4-8v12m5-16v20m5-16v12m4-8v4'
}
const icon=(k,n=20)=>`<svg width="${n}" height="${n}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.75" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="${paths[k]}"/></svg>`
const btn=(a,str,cls='',ok=true,tip='')=>`<button data-action="${a}" class="${cls}" ${ok?'':'disabled'} ${tip?`title="${esc(tip)}" aria-label="${esc(tip)}"`:''}>${str}</button>`
const kind=i=>i<2?'mic':i<4?'guitar':stereoSource(i)===1?'usb':i<6?'line':i===6?'usb':fxId(i)?'fx':'speaker'
const field=k=>{
 if(k==='gain')return [-20,60,.5,'dB']
 if(k==='limiter')return [-30,0,.5,'dB']
 if(k==='pan')return [-1,1,.01,'']
 if(k==='delay')return [0,341,.1,'ms']
 if(k==='bpm')return [20,300,1,'BPM']
 if(k==='lowcut')return [20,600,1,'Hz']
 if(k==='comp'||/^p\d$/.test(k))return [0,100,1,'%']
 if(k.endsWith('.hz'))return [20,20000,1,'Hz']
 if(k.endsWith('.q'))return [0,19.7,.1,'Q']
 if(k.endsWith('.db'))return [-15,15,.1,'dB']
 return [-71,10,.1,'dB']
}
const format=(k,v)=>v==null?'—':k==='pan'?pan(v):field(k)[3]==='dB'?db(v):String(+v.toFixed(2))
const writable=k=>['delay','bpm','phones','r0','r1'].includes(k)?ble():midi()
function number(i,k,cls='',label=''){
 const v=mixerValue(i,k),unit=field(k)[3]
 return btn(`number:${i}:${k}`,`<b>${format(k,v)}</b>${unit?`<small>${unit}</small>`:''}`,`value ${cls}`,writable(k),label||title(i)+' '+k)
}
function range(i,k,label,cls=''){
 const [l,h,s]=field(k),v=mixerValue(i,k),x=clamp(v??l,l,h)
 return `<div class="range ${cls}" data-param="${i}:${k}"><span>${label}</span><input aria-label="${esc(label)}" type="range" ${writable(k)?'':'disabled'} min="${l}" max="${h}" step="${s}" value="${x}" style="--fill:${100*(x-l)/(h-l)}%">${number(i,k,'',label+' 数值')}</div>`
}
function meter(indices,cls=''){
 const usb=String(indices[0]).startsWith('u')
 const label=usb?'USB 回放 '+indices.map(j=>Number(j.slice(1))+1).join('/')+' · 按已应用矩阵映射的 RX 电平':
  indices[0]==='b8'?'USB / BT · BLE L/R':indices.length?'录音轨 '+indices.map(x=>x+1).join('/')+' · dBFS':'无可用电平'
 return `<span class="leds ${cls}" title="${label}">${indices.map(j=>`<span class="meter" data-meter="${j}"><i></i><em></em></span>`).join('')}</span>`
}
function stereoHeader(i){
 const src=stereoSource(i), labels=[title(i),usbPair(i)]
 const tip=title(i)+' · '+(src==null?'等待输入源回读':src===1?usbPair(i)+' 回放':'本机输入')+'。上排为本机录音轨，下排为映射到 USB 的 RX 电平。亮点表示当前输入。'
 return btn('select:'+i,labels.map((label,k)=>
  `<span class="source-row ${k===src?'picked':''}"><b>${label}</b>${meter(stereoLanes(i,k),'source-bars')}</span>`
 ).join(''),'channel source-head',true,tip)
}
function paint(){
 const f=x=>x==null?0:clamp(x < -60?(x+90)/3:10+(x+60)*1.5,0,100)
 for(const node of document.querySelectorAll('[data-meter]')){
  const m=laneMeter(node.dataset.meter)
  node.classList.toggle('unavailable',!m)
  node.style.setProperty('--signal',f(m?.db)+'%')
  node.style.setProperty('--peak',f(m?.hold)+'%')
  node.style.setProperty('--held',m?.hold > -90?'1':'0')
  node.classList.toggle('clipped',m?.db>=-.01)
 }
 for(const node of document.querySelectorAll('[data-dbfs]')){
  const list=node.dataset.dbfs.split(',').filter(Boolean).map(j=>laneMeter(j)?.db).filter(Number.isFinite)
  node.textContent=list.length?db(Math.max(...list)):'—'
 }
}
const scale=[[-71,0],[-60,7],[-50,14],[-40,21],[-30,31],[-20,43],[-15,52],[-10,61],[-5,70],[0,79],[5,88],[10,100]]
function interp(x,idx){
 const j=1-idx, next=scale.findIndex(a=>a[idx]>=x)
 if(next<=0)return scale[next===0?0:scale.length-1][j]
 const a=scale[next-1],b=scale[next]
 return a[j]+(b[j]-a[j])*(x-a[idx])/(b[idx]-a[idx])
}
const place=v=>interp(v??-71,0),dBAt=p=>interp(p,1)
const ticks=scale.map(([d,p],k)=>`<i style="bottom:${p}%" class="${d===0?'unity':''}">${d===-71?'−∞':d>0?'+'+d:d}</i>`+(k?`<s style="bottom:${(scale[k-1][1]+p)/2}%"></s>`:'')).join('')
const chip=(i,short=false)=>btn(`select:${i}`,`${icon(kind(i),short?18:24)}<div><small>${title(i)}</small><strong>${esc(name(i))}</strong></div>`,`chip ${i===ui.sel?'selected':''}`,true,'编辑 '+title(i))
const tags=i=>`style="--ch:${hues[i]}"`
function flag(i,key,label,color='lit'){
 const v=rec(i)[key],ready=(key==='mute'||key==='solo')&&i<7?midi():ble()
 return btn(`flag:${i}:${key}`,label,v?color:'',ready&&v!=null,`${title(i)} ${label}${v==null?' · 等待回读':''}`)
}
function on(i){
 const sof=i<7&&ui.bus!==15, v=sof?level(i):rec(i).mute
 const known=v!=null,active=known&&(sof?v>=-70:!v)
 return btn(`on:${i}`,known?(active?'ON':'OFF'):'ON —',`on ${active?'live':''}`,known&&(i<7?midi():ble()),sof?`${title(i)} → ${keys[ui.bus]} 发送开关`:`${title(i)} 通道开关`)
}
function rotary(i){
 const p=rec(i).pan
 return `<div class="rotary" data-param="${i}:pan"><span>${i<4?'PAN':'BAL'}</span><button class="knob" aria-label="${title(i)} 声像" style="--turn:${(p||0)*138}deg" ${midi()?'':'disabled'}><i></i></button>${number(i,'pan')}</div>`
}
const graph=i=>fxId(i)?btn('page:fx',`<small>PRESET</small>${esc(presets[i-12][fx(i).preset-1]||'—')}`,'mini preset'):btn(`select:${i}`,`<canvas data-eq="${i}"></canvas><small>${i<7?'EQ':'GEQ'}</small>`,'mini',true,`${title(i)} 均衡器`)
function strip(i){
 const val=level(i),inputs=lanes(i),r=rec(i)
 return `<article class="strip ${i>6?'master':''} ${i===ui.sel?'sel':''}" ${tags(i)}>
 ${stereo(i)?stereoHeader(i):btn(`select:${i}`,`<b>${title(i)}</b><span>${r.phantom&&i<2?'<em>48V</em>':i===6?'ST':ports[i]||(i===15?'L / R':'BUS')}</span>`,'channel')}
 ${graph(i)}${rotary(i)}
 <div class="track" data-param="${i}:${scopeKey(i)}">
 <div class="travel">
 ${meter(inputs)}
 <div class="railbar"></div><div class="ticks">${ticks}</div>
 <div class="handle ${val==null?'unknown':''}" role="slider" tabindex="0" aria-label="${title(i)} ${keys[ui.bus]} 推子" aria-valuemin="-71" aria-valuemax="10" aria-valuenow="${Math.max(-71,val??-71)}" aria-valuetext="${db(val)} dB" aria-disabled="${!midi()}" style="bottom:${place(val)}%"><i></i></div>
 </div></div>
 ${number(i,scopeKey(i),'readout')}
 <div class="keypair">${on(i)}${flag(i,'solo','CUE','cue')}</div>
 ${chip(i)}
 </article>`
}
function rail(){
 const isLink=linked(),known=st.settings.mon_link!=null
 const toggle=btn('setup:set:11:'+(isLink?0:1),'MON 1/2 · '+(known?(isLink?'LINK':'MONO'):'—'),
  'mon-link'+(isLink?' lit':''),ble()&&known&&!ui.stale,'切换 MON 1/2 独立或立体声联动')
 const solos=[...channelsForCue()].filter(i=>rec(i).solo)
 return `<aside><label>SENDS ON FADER</label>${toggle}<div class="targets">${busIds.map(i=>`<button ${tags(i)} aria-pressed="${ui.bus===i||isLink&&monitor(i)&&monitor(ui.bus)}" class="target ${ui.bus===i||isLink&&monitor(i)&&monitor(ui.bus)?'current':''}" data-action="bus:${i}">${icon(i===15?'speaker':i<12?'phones':'fx',21)}${keys[i].replace(/(\d)/,' $1')}</button>`).join('')}</div>
 <div class="utility">${btn('clear','CLEAR CUE'+(solos.length?` · ${solos.length}`:''),solos.length?'cue':'',!!solos.length)}
 ${btn('fxmute','FX MUTE',st.settings.fx_mute?'red':'',midi(),'FX 静音 · 写入值，无设备回读')}</div>
 <div class="phones"><label>${icon('phones',17)} PHONES</label>${range(9,'phones','耳机')}</div></aside>`
}
function channelsForCue(){return [0,1,2,3,4,5,6,...busIds]}
function overview(i){
 const r=rec(i)
 const tile=(k,label)=>`<div class="tile"><small>${label}</small>${number(i,k)}</div>`
 return `<article class="strip channelview ${i>6?'master':''}" ${tags(i)}>
 ${stereo(i)?stereoHeader(i):btn(`select:${i}`,title(i)+' '+icon('arrow',15),'channel')}
 ${i<6?tile('gain','HA GAIN'):i===6?tile('comp','COMP'):fxId(i)?tile('p1','PARAM 1'):tile('limiter','LIMITER')}
 <div class="pair">${i<6?flag(i,'lowcut_on','HPF'):''}${i<7?flag(i,'phase','Ø'):!fxId(i)?number(i,'delay'):''}${i<2?flag(i,'phantom','48V','red'):''}</div>
 ${graph(i)}
 ${i<7?`<div class="tile"><small>SENDS</small>${busIds.slice(1).map((id,j)=>`<div class="sendrow" ${tags(id)}>${keys[id]}${j<2&&linked()?' ↔':''}${number(i,'s'+j)}</div>`).join('')}</div>`:`<div class="tile">${fxId(i)?btn('page:fx','效果器'):btn('page:routing','路由')}${range(i,'level','电平')}</div>`}
 ${rotary(i)}
 <div class="miniLevel">${meter(lanes(i))}${number(i,scopeKey(i))}</div>
 <div class="keypair">${on(i)}${flag(i,'solo','CUE','cue')}</div>${chip(i)}</article>`
}
function selected(i){
 if(fxId(i))return `<div class="banks">${strip(i)}</div>`
 const r=rec(i),bands=r.peq||r.geq||Array.from({length:i<7?4:9},()=>({}))
 return `<div class="editor" ${tags(i)}>
 <div class="edhead">${btn('prev',icon('arrowL'),' ',true,'上一通道')}<strong>${title(i)}　${esc(name(i))}</strong>${btn('next',icon('arrowR'),' ',true,'下一通道')}${btn(`rename:${i}`,icon('pencil',17)+' 改名','',ble())}<div class="spring"></div>${btn('view:fader',icon('close'),' ',true,'关闭通道编辑')}</div>
 <div class="preamp">
 ${i<6?range(i,'gain','增益'):''}${i<2?flag(i,'phantom','+48V','red'):''}${i<7?flag(i,'phase','Ø 反相'):''}${i<6?flag(i,'lowcut_on','HPF')+range(i,'lowcut','低切'):''}
 ${i<7?range(i,'comp','压缩'):range(i,'limiter','限幅')+range(i,'delay','延时')}
 </div>
 <section class="eq"><h4>${i<7?'PEQ　参数均衡':'GEQ　输出均衡'}<span>48 kHz</span>${btn('flat:'+i,'FLAT','',midi())}</h4><canvas data-eq="${i}" class="big"></canvas>
 <div class="bands">${bands.map((b,k)=>`<div class="band"><strong>${i<7?['LOW','L-MID','H-MID','HIGH'][k]:'BAND '+(k+1)}</strong>${range(i,`eq.${k}.db`,'增益')}${pref.simple?'':number(i,`eq.${k}.hz`)+number(i,`eq.${k}.q`)}</div>`).join('')}</div></section>
 ${i<7?`<div class="sends">${busIds.slice(1).map((id,j)=>`<section ${tags(id)}>${range(i,'s'+j,keys[id]+(j<2&&linked()?' ↔':''))}</section>`).join('')}</div>`:''}
 </div><div class="focusStrip">${strip(i)}</div>`
}
// Biquad response evaluated at 48 kHz. Edge bands with Q=0 use shelves.
function coefficients({hz,db,q},i,last){
 const w=Math.PI*clamp(hz,20,20000)/24000, s=Math.sin(w), c=Math.cos(w), A=10**(db/40)
 if(q===0&&(i===0||i===last)){
  const p=A+1,m=A-1,t=Math.sqrt(2*A)*s
  return i===0?[A*(p-m*c+t),2*A*(m-p*c),A*(p-m*c-t),p+m*c+t,-2*(m+p*c),p+m*c-t]:
    [A*(p+m*c+t),-2*A*(m+p*c),A*(p+m*c-t),p-m*c+t,2*(m-p*c),p-m*c-t]
 }
 const a=s/(2*Math.max(.16,q))
 return [1+a*A,-2*c,1-a*A,1+a/A,-2*c,1-a/A]
}
function drawEQ(cv,override){
 const i=+cv.dataset.eq,r=rec(i),big=cv.classList.contains('big'),W=cv.clientWidth,H=cv.clientHeight
 if(!W||!H)return
 const scale=Math.min(2,window.devicePixelRatio||1),g=cv.getContext('2d')
 const width=Math.round(W*scale),height=Math.round(H*scale)
 if(cv.width!==width)cv.width=width
 if(cv.height!==height)cv.height=height
 g.setTransform(scale,0,0,scale,0,0)
 g.clearRect(0,0,W+1,H+1)
 const h=H-(big?20:0),w=W,x=f=>w*Math.log10(f/20)/3,y=db=>h*(.5-db/(big?36:26))
 g.font='11px Arial';g.fillStyle='#8e9da7';g.textAlign='center'
 g.beginPath()
 for(const f of [20,50,100,200,500,1000,2000,5000,10000,20000]){
  const p=x(f)
  g.moveTo(p,0);g.lineTo(p,h)
  if(big)g.fillText(f<1000?f:f/1000+'k',clamp(p,12,w-12),H-5)
 }
 for(const d of [-12,-6,0,6,12]){
  g.moveTo(0,y(d));g.lineTo(w,y(d))
  if(big)g.fillText(d,14,y(d)-3)
 }
 g.strokeStyle='#283237';g.lineWidth=.8;g.stroke()
 const bands=override||r.peq||r.geq||[]
 const co=bands.map((b,k)=>b.hz&&b.q!=null&&b.db!=null?coefficients(b,k,bands.length-1):null).filter(Boolean)
 g.beginPath()
 for(let px=0;px<=w;px++){
  const f=20*1000**(px/w),a=f*Math.PI/24000,c=Math.cos(a),s=Math.sin(a)
  const power=(a,b,d)=>((a+d)*c+b)**2+((a-d)*s)**2
  let v=r.lowcut_on?-10*Math.log10(1+(r.lowcut/f)**4):0
  for(const [a,b,d,e,j,k] of co)v+=10*Math.log10(power(a,b,d)/power(e,j,k))
  g.lineTo(px,clamp(y(v),1,h-1))
 }
 g.strokeStyle=co.length?'#50e7bd':'#55616e';g.lineWidth=big?2:1.65;g.stroke()
 g.lineTo(w,h/2);g.lineTo(0,h/2);g.fillStyle='#36dcb439';g.fill()
 if(big)bands.forEach((b,k)=>{
  if(!b.hz||b.db==null)return
  g.beginPath();g.arc(x(b.hz),y(b.db),10,0,Math.PI*2);g.fillStyle='#56e2c4';g.fill()
  g.fillStyle='#0e2525';g.fillText(k+1,x(b.hz),y(b.db)+4)
 })
}
