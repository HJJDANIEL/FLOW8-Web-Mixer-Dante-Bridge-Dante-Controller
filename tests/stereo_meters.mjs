// Offline only. The four RX values are deliberately different from capture.
import assert from 'node:assert/strict'
import {ui,hw,st,lanes,laneMeter,stereoSource} from '../web/model.js'
import {strip,overview} from '../web/widgets.js'
Object.assign(ui,{online:true,meters:Array.from({length:10},(_,i)=>({db:-40-i}))})
Object.assign(st,{src:'dump',settings:{usb_mode:0,ch56_usb:1,ch78_usb:0}})
const audio={mode:'inferno-return',state:'running',active_patch:{out:[4,2,0,2]},
 rx_meters:[-10,-11,-12,-13].map(db=>({db}))}
Object.assign(hw,{ble:'connected',capture:'run',aes67:audio,dante_patch:{out:[1,2,3,4]}})
const values=i=>lanes(i).map(k=>laneMeter(k)?.db)
assert.deepEqual(values(4),[-13,-11])
assert.deepEqual(values(5),[-46,-47])
assert.deepEqual(values(15),[-48,-49])
for(const render of [strip,overview]){
 assert.match(render(4),/CH 5\/6/)
 assert.match(render(4),/picked"><b>USB 1\/2/)
 assert.match(render(5),/picked"><b>CH 7\/8/)
 assert.match(render(5),/USB 3\/4/)
}
st.settings.ch78_usb=1
assert.deepEqual(values(5),[undefined,-11])
audio.active_patch.out=[1,2,3,4]
assert.deepEqual(values(4),[-10,-11])
assert.deepEqual(values(5),[-12,-13])
audio.mode='inferno'
assert.deepEqual(values(5),[undefined,undefined])
audio.mode='inferno-return'
audio.state='waiting'
assert.equal(laneMeter('u2'),undefined)
audio.state='running'
audio.active_patch=null
assert.equal(laneMeter('u0'),undefined)
st.src='shadow'
ui.confirmedInputs={ch56_usb:1,ch78_usb:0}
assert.equal(stereoSource(4),1)
assert.equal(stereoSource(5),null)
hw.ble_meters=Array.from({length:12},(_,i)=>-30-i)
hw.capture='stop'
assert.deepEqual(values(6),[-38,-39])
assert.deepEqual(values(15),[-40,-41])
assert.deepEqual(values(4),[-34,-35])
assert.equal(laneMeter(4),undefined)
hw.capture='run'
assert.deepEqual(values(15),[-48,-49])
hw.ble_meters=null
ui.stale=true
assert.deepEqual(lanes(4),[])
ui.online=false
assert.equal(laneMeter(4),undefined)
console.log('Stereo source and applied USB mapping checks passed')
