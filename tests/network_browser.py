"""End-to-end matrix checks against the in-memory server only."""
import os
import browser_check
from playwright.sync_api import expect


def run(page, url):
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.goto(url)
    expect(page.locator(".status")).to_have_text("模拟模式")
    page.locator('[data-action="page:network"]').click()
    flow, desk = '192.0.2.1', '192.0.2.2'

    def cell(r, t, receiver=desk, sender=flow):
        return page.locator(f'[data-receiver="{receiver}"] [data-rx="{r}"] '
                            f'[data-sender="{sender}"][data-tx="{t}"]')

    def fold(axis, ip):
        page.locator(f'[data-fold="{axis}"][data-device="{ip}"]').click()

    def all_devices(axis, expand):
        page.locator(f'[data-all="{axis}"][data-open="{int(expand)}"]').click()

    button = lambda key: page.locator(f'[data-net="{key}"]')
    confirm = page.locator('#ask button[value=ok]')
    expect(page.locator(".nr-cell")).to_have_count(224)
    expect(page.locator("[data-col]")).to_have_count(26)
    expect(page.locator("[data-rx]")).to_have_count(20)
    expect(cell(1,1)).to_have_text("✓")
    expect(cell(1,1,desk,desk)).to_have_count(0)
    expect(page.locator('.nr-route .wait')).to_have_count(1)
    for w,h in [(1440,900),(1280,800),(1024,768),(930,680),(740,460),(390,844),(360,720)]:
        page.set_viewport_size(dict(width=w,height=h))
        assert page.evaluate("""() => ['#top','.nr','.nr-key'].every(s=>{
           const el=document.querySelector(s)
           return el.scrollWidth<=el.clientWidth+1
        })"""), w
        if w>=1280:
            assert page.locator('.nr-scroll').evaluate(
                'e=>e.scrollWidth<=e.clientWidth && e.scrollHeight<=e.clientHeight+1')
        if os.getenv("FLOW8_TEST_SCREENSHOTS"):
            page.screenshot(path=f"/tmp/f8network/{w}.png")

    fold("tx",flow)
    expect(page.locator(".nr-cell")).to_have_count(64)
    expect(page.locator("[data-rx]")).to_have_count(20)
    fold("rx",flow)
    expect(page.locator(".nr-cell")).to_have_count(0)
    all_devices("rx",False)
    all_devices("tx",False)
    expect(page.locator(".nr-summary")).to_have_text("1 路")
    expect(page.locator(".nr-device")).to_have_count(4)
    all_devices("rx",True)
    all_devices("tx",True)
    expect(page.locator(".nr-cell")).to_have_count(224)

    page.locator('[data-choose=span]').select_option("2")
    cell(1,10).click()
    expect(button("save")).to_be_disabled()
    cell(3,3).click()
    expect(page.locator('.nr-cell.edit')).to_have_count(2)
    button("save").click()
    expect(page.locator("#ask p")).to_contain_text("RX 4")
    page.locator("#ask button[value=cancel]").click()
    button("save").click()
    confirm.click()
    expect(cell(4,4)).to_have_text("✓")
    page.locator('[data-choose=span]').select_option("1")
    cell(1,1).click()
    cell(2,2).click()
    cell(1,16,flow,desk).click()
    expect(button("save")).to_contain_text("3")
    all_devices("tx",False)
    all_devices("rx",False)
    expect(page.locator('.nr-summary.edit')).to_have_count(2)
    button("save").click()
    for name in ("Yamaha-DM3","FLOW8-Inferno"):
        expect(page.locator("#ask p")).to_contain_text(name)
    confirm.click()
    expect(button("save")).to_be_disabled()
    expect(page.locator('.nr-summary.live')).to_have_count(2)
    all_devices("tx",True)
    all_devices("rx",True)
    expect(cell(1,1)).to_have_text("")
    expect(cell(2,2)).to_have_text("✓")
    expect(cell(1,16,flow,desk)).to_have_text("✓")
    page.locator('[data-action="page:dante"]').click()
    expect(page.locator('.dp-cell')).to_have_count(116)
    page.locator('[data-action="page:network"]').click()
    expect(cell(1,16,flow,desk)).to_have_text("✓")
    assert not errors,errors
    print("Network routes UI passed")


if __name__=="__main__":
    browser_check.run=run
    browser_check.main()
