import assert from 'node:assert/strict'
import {ui,hw} from '../web/model.js'
import {danteAction,dantePage,drawTrend,trendScale,highUSB,trendMessage} from '../web/dante.js'
ui.online=true
hw.dante_patch={tx:Array(10).fill(0),out:[1,2,3,4]}
hw.aes67={mode:'inferno-return',state:'running',worker_pid:42,active_patch:hw.dante_patch}
assert.match(dantePage(()=>''),/重启 Dante 引擎/)
assert.deepEqual([null,1.499,1.5,1.501,3].map(highUSB),[false,false,false,true,true])
const chart={},root={querySelector:()=>chart}
trendMessage({t:'trend',rows:[{online:true,t:1000,output:1.5}]})
drawTrend(root)
assert.doesNotMatch(chart.innerHTML,/#ff4054/)
trendMessage({point:{online:true,t:2000,output:3,late:2}})
drawTrend(root)
assert.match(chart.innerHTML,/#ff4054/)
assert.match(chart.innerHTML,/迟到 2/)
const sent=[],api={ask:async()=>false,render(){},toast(){},ack:d=>sent.push(d)}
const click=()=>danteAction('setup:dp:restart',api)
await click()
api.ask=async()=>{hw.aes67.worker_pid++;return true}
await click()
assert.equal(sent.length,0)
api.ask=async()=>true
await click()
assert.deepEqual(sent,[{cmd:'restart_dante',mode:'inferno-return',worker_pid:43,confirm:true}])
const render=()=>dantePage(()=>'')
assert.match(render(),/class="dp-stats"/)
await danteAction('setup:dp:view:chart',api)
assert.match(render(),/class="dp-trend"/)
assert.equal(render().match(/data-native-output/g).length,1)
await danteAction('setup:dp:view:stats',api)
assert.doesNotMatch(render(),/class="dp-trend"/)
assert.equal(sent.length,1)
const narrow=trendScale([.91,1.02,1.18])
assert.ok(narrow.low>0&&narrow.high-narrow.low<1000)
assert.equal(trendScale([.93,1.17],narrow),narrow)
const spike=trendScale([.9,5.021],narrow)
assert.ok(spike.low<=900&&spike.high>=5021)
assert.deepEqual(trendScale([.91,1.02,1.18],spike),narrow)
assert.equal(trendScale([0,100]).low,0)
assert.ok(trendScale([0,100]).high>=100000)
