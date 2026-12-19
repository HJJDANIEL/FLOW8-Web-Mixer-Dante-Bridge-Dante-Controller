"""Exercise the matrix only against an isolated in-memory demo service."""
import browser_check
from playwright.sync_api import expect


def run(page,url):
    errors=[]
    page.on("pageerror",lambda e:errors.append(str(e)))
    def action(key):
        return page.locator(f'[data-action="setup:dp:{key}"]').first

    def open_dante(p):
        p.goto(url)
        p.locator('[data-action="page:dante"]').click()
        expect(p.locator(".dp-cell")).to_have_count(116)

    open_dante(page)
    # Only inject telemetry in the in-memory demo. No audio action is submitted.
    metrics=page.evaluate("""async () => {
        const {hw}=await import('/web/model.js')
        const {setupMeters}=await import('/web/setup.js')
        const old=hw.aes67
        try {
            hw.aes67={engine:'native',mode:'inferno',state:'running',
                active_patch:hw.dante_patch,late_blocks:1,rate_ppm:-7,rx_wait_blocks:23,rx_gap_blocks:2,
                tx_max_fpp:60,tx_min_ready:12,tx_short_packets:0,native_restarts:0}
            setupMeters()
            const read=()=>['gap','ready','short','restarts'].map(k=>document.querySelector('[data-native-'+k+']').textContent)
            const running=read()
            hw.aes67.rx_wait_blocks++
            hw.aes67.tx_min_ready=0
            hw.aes67.tx_short_packets++
            setupMeters()
            const next=read()
            hw.aes67.state='waiting'
            setupMeters()
            return [running,next,read()]
        } finally {hw.aes67=old;setupMeters()}
    }""")
    assert metrics==[["2","12","0","0"],["2","0","1","0"],["—"]*4],metrics
    expect(action("reset")).to_have_text("重置统计")
    expect(action("reset")).to_be_disabled()
    expect(page.locator(".dp-status")).to_contain_text("稳定性检测")
    expect(action("tx:9:9")).to_have_attribute("aria-pressed","false")
    expect(action("tx:1:1")).to_have_attribute("aria-pressed","true")
    expect(action("save")).to_be_disabled()
    for w,h in [(1440,900),(1024,768),(916,720),(768,1024),(390,844),(360,740)]:
        page.set_viewport_size(dict(width=w,height=h))
        widths=page.evaluate("""[document.documentElement,...document.querySelectorAll('#top,.f8-setup,.dp-panel')].map(e=>e.scrollWidth-e.clientWidth)""")
        print(w,widths)
        if w in (1440,390):
            page.screenshot(path=f"review/dante-demo-{w}.png")
        assert max(widths)<=1
    action("tx:10:10").click()
    expect(action("tx:10:10")).to_have_attribute("aria-pressed","true")
    action("undo").click()
    page.set_viewport_size(dict(width=1440,height=900))
    second=page.context.browser.new_page()
    open_dante(second)
    second.locator('[data-action="setup:dp:tx:clear"]').click()
    action("tx:9:1").click()
    action("tx:9:2").click()
    action("out:direct").click()
    action("out:4:1").click()
    action("out:3:3").click()
    expect(action("tx:1:1")).to_have_attribute("aria-pressed","false")
    expect(action("out:3:3")).to_have_attribute("aria-pressed","false")
    action("save").click()
    expect(page.locator('#ask')).to_contain_text("MAIN")
    page.locator("#ask button[value=cancel]").click()
    expect(action("save")).to_be_enabled()
    action("save").click()
    page.locator("#ask button[value=ok]").click()
    expect(page.locator("#notice")).to_contain_text("已保存")
    expect(second.locator(".dp-commit")).to_contain_text("其他控制端")
    expect(second.locator('[data-action="setup:dp:save"]')).to_be_disabled()
    second.close()
    open_dante(page)
    for key in ["tx:9:1","tx:9:2","out:4:1"]:
        expect(action(key)).to_have_attribute("aria-pressed","true")
    expect(action("out:3:3")).to_have_attribute("aria-pressed","false")
    action("tx:direct").click()
    expect(page.locator('.dp-tx [aria-pressed=true]')).to_have_count(10)
    action("tx:inputs").click()
    expect(page.locator('.dp-tx [aria-pressed=true]')).to_have_count(8)
    action("tx:main").click()
    expect(page.locator(".dp-status h3 button")).to_have_text("重置统计")
    expect(page.locator(".dp-status .dp-switch button")).to_have_text(["指标", "图表"])
    expect(page.locator(".dp-status")).to_contain_text("稳定性检测")
    expect(action("tx:9:9")).to_have_attribute("aria-pressed","true")
    expect(action("tx:10:10")).to_have_attribute("aria-pressed","true")
    action("out:clear").click()
    expect(page.locator('.dp-out [aria-pressed=true]')).to_have_count(0)
    action("save").click()
    page.locator("#ask button[value=ok]").click()
    expect(action("save")).to_be_disabled()
    open_dante(page)
    expect(page.locator('.dp-out [aria-pressed=true]')).to_have_count(0)
    expect(page.locator('.dp-out [data-fs-rx]')).to_have_count(4)
    assert not errors,errors
    print('Dante UI demo passed')


if __name__=="__main__":
    browser_check.run=run
    browser_check.main()
