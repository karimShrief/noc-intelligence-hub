"""Exercise the wildcard listener with distinct client/server processes on a loopback-only test host."""
import contextlib
import http.client
import json
from pathlib import Path
import secrets
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from test_central import fixtures,Client,ROOT
from cmdb import security
from app import config

class LanDeployment(unittest.TestCase):
    def test_internal_origin_constraints(self):
        with tempfile.TemporaryDirectory() as tmp:
            p=Path(tmp)/'server.json'
            cfg=dict(bind='0.0.0.0',port=8081,origin='http://192.168.100.10:8081',data_dir='db',session_hours=8,internal_http=True)
            p.write_text(json.dumps(cfg));self.assertEqual(config(p)[0]['bind'],'0.0.0.0')
            for changed in [dict(internal_http=False),dict(origin='http://203.0.113.1:8081'),dict(origin='http://192.168.100.10:8080'),dict(origin='http://0.0.0.0:8081')]:
                p.write_text(json.dumps(cfg|changed))
                with self.assertRaises(ValueError):config(p)

    def test_shared_listener_persistence(self):
        with tempfile.TemporaryDirectory() as tmp:
            work=Path(tmp);data=work/'central';security.initialize(data)
            with security.control(data) as db:
                users={role:secrets.token_urlsafe(24) for role in ('admin','agent')}
                for role,pwd in users.items():security.credentials(db,role,role,pwd,'fixture')
            with socket.socket() as s:s.bind(('127.0.0.1',0));port=s.getsockname()[1]
            settings=work/'server.json';host=f'192.168.100.10:{port}';origin='http://'+host
            settings.write_text(json.dumps(dict(bind='0.0.0.0',origin=origin,port=port,internal_http=True,data_dir=str(data),session_hours=8)))
            xlsx=fixtures(work)['Inventory'][1];before=None
            for attempt in range(2):
                proc=subprocess.Popen([sys.executable,'-I','-S','-B',str(ROOT/'app.py'),'--config',str(settings),'serve'],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
                try:
                    for _ in range(150):
                        if proc.poll() is not None:self.fail('Listener exited unexpectedly')
                        try:
                            conn=http.client.HTTPConnection('127.0.0.2',port,timeout=2)
                            conn.request('GET','/health',headers={'Host':host});resp=conn.getresponse()
                            self.assertEqual(resp.status,200);resp.read();conn.close();break
                        except OSError:time.sleep(.04)
                    else:self.fail('Wildcard listener did not become reachable on the second loopback address')
                    class LanClient(Client):
                        def call(self,path,obj=None,**kw):
                            kw['headers']={'Host':host,'Origin':origin,**kw.get('headers',{})}
                            return super().call(path,obj,**kw)
                    admin,agent=LanClient(port),LanClient(port)
                    self.assertEqual(agent.call('/api/status')[0],401)
                    for role,c in [('admin',admin),('agent',agent)]:c.signin(role,users[role])
                    if not attempt:admin.confirm(admin.upload('Inventory',xlsx))
                    self.assertEqual(agent.call('/api/admin/history')[0],403)
                    self.assertEqual(agent.call('/api/status',headers={'Host':'wrong.example'})[0],403)
                    self.assertEqual(admin.call('/api/admin/confirm',{},headers={'Origin':'http://untrusted.invalid'})[0],403)
                    snap=agent.get('status')['snapshot'];self.assertTrue(snap)
                    count=agent.get('search',q='test-api-01')['total'];self.assertGreater(count,0)
                    self.assertEqual(admin.get('status')['snapshot'],snap)
                    if attempt:self.assertEqual((snap,count),before)
                    before=(snap,count)
                finally:proc.terminate();proc.wait(timeout=12)
