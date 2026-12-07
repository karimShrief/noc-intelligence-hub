"""Optional browser acceptance check. Requires locally available Chromium and Playwright."""
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import os
import shutil
import tempfile
from playwright.sync_api import sync_playwright,expect
from test_central import Running,fixtures,ignore,COMMENT
def main():
    with tempfile.TemporaryDirectory() as tmp,sync_playwright() as pw:
        folder=Path(tmp);inputs=fixtures(folder);server=Running(folder)
        binary=os.environ.get('NOC_CHROMIUM') or shutil.which('chromium')
        browser=pw.chromium.launch(executable_path=binary,headless=True,args=['--no-sandbox','--disable-dev-shm-usage'])
        try:
            ctx=browser.new_context(permissions=['clipboard-read','clipboard-write'])
            page=ctx.new_page();page.set_default_timeout(7500);errors=[];page.on('pageerror',lambda err:errors.append(str(err)))
            def login(who,pwd):
                page.goto(server.origin)
                page.get_by_role('textbox',name='Username',exact=True).fill(who)
                page.get_by_label('Password',exact=True).fill(pwd)
                page.get_by_role('button',name='Sign in',exact=True).click()
                expect(page.locator('#logout')).to_be_visible()
            def nav(key):page.get_by_role('navigation').get_by_role('button',name=key,exact=True).click()
            login('test-admin',server.ap);nav('Data management')
            for role,title in [('Inventory','Infrastructure Inventory'),('Connectivity','Master Connectivity')]:
                page.get_by_label(title,exact=True).set_input_files(inputs[role][1])
                page.get_by_role('button',name='Preview '+title,exact=True).click()
                page.get_by_role('button',name='Confirm import',exact=True).click()
                expect(page.get_by_text('Import published.',exact=True)).to_be_visible()
                expect(page.locator('.sourceform').filter(has=page.get_by_role('heading',name=title)).get_by_text(inputs[role][0],exact=True)).to_be_visible()
            mon=folder/'Monitoring.xlsx'
            page.get_by_label('Monitoring Ignore List',exact=True).set_input_files(mon)
            page.get_by_role('button',name='Inspect worksheet headers').click()
            page.get_by_text('Operations',exact=True).click()
            form=page.locator('.sourceform').filter(has=page.get_by_role('heading',name='Monitoring Ignore List'))
            form.locator('select').first.select_option('2')
            from test_central import MAPPING
            for dest,field in MAPPING[0]['fields'].items():form.locator(".mapgrid label").filter(has=page.get_by_text(dest,exact=True)).locator("select").select_option(field)
            page.get_by_role('button',name='Preview Monitoring Ignore List').click()
            page.get_by_role('button',name='Confirm import').click()
            expect(page.locator('.sourceform').filter(has_text='Monitoring Ignore List').get_by_text('Monitoring.xlsx',exact=True)).to_be_visible()
            print('PASS administrator browser uploads and confirms all three sources')
            page.locator('#logout').click();expect(page.locator('.loginform')).to_be_visible()
            server.close();server.start(team=True);login('test-agent',server.rp)
            expect(page.get_by_role('navigation').get_by_text('Data management')).to_have_count(0)
            page.goto(server.origin+'/#manage');expect(page.get_by_role('heading',name='Operational overview')).to_be_visible()
            search = page.get_by_role('combobox',name='Search all configuration items…')
            search.fill('iaas-demo')
            suggestion = page.get_by_role('option').filter(has_text='iaas-demo')
            expect(suggestion).to_contain_text('External Entity — QA Agency')
            search.press('ArrowDown');search.press('Enter')
            expect(page.get_by_role('heading',name='iaas-demo',exact=True)).to_be_visible()
            back = page.get_by_role('button',name='← Back',exact=True)
            back.click();expect(search).to_have_value('iaas-demo');expect(suggestion).to_be_visible()
            search.press('Escape');expect(suggestion).to_have_count(0)
            search.fill('absent-fixture');expect(page.get_by_text('No matching configuration items.')).to_be_visible()
            # Deliver the older real response after the newer one, even after abort.
            page.evaluate('''() => {
              const original=window.fetch;
              window.olderReady=new Promise(done=>window.markOlderReady=done);
              window.fetch=async (url,options)=>{
                const query=new URL(url,location.href).searchParams;
                if(query.get('suggest') && query.get('q')==='test-api'){
                  const response=await original(url,{...options,signal:undefined});
                  await new Promise(done=>{window.releaseOlder=done;window.markOlderReady()});
                  window.fetch=original;
                  return response;
                }
                return original(url,options);
              };
            }''')
            search.fill('test-api');page.evaluate('window.olderReady')
            search.fill('test-0.example')
            expect(page.get_by_role('option').first).to_contain_text('test-0.example')
            page.evaluate('''async () => {releaseOlder();await new Promise(requestAnimationFrame)}''')
            expect(page.get_by_role('option').first).to_contain_text('test-0.example')
            if os.environ.get('NOC_PREVIEW_DIR'):
                page.screenshot(path=str(Path(os.environ['NOC_PREVIEW_DIR'])/'live-search.png'))
            page.get_by_role('option').first.click()
            expect(page.get_by_role('heading',name='Backend nodes and ownership')).to_be_visible()
            page.locator('table').first.get_by_role('button',name='test-api-01',exact=True).click()
            expect(page.get_by_role('heading',name='test-api-01',exact=True)).to_be_visible()
            if os.environ.get('NOC_PREVIEW_DIR'):
                page.locator('#theme').click()
                page.screenshot(path=str(Path(os.environ['NOC_PREVIEW_DIR'])/'ci-detail-light.png'))
                page.locator('#theme').click()
            page.go_back();expect(page.get_by_role('heading',name='Backend nodes and ownership')).to_be_visible()
            page.go_forward();expect(page.get_by_role('heading',name='test-api-01',exact=True)).to_be_visible()
            back.click();back.click();expect(search).to_have_value('test-0.example')
            assert page.evaluate('''() => {
              const route={body:'Routing · Training desk',routing:'Training desk'};
              const empty=['',null,' N/A ',' NO  Comments. ','Not Applicable','—'];
              return empty.every(body=>warnings({comments:[{body}]})===null) &&
                warnings({comments:[{body:'No Comment'},route]}).childElementCount===1 &&
                commentBlock(route,false).classList.contains('routing') &&
                classification({scope:'Internal / shared',entity:'Private'})==='Internal / shared';
            }''')
            nav('CI Explorer')
            f=page.get_by_placeholder('Search hostname, IP, VM, interface, entity, serial or service…')
            page.get_by_label('Filter CI type').select_option('VM')
            f.fill('migration');expect(page.get_by_role('button',name='test-api-01',exact=True)).to_be_visible()
            f.press('Escape')
            comment=page.locator('.comment').filter(has_text='Pending migration').first
            expect(comment).to_contain_text('Pending migration <fixture>')
            assert comment.evaluate('e=>getComputedStyle(e).fontWeight')=='400'
            assert comment.locator('fixture').count()==0
            page.get_by_role('button',name='test-api-01',exact=True).click()
            expect(page.get_by_text('Monitoring exception · CPU',exact=True).first).to_be_visible()
            back.click();expect(f).to_have_value('migration')
            expect(page.get_by_label('Filter CI type')).to_have_value('VM')
            nav('Service dependencies')
            page.get_by_placeholder('Search websites, services or storage…').fill('test-0.example')
            page.get_by_placeholder('Search websites, services or storage…').press('Escape')
            page.get_by_role('button',name='test-0.example',exact=True).click()
            expect(page.get_by_role('heading',name='Backend nodes and ownership')).to_be_visible()
            expect(page.get_by_text('Test operations',exact=True).first).to_be_visible()
            print('PASS agent navigation, comment rendering, exception visibility and backend ownership')
            nav('Physical Connectivity')
            page.get_by_placeholder('Search device, rack, port, cable label or remarks…').fill('designated-id')
            expect(page.get_by_role('table').get_by_text('MISSING LABEL',exact=True)).to_be_visible()
            page.get_by_role('button',name='Row 2',exact=True).click();expect(page.locator('dialog')).to_be_visible();page.locator('#close').click()
            nav('Monitoring Exceptions')
            page.get_by_placeholder('Search hostname, address, component, reason or tool…').fill('Memory note')
            expect(page.locator('tbody').get_by_text('Expired',exact=True)).to_be_visible()
            nav('Data quality');page.get_by_placeholder('Search issue, worksheet or source value…').fill('Lifecycle conflict')
            expect(page.locator('tbody').get_by_text('Lifecycle conflict',exact=True).first).to_be_visible()
            print('PASS connectivity, source row drill-down, exception and data quality contextual searches')
            nav('Relationship Analyzer');pick=page.locator('.picker')
            for i,name in [(0,'test-0.example'),(1,'test-api-01')]:
                pick.nth(i).locator('input').fill(name)
                pick.nth(i).locator('.choice').filter(has_text=name).first.click()
            page.get_by_role('button',name='Check relationship',exact=True).click()
            expect(page.locator('.pathnode')).to_have_count(2)
            page.locator('.pathnode').last.click()
            expect(page.locator('.pathinfo .comment').first).to_be_visible()
            page.get_by_role('button',name='Copy investigation summary').click()
            clipboard=page.evaluate('navigator.clipboard.readText()');assert 'Direct logical dependency' in clipboard and 'CPU' in clipboard and 'root cause' in clipboard
            page.get_by_role('button',name='Zoom +',exact=True).click();assert float(page.locator('.pathdiagram').evaluate('e=>e.style.zoom'))>1
            print('PASS interactive relationship path, selected-node inspection, zoom and clipboard summary')
            nav('Topology');page.locator('.picker input').fill('test-api-01')
            page.locator('.choice').first.click();expect(page.locator('.gnode').first).to_be_visible()
            expect(page.get_by_text('Monitoring exception · CPU',exact=True).first).to_be_visible()
            page.get_by_role('button',name='Collapse map').click();expect(page.locator('.gnode')).to_have_count(1)
            page.get_by_role('button',name='Expand connections',exact=True).click();expect(page.locator('.gnode').nth(1)).to_be_visible()
            page.locator('#theme').click();assert page.locator('html').get_attribute('data-theme')=='light'
            page.reload();expect(page.locator('.gnode').first).to_be_visible();assert page.locator('html').get_attribute('data-theme')=='light'
            page.locator('#theme').click();assert page.locator('html').get_attribute('data-theme')=='dark'
            page.locator('#logout').click();expect(page.locator('.loginform')).to_be_visible()
            assert not errors,errors
            print('PASS topology expand/collapse, persistent themes, sign-out and zero uncaught page errors')
            print('Chromium '+browser.version)
        finally:browser.close();server.close()
if __name__=='__main__':main()
