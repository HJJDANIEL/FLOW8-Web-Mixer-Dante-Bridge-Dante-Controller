"""Exercise only an isolated local demo. Requires playwright and Edge or Chromium."""
import os
from pathlib import Path
import socket
import subprocess
import sys
import time
from urllib.request import urlopen

from playwright.sync_api import sync_playwright, expect

def run(page, url):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    def action(a):
        return page.locator(f'[data-action="{a}"]').first
    def click(a):
        action(a).click()
    def accept(val=None):
        if val is not None:
            page.locator('#ask input').fill(val)
        page.locator('#ask button[value=ok]').click()
    expect(page.locator('.status')).to_have_text("模拟模式")
    expect(page.locator('.strip')).to_have_count(8)
    # Keep the signal constant and inspect the first painted state, before
    # the 55 ms transition can hide an unwanted reset on a control redraw.
    clipped = page.evaluate("""async () => {
        const {ui,hw}=await import('/web/model.js')
        const old=ui.meters, capture=hw.capture
        try {
            hw.capture='run'
            ui.meters=Array.from({length:10},()=>({db:-12,hold:-10}))
            return [1,2].map(()=>{
                document.querySelector('[data-action=lock]').click()
                const bar=document.querySelector('[data-meter="0"] i')
                return parseFloat(getComputedStyle(bar).clipPath.slice(6))
            })
        } finally {ui.meters=old;hw.capture=capture}
    }""")
    assert clipped == [18,18], clipped
    h=page.locator(".handle").first
    expect(h).to_be_visible()
    b=h.evaluate("e=>e.getBoundingClientRect().toJSON()")
    page.mouse.move(b["x"]+10,b["y"]+12)
    page.mouse.down()
    page.mouse.move(b["x"]+10,b["y"]+72,steps=10)
    page.mouse.up()
    page.wait_for_timeout(220)
    assert float(h.get_attribute("aria-valuenow")) < -6
    val=h.get_attribute("aria-valuenow")
    click("on:0")
    expect(action("on:0")).to_have_text("OFF")
    click("flag:0:solo")
    expect(action("clear")).to_be_enabled()
    click("clear")
    expect(action("clear")).to_be_disabled()
    click("bus:10")
    click("on:0")
    expect(action("on:0")).to_have_text("OFF")
    click("home")
    expect(h).to_have_attribute("aria-valuenow",val)
    click("home")
    expect(page.locator('.channelview')).to_have_count(8)
    click("home")
    expect(page.locator('.band')).to_have_count(4)
    click("flag:0:phantom")
    page.locator("#ask button[value=cancel]").click()
    click("number:0:eq.0.db")
    accept("5")
    expect(action("number:0:eq.0.db")).to_contain_text("+5.0")
    click("rename:0")
    accept("Vocal")
    expect(page.locator(".edhead")).to_contain_text("Vocal")
    click("view:fader")
    click("select:15")
    expect(page.locator('.band')).to_have_count(9)
    expect(page.locator(".views button")).to_have_text(["推子","通道条","单通道"])
    click("page:fx")
    click("preset:13:16")
    expect(action("tap")).to_be_disabled()
    click("page:scene")
    click("editSnap")
    click("slot:5")
    click("hwedit:save")
    accept("Live 5")
    accept()
    expect(action("slot:5")).to_contain_text("Live 5")
    click("lib:local")
    click("new")
    accept("Show")
    click("restore:0")
    accept()
    expect(page.locator("#notice")).to_contain_text("无需写入",timeout=10000)
    click("page:mix")
    click("page:fx")
    click("preset:13:2")
    click("page:scene")
    click("restore:0")
    accept()
    expect(page.locator("#notice")).to_contain_text("已提交",timeout=10000)
    click("page:setup")
    click("setup:disconnect")
    accept()
    expect(action("setup:auto")).to_be_visible()
    click("page:routing")
    expect(action("setup:set:7:1")).to_be_disabled()
    click("device")
    click("setup:auto")
    expect(action("setup:disconnect")).to_be_visible()
    expect(page.locator('[data-action="page:aes67"]')).to_have_count(0)
    click("page:dante")
    expect(page.locator(".fs-track")).to_have_count(14)
    click("home")
    for width,height in [(1440,900),(1024,768),(390,844)]:
        page.set_viewport_size(dict(width=width,height=height))
        assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
        if width>900:
            assert page.locator(".banks").evaluate("a=>a.scrollWidth===a.clientWidth && a.scrollHeight===a.clientHeight")
    assert not errors,errors
    print("Browser demo checks passed")

def main():
    with socket.socket() as s:
        s.bind(("127.0.0.1",0))
        port=s.getsockname()[1]
    url=f"http://127.0.0.1:{port}/"
    env={k:v for k,v in os.environ.items() if not k.startswith("FLOW8_")}
    proc=subprocess.Popen([sys.executable,"flow8d.py","--demo","--port",str(port)],env=env,
                          cwd=Path(__file__).resolve().parents[1],stdout=subprocess.DEVNULL)
    try:
        for _ in range(40):
            try:
                with urlopen(url,timeout=.5):
                    break
            except OSError:
                time.sleep(.15)
        with sync_playwright() as p:
            b=p.chromium.launch(channel="msedge" if os.name=="nt" else None)
            page=b.new_page(viewport=dict(width=1440,height=900))
            page.set_default_timeout(4000)
            run(page,url)
            b.close()
    finally:
        proc.terminate()
        proc.wait(5)

if __name__=="__main__":
    main()
