// Node 22+. No browser, mixer, audio capture or remote service.
import assert from 'node:assert/strict'
import {setTimeout as delay} from 'node:timers/promises'
import {createEdits} from '../web/edits.js'
import {st,hw,ui,mixerValue,message} from '../web/model.js'

const pending=[],errors=[]
const edits=createEdits({
 ack:cmd=>new Promise((resolve,reject)=>pending.push({cmd,resolve,reject})),
 redraw:()=>{},notice:text=>errors.push(text)
})
hw.ble='connected'
ui.online=true
const state=(db,src='dump',other=0)=>({
 src,ch:{1:{peq:[{hz:500,db,q:1}]},2:{level_db:other}},
 bus:{MAIN:{geq:[{hz:100,db:0,q:1}]}},fx:{},settings:{},phones_db:-5
})
const set=(i,k,v)=>{edits.put(i,k,v);edits.flush();edits.compose()}
const db=()=>mixerValue(0,'eq.0.db')
const settle=()=>delay(0)
try{
 for(const [i,k,dest] of [[0,'level',15],[6,'s0',10],[2,'s3',13],[12,'level',12],[15,'level',15]]){
  assert.deepEqual(message(i,k,0),{cmd:'ble',op:'send',src:i,id:dest,db:0})
  assert.equal(message(i,k,0,st,true).v,111)
 }
 hw.ble='idle'
 assert.deepEqual(message(0,'level',0),{cmd:'cc',ch:1,cc:7,v:111})
 for(const code of [1,26,58,82,92,111,127])
  assert.equal(message(1,'level',code*80/127-70).v,code)
 assert.equal(message(1,'level',-71).v,0)
 hw.ble='connected'
 const initial=state(0)
 edits.receive(initial)
 set(0,'eq.0.db',2)
 set(0,'eq.0.db',5)
 assert.equal(initial.ch[1].peq[0].db,0)
 assert.equal(db(),5)
 pending.shift().resolve()
 await settle()
 edits.receive(state(1.9,'shadow',-25))
 assert.equal(db(),5)
 assert.equal(st.ch[2].level_db,-25)
 pending.shift().resolve()
 await settle()
 edits.receive(state(5,'shadow'))
 edits.receive(state(0))
 assert.equal(db(),5)
 edits.receive(state(5,'ble'))
 assert.equal(edits.active(),false)
 edits.receive(state(8))
 assert.equal(db(),8)
 // A stale rejection must not undo a later correction.
 set(0,'eq.0.db',4)
 set(0,'eq.0.db',6)
 pending.shift().reject(Error('old'))
 await settle()
 assert.equal(db(),6)
 assert.deepEqual(errors,[])
 pending.shift().reject(Error('latest'))
 await settle()
 assert.equal(db(),8)
 assert.deepEqual(errors,['latest'])
 // If the device actually differs, the UI must return to hardware truth.
 set(0,'eq.0.db',7)
 pending.shift().resolve()
 await delay(280)
 edits.receive(state(-2))
 assert.equal(db(),-2)
 assert.equal(edits.active(),false)
 assert.match(errors.at(-1),/设备回读/)
 // Keep only the most recent GATT write behind a slow first one.
 set(9,'phones',-8)
 set(9,'phones',-9)
 set(9,'phones',-12)
 assert.equal(pending.length,1)
 pending.shift().resolve()
 await settle()
 assert.equal(pending.length,1)
 assert.equal(pending[0].cmd.db,-12)
 edits.clear()
 pending.shift().resolve()
 await settle()
 assert.equal(st.phones_db,-5)
 assert.equal(edits.active(),false)
 edits.receive(state(1))
 set(15,'eq.0.db',5)
 pending.shift().resolve()
 await settle()
 edits.receive(state(1))
 assert.equal(mixerValue(15,'eq.0.db'),5)
 edits.clear()
 assert.equal(mixerValue(15,'eq.0.db'),0)
 console.log('Edit reconciliation checks passed')
}finally{edits.clear()}
