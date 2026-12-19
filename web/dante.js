import {ui,hw,esc,st} from './model.js'

let view='stats'
let restarting=false
let draft=null, base=null, saving=false, resetting=false
const saved=()=>hw.dante_patch
const same=(a,b)=>!!a&&!!b&&['tx','out'].every(k=>a[k]?.join()===b[k]?.join())
const changes=(a,b)=>['tx','out'].flatMap(k=>a[k].flatMap((n,i)=>
  n===b[k][i]?[]:[(k==='tx'?'TX ':'OUT ')+(i+1)+' ← '+(n?(k==='tx'?'IN ':'RX ')+n:'断开')]))
const times=(n,f)=>Array.from({length:n},(_,i)=>f(i+1)).join('')
const btn=(act,label,disabled=false,attr='')=>
  `<button data-action="setup:dp:${act}" ${attr} ${disabled||saving||!ui.online?'disabled':''}>${label}</button>`
const labels=['MIC 1','MIC 2','COMBO 3','COMBO 4','LINE 5L','LINE 6R','LINE 7L','LINE 8R','MAIN L','MAIN R']
const active=()=>['inferno','inferno-return'].includes(hw.aes67?.mode)

function grid(key,patch,track){
  const tx=key==='tx',src=tx?'IN':'RX',dst=tx?'TX':'USB',map=patch[key],count=map.length
  const bt=ui.stale||!ui.online?'待回读':({0:'MAIN MIX',1:'仅耳机'})[st.settings?.playback]||'待回读'
  const changed=i=>map[i-1]!==saved()[key][i-1]
  const headers=times(count,i=>`<div class="dp-col ${changed(i)?'dp-edited':''} ${!map[i-1]?'dp-empty':''}">${dst}<b>${i}</b></div>`)
  const rows=times(count,n=>{
    const cells=times(count,i=>{
      const on=map[i-1]===n, previous=saved()[key][i-1]===n
      const label=`${src} ${n} → ${dst} ${i}`
      return btn(`${key}:${n}:${i}`,on?'✓':previous?'×':'',false,
        `class="dp-cell ${on!==previous?'dp-edited':''}" aria-label="${label}" title="${label}" aria-pressed="${on}"`)
    })
    const name=tx?(st.settings?.usb_mode===0?labels[n-1]:'待回读'):''
    return `<div class="dp-row"><div class="dp-name"><b>${src} ${n}</b><small>${name}</small>${track(n-1,!tx)}</div>${cells}</div>`
  })
  return `<section class="fs-panel dp-panel dp-${key}">
    <h3><span>${tx?'FLOW 8 输入 → Dante 发送':'Dante 接收 → USB 回放'}</span><small>${map.filter(Boolean).length} / ${count}</small></h3>
    <div class="dp-scroll"><div class="dp-table" style="--n:${count}">
      <div class="dp-row"><div class="dp-name dp-key">源 ↓　目标 →</div>${headers}</div>${rows}
    </div></div>
    <div class="dp-tools">${btn(key+':direct','同号直通')}${btn(key+':clear','全部断开')}
    ${tx?btn('tx:inputs','仅 IN 1–8')+btn('tx:main','主混 → TX 9/10'):''}</div>
    ${tx?'<div class="dp-bt">USB / BT 回放　→　'+bt+'</div>':''}
  </section>`
}

export function dantePage(track){
  if(!saved())return `<div class="fs-alert">${esc(hw.dante_error||'此服务器尚未启用 Inferno。')}</div>`
  const a=hw.aes67||{},run=active()&&a.state==='running'
  const patch=draft||saved(),changed=changes(patch,saved()),conflict=draft&&!same(base,saved())
  const applied=run&&same(saved(),a.active_patch)
  const state=!ui.online?'离线':hw.demo?'模拟':!run?'等待连接':!applied?'等待应用':'运行中'
  const since=a.stats_window?.since_ms
  const start=since?new Date(since).toLocaleTimeString('zh-CN',{hour12:false}):''
  const stats=[['short','TX 未写齐','包'],['gap','RX 超时','块'],['ready','TX 最小余量','帧'],['restarts','引擎重启','次']]
  stats.push(['avg','RX 均值','ms'],['peak','RX 峰值','ms'],['p99','RX P99','ms'],
    ['late','RX 迟到','包'],['input','USB 采集','ms'],['output','USB 回放','ms'],
    ['recover','欠载恢复','次'],['packets','RX 收包','包'])
  return `<div class="dp-grid">
    ${grid('tx',patch,track)}
    <div class="fs-pile">
      ${grid('out',patch,track)}
      <section class="fs-panel dp-status">
        <h3>稳定性检测 ${start?'<small title="本轮统计开始时间">'+esc(start)+' 起</small>':''}
          <span class="fs-flag ${applied?'fs-ok':'fs-warn'}">${state}</span>
          ${btn('reset',resetting?'重置中…':'重置统计',resetting||!run||!a.stats_window,'title="所有控制端重新统计，保留历史日志，音频继续运行"')}</h3>
        <div class="dp-viewbar">
          <div class="dp-switch" role="group" aria-label="稳定性视图">
            ${[['stats','指标'],['chart','图表']].map(([id,label])=>
              `<button data-action="setup:dp:view:${id}" aria-pressed="${view===id}">${label}</button>`).join('')}
          </div>
          ${view==='chart'?'<span>USB 回放 <b data-native-output>—</b> ms <small class="dp-limit">上限 1.5</small></span>':''}
        </div>
        ${view==='stats'?`
        <div class="dp-stats" title="RX 为本轮各流的到包统计，P99 上限 100 ms。迟到按各流协商期限判断。USB 为当前驱动排队时间。">
          <div>PTP 时钟<b>${run?esc(a.ptp==='Slave'?'从钟':a.ptp||'—'):'—'}</b></div>
          <div>USB 回放<b>${applied&&a.mode==='inferno-return'?a.active_patch.out.filter(Boolean).length+' / 4':'—'}</b></div>
          ${stats.map(([key,label,unit])=>`<div>${label}<span><b data-native-${key}>—</b> ${unit}</span></div>`).join('')}
        </div>
        `:`<div class="dp-chart">
        <div class="dp-legend">60 秒 · ms <span>均值</span><span>P99</span><span>峰值</span><span>USB 回放</span></div>
        <div class="dp-trend" aria-label="近一分钟延迟，红虚线为回放上限 1.5 ms，红点为异常事件"></div>
          <div class="dp-axis"><span>−60 s</span><span>−30 s</span><span>现在</span></div>
        </div>`}
      </section>
    </div>
  </div>
  <div class="dp-commit">
    <span class="${draft?'fs-warn':''}" role="status">${conflict?'其他控制端已修改路由':saving?'正在保存…':changed.length?changed.length+' 个目标待保存':applied?'路由已应用':'无待保存修改'}</span>
    ${btn('restart',restarting?'重启中…':'重启 Dante 引擎',restarting||hw.demo||!run||!a.worker_pid||!active())}
    ${btn('undo',conflict?'重新载入':'撤销修改',!draft)}
    ${btn('save','保存路由',!changed.length||conflict,'class="fs-primary"')}
  </div>`
}

export async function danteAction(action,api){
  const [,,key,value,col]=action.split(':')
  if(key==='view'&&['stats','chart'].includes(value)){
    if(view!==value){view=value;api.render()}
    return
  }
  if(!saved()||saving||!ui.online)return
  if(key==='restart'){
    const {mode,worker_pid}=hw.aes67||{}
    if(restarting||!worker_pid||hw.demo||!active())return
    if(!await api.ask('确认重启 Dante 引擎？','收发和 USB 回放会短暂中断。重启将使用已保存的路由。'))return
    if(restarting||!ui.online||mode!==hw.aes67?.mode||worker_pid!==hw.aes67?.worker_pid)return api.toast('引擎状态已变化，请重新确认')
    restarting=true;api.render()
    try{
      await api.ack({cmd:'restart_dante',mode,worker_pid,confirm:true})
      api.toast('已提交重启请求')
    }catch(e){api.toast(e.message)}
    finally{restarting=false;api.render()}
    return
  }
  if(key==='reset'){
    const a=hw.aes67
    if(resetting||!a?.stats_window||a.state!=='running')return
    resetting=true;api.render()
    try{
      await api.ack({cmd:'reset_stats',worker_pid:a.worker_pid,since_ms:a.stats_window.since_ms})
      api.toast('已重置稳定性统计，历史日志已保留')
    }catch(e){api.toast(e.message)}
    finally{resetting=false;api.render()}
    return
  }
  if(key==='undo'){draft=base=null;api.render();return}
  if(key==='save'){
    if(!draft||!same(base,saved()))return api.toast('路由已变更，请重新载入')
    const mode=hw.aes67?.mode, returning=draft.out.some(Boolean)
    const details=changes(draft,base).join('，')
    const main=draft.tx.some(n=>n>=9)?'将包含 MAIN 主混，可能包含蓝牙与 USB 返回。':''
    const text=hw.demo?'仅在模拟服务中保存。':returning?'保存后按矩阵回放，请确认下游音量及反馈风险。':'USB 回放全部断开。'
    if(!await api.ask('保存 Dante 路由',details+'。'+main+text))return
    if(!same(base,saved())||mode!==hw.aes67?.mode)return api.toast('状态有变化，请再次确认')
    saving=true;api.render()
    try{
      await api.ack({cmd:'dante_patch',base,patch:draft,confirm:true,confirm_return:true})
      draft=base=null
      if(!hw.demo&&mode!=='inferno-return'){
        try{await api.ack({cmd:'audio_mode',mode:'inferno-return',confirm:true,confirm_return:true})}
        catch(e){return api.toast('路由已保存，Dante 启动失败 · '+e.message)}
      }
      api.toast(hw.demo?'已保存模拟路由':'已保存 Dante 路由')
    }catch(e){api.toast(e.message)}
    finally{saving=false;api.render()}
    return
  }
  if(!['tx','out'].includes(key))return
  if(!draft){
    base=saved()
    draft={tx:base.tx.slice(),out:base.out.slice()}
  }
  const map=draft[key]
  if(value==='clear')map.fill(0)
  else if(value==='main'&&key==='tx')map.splice(8,2,9,10)
  else if(value==='direct'||value==='inputs')draft[key]=map.map((_,i)=>value==='inputs'&&i>=8?0:i+1)
  else map[+col-1]=map[+col-1]===+value?0:+value
  if(same(base,draft))draft=base=null
  api.render()
}

// History arrives once on connect, then one point per native sampling interval.
let rows=[], lastChart, lastRow
export function trendMessage(d){
  if(d.t==='trend'){rows=d.rows;scale=null}
  if(d.point){
    if(rows.at(-1)?.t===d.point.t)rows.pop()
    rows.push(d.point)
    if(rows.length>1000)rows.shift()
  }
}
export const highUSB=v=>Number.isFinite(v)&&v>1.5
let scale
// Work in microseconds so tick rounding is exact. Expand immediately on a
// spike, but retain the current bounds through small changes at either edge.
export function trendScale(values,previous){
  if(!values.length)return previous||{low:0,high:2000}
  const min=Math.floor(Math.min(...values)*1000),max=Math.ceil(Math.max(...values)*1000)
  const pad=Math.max(30,(max-min)*.1)
  const lo=Math.max(0,min-pad),hi=max+pad
  let step=100
  for(const candidate of [100,150,200,250,300,400,500,750,1000,1500,2000,2500,5000,10000,15000,20000,25000,30000]){
    step=candidate
    if(Math.floor(lo/step)+4>=Math.ceil(hi/step))break
  }
  const low=Math.max(0,Math.round((lo+hi)/(2*step)-2)*step)
  if(previous&&min>=previous.low&&max<=previous.high&&
     previous.high-previous.low<=step*6)return previous
  return {low,high:low+4*step}
}
export function drawTrend(root){
  const chart=root.querySelector('.dp-trend'),end=rows.at(-1)
  if(!chart||chart===lastChart&&end===lastRow)return
  lastChart=chart;lastRow=end
  if(!end){chart.textContent='等待延迟采样';return}
  const data=rows.filter(p=>p.t>=end.t-60000)
  const fields=[['avg','#55dcb0'],['p99','#a993ff'],['peak','#ffbd63'],['output','#59caff']]
  const values=data.filter(p=>p.online).flatMap(p=>fields.map(([k])=>p[k])).filter(Number.isFinite)
  scale=trendScale(values,scale)
  const {low,high}=scale
  const x=p=>+(320+(p.t-end.t)*288/60000).toFixed(2), y=v=>+(55-(v*1000-low)*50/(high-low)).toFixed(2)
  let labels='',svg=''
  for(let i=0;i<=4;i++){
    const v=(low+(high-low)*i/4)/1000
    const label=v.toFixed((high-low)%400?2:1)
    labels+='<span class="dp-tick" style="top:'+y(v)*100/60+'%">'+label+'</span>'
    svg+='<path stroke="currentColor" opacity=".15" vector-effect="non-scaling-stroke" d="M32 '+y(v)+'H320"/>'
  }
  if(low<=1500&&high>=1500)
    svg+='<path stroke="#ff656e" opacity=".8" vector-effect="non-scaling-stroke" stroke-dasharray="4 4" d="M32 '+y(1.5)+'H320"/>'
  for(const [key,color] of fields){
    let prev
    for(const p of data){
      if(!p.online||!Number.isFinite(p[key])){prev=null;continue}
      const link=prev&&!p.restart&&p.t-prev.t<2500
      const hot=key==='output'&&highUSB(p[key])
      const from=link?prev:p
      svg+='<path stroke="'+(hot?'#ff4054':color)+'" vector-effect="non-scaling-stroke" stroke-width="'+(hot?2.8:1.4)+'" stroke-linecap="round" d="M'+x(from)+' '+y(from[key])+'L'+x(p)+' '+y(p[key])+'"/>'
      prev=p
    }
  }
  for(const p of data){
    const event=p.restart||p.late||p.gap||p.short||p.underrun||p.overrun||p.blocks
    if(event)svg+='<circle cx="'+x(p)+'" cy="2" r="2" fill="#ff655f"/>'
    const info=[new Date(p.t).toLocaleTimeString('zh-CN',{hour12:false}),...fields.map(([k],i)=>['均值','P99','峰值','回放'][i]+' '+(p[k]??'—')),
      ...Object.entries({late:'迟到',gap:'超时',short:'未写齐',underrun:'欠载',overrun:'采集溢出',blocks:'迟块',restart:'重启'}).filter(([k])=>p[k]).map(([k,n])=>n+' '+Number(p[k]))]
    svg+='<rect x="'+(x(p)-2.5)+'" width="5" height="60" fill="transparent"><title>'+esc(info.join(' · '))+'</title></rect>'
  }
  chart.innerHTML=labels+'<svg viewBox="0 0 324 60" preserveAspectRatio="none" width="100%" height="100%">'+svg+'</svg>'
}
