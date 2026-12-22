#!/usr/bin/env python3
"""Landing menu regression: simulated read-only availability endpoint, no equipment commands."""
import os, re
from pathlib import Path
from playwright.sync_api import sync_playwright
WWW=Path(__file__).resolve().parents[1]/'UpdaterFiles'/'www'
with sync_playwright() as p:
    browser=p.chromium.launch(executable_path=os.environ.get('CHROMIUM_EXECUTABLE') or None,headless=True)
    page=browser.new_page(); errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
    page.set_content(re.sub(r'<script[^>]*>.*?</script>|<link[^>]*rel="stylesheet"[^>]*>','',(WWW/'menu.html').read_text(),flags=re.S))
    page.add_style_tag(content=(WWW/'menu.css').read_text())
    page.evaluate('''()=>{window.statusFixture={hasScreens:false};window.fetch=async(url,options)=>{if(url!=='/operator/status'||options.cache!=='no-store')throw Error('Incorrect status request');return {ok:statusFixture!==null,json:async()=>statusFixture};};const real=setTimeout;window.setTimeout=(fn,ms,...args)=>real(fn,ms===5000?100:ms,...args);}''')
    page.add_script_tag(content=(WWW/'menu.js').read_text())
    link=page.locator('#operator-link')
    page.wait_for_function("document.querySelector('#operator-description').textContent==='Screens are defined in TestCentrix Automation.'")
    assert link.get_attribute('href') is None and link.get_attribute('aria-disabled')=='true'
    assert page.locator('#automation-link').get_attribute('href')=='/automation/'
    page.evaluate('statusFixture={hasScreens:true}')
    page.wait_for_function("document.querySelector('#operator-link').getAttribute('href')==='/operator/'")
    assert link.get_attribute('aria-disabled') is None
    assert page.locator('nav a[target="_blank"][rel="noopener"]').count()==3
    page.evaluate('statusFixture=null')
    page.wait_for_function("document.querySelector('#operator-description').textContent==='TestCentrix Automation is unavailable.'")
    assert link.get_attribute('href') is None
    assert page.get_by_role('link',name='Configuration').get_attribute('href')=='/configuration/'
    assert page.locator('#automation-link').get_attribute('href') is None and page.locator('#automation-link').get_attribute('aria-disabled')=='true'
    page.evaluate('statusFixture={hasScreens:true}')
    page.wait_for_function("document.querySelector('#operator-link').hasAttribute('href')")
    assert page.locator('#automation-link').get_attribute('href')=='/automation/'
    page.evaluate('statusFixture={hasScreens:false}')
    page.wait_for_function("!document.querySelector('#operator-link').hasAttribute('href')")
    assert not errors,errors
    browser.close()
print('PASS: Menu empty, available, unavailable, recovered and last Screen removed (simulated status endpoint)')
