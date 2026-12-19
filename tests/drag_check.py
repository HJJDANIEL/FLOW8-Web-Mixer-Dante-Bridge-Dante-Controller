"""Delayed WS echo regression check. Run python tests/drag_check.py (Playwright + Edge)."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright


# Keep a second, undelayed view of the actual demo state and delay only the UI
# delivery. No fabricated values, lost writes or reordered state messages.
PROBE = r"""
(() => {
  const Native = window.WebSocket, replay = new WeakSet()
  const p = window.dragProbe = {writes:[], frames:[], echoes:0, errors:[]}
  window.WebSocket = class extends Native {
    constructor(...args) {
      super(...args)
      this.addEventListener('message', e => {
        if (replay.has(e)) return
        const msg = JSON.parse(e.data)
        if (msg.t === 'error') p.errors.push(msg.error)
        if (msg.t === 'state') p.actual = msg.state.ch['1']
        if (!p.writes.length || !['state','ack'].includes(msg.t)) return
        e.stopImmediatePropagation()
        const later = new MessageEvent('message',{data:e.data, origin:e.origin})
        replay.add(later)
        setTimeout(() => {
          if (msg.t === 'state') p.echoes++
          this.dispatchEvent(later)
        }, 340)
      })
    }
    send(data) { p.writes.push(JSON.parse(data)); super.send(data) }
  }

  // Track the real canvas marker centers at draw time, independently of model.js.
  const arc = CanvasRenderingContext2D.prototype.arc
  const points = new WeakMap()
  CanvasRenderingContext2D.prototype.arc = function(x,y,r,...rest) {
    if (this.canvas.matches('.big[data-eq="0"]') && r >= 6) {
      const list = points.get(this.canvas) || []
      list.push({x,y})
      points.set(this.canvas,list.slice(-4))
    }
    return arc.call(this,x,y,r,...rest)
  }
  const qs = s => document.querySelector(s)
  const num = key => Number(qs('[data-action="number:0:'+key+'"] b').textContent.replace('−','-'))
  p.read = function() {
    if (p.kind === 'level') {
      const el = qs('[data-param="0:level"] .handle')
      return {db:num('level'), y:el.getBoundingClientRect().top}
    }
    const cv = qs('.big[data-eq="0"]'), {x,y} = points.get(cv)[0]
    const box = cv.getBoundingClientRect()
    return {db:num('eq.0.db'), hz:num('eq.0.hz'), x:x+box.x, y:y+box.y,
            dotHz:20*1000**(x/cv.clientWidth), dotDb:36*(.5-y/(cv.clientHeight-20))}
  }
  document.addEventListener('pointerup', () => {
    if (!p.armed) return
    p.armed = false
    const t = performance.now(), n = p.echoes
    p.frames = []
    function sample() {
      const ms = performance.now()-t
      p.frames.push({...p.read(),ms,echoes:p.echoes-n})
      if (ms < 260) requestAnimationFrame(sample)
    }
    requestAnimationFrame(sample)
  }, true)
})()
"""


def check(page, kind, failures):
    page.evaluate("kind => {dragProbe.kind=kind; dragProbe.writes=[]}", kind)
    before = page.evaluate("dragProbe.read()")
    if kind == "eq":
        x, y = before["x"], before["y"]
        dx, dy = 82, -48
    else:
        box = page.locator('[data-param="0:level"] .handle').bounding_box()
        x, y = box["x"] + box["width"]/2, box["y"] + box["height"]/2
        dx, dy = 0, 85
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx/2, y + dy/2, steps=9)
    mid = page.evaluate("dragProbe.read()")
    page.mouse.move(x + dx, y + dy, steps=10)
    last = page.evaluate("dragProbe.armed=true; dragProbe.read()")
    page.mouse.up()
    page.wait_for_function("dragProbe.frames.at(-1)?.ms>=260")
    page.wait_for_timeout(600)
    frames, writes, actual, final = page.evaluate(
        "[dragProbe.frames,dragProbe.writes,dragProbe.actual,dragProbe.read()]")
    target = actual["peq"][0] if kind == "eq" else {"db":actual["level_db"]}
    frames = [f for f in frames if f["ms"] <= 250]

    def verify(ok, error):
        if not ok:
            failures.append(f"{kind}: {error}")

    verify(len(writes) > 1 and frames and frames[-1]["echoes"] > 0,
           "did not exercise the delayed-state race")
    verify(abs(target["db"] - before["db"]) > 4, "drag did not reach backend")
    verify(abs(mid["db"] - before["db"]) > 1.5 and abs(last["db"] - mid["db"]) > 1.5,
           f"readout frozen during drag {before['db']} -> {mid['db']} -> {last['db']}")
    verify(abs(last["y"] - before["y"] - dy) < 3, "marker did not follow the pointer")
    verify(abs(final["db"] - target["db"]) <= .11, f"final dB {final} vs backend {target}")
    # Allow the nearest MIDI/BLE step when the continuous pointer value snaps.
    verify(abs(last["db"] - target["db"]) <= .45, "last pointer value differs from backend")
    for f in frames:
        if abs(f["db"] - target["db"]) > .45 or abs(f["y"] - last["y"]) > 5:
            verify(False, f"rebound after {f['ms']:.0f}ms: {f['db']} dB vs {target['db']} dB")
            break
    if kind == "eq":
        verify(abs(final["hz"] - target["hz"]) <= 1, "frequency differs from backend")
        for f in [mid, last, *frames, final]:
            if abs(f["db"] - f["dotDb"]) > .21 or abs(f["hz"]/f["dotHz"] - 1) > .02:
                verify(False, f"readout does not match rendered point {f}")
                break
        verify(all(abs(f["dotHz"]/target["hz"] - 1) <= .04 for f in [last, *frames]),
               "frequency jumped on release")
    print(f"{kind}: {len(writes)} writes, {len(frames)} release frames, "
          f"{frames[-1]['echoes'] if frames else 0} delayed states, backend {target}")


def main():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    url = f"http://127.0.0.1:{port}/"
    env = {k:v for k,v in os.environ.items() if not k.startswith("FLOW8_")}
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    proc = subprocess.Popen([sys.executable, "flow8d.py", "--demo", "--port", str(port)],
                            cwd=Path(__file__).resolve().parents[1], env=env, stdout=subprocess.DEVNULL)
    failures = []
    try:
        for _ in range(40):
            try:
                with urlopen(url, timeout=.5):
                    break
            except OSError:
                time.sleep(.15)
        with sync_playwright() as playwright:
            browser = playwright.chromium.launch(channel="msedge" if os.name == "nt" else None)
            page = browser.new_page(viewport={"width":1440, "height":900})
            page.set_default_timeout(5000)
            page.on("pageerror", lambda e: failures.append(str(e)))
            page.add_init_script(PROBE)
            page.goto(url)
            expect(page.locator(".status")).to_have_text("模拟模式")
            check(page, "level", failures)
            page.locator('[data-action="select:0"]').first.click()
            expect(page.locator(".big")).to_be_visible()
            check(page, "eq", failures)
            failures.extend(page.evaluate("dragProbe.errors"))
            browser.close()
        assert not failures, "\n".join(failures)
        print("Delayed WS drag checks passed")
    finally:
        proc.terminate()
        proc.wait(5)


if __name__ == "__main__":
    main()
