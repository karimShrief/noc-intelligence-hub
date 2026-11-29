"""End-to-end HTTP tests against the production ASGI entry point using synthetic workbooks."""
import collections
import concurrent.futures
import contextlib
import datetime
import http.client
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parent))
import secrets
import shutil
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
import urllib.parse
import zipfile
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'vendor'),str(ROOT/'excel_reader.zip')]
from cmdb import security,repository as repo
from cmdb.store import connect,current,build
from cmdb.enrich import label_status,LABELS
from cmdb.monitoring import timing
from openpyxl import Workbook,load_workbook
from test_regression import fixture

COMMENT='  Pending migration <fixture>  '
MAPPING=[{'sheet':'Operations','header':2,'fields':{'hostname':'Observed name','ip':'Observed IP','reason':'Operator note','category':'Alert class','scope':'Coverage','expires':'End','interface':'Port','tool':'System'}}]

def ignore(path,replace=False):
    w=Workbook();ws=w.active;ws.title='Operations';ws.append(['Synthetic training workbook'])
    ws.append(['Observed name','Observed IP','Operator note','Alert class','Coverage','End','Port','System'])
    rows=[['test-api-01',None,'CPU note' if not replace else 'Changed CPU note','CPU','Alert-specific','2099-12-01',None,'Lab'],
          ['test-api-01',None,'Memory note','Memory','Alert-specific','2001-01-01',None,'Lab'],
          ['rack-test-b',None,'Port note','Interface','Single interface',None,'eth2/2','Lab'],
          [None,'192.0.2.22','Duplicate IP','Unknown',None,None,None,'Lab'],
          ['missing-device',None,'Unavailable identity','Other','Full CI exclusion',None,None,'Lab']]
    if replace:rows=rows[:-1]
    for r in [*rows,rows[0]]:ws.append(r)
    w.save(path)

def fixtures(folder):
    inputs=fixture(folder)
    w=load_workbook(inputs['Inventory'][1]);s=w['SDD (Shared-Internal)']
    def put(sheet,d):sheet.append([d.get(c.value) for c in sheet[1]])
    comments=next(c.column for c in s[1] if c.value=='Comments')
    for n in (2,3):s.cell(n,comments,COMMENT)
    put(w['Decommissioned'],{'VM name':'test-app-02','Month / Year':'2025-02','IP address':'192.0.2.11'})
    put(w['Decommissioned'],{'VM name':'test-app-03','Month / Year':'2025-02','IP address':'192.0.2.155'})
    put(w['Infrastructure Service'],{'Server Host Name':'iaas-demo','Server IP Address':'198.51.100.8','Entity Name':'QA Agency','vCD Network':'N1','Comments':'External test note'})
    w['Production URLs'].cell(1,w['Production URLs'].max_column+1,'Comments')
    w['Production URLs'].cell(2,w['Production URLs'].max_column,'Publication-only test text')
    w.save(inputs['Inventory'][1]);w.close()
    p=inputs['Connectivity'][1];w=load_workbook(p);m=w['Master']
    for k,v in [('Label Existed','No'),('Label Applied','Pending'),('Label ID','designated-id')]:m.cell(2,next(c.column for c in m[1] if c.value==k),v)
    w.save(p);w.close()
    ignore(folder/'Monitoring.xlsx')
    return inputs

class Client:
    def __init__(self,port):self.port=port;self.cookie='';self.csrf=''
    def call(self,path,obj=None,**kw):
        method=kw.get('method','POST' if obj is not None else 'GET')
        h={'Origin':f'http://127.0.0.1:{self.port}','X-Noc-Request':'1','X-CSRF':self.csrf,'Cookie':self.cookie,'Content-Type':'application/json',**kw.get('headers',{})}
        b=obj if isinstance(obj,bytes) else json.dumps(obj).encode() if obj is not None else None
        c=http.client.HTTPConnection('127.0.0.1',self.port,timeout=45);c.request(method,path,body=b,headers=h)
        res=c.getresponse();raw=res.read()
        if res.getheader('Set-Cookie'):self.cookie=res.getheader('Set-Cookie').split(';')[0]
        ct=res.getheader('Content-Type','');c.close()
        return res.status,json.loads(raw) if 'json' in ct else raw
    def ok(self,path,obj=None,**kw):
        status,res=self.call(path,obj,**kw)
        if status!=200:raise AssertionError((status,res))
        return res
    def signin(self,n,p):
        self.ok('/api/login',{'username':n,'password':p})
        self.csrf=self.ok('/api/status')['token']
    def upload(self,role,path,mapping=None):
        h={'Content-Type':'application/octet-stream','X-Filename':path.name}
        if mapping:h['X-Mapping']=urllib.parse.quote(json.dumps(mapping))
        return self.ok('/api/admin/preview?source='+role,path.read_bytes(),headers=h)
    def get(self,name,**q):return self.ok('/api/'+name+'?'+urllib.parse.urlencode(q))
    def confirm(self,p):return self.ok('/api/admin/confirm',{'id':p['preview']})

class Running:
    def __init__(self,tmp):
        self.tmp=tmp;self.data=tmp/'data';security.initialize(self.data)
        self.ap=secrets.token_urlsafe(22);self.rp=secrets.token_urlsafe(22)
        with security.control(self.data) as db:
            security.credentials(db,'admin','test-admin',self.ap,'test');security.credentials(db,'agent','test-agent',self.rp,'test')
        with socket.socket() as sock:sock.bind(('127.0.0.1',0));self.port=sock.getsockname()[1]
        self.origin=f'http://127.0.0.1:{self.port}'
        self.cfg=tmp/'server.json';self.cfg.write_text(json.dumps({'bind':'127.0.0.1','port':self.port,'origin':self.origin,'data_dir':str(self.data),'session_hours':1}))
        self.start()
        self.admin=Client(self.port);self.agent=Client(self.port);self.admin.signin('test-admin',self.ap);self.agent.signin('test-agent',self.rp)
    def start(self, *, team=False):
        command = ['serve'] if team else ['operator-console', '--port', str(self.port)]
        self.proc=subprocess.Popen([sys.executable,'-I','-S','-B',str(ROOT/'app.py'),'--config',str(self.cfg),*command],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        for _ in range(160):
            if self.proc.poll() is not None:raise RuntimeError('Failed to start: '+str((self.data/'server.log').read_text() if (self.data/'server.log').exists() else 'see configuration'))
            try:
                if Client(self.port).call('/health')[0]==200:return
            except OSError:pass
            time.sleep(.04)
        raise RuntimeError('Startup timed out')
    def close(self):
        self.proc.terminate();self.proc.wait(timeout=12)

class Central(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory();cls.folder=Path(cls.tmp.name);cls.src=fixtures(cls.folder);cls.server=Running(cls.folder);cls.a=cls.server.admin;cls.r=cls.server.agent
        for role,(_,p) in cls.src.items():cls.a.confirm(cls.a.upload(role,p))
        cls.mp=cls.folder/'Monitoring.xlsx';cls.a.confirm(cls.a.upload('Monitoring',cls.mp,MAPPING))
    @classmethod
    def tearDownClass(cls):cls.server.close();cls.tmp.cleanup()
    def ci(self,name,kind):
        return next(c for c in self.r.get('search',q=name,kind=kind)['items'] if c['name']==name)
    def path(self,a,b,**kw):return self.r.get('path',a=a['id'],b=b['id'],**kw)
    def test_01_auth_role_csrf(self):
        public=Client(self.server.port)
        for path in ('/api/search','/api/status','/api/record','/api/admin/history'):self.assertEqual(public.call(path)[0],401)
        self.assertTrue(self.r.get('status')['readOnly']);self.assertFalse(self.a.get('status')['readOnly'])
        for p in ['history','preview','inspect','accounts','restore','confirm','review']:
            self.assertEqual(self.r.call('/api/admin/'+p,{})[0],403)
        self.assertEqual(self.r.call('/manage')[0],403);self.assertEqual(self.r.call('/api/import',{})[0],403)
        self.assertEqual(self.r.call('/api/ci',{},method='DELETE')[0],405)
        for h in [{'Origin':'http://wrong'},{'X-CSRF':'invalid'},{'X-Noc-Request':''}]:
            self.assertEqual(self.a.call('/api/admin/confirm',{'id':'X'},headers=h)[0],403)
        self.assertEqual(self.a.call('/api/status',headers={'Host':'other'})[0],403)
        self.assertEqual(self.a.call('/private-data/control.sqlite')[0],404)
    def test_02_sessions(self):
        c=Client(self.server.port)
        self.assertEqual(c.call('/api/login',{'username':'test-agent','password':'invalid'})[0],401)
        c.signin('test-agent',self.server.rp);old=c.cookie;c.ok('/api/logout',{});c.cookie=old
        self.assertEqual(c.call('/api/search')[0],401)
        c.signin('test-agent',self.server.rp)
        with security.control(self.server.data) as db:db.execute('UPDATE session SET expires=0 WHERE token=?',(security.token_hash(c.cookie.split('=',1)[1]),))
        self.assertEqual(c.call('/api/status')[0],401)
        for _ in range(10):self.assertEqual(c.call('/api/login',{'username':'unknown-rate','password':'invalid'})[0],401)
        self.assertEqual(c.call('/api/login',{'username':'unknown-rate','password':'invalid'})[0],429)
    def test_03_comments_search_ownership(self):
        primary=self.ci('test-api-01','VM')
        self.assertEqual([c['body'] for c in primary['comments']],[COMMENT,COMMENT])
        self.assertTrue(all(r['filename']=='Inventory.xlsx' for r in primary['comments']))
        self.assertEqual(self.r.get('ci',id=primary['id'])['ci']['comments'],primary['comments'])
        self.assertTrue(self.ci('iaas-demo','VM')['comments'])
        self.assertFalse(self.ci('test-0.example','Website')['comments'])
        self.assertTrue(self.ci('test-0.example','Website')['backendOwners'])
        self.assertEqual(self.r.get('search',q='migration',comments='1')['total'],1)
        for term in ('VM-TEST-API-01','192.0.2.10','test-api-01','Test operations'):
            self.assertGreater(self.r.get('search',q=term,kind='VM')['total'],0)
        self.assertEqual(self.r.get('search',q='CPU note',kind='VM')['total'],1)
        self.assertGreater(self.r.get('search',q='designated-id')['total'],0)
        self.assertEqual(self.r.get('search',q='test-api',owner='Test operations',member='Test contact',kind='VM',limit=1)['total'],1)
        c=self.r.get('search',kind='VM',limit=1,offset=2);self.assertEqual(len(c['items']),1);self.assertGreater(c['total'],2)
    def test_04_lifecycle(self):
        for kind in ('VM','Retired VM'):
            self.assertTrue(self.ci('test-app-02',kind)['conflict']);self.assertFalse(self.ci('test-app-03',kind)['conflict'])
        self.assertEqual(self.r.get('search',lifecycle='Conflict')['total'],2)
        self.assertEqual(self.ci('test-app-02','Retired VM')['lifecycle'],'Decommissioned')
    def test_05_labels(self):
        c=self.r.get('cables',label='MISSING LABEL');self.assertEqual(c['total'],1)
        row=c['items'][0];self.assertEqual(row['fields']['Label ID'],'designated-id')
        self.assertEqual(self.r.get('cables',q='missing label')['total'],1)
        self.assertEqual(label_status({'Label Existed':'Yes'},'Label exists but is wrong/outdated','Documented cable'),LABELS[2])
        self.assertEqual(label_status({},'','Documented cable'),LABELS[3])
        self.assertEqual(label_status({'Label Existed':'Yes'},'','Documented cable'),LABELS[0])
        self.assertEqual(label_status({},'','Spare / unused'),LABELS[4])
        self.assertEqual(label_status({'Label Existed':'No','Label Applied':'Pending'},'Label exists but is wrong/outdated','Documented cable'),LABELS[3])
    def test_06_monitoring(self):
        self.assertEqual(self.r.get('exceptions')['total'],5)
        self.assertEqual(self.r.get('exceptions',state='Unmatched')['total'],1)
        self.assertEqual(self.r.get('exceptions',state='Ambiguous')['items'][0]['ci'],None)
        primary=self.ci('test-api-01','VM')
        self.assertEqual(len(primary['exceptions']),2)
        self.assertEqual(self.r.get('exceptions',q='Memory note',expires='2001-01-01')['items'][0]['timing'],'Expired')
        self.assertEqual(self.r.get('exceptions',scope='Alert-specific',tool='Lab',category='CPU')['total'],1)
        x=self.r.get('exceptions',q='Port note')['items'][0];self.assertEqual(x['name'],'rack-test-b / eth2/2')
        self.assertEqual(x['sources'][0]['sheet'],'Operations')
        self.assertEqual(len(self.r.get('exceptions',category='CPU')['items'][0]['sources']),2)
        self.assertEqual(self.r.get('status')['exceptionStats']['Explicit full CI exclusions'],1)
    def test_07_analysis(self):
        a=self.ci('rack-test-a','Cable device');b=self.ci('rack-test-b','Cable device');c=self.ci('rack-test-c','Cable device')
        v=self.ci('test-api-01','VM');w=self.ci('test-0.example','Website')
        cases=[(v,v,'Same CI or validated identity match'),(a,b,'Direct physical connection'),(a,c,'Shared infrastructure'),
             (w,v,'Direct logical dependency'),(w,self.ci('test-cluster','Virtualization cluster'),'Indirect operational dependency'),
             (v,self.ci('Test App','Application'),'General association'),(a,self.ci('rack-test-d','Cable device'),'Ambiguous or unverified relationship'),
             (w,self.ci('test-retired','Retired VM'),'No documented relationship found')]
        for x,y,label in cases:
            with self.subTest(label=label):self.assertEqual(self.path(x,y)['state'],label)
        retired=self.ci('test-app-02','Retired VM');historical=self.path(retired,retired)['nodes'][0]
        self.assertTrue(historical['conflict']);self.assertEqual(historical['lifecycle'],'Decommissioned')
        chassis=self.path(self.ci('rack-test-a','Rack placement'),self.ci('rack-test-a','SD-WAN hardware'))
        self.assertEqual(chassis['state'],'Same CI or validated identity match')
        d=self.path(a,b);self.assertTrue(all(e['evidence']['total'] for e in d['steps']))
        self.assertIn('MISSING LABEL',[c['label'] for e in d['steps'] for c in e['cables']])
        result=self.path(w,v);self.assertTrue(result['nodes'][1]['comments']);self.assertEqual(len(result['nodes'][1]['exceptions']),2)
    def test_08_refresh_rollback_concurrency(self):
        r=self.server
        other=Client(r.port);other.signin('test-agent',r.rp)
        old=self.a.get('status')['snapshot']
        p=self.folder/'replacement.xlsx';ignore(p,True)
        with concurrent.futures.ThreadPoolExecutor(max_workers=6) as pool:
            future=pool.submit(self.a.upload,'Monitoring',p,MAPPING)
            checks=[pool.submit(client.get,'exceptions') for client in [other,self.r]*3]
            proposed=future.result();self.assertEqual(proposed['exceptionChanges'],{'changed':1,'removed':1,'added':0});self.assertTrue(all(f.result()['total']==5 for f in checks))
            apply=pool.submit(self.a.confirm,proposed)
            checks=[pool.submit(other.get,'exceptions') for _ in range(8)]
            apply.result();self.assertTrue(all(f.result()['total'] in (4,5) for f in checks))
        self.assertEqual(self.r.get('exceptions')['total'],4);self.assertEqual(self.r.get('exceptions',q='Changed CPU note')['total'],1)
        self.assertEqual(self.a.call('/api/admin/confirm',{'id':proposed['preview']})[0],409)
        self.assertEqual(self.r.call('/api/search',headers={'X-Snapshot':old})[0],409)
        with security.control(r.data) as ctl:active=repo.active(ctl)
        bad=self.folder/'broken.xlsx';bad.write_bytes(b'Invalid')
        with self.assertRaises(AssertionError):self.a.upload('Inventory',bad)
        self.assertEqual(self.a.get('status')['snapshot'],active)
        self.a.ok('/api/admin/restore',{'id':old});self.assertEqual(self.r.get('exceptions')['total'],5)
        self.assertIn('Recover backup',[e['action'] for e in self.a.get('admin/history')['audit']])
        r.close();r.start();self.assertEqual(self.r.get('exceptions')['total'],5)
    def test_09_stability_and_integrity(self):
        old=self.ci('iaas-demo','VM')['id']
        p=self.folder/'changed.xlsx';w=load_workbook(self.src['Inventory'][1]);s=w['Infrastructure Service'];s.cell(2,next(c.column for c in s[1] if c.value=='Comments'),'Updated comment');w.save(p);w.close()
        self.a.confirm(self.a.upload('Inventory',p))
        self.assertEqual(self.ci('iaas-demo','VM')['id'],old)
        self.assertEqual(self.r.get('exceptions',state='Matched')['total'],3)
        for _ in range(2):
            self.a.confirm(self.a.upload('Connectivity',self.src['Connectivity'][1]))
            self.assertEqual(self.r.get('cables')['total'],8)
        with security.control(self.server.data) as ctl,contextlib.closing(connect(repo.location(self.server.data,repo.active(ctl)))) as db:
            for conn in (ctl,db):
                self.assertEqual(conn.execute('PRAGMA integrity_check').fetchone()[0],'ok');self.assertFalse(conn.execute('PRAGMA foreign_key_check').fetchall())
        issue=self.r.get('issues',kind='Lifecycle conflict')['items'][0]
        self.a.ok('/api/admin/review',{'generation':self.a.get('status')['snapshot'],'kind':issue['kind'],'record':issue['record'],'note':'Validate against source owner.'})
        self.assertEqual(len(self.a.get('admin/history')['reviews']),1)
    def test_10_migration(self):
        source=self.folder/'legacy';build(source,self.src)
        meta=current(source)
        # Construct a legacy schema by removing only V2 additions from this fictional snapshot.
        with contextlib.closing(sqlite3.connect(source/meta['database'])) as db, db:
            for t in ('operational_comment','responsibility','lifecycle_conflict','inventory_status','cable_label','exception_evidence','monitoring_exception'):db.execute('DROP TABLE '+t)
            before=[tuple(db.execute('SELECT COUNT(*) FROM '+t).fetchone()) for t in ('ci','edge','proof','origin','alias')]
        dest=self.folder/'migration';security.initialize(dest);repo.migrate(dest,source,'test')
        with security.control(dest) as ctl,contextlib.closing(connect(repo.location(dest,repo.active(ctl)))) as db:
            self.assertEqual(before,[tuple(db.execute('SELECT COUNT(*) FROM '+t).fetchone()) for t in ('ci','edge','proof','origin','alias')]);repo.integrity(db)
    def test_11_workbook_bounds(self):
        p=self.folder/'unsafe.xlsx'
        with zipfile.ZipFile(p,'w') as z:
            for k in ('[Content_Types].xml','xl/workbook.xml'):z.writestr(k,'<xml/>')
            z.writestr('xl/worksheets/sheet1.xml','<!DOCTYPE example><xml/>')
        with self.assertRaises(AssertionError):self.a.upload('Monitoring',p,MAPPING)

    def test_12_alternative_paths_and_review_filters(self):
        website=self.ci('test-2.example','Website')
        cluster=self.ci('test-cluster','Virtualization cluster')
        result=self.path(website,cluster)
        paths=[result,*result['alternatives']]
        self.assertGreaterEqual(len({p['nodes'][1]['id'] for p in paths if p['state']=='Indirect operational dependency'}),2)
        self.assertEqual(self.r.get('issues',q=next(b['filename'] for b in self.a.get('status')['books'] if b['role']=='Inventory'),kind='Lifecycle conflict')['total'],1)
        issue=self.r.get('issues',kind='Lifecycle conflict')['items'][0]
        self.a.ok('/api/admin/review',{'generation':self.a.get('status')['snapshot'],'kind':issue['kind'],'record':issue['record'],'note':'Compared source rows.'})
        self.assertEqual(self.r.get('issues',kind='Lifecycle conflict',resolution='Reviewed')['total'],1)
        self.assertEqual(self.r.get('issues',kind='Lifecycle conflict',resolution='Open')['total'],0)
        self.assertIn('backup',self.a.ok('/api/admin/backup',{}))
        self.assertEqual(self.r.call('/api/admin/backup',{})[0],403)

    def test_13_change_credentials(self):
        c=Client(self.server.port);c.signin('test-agent',self.server.rp)
        new=secrets.token_urlsafe(26)
        self.a.ok('/api/admin/accounts',{'role':'agent','username':'qa-rotated','password':new,'current':self.server.ap})
        self.assertEqual(c.call('/api/status')[0],401)
        self.assertEqual(c.call('/api/login',{'username':'test-agent','password':self.server.rp})[0],401)
        c.signin('qa-rotated',new)
        with security.control(self.server.data) as ctl:
            self.assertEqual(ctl.execute('SELECT count(*) FROM account').fetchone()[0],2)
            row=ctl.execute("SELECT salt,hash FROM account WHERE role='agent'").fetchone()
            self.assertNotEqual(row['hash'],new.encode());self.assertGreaterEqual(len(row['salt']),16)
        self.a.ok('/api/admin/accounts',{'role':'agent','username':'test-agent','password':self.server.rp,'current':self.server.ap})
        self.r.signin('test-agent',self.server.rp)

    def test_14_bound_host_and_secure_cookie(self):
        # Run a second instance against disposable state on a different real loopback
        # interface. Host header simulates the approved gateway's backend request.
        copy=self.folder/'bound-config.json'
        with socket.socket() as sock:sock.bind(('127.0.0.2',0));port=sock.getsockname()[1]
        cfg=json.loads(self.server.cfg.read_text());cfg.update(bind='127.0.0.2',port=port,origin='https://hub.example.invalid')
        copy.write_text(json.dumps(cfg))
        proc=subprocess.Popen([sys.executable,'-I','-S',str(ROOT/'app.py'),'--config',str(copy),'serve'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        try:
            for _ in range(100):
                try:
                    c=http.client.HTTPConnection('127.0.0.2',port,timeout=2)
                    c.request('GET','/health',headers={'Host':'hub.example.invalid'})
                    res=c.getresponse();self.assertEqual(res.status,200);res.read();c.close();break
                except OSError:time.sleep(.03)
            else:self.fail('Alternate interface never became ready.')
            c=http.client.HTTPConnection('127.0.0.2',port)
            c.request('POST','/api/login',json.dumps({'username':'test-admin','password':self.server.ap}),
                    {'Host':'hub.example.invalid','Origin':cfg['origin'],'Content-Type':'application/json','X-Noc-Request':'1'})
            res=c.getresponse();self.assertEqual(res.status,200)
            cookie=res.getheader('Set-Cookie')
            for field in ('HttpOnly','SameSite=Strict','Secure'):self.assertIn(field,cookie)
            res.read();c.close()
        finally:proc.terminate();proc.wait(timeout=10)

    def test_15_ambiguous_identity_and_literal_search(self):
        dup=self.r.get('search',q='192.0.2.22',kind='VM')
        self.assertEqual(dup['total'],2);self.assertEqual(len({c['id'] for c in dup['items']}),2)
        for c in dup['items']:self.assertTrue(c['reference'])
        self.assertEqual(self.r.get('search',q="literal % and ' characters")['total'],0)
        from cmdb.monitoring import classification
        self.assertEqual(classification({'category':'CPU','scope':'Full CI exclusion'}),'Conflicting scope — validate')
        self.assertEqual(classification({'category':'CPU','scope':''}),'CPU utilization')
        self.assertEqual(timing({'effective':'2099-01-01','expires':''}),'Future')
        self.assertEqual(timing({'effective':'format unknown','expires':''}),'Date requires validation')

    def test_16_printer_metadata_and_repeated_comments(self):
        from cmdb.preflight import validate
        file=self.folder/'print-options.xlsx';shutil.copyfile(self.src['Inventory'][1],file)
        with zipfile.ZipFile(file,'a') as z:z.writestr('xl/printerSettings/printerSettings1.bin',b'opaque print setup')
        validate(file)
        w=load_workbook(self.src['Inventory'][1]);sheet=w['SDD (Shared-Internal)']
        column=next(c.column for c in sheet[1] if c.value=='Comments')
        sheet.cell(3,column).value='Second documented note'
        dest=self.folder/'two-notes.xlsx';w.save(dest);w.close()
        private=self.folder/'comments-case';build(private,{'Inventory':(dest.name,dest)})
        with contextlib.closing(connect(private)) as db:
            profiles=db.execute("SELECT id FROM ci WHERE name='test-api-01' AND kind='VM'").fetchall()
            for (ci,) in profiles:
                self.assertEqual({r[0] for r in db.execute('SELECT body FROM operational_comment WHERE ci=?',(ci,))},{COMMENT,'Second documented note'})

if __name__=='__main__':unittest.main()
