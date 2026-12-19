export {keys,busIds,channels,ports,hues,settings,presets,$,esc,clamp,fxId,read,pref,ui,st,hw,rec,fx,ble,midi,name,title,enabled,visible,db,pan,level,lanes,send,cc,message,bits,mixerValue,scopeKey}
const keys=['1','2','3','4','5/6','7/8','USB/BT',,, 'PHONES','MON1','MON2','FX1','FX2',,'MAIN']
const busIds=[15,10,11,12,13], channels=[0,1,2,3,4,5,6]
const ports=['MIC','MIC','COMBO','COMBO','LINE','LINE','USB / BT']
const hues=['#57b9ed','#57b9ed','#49cfbc','#49cfbc','#bc98ff','#ffb968','#849efd',,,'#53deca','#65baff','#73df94','#b99aff','#ff89c4',,'#4de1c3']
const settings={1:'bt_usb',2:'playback',7:'usb_mode',8:'mon_src',9:'ch56_usb',10:'ch78_usb',11:'mon_link',12:'phones_src',13:'phones_tap',14:'main_pad',15:'mon_pad',17:'mon_tap'}
const presets=[['AMBIENCE','PERC-REV1','PERC-REV2','GUIT-REV1','GUIT-REV2','CHAMBER','ROOM','CONCERT','CHURCH','CATHEDRAL','TEMPLE','STADIUM'],['DELAY 1/1','DELAY 1/2','DELAY 1/3','DELAY 2/1','ECHO 1/1','ECHO 1/2','ECHO 1/3','ECHO 2/1','WIDE ECHO','PING PONG','PING P 1/3','PING P R>L']].map(a=>a.concat('FLANGER','SOFT CHOR','WARM CHOR','DEEP CHOR'))
const $=id=>document.getElementById(id),esc=v=>String(v??'').replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]))
const clamp=(x,l,h)=>Math.max(l,Math.min(h,x)),fxId=i=>i===12||i===13
const read=(k,d)=>{try{return JSON.parse(localStorage.getItem(k))??d}catch{return d}}
const pref={}
export const monitor=i=>i===10||i===11
export const linked=()=>st.settings.mon_link===1
export function peer(i,k){
 if(!linked())return
 if(monitor(i))return [21-i,k]
 if((i<7&&/^s[01]$/.test(k))||(fxId(i)&&/^r[01]$/.test(k)))return [i,k[0]+(1-Number(k[1]))]
}
const ui={page:'mix',view:'fader',bus:15,sel:0,setup:'device',lib:'mixer',devices:null,online:false,mask:{CH:true,FX:true,MAIN:true,MON:true,ROUT:true},meters:[]}
const st={ch:{},bus:{},fx:{},settings:{}},hw={}
const rec=(i,s=st)=>(i<7?s.ch:s.bus)?.[keys[i]]||{},fx=(i,s=st)=>s.fx?.[keys[i]]||{}
const ble=()=>ui.online&&hw.ble==='connected',midi=()=>ui.online&&hw.midi==='run'
export const stereo=i=>i===4||i===5
export const usbPair=i=>i===4?'USB 1/2':'USB 3/4'
export function stereoSource(i){
 if(!stereo(i)||!ble()||ui.stale)return null
 const key=i===4?'ch56_usb':'ch78_usb'
 const source=st.settings?.[key]
 if(st.src==='shadow'&&source!==ui.confirmedInputs?.[key])return null
 return source===0||source===1?source:null
}
// Numbers are capture lanes. u0..u3 identify physical playback destinations,
// whose RX sources can change between meter frames without a mixer dump.
export const stereoLanes=(i,usb)=>usb?(i===4?['u0','u1']:['u2','u3']):(i===4?[4,5]:[6,7])
export function laneMeter(key){
 if(!ui.online)return
 if(String(key).startsWith('b')){
  const db=hw.ble_meters?.[Number(key.slice(1))]
  return ble()&&Number.isFinite(db)?{db,hold:db}:undefined
 }
 const live=hw.capture==='run'
 if(String(key).startsWith('u')){
  const a=hw.aes67,j=Number(key.slice(1))
  if(live&&a?.mode==='inferno-return'&&a.state==='running'){
   const src=a.active_patch?.out?.[j]
   if(src===0)return
   if(Number.isInteger(src)&&src>=1&&src<=4&&a.rx_meters?.[src-1])return a.rx_meters[src-1]
  }
  // A mixer meter only describes the currently selected source.
  if(stereoSource(j<2?4:5)===1)return laneMeter('b'+(4+j))
  return
 }
 const n=Number(key)
 if(st.settings.usb_mode===1){
  if(n>1)return
  return live&&ui.meters[n]?ui.meters[n]:laneMeter('b'+(10+n))
 }
 if(live&&ui.meters[n])return ui.meters[n]
 if(n>=4&&n<8&&stereoSource(n<6?4:5)!==0)return
 return laneMeter('b'+(n>=8?n+2:n))
}
const name=i=>rec(i).name||(stereoSource(i)===1?usbPair(i):i<6?`${ports[i]} ${keys[i]}`:keys[i]),title=i=>i<6?'CH '+keys[i]:keys[i]
const enabled=i=>i>6||!pref.hidden?.includes(i),visible=()=>channels.filter(enabled)
const db=v=>v==null?'—':v< -70?'−∞':(v>0?'+':'')+v.toFixed(1),pan=v=>v==null?'—':Math.abs(v)<.005?'C':(v>0?'R':'L')+Math.round(Math.abs(v)*100)
const level=i=>i<7&&ui.bus!==15?rec(i).sends?.[ui.bus-10]:rec(i).level_db
function lanes(i){
 if(i===6)return ['b8','b9']
 if(stereo(i)){
  const src=stereoSource(i)
  return src==null?[]:stereoLanes(i,src)
 }
 if(st.settings.usb_mode===1)return i===15?[0,1]:[]
 return i<4?[i]:i===15?[8,9]:[]
}
const send=(op,id,props={})=>({cmd:'ble',op,id,...props})
const cc=(ch,cc,v)=>({cmd:'cc',ch,cc,v:clamp(Math.round(v),0,127)})
const midiCh=i=>i<7?i+1:i===15?8:i-1
const levV=x=>x< -70?0:Math.max(1,127*(x+70)/80)
export const faderKey=k=>k==='level'||/^s[0-3]$/.test(k)
// MIDI changes one parameter at a time without overwriting adjacent EQ bands.
function message(i,key,x,s=st,continuous=false){
 const ch=midiCh(i),r=rec(i,s),num=+key.slice(1)
 if(faderKey(key)){
  // MIDI code 111 reads -0.07874 dB. Finalize unity with the mixer's
  // exact 0 dB BLE step. Crossing zero during a drag stays on USB.
  const dest=key==='level'?(i<7?15:i):10+num
  if(!continuous&&x===0&&ble())return send('send',dest,{src:i,db:0})
  return cc(ch,key==='level'?7:14+num,levV(x))
 }
 if(/^r\d$/.test(key))return send('send',10+num,{src:i,db:x< -70?-144:x})
 if(key==='phones')return send('phones',9,{db:x< -70?-144:x})
 if(key==='pan')return cc(ch,10,64+63*x)
 if(key==='gain'&&x===0&&ble()&&!continuous)return send('gain',i,{db:0})
 if(key==='gain')return cc(ch,8,127*(x+20)/80)
 if(key==='limiter')return cc(ch,8,127*(x+30)/30)
 if(key==='comp')return cc(ch,11,x)
 if(key==='delay')return send('delay',i,{samples:Math.round(x*48)})
 if(key==='bpm')return send('fxtempo',13,{bpm:x})
 if(key==='preset')return {cmd:'pc',ch:i+2,v:x}
 if(key==='p1'||key==='p2'||key==='p3')return cc(i+2,num,key==='p2'?127*x:x)
 if(key==='lowcut'&&(!ble()||r.lowcut_on==null))return cc(ch,9,127*Math.log(x/20)/Math.log(30))
 if(key==='lowcut'||key==='lowcut_on')return send('lowcut',i,{hz:key==='lowcut'?x:r.lowcut,v:key==='lowcut_on'?x:r.lowcut_on})
 if(key==='phase')return send('phase',i,{v:x})
 if(key==='mute'||key==='solo')return i<7?cc(ch,key==='mute'?5:6,x*127):send(key,i,{v:x})
 if(key==='name')return send('rename',i,{text:x})
 if(key.startsWith('eq')){
   const [,b,prop]=key.split('.'),band=+b
   if(prop==='db')return cc(ch,(i<7?1:11)+band,64+x*63/15)
   if(prop==='hz')return cc(ch,21+band,127*Math.log(x/20)/Math.log(1000))
   return cc(ch,31+band,x*127/19.7)
 }
 if(key==='routing'){
   const f=fx(i,s)
   return send('fx',i,{p1:f.p1,p2:f.p2,p3:f.p3,bits:x})
 }
 throw Error('未知参数 '+key)
}
const bits=f=>+!!f.to_main+2*!!f.to_mon1+4*!!f.to_mon2
const mixerValue=(i,k,s=st)=>{
 const r=rec(i,s)
 if(k==='level')return r.level_db
 if(/^s\d$/.test(k))return r.sends?.[+k[1]]
 if(/^r\d$/.test(k))return r.returns?.[+k[1]]
 if(k==='comp')return r.comp==null?null:Math.round(r.comp*100)
 if(k==='delay')return r.delay_ms
 if(k==='phones')return s.phones_db
 if(k==='bpm')return s.settings.fx_bpm
 if(/^p\d$/.test(k))return fx(i,s)[k]
 if(k.startsWith('eq')){const [,b,p]=k.split('.');return (r.peq||r.geq)?.[b]?.[p]}
 return r[k]
}
const scopeKey=i=>i<7&&ui.bus!==15?'s'+(ui.bus-10):'level'
