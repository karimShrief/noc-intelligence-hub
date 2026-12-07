"""Exercise a dedicated local Chromium DevTools page using fictional workbooks."""
import argparse
from contextlib import closing
import http.client
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import tempfile
import time
from urllib.parse import urlsplit
from websockets.sync.client import connect as websocket
from test_central import Running,fixtures,MAPPING
class Browser:
    def __init__(self, port):
        with closing(http.client.HTTPConnection('127.0.0.1',port)) as client:
            client.request('GET','/json/list')
            tabs=json.loads(client.getresponse().read())
        pages=[t for t in tabs if t['type']=='page' and t['url'] in ('','about:blank')]
        if len(pages)!=1:
            raise ValueError('Use a separate test browser with exactly one blank page.')
        url=pages[0]['webSocketDebuggerUrl']
        if urlsplit(url).hostname not in ('127.0.0.1','localhost'):
            raise ValueError('Test browser must be on this workstation.')
        self.ws=websocket(url,proxy=None)
        self.seq=0
        self.errors=[]
        self.remote_requests=[]
    def close(self):
        self.ws.close()
    def call(self, method, **params):
        self.seq+=1
        self.ws.send(json.dumps(dict(id=self.seq,method=method,params=params)))
        while True:
            event=json.loads(self.ws.recv(timeout=15))
            if event.get('method')=='Runtime.exceptionThrown':
                self.errors.append(event['params']['exceptionDetails'].get('text'))
            if event.get('method')=='Network.requestWillBeSent':
                address=urlsplit(event['params']['request']['url'])
                if address.scheme in ('http','https') and address.hostname not in ('127.0.0.1','localhost'):
                    self.remote_requests.append(address.hostname)
            if event.get('id')==self.seq:
                if 'error' in event:raise RuntimeError(event['error'])
                return event.get('result',{})
    def js(self, expression):
        response=self.call('Runtime.evaluate',expression=expression,returnByValue=True,awaitPromise=True)
        if response.get('exceptionDetails'):
            raise RuntimeError(response['exceptionDetails']['text'])
        return response.get('result',{}).get('value')
    def until(self, expression, timeout=20):
        deadline=time.monotonic()+timeout
        while time.monotonic()<deadline:
            if self.js('Boolean('+expression+')'):return
            time.sleep(.08)
        raise AssertionError('Browser condition did not become true: '+expression)
    def file(self,role,path):
        node=self.call('DOM.getDocument')['root']['nodeId']
        field=self.call('DOM.querySelector',nodeId=node,selector=f'input[name={role}]')['nodeId']
        self.call('DOM.setFileInputFiles',nodeId=field,files=[str(path.resolve())])
    def click(self,selector):
        self.js('document.querySelector('+json.dumps(selector)+').click()')
    def fill(self,selector,value,event='input'):
        self.js("(()=>{const e=document.querySelector("+json.dumps(selector)+");e.value="+json.dumps(value)+";e.dispatchEvent(new Event("+json.dumps(event)+",{bubbles:true}))})()")
    def button(self,label):
        self.until("Array.from(document.querySelectorAll('button')).some(b=>b.textContent==="+json.dumps(label)+")")
        self.js("Array.from(document.querySelectorAll('button')).find(b=>b.textContent==="+json.dumps(label)+").click()")


def run(port):
    with tempfile.TemporaryDirectory() as tmp,closing(Browser(port)) as b:
        folder=Path(tmp)
        inputs=fixtures(folder);server=Running(folder)
        try:
            b.call('Page.enable');b.call('Runtime.enable');b.call('Network.enable')
            b.call('Page.navigate',url=server.origin)
            try:
                b.call('Browser.grantPermissions',origin=server.origin,permissions=['clipboardReadWrite','clipboardSanitizedWrite'])
                b.call('Emulation.setFocusEmulationEnabled',enabled=True)
            except RuntimeError:pass
            def until(exp):b.until(exp,18)
            def action(expr):b.js(expr)
            def login(name,pwd):
                until("document.querySelector('.loginform')")
                b.fill('[aria-label=Username]',name);b.fill('[aria-label=Password]',pwd);b.click('.loginform button')
                until("!document.querySelector('#logout').hidden")
            def nav(label):
                b.button(label)
                until("document.querySelector('#crumb').textContent==="+json.dumps(label))
            def attach(selector,path):
                id=b.call('DOM.getDocument')['root']['nodeId']
                n=b.call('DOM.querySelector',nodeId=id,selector=selector)['nodeId']
                b.call('DOM.setFileInputFiles',nodeId=n,files=[str(path.resolve())])
            def contains(s):until("document.querySelector('main')?.innerText.includes("+json.dumps(s)+")")
            def choice(container,name):
                sel=container+' input[type=search]';b.fill(sel,name)
                until("document.querySelector("+json.dumps(container+' .choice')+")")
                b.click(container+' .choice')
            login('test-admin',server.ap);nav('Data management')
            for role,title in [('Inventory','Infrastructure Inventory'),('Connectivity','Master Connectivity'),('Monitoring','Monitoring Ignore List')]:
                path=inputs[role][1] if role!='Monitoring' else folder/'Monitoring.xlsx'
                attach('[aria-label="'+title+'"]',path)
                if role=='Monitoring':
                    b.button('Inspect worksheet headers');contains('Choose the sheet')
                    action("document.querySelector('.sourceform details').open=true")
                    b.fill('.sourceform details select','2','change')
                    for k,field in MAPPING[0]['fields'].items():
                        action("Array.from(document.querySelectorAll('.mapgrid label')).find(l=>l.firstChild.textContent==="+json.dumps(k)+").querySelector('select').value="+json.dumps(field))
                b.button('Preview '+title);until("Array.from(document.querySelectorAll('button')).some(b=>b.textContent==='Confirm import')");b.button('Confirm import')
                contains(path.name)
                until("Array.from(document.querySelectorAll('.sourceform .sub')).some(s=>s.textContent==="+json.dumps(path.name)+")")
            print('Passed: browser admin login; three source forms; inspection, column mapping, preview and commit.',flush=True)
            b.click('#logout')
            until("document.querySelector('.loginform')")
            server.close()
            server.start(team=True)
            b.call('Page.navigate',url=server.origin)
            login('test-agent',server.rp)
            assert 'Data management' not in b.js("document.querySelector('nav').innerText")
            action("location.hash='manage'");contains('Operational overview')
            nav('CI Explorer');b.fill('main input[type=search]','migration');contains('Pending migration <fixture>')
            assert b.js("getComputedStyle(document.querySelector('.comment')).fontWeight")=='400'
            assert b.js("document.querySelectorAll('fixture').length")==0
            b.button('test-api-01');contains('Monitoring exception · CPU');contains('Test contact')
            action("document.querySelector('.comment').textContent='Temporary local edit'")
            contains('Temporary local edit')
            b.call('Page.reload',ignoreCache=True)
            contains('Pending migration <fixture>')
            assert not b.js("document.body.innerText.includes('Temporary local edit')")
            nav('CI Explorer');b.fill('main input[type=search]','test-app-02')
            until("document.querySelector('tbody .danger') && document.querySelector('tbody').innerText.includes('DECOMMISSIONED')")
            assert b.js("document.querySelector('tbody').innerText.includes('Lifecycle Conflict')")
            nav('Service dependencies');b.fill('main input[type=search]','test-0.example');contains('test-0.example')
            b.button('test-0.example');contains('Backend nodes and ownership');contains('Test operations')
            print('Passed: hidden agent management navigation and guarded direct route; comment styling and escaping; website backend ownership.',flush=True)
            nav('Physical Connectivity');b.fill('main input[type=search]','designated-id');contains('MISSING LABEL')
            b.button('Row 2');until("document.querySelector('dialog').open");b.click('#close')
            nav('Monitoring Exceptions');b.fill('main input[type=search]','Memory note');until("document.querySelector('tbody')?.innerText.includes('Expired')")
            nav('Data quality');b.fill('main input[type=search]','Lifecycle conflict');until("document.querySelector('tbody')?.innerText.includes('Lifecycle conflict')")
            nav('Relationship Analyzer')
            choice('.split > :first-child .picker','test-0.example')
            choice('.split > :nth-child(2) .picker','test-api-01')
            b.button('Check relationship');contains('Direct logical dependency')
            until("document.querySelectorAll('.pathnode').length===2")
            b.click('.pathnode:last-child');until("document.querySelector('.pathinfo .comment')")
            b.button('Zoom +');assert float(b.js("document.querySelector('.pathdiagram').style.zoom"))>1
            b.call('Runtime.evaluate',expression="Array.from(document.querySelectorAll('button')).find(b=>b.textContent==='Copy investigation summary').click()",userGesture=True)
            until("document.querySelector('#toast').textContent.includes('summary copied')||document.querySelector('.summarytext')")
            if b.js("!!document.querySelector('.summarytext')"):
                assert 'CPU' in b.js("document.querySelector('.summarytext').value");b.click('#close')
                print('Passed: selectable clipboard fallback (browser denied system clipboard).',flush=True)
            else:
                import os
                probe=os.environ.get('NOC_TEST_CLIPBOARD_FILE')
                if probe:
                    until("document.querySelector('#toast').textContent.includes('summary copied')")
                    for _ in range(30):
                        clip=Path(probe).read_text() if Path(probe).exists() else ''
                        if 'CPU' in clip:break
                        time.sleep(.1)
                else:clip=b.js('navigator.clipboard.readText()')
                assert 'CPU' in clip and 'root cause' in clip
                print('Passed: copied investigation summary verified by clipboard readback.',flush=True)
            print('Passed: contextual cable, exception, quality lookups; evidence drawer; relationship visualization, node selection and zoom.',flush=True)
            nav('Topology');choice('.picker','test-api-01');until("document.querySelectorAll('.gnode').length>1");contains('Monitoring exception · CPU')
            b.button('Collapse map');until("document.querySelectorAll('.gnode').length===1");b.button('Expand connections');until("document.querySelectorAll('.gnode').length>1")
            b.click('#theme');assert b.js('document.documentElement.dataset.theme')=='light'
            b.js('window.beforeReload=true');b.call('Page.reload');until("!window.beforeReload && document.readyState==='complete' && document.querySelector('.gnode')");assert b.js('document.documentElement.dataset.theme')=='light'
            b.click('#theme');assert b.js('document.documentElement.dataset.theme')=='dark'
            b.click('#logout');until("document.querySelector('.loginform')")
            assert not b.errors,b.errors
            assert not b.remote_requests,b.remote_requests
            print('Passed: topology expansion, collapse, warning panel, persistent themes, sign-out. No uncaught JS errors or external HTTP requests.',flush=True)
            print('User agent:',b.js('navigator.userAgent'))
        except Exception:
            print('Browser state:',b.js("document.body.innerText").replace(server.rp,'[redacted]').replace(server.ap,'[redacted]')[:1800], 'JS errors:',b.errors,flush=True)
            raise
        finally:server.close()
if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--port',type=int,required=True)
    run(parser.parse_args().port)
