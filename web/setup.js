import {saveDesk} from './desk.js'
import {fitDesk} from './fit.js'
import {dantePage,danteAction,drawTrend,highUSB} from './dante.js'
import {meter} from './widgets.js'
import {
  ui, st, hw, pref, linked, mixerValue, esc, clamp, keys, rec, fx, ble, midi, bits, name, enabled,
  visible, settings, send, message, db, hues, stereoLanes, stereoSource, laneMeter,
} from './model.js'

const pages = {device:'设备连接',inputs:'输入配置',prefs:'偏好设置'}
const routes = {
  2:['USB / BT 回放', 'MAIN MIX', '仅耳机'],
  7:['USB 采集模式', 'RECORDING', 'STREAMING'],
  8:['MON OUT 1/2', '监听混音', 'USB 1/2', 'USB 3/4'],
  9:['CH 5/6', '本机输入', 'USB 1/2'],
  10:['CH 7/8', '本机输入', 'USB 3/4'],
  11:['MON OUT 1/2', 'MONO 独立', 'LINK 联动'],
  12:['耳机源', 'MAIN', 'MON 1/2'],
  13:['耳机取样', 'PRE', 'POST'],
  14:['MAIN OUT', '标准', '−10 dBV'],
  15:['MON OUT', '标准', '−10 dBV'],
  17:['通道送监听', 'PRE', 'POST'],
}
const preferences = {
  fine:['精细推子','放慢拖动时的电平变化'],
  hideDb:['显示分贝值','在推子上显示 dB'],
  simple:['全参量 EQ','提供频率和 Q 值调节'],
  follow:['硬件跟随混音层','切换网页母线时同步切换机身层'],
  awake:['保持屏幕常亮','仅在当前页面可见时生效'],
}
const reversed = ['hideDb','simple']
const sw = (condition, text) => condition ? text : ''
const btn = (action,label,extra='',disabled=false) =>
  `<button type="button" data-action="setup:${action}" ${extra} ${sw(disabled,'disabled')}>${label}</button>`
const go = (i,label) => `<button type="button" class="fs-link" data-action="select:${i}">${label} <span>›</span></button>`
const panel = (title,body,action='',extra='') =>
  `<section class="fs-panel ${extra}"><h3>${title}${action}</h3>${body}</section>`
const dim = str => `<p class="fs-note">${str}</p>`
const line = (text,control) => `<div class="fs-row"><div>${text}</div>${control}</div>`
const flag = (text,tone='') => `<span class="fs-flag ${tone}">${esc(text)}</span>`
const alert = text => text ? `<div class="fs-alert" role="status">${esc(text)}</div>` : ''
const aes = () => ui.online ? (hw.aes67 || {}) : {}
const bridge = () => !!aes().state && aes().state!=='off'
const stateOf = sid => st.settings?.[settings[sid]]
const fxKnown = f => ['p1','p2','p3','to_main','to_mon1','to_mon2'].every(k=>Number.isInteger(f[k]))
const pre = (s='') => `<span class="fs-sub">${s}</span>`
const statusText = (v,dict,other='—')=>Object.hasOwn(dict,v)?dict[v]:other
const audioStatus = () => !ui.online ? '连接中断' : statusText(hw.capture,{run:'采集中',stop:'已停止',error:'采集异常'})
const bleStatus = () => !ui.online ? '离线' : statusText(hw.ble,{idle:'未连接',scanning:'扫描中',connecting:'连接中',connected:'已连接',error:'连接失败'},'未连接')
const dumpAt = () => hw.demo?'模拟数据':hw.dump_ts ? new Date(hw.dump_ts*1000).toLocaleTimeString('zh-CN',{hour12:false}) : '未收到'
const meterOn = () => ui.online && hw.capture==='run'

function route(sid){
  const [label,...values]=routes[sid], value=stateOf(sid)
  const controls=values.map((v,i)=>{
    const locked=sid===7&&i===1&&bridge()
    const bars=sid===9||sid===10?meter(stereoLanes(sid-5,i),'source-bars'):''
    return btn(`set:${sid}:${i}`,v+bars,`aria-label="${label} · ${v}" aria-pressed="${i===value}" ${sw(locked,'title="桥接需要 RECORDING"')}`,!ble()||locked)
  }).join('')
  return line(label,`<div class="fs-options">${controls}</div>`)
}
function routing(){
  const unknown=stateOf(7)==null
  const mode=unknown?'等待设备回读':stateOf(7)===1?'主混 L/R · 2 路':'模拟输入 1–8 ＋ 主混 L/R'
  const grid=['MAIN','MON1','MON2'].map((bus,k)=>{
    const cols=[12,13].map(i=>{
      const f=fx(i),known=fxKnown(f),on=!!(bits(f)&(1<<k))
      const lbl=`${keys[i]} → ${bus}`
      return btn(`fx:${i}:${k}`,known?(on?'ON':'OFF'):'—',
        `aria-pressed="${on&&known}" aria-label="${lbl}" title="${lbl}"`,!ble()||!known)
    }).join('')
    return `<span>${bus}</span>${cols}`
  }).join('')
  return `${!ble()?alert('路由由 FLOW 8 蓝牙控制。请在设备连接页完成配对，当前仅显示上次状态。'):''}
    <div class="fs-grid">
      ${panel('FLOW 8 → USB',route(7)+dim(unknown?'录音模式提供十路 USB 采集。':stateOf(7)===1
        ?'当前为双声道主混。八路接口箱需要切换到 RECORDING。'
        :bridge()?'桥接模式下已锁定 RECORDING。':'前八轨从输入增益后取样，使用 DM3 调整接收电平。'),
        flag(mode,stateOf(7)===1?'fs-warn':''))}
      ${panel('USB → FLOW 8',route(9)+route(10)+
        dim('每组可选一个输入。混音页亮点标出当前选择。两排小表分别显示本机录音轨和按已应用路由映射的 Dante RX 电平。斜纹表示没有可用读数。')+
        route(8)+route(2),pre('电脑回放'))}
      ${panel('效果返回',`<div class="fs-matrix"><small>目标</small>${go(12,'FX1')}${go(13,'FX2')}${grid}</div>`+
        dim('开关决定效果送往哪条母线。点 FX1 或 FX2 可调整返回电平。'))}
      ${panel('耳机与监听',route(11)+route(12)+route(13)+route(17)+dim('PRE 取推子前信号，POST 跟随推子。LINK 同步两路监听参数、发送与效果返回。'))}
    </div>`
}

function devices(){
  const busy=hw.ble==='scanning'||hw.ble==='connecting', online=ui.online
  const address=hw.ble_address, title=hw.demo?'FLOW 8 · DEMO':hw.ble_name||'FLOW 8'
  const connected=ble()
  let commands=connected||busy?btn('disconnect',busy?'取消连接':'断开连接','class="fs-disconnect"',!online):
    btn('auto','自动连接','class="fs-primary"',!online)+btn('scan','扫描设备','',!online)
  const found=!connected&&!busy&&ui.devices ? ui.devices.map((d,i)=>line(
    `${esc(d.name||'FLOW 8')}${pre(esc(d.address)+' · '+esc(d.rssi??'—')+' dBm')}`,
    btn(`connect:${i}`,'连接','',!online))).join('')||dim('没有找到 FLOW 8。请确认机身已开启 PAIR APP。') : ''
  return `<div class="fs-grid">
    ${panel('蓝牙控制',`<div class="fs-connection">
        <svg viewBox="0 0 36 40" aria-hidden="true"><path d="M6 9L29 30L18 38V2L29 10L6 31"/></svg>
        <div><b>${esc(title)}</b>${pre(connected?esc(address||'Bluetooth LE'):'Bluetooth LE')}</div>
        <div class="fs-actions">${commands}</div>
      </div>${alert(hw.ble_error)}${found}`+dim(connected?
        '调音台只接受一个蓝牙控制端。要改用手机 App，请先断开此连接。':
        '在机身选择 MENU → BT PAIRING → PAIR APP，在 60 秒内发起连接。请先断开手机 App。'),
      flag(bleStatus(),connected?'fs-ok':busy?'fs-warn':''))}
    ${panel('设备信息',
      (hw.login_required?line('当前用户 · flow8',btn('logout','退出登录')):'')+
      line('控制服务',flag(!online?'离线':hw.demo?'模拟模式':'已连接',!online?'fs-warn':hw.demo?'':'fs-ok'))+
      line('固件版本',esc(connected ? st.dev?.fw??'—' : '—'))+
      line('蓝牙 API',esc(connected ? st.dev?.api??'—' : '—'))+
      line(hw.read_source==='ble'?'最近蓝牙回读':hw.read_source==='dump'?'最近 MIDI 回读':'最近状态回读',`<span data-read-at>${esc(dumpAt())}</span>`),btn('dump','手动 MIDI Dump','',!connected))}
    ${panel('USB MIDI',
      line('MIDI 接收',flag(midi()?'运行中':online?'不可用':'离线',midi()?'fs-ok':''))+
      line('已接收字节',esc(Number(hw.midi_rx||0).toLocaleString()))+
      alert(hw.midi_error||hw.dump_error||hw.verify_error)+
      dim('日常回读走蓝牙。断开后仍可发送 MIDI 指令和接收外部触发的 Dump，无法仅靠 USB 主动查询。'))}
    ${panel('USB 音频',
      line('电平采集',flag(audioStatus(),meterOn()?'fs-ok':''))+
      line('当前模式',esc(routes[7][stateOf(7)+1]||'—'))+
      line('XRUN',esc(hw.xruns??'—'))+alert(hw.capture_error),btn('page:dante','Dante ›'))}
    </div>`
}

function prefPanel(){
  const toggles=Object.entries(preferences).map(([key,[label,hint]])=>{
    let on=!!pref[key]!==reversed.includes(key)
    const awake=key==='awake', unsupported=awake&&!canWake()
    if (unsupported){hint='此功能需要支持常亮的浏览器和 HTTPS 或 localhost';on=false}
    if(awake&&on&&!wake) hint='等待浏览器允许屏幕常亮'
    return line(label+pre(hint),btn('pref:'+key,`<i></i>${on?'ON':'OFF'}`,
      `class="fs-switch" role="switch" aria-checked="${on}" aria-label="${label}"`,unsupported))
  }).join('')
  return `<div class="fs-grid">
    ${panel('操作偏好',toggles,pre('服务器保存'))}
    <div class="fs-pile">
      ${panel('输出设置',route(14)+route(15)+
        line('主输出延时',go(15,(rec(15).delay_ms??'—')+' ms'))+
        (!ble()?dim('更改输出衰减或延时需要连接蓝牙。'):''))}
      ${panel('脚踏开关',line('工作模式','<div class="fs-options">'+
        ['快照 ±','FX MUTE / TAP'].map((label,i)=>btn('foot:'+i,label,`aria-pressed="${st.footswitch===i}"`,!ble())).join('')+'</div>')+
        dim('依赖蓝牙设置回复。未高亮表示未知，写入后请在机身检查。'))}
    </div>
  </div>`
}

// The eight physical sockets correspond to six analog mixer strips.
const socket = n => {
  const combo=n>2&&n<=4, line=n>4
  return `<svg class="fs-jack" aria-hidden="true" viewBox="0 0 64 64">
    <circle cx="32" cy="32" r="30" fill="#121518" stroke="#414851"/>
    <circle cx="32" cy="32" r="26" fill="#20252a" stroke="#575e66" stroke-width="2"/>
    ${line?'':[[18,23],[46,23],[32,47]].map(([x,y])=>
      `<circle cx="${x}" cy="${y}" r="4" fill="#080b0d" stroke="#6f757d"/>`).join('')}
    ${line||combo?`<circle cx="32" cy="32" r="${line?15:9}" fill="#090b0e" stroke="#929ca5" stroke-width="3"/>`:
      '<path fill="#111519" d="M25 6H39V12H25Z"/>'}
  </svg>`
}
function inputPage(){
  const boxes=Array.from({length:8},(_,idx)=>{
    const n=idx+1,id=n<=4?idx:n<=6?4:5, r=rec(id), jack=n<=2?'MIC':n<=4?'COMBO':n%2?'LINE':'HI-Z'
    const label=n<=4?String(n):n+(n%2?'L':'R'), active=enabled(id)
    const source=stereoSource(id)
    const src=n<=2 ? (r.phantom?'+48 V':'XLR') : n<=4 ? 'XLR / TRS' :
      source==null?'待回读':source===1 ? 'USB '+(n-4) : n%2?'LINE':'LINE / HI-Z'
    return `<section class="fs-socket ${sw(!active,'fs-hidden')}" style="--strip:${hues[id]}">
       <div class="fs-legend"><b>${label}</b> ${jack}${flag(src,n<=2&&r.phantom?'fs-warn':'')}</div>
       <button type="button" data-action="select:${id}" class="fs-input">
        ${socket(n)}<strong>${esc(name(id))}</strong>
        ${pre('CH '+keys[id]+' · '+db(r.gain)+' dB ›')}</button>
       ${track(n<=4?idx:source==null?'unknown':source===1?'u'+(n-5):idx)}
       ${btn('hide:'+id,active?'已显示':'已隐藏',
         `class="fs-visible" aria-label="${label} · 显示输入" aria-pressed="${active}"`)}
    </section>`
  }).join('')
  return `<div class="fs-inputs">${boxes}</div>${dim('隐藏设置在所有控制端同步。5/6 和 7/8 各共用一条推子。点击插口进入通道编辑。')}`
}

function track(idx,rx=false) {
  return `<div class="fs-track" data-fs-meter="${idx}" ${sw(rx,'data-fs-rx')}><div><i></i><em></em></div><span>—</span></div>`
}
const audioModes={meters:'仅采集',loopback:'本机回环','network-test':'网络测试',run:'AES67'}
const infernoModes={inferno:'仅监测 RX','inferno-return':'RX → USB 回放'}
const isInferno=mode=>hw.inferno_enabled===true&&Object.hasOwn(infernoModes,mode)
function audioMenu(a){
  if(!hw.audio_iface&&!hw.inferno_enabled)return ''
  const controls=modes=>`<div class="fs-options">${Object.entries(modes).map(([mode,label])=>
    btn('audio:'+mode,label,`aria-pressed="${a.mode===mode}"`,!ui.online)).join('')}</div>`
  const where=a.iface&&a.ip&&a.mode!=='loopback'?esc(a.iface)+' · '+esc(a.ip):esc(hw.audio_iface||'—')
  const normal=controls(audioModes)+dim('网络测试会组播真实音频，采用本机时钟。AES67 模式等待 PTP 从钟锁定后再发送。')
  if(!hw.inferno_enabled)return panel('音频模式',normal,pre(where))
  return `<div class="fs-grid fs-mode">
    ${panel('音频模式',normal,pre(where))}
    ${panel('Inferno · Dante 实验',controls(infernoModes)+
      dim('按 Dante 路由发送，最多 10 路。建议先监测接收电平，核对路由后再开启回放。')+
      btn('page:dante','Dante 路由矩阵 ›','class="fs-link"'),
      flag('非官方 · 仅供测试','fs-warn'))}
  </div>`
}
const inputLabels=['MIC 1','MIC 2','COMBO 3','COMBO 4','LINE 5L','LINE 6R','LINE 7L','LINE 8R','MAIN L','MAIN R']
function infernoPanel(a,usb){
  const playback=a.mode==='inferno-return',running=a.state==='running'
  const status=statusText(a.state,{running:'本机运行中',waiting:'等待启动',error:'运行异常',offline:'状态离线'},'等待状态')
  const rows=(count,rx)=>Array.from({length:count},(_,idx)=>{
    const n=idx+1
    const source=rx?'RX '+n:usb===0?inputLabels[idx]:'待确认'
    const patch=(running&&a.active_patch)||hw.dante_patch
    const targets=(rx?patch?.out:patch?.tx)?.flatMap((src,i)=>src===n?[i+1]:[])||[]
    const dest=rx&&!playback?'仅监测':targets.length?(rx?'OUT ':'TX ')+targets.join('/'):'断开'
    return `<div class="fs-io-row"><b>${source}</b>${track(idx,rx)}<span>${dest}</span></div>`
  }).join('')
  const io=(count,rx)=>`<div class="fs-io ${rx?'fs-rx':''}">
    <div class="fs-io-row fs-th"><span>${rx?'网络接收':'本机输入'}</span><span>电平 · dBFS</span><span>${rx?'接收去向':'网络发送'}</span></div>
    ${rows(count,rx)}</div>`
  const hint=playback?'已接通的 RX 将按矩阵进入 USB 回放。请检查通道和监听路由，避免反馈。':
    '只显示 RX 电平，接收音频不会送入 FLOW 8。'
  const quantum=Number(a.quantum)
  return `<div class="fs-grid fs-inferno">
    <div class="fs-pile">
      ${panel('TX · 10 路输入',io(10,false)+dim('USB 1–8 取自通道推子前。9/10 为主推子前的 MAIN L/R，可包含蓝牙播放。'),
        flag(audioStatus(),meterOn()?'fs-ok':''))}
    </div>
    <div class="fs-pile">
      ${panel('RX · 4 路返回',io(4,true)+(playback?alert(hint):dim(hint)),
        flag(playback?'送入 USB 回放':'仅监测',playback?'fs-warn':''))}
      ${panel(esc(a.name||'FLOW8-Inferno'),
        line('网络接口',esc(a.iface||'—')+' · '+esc(a.ip||'—'))+
        line('PTP',esc(a.ptp||'—'))+
        line('处理块',quantum>0?esc(quantum)+' 帧 · '+(quantum/48).toFixed(2)+' ms':'—')+
        (a.state==='error'?alert(a.message):a.message?dim(esc(a.message)):'')+
        dim('外部订阅尚未证实。请在 Dante Controller 检查订阅，并在 DM3 核对接收电平。'),
        flag(status,running?'fs-ok':'fs-warn'),'fs-inferno-state')}
    </div>
  </div>`
}
function bridgePanel(){
  const a=aes(),streams=Array.isArray(a.streams)?a.streams:[],ptp=a.ptp
  const warning=stateOf(7)===1?alert('当前为 STREAMING。USB 1/2 是主混，八路输入需要 RECORDING。'):''
  if(isInferno(a.mode))return warning+audioMenu(a)+infernoPanel(a,stateOf(7))
  const state=statusText(a.state,{off:'未启用',stopped:'已停止',offline:'状态离线',waiting:'等待发送',testing:'本机回环',sending:'本机发送中',error:'桥接异常'},'未知')
  const usb=stateOf(7),locked=ptp==='SLAVE',clock=statusText(a.clock,{phc:'PHC · 硬件',software:'软件时间戳'},'—')
  const hint=!ui.online?'尚未连接控制服务。':hw.demo?'模拟模式只显示测试电平，没有向网络发送音频。':
    a.message||'当前服务未读到桥接数据。请在 Linux 端启用桥接并配置 FLOW8_BRIDGE_STATUS。'
  const bus=streams.map(s=>`<div class="fs-stream">
    <b>${esc(s.name)}</b><span>${esc(s.address)}:${esc(s.port)}</span>
    <small>USB ${Number(s.offset)+1}–${Number(s.offset)+Number(s.channels)}</small>
  </div>`).join('')
  const strips=Array.from({length:10},(_,idx)=>{
    const id=idx<4?idx:idx<6?4:idx<8?5:15
    const stream=streams.find(s=>idx>=s.offset&&idx<s.offset+s.channels)
    const source=usb===1 ? (idx<2 ? ['MAIN L','MAIN R'][idx]:'—') : usb!==0 ? '待回读' : 
      idx<8 ? inputLabels[idx] : ['MAIN L','MAIN R'][idx-8]
    const dest=stream?esc(stream.name)+' / '+(idx-stream.offset+1):'—'
    return `<div class="fs-patch" style="--strip:${hues[id]}">
      <small>${String(idx+1).padStart(2,'0')}</small><b>${source}</b>${track(idx)}<span>${dest}</span>
    </div>`
  }).join('')
  const stats=Object.entries(a.counters||{}).map(([k,v])=>line(esc(k),esc(v.packets)+' RTP · '+esc(v.sap)+' SAP')+
    line('序号中断 / 时间戳跳变',flag(v.gaps+' / '+v.jumps,v.gaps||v.jumps?'fs-warn':'fs-ok'))).join('')
  return `${warning}${hw.inferno_enabled?audioMenu(a):''}
    <div class="fs-grid fs-audio">
      <div class="fs-pile">${hw.inferno_enabled?'':audioMenu(a)}${panel('USB 录音轨',`<div class="fs-patch fs-th"><small>USB</small><span>来源</span><span>电平 · dBFS</span><span>发送流 / 通道</span></div>${strips}`+
        dim('输入 1–8 在增益后、通道推子前取样。请在 DM3 上静音对应的接收通道。'),flag(audioStatus(),meterOn()?'fs-ok':''))}</div>
      <div class="fs-pile">
        ${panel('AES67 发送端',
          line('网络接口',esc(a.iface||'—'))+
          line('本机地址',esc(a.ip||'—'))+
          line('PTPv2 · 域 0',flag(ptp||'—',locked?'fs-ok':bridge()?'fs-warn':''))+
          line('时钟',esc(a.iface?clock:'—'))+
          line('处理块',a.quantum?esc(a.quantum)+' 帧 · '+esc(a.quantum/48)+' ms':'—')+
          stats+dim(esc(hint)),flag(a.mode==='network-test'&&a.state==='testing'?'网络测试中':state,a.state==='sending'?'fs-ok':bridge()?'fs-warn':''))}
        ${panel('组播流',bus||dim('尚无已配置的流。第一条发送 USB 1–8，第二条可选发主混 9/10。'),
          pre('48 kHz · L24 · 1 ms'))}
          ${panel('接收端检查',dim('在同一有线网段运行脚本可核对收包和各路电平。DM3 订阅需另行验证。')+
            '<code>.\\Check-Flow8.ps1 -Seconds 30</code>',
            '<a class="fs-download" href="/Check-Flow8.ps1" download>下载 Windows 脚本 ↓</a>')}
      </div>
    </div>`
}
function heading(){
  if(ui.page==='dante') return '<h2>Dante 路由</h2><span class="fs-sub">48 kHz</span>'
  if(ui.page==='routing') return `<h2>路由</h2>${btn('page:setup','设备连接 ›')}`
  if(ui.page==='aes67') return `<h2>${hw.inferno_enabled?'网络音频':'AES67 监测'}</h2>${btn('page:routing','USB 路由 ›')}`
  const tabs=Object.entries(pages).map(([key,label])=>btn('tab:'+key,label,`aria-pressed="${ui.setup===key}"`)).join('')
  return `<h2>设置</h2><div class="fs-options">${tabs}</div>`
}

let lastStatus=''
function statusKey(){
  // Meter samples change at 20 Hz. Rebuild the panels only for metadata changes.
  const {rx_meters,native_frames,...audio}=aes()
  if(ui.page==='dante')return JSON.stringify([hw.dante_patch,hw.dante_error,hw.demo,ui.online,stateOf(7),stateOf(2),ui.stale,audio.mode,audio.state,audio.ptp,audio.engine,audio.message,audio.active_patch,audio.stats_window?.since_ms])
  if(ui.page==='aes67')return JSON.stringify([audio,hw.audio_iface,hw.inferno_enabled,hw.capture,ui.online,stateOf(7),hw.dante_patch])
  return JSON.stringify([audio.state,hw.capture,hw.capture_error,hw.xruns,hw.ble,hw.ble_error,hw.midi,hw.midi_error,hw.dump_error,hw.verify_error,hw.read_source,ui.online])
}
const pageBody=()=>ui.page==='dante'?dantePage(track):ui.page==='routing'?routing():ui.page==='aes67'?bridgePanel():
  ui.setup==='prefs'?prefPanel():ui.setup==='inputs'?inputPage():devices()

export function setupPage(){
  lastStatus=statusKey()
  return `<div class="f8-setup" data-page="${ui.page}-${ui.setup}"><div class="fs-wrap">
    <div class="fs-top">${heading()}</div>
    <div class="fs-body">${pageBody()}</div>
  </div></div>`
}

export function setupMeters(){
  const root=document.querySelector('.f8-setup')
  if(!root)return
  const current=statusKey()
  if(current!==lastStatus){
    lastStatus=current
    const x=root.querySelector('.dp-scroll')?.scrollLeft
    root.querySelector('.fs-body').innerHTML=pageBody()
    fitDesk()
    if(x)root.querySelector('.dp-scroll')?.scrollTo(x,0)
  }
  const stamp=root.querySelector('[data-read-at]')
  if(stamp&&stamp.dataset.second!==String(Math.floor(hw.dump_ts))){
    stamp.dataset.second=String(Math.floor(hw.dump_ts))
    stamp.textContent=dumpAt()
  }
  if(ui.page==='dante'&&aes().engine==='native'){
    drawTrend(root)
    const currentStats=aes().stats_window||aes()
    for(const [tag,key] of [['gap','rx_gap_blocks'],['ready','tx_min_ready'],['short','tx_short_packets'],['restarts','native_restarts'],
      ['avg','rx_avg_ms'],['peak','rx_peak_ms'],['p99','rx_p99_ms'],['late','rx_late_packets'],
      ['input','usb_in_ms'],['output','usb_out_ms'],['recover','usb_recoveries'],['packets','rx_packets']]){
      const el=root.querySelector('[data-native-'+tag+']')
      const raw=aes().state==='running'?(key.startsWith('usb_')&&key.endsWith('_ms')?aes():currentStats)[key]:null
      const value=raw==null?'—':tag==='p99'&&raw>=100?'≥100':key.endsWith('_ms')?Number(raw).toFixed(3):String(raw)
      if(el&&tag==='output')el.parentElement.classList.toggle('dp-hot',highUSB(raw))
      if(el&&el.textContent!==value)el.textContent=value
      if(el&&['late','gap','short','restarts','recover'].includes(tag))el.classList.toggle('fs-warn',Number(value)>0)
    }
  }
  for(const bar of root.querySelectorAll('[data-fs-meter]')){
    const n=bar.dataset.fsMeter,rx=bar.hasAttribute('data-fs-rx')
    const m=rx?aes().state==='running'&&aes().rx_meters?.[n]:laneMeter(n)
    const valid=m&&Number.isFinite(m.db)
    const pos=d=>clamp((d+90)/90*100,0,100)+'%'
    bar.firstElementChild.firstElementChild.style.width=pos(valid?m.db:-90)
    bar.firstElementChild.lastElementChild.style.left=pos(valid?m.hold??m.db:-90)
    const label=valid?(m.db<=-90?'≤−90':m.db.toFixed(1)):'—'
    if(bar.lastElementChild.textContent!==label)bar.lastElementChild.textContent=label
  }
}

let wake=null
const canWake=()=>!!globalThis.navigator?.wakeLock?.request
export async function wakeRefresh(){
  if(!pref.awake||document.hidden||!canWake()){
    if(wake)await wake.release()
    wake=null
  }else if(!wake){
    const token=await navigator.wakeLock.request('screen')
    if(!pref.awake||document.hidden){await token.release();return}
    wake=token
    token.addEventListener('release',()=>{ if(wake===token)wake=null })
  }
}
if(typeof document!=='undefined'){
  document.addEventListener('visibilitychange',()=>wakeRefresh().catch(()=>{}))
  if(pref.awake)wakeRefresh().catch(()=>{})
}

// On an explicit transition only, let the desk pair the buses first. Reconcile
// any remaining differences from MON 1 after a fresh, confirmed mixer read.
function monitorDifferences(){
  const changes=[]
  function compare(i,k,j,l){
    const value=mixerValue(i,k)
    if(value!=null&&value!==mixerValue(j,l))changes.push(message(i,k,value))
  }
  for(const k of ['level','mute','solo','limiter','delay','pan'])compare(10,k,11,k)
  for(let b=0;b<9;b++)for(const prop of ['hz','db','q']){
    const k='eq.'+b+'.'+prop
    compare(10,k,11,k)
  }
  for(let i=0;i<7;i++)compare(i,'s0',i,'s1')
  for(const i of [12,13]){
    compare(i,'r0',i,'r1')
    const f=fx(i)
    if(fxKnown(f)&&f.to_mon1!==f.to_mon2)changes.push(message(i,'routing',(bits(f)&1)|(f.to_mon1?6:0)))
  }
  return changes
}
async function setMonitorLink(v,api){
  async function confirm(){
    if(hw.demo)return
    const last=hw.dump_ts
    for(let i=0;i<50;i++){
      await new Promise(resolve=>setTimeout(resolve,60))
      if(ble()&&hw.dump_ts!==last&&['ble','dump'].includes(st.src)&&stateOf(11)===v)return
    }
    throw Error('未确认 MON 1/2 模式，请检查设备回读')
  }
  ui.busy=true;api.render()
  try{
    await api.ack(send('setting',0,{sid:11,v}))
    await confirm()
    if(!v||hw.demo)return
    const changes=monitorDifferences()
    for(const d of changes){
      if(!ble()||!linked())throw Error('MON 关联已变化，停止同步')
      await api.ack(d)
    }
    if(changes.length){
      await confirm()
      if(monitorDifferences().length)throw Error('MON 两路回读仍有差异，请检查设备')
    }
  }finally{ui.busy=false;api.render()}
}

export async function setupAction(action,el,api){
  const [,verb,value,opt]=action.split(':'),id=Number(value),v=Number(opt)
  if(verb==='tab'){ui.setup=value;api.render();return}
  if(verb==='page'){ui.page=value;ui.setup='device';api.render();return}
  if(verb==='pref'){
    if(!Object.hasOwn(preferences,value))return
    pref[value]=!pref[value]
    if(value==='awake'){
      try{await wakeRefresh()}catch{
        pref.awake=false
        api.toast('浏览器拒绝保持常亮，请检查电源设置及页面权限')
      }
    }
    return saveDesk(api.render)
  }
  if(verb==='hide'){
    if(enabled(id)&&visible().length===1){api.toast('至少保留一条可见输入');return}
    pref.hidden=enabled(id)?[...(pref.hidden||[]),id]:(pref.hidden||[]).filter(i=>i!==id)
    if(ui.sel<7&&!enabled(ui.sel))ui.sel=visible()[0]
    return saveDesk(api.render)
  }
  if(!ui.online)return api.toast('控制服务已断开')
  if(verb==='logout'){
    if(!await api.ask('退出登录','退出此浏览器的控制台，音频服务将继续运行。'))return
    try{
      const result=await fetch('/logout',{method:'POST',referrerPolicy:'same-origin'})
      if(result.ok||result.status===401)location.replace('/login')
      else api.toast('退出失败，请重新尝试')
    }catch{api.toast('连接已断开，请重新尝试退出')}
    return
  }
  if(verb==='dp')return danteAction(action,api)
  if(verb==='audio'){
    const experiment=isInferno(value)
    if(!experiment&&!Object.hasOwn(audioModes,value))return api.toast('此音频模式不可用')
    const mode=experiment?'Inferno · '+infernoModes[value]:audioModes[value]
    const previous=aes().mode
    const lan=['network-test','run'].includes(value)
    const patch=hw.dante_patch
    const msg=experiment?'非官方 Dante 实验，仅供测试。将通过 '+(hw.audio_iface||aes().iface||'本机网卡')+' 按已保存矩阵发送 '+(patch?.tx.filter(Boolean).length||0)+' 路真实音频并接收 4 路。'+(patch?.tx.some(n=>n>=9)?'发送包含主混，请检查回路。':''):
      lan?'将通过 '+hw.audio_iface+' 向局域网组播 8 路真实音频。网内设备可收听。':'停止局域网音频发送。'
    if(await api.ask('切换到'+mode,msg+'切换时 USB 采集短暂中断。')){
      if(value==='inferno-return'&&!await api.ask('再次确认 · 允许回送至 FLOW 8',
        '已接通的 RX 将按已保存矩阵送到 USB 回放 1–4，可能造成反馈啸叫。请先静音下游设备，在 DM3 和 FLOW 8 上确认没有回送环路，再开启回放。'))return
      if(!ui.online||previous!==aes().mode||(experiment&&(!isInferno(value)||JSON.stringify(patch)!==JSON.stringify(hw.dante_patch))))return api.toast('音频模式已变化，请重新确认')
      api.post({cmd:'audio_mode',mode:value,confirm:true,confirm_return:value==='inferno-return'})
      api.toast('正在切换音频服务')
    }
    return
  }
  if(verb==='scan'||verb==='auto'){
    ui.devices=null
    api.post({cmd:'ble_'+verb})
    return
  }
  if(verb==='connect'){
    const target=ui.devices?.[id]
    if(target)api.post({cmd:'ble_connect',address:target.address})
    return
  }
  if(verb==='disconnect'){
    if(!await api.ask('断开蓝牙连接','自动状态回读和蓝牙专用控制将暂停。USB 音频和 MIDI 可继续工作。'))return
    ui.devices=null
    api.post({cmd:'ble_disconnect'});return
  }
  if(!ble())return api.toast('请先连接 FLOW 8 蓝牙')
  if(verb==='foot'){
    if(await api.ask('更改脚踏模式',id?'脚踏将控制 FX 静音和 TAP。':'脚踏将切换快照，请先松开踏板。'))
      api.post(send('footswitch',0,{v:id,confirm:true}))
    return
  }
  if(verb==='dump'){api.post({cmd:'dump',manual:true});return}
  if(verb==='fx'){
    const mask=v&&linked()?6:1<<v,original=bits(fx(id))
    if(!fxKnown(fx(id)))return api.toast('请等待完整 FX 参数回读')
    const target=v&&linked()?'MON 1+2':['MAIN','MON1','MON2'][v]
    if(!await api.ask('更改效果路由',`${original&mask?'关闭':'打开'} ${keys[id]} 到 ${target} 的效果返回？`))return
    if(!ble()||!fxKnown(fx(id))||original!==bits(fx(id)))return api.toast('路由状态已变化，请重新确认')
    api.post(message(id,'routing',original&mask?original&~mask:original|mask));return
  }
  if(verb==='set'){
    const original=stateOf(id), [label,...values]=routes[id]
    if(original===v)return
    if(id===7&&v===1&&bridge())return api.toast('桥接期间必须使用 RECORDING')
    const hint=id===7?'切换可能中断 USB 采集和网络发送。':
      id===11&&v?'将以 MON 1 为准同步 MON 2 的参数、发送及效果返回。请先调低监听音量。':'输出信号或音量可能立即变化。'
    if(!await api.ask(`更改 ${label}`,`${values[original]??'未知'} → ${values[v]}。${hint}`))return
    if(!ble()||stateOf(id)!==original)return api.toast('设备状态已变化，请重新确认')
    if(id===11)return setMonitorLink(v,api)
    api.post(send('setting',0,{sid:id,v}))
  }
}
