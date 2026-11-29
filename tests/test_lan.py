"""Test the team listener through TLS and publish workbooks from the host."""
import http.client
import json
from pathlib import Path
import secrets
import socket
import ssl
import subprocess
import sys
import tempfile
import time
import unittest

from test_central import fixtures, ROOT
from cmdb import security
from app import config


class TeamDeployment(unittest.TestCase):
    def test_internal_http_requires_matching_private_endpoint(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'server.json'
            settings = dict(bind='192.168.1.10', port=8081, origin='http://192.168.1.10:8081',
                            internal_http=True, data_dir='db', session_hours=8)
            p.write_text(json.dumps(settings))
            self.assertEqual(config(p)[0]['origin'], settings['origin'])
            for changes in [dict(internal_http=False), dict(port=8082), dict(bind='192.168.1.20'),
                            dict(bind='8.8.8.8', origin='http://8.8.8.8:8081')]:
                p.write_text(json.dumps(settings | changes))
                with self.assertRaises(ValueError):
                    config(p)

    def test_deny_unbound_or_mismatched_lan(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / 'server.json'
            for bind, origin in [('0.0.0.0', 'http://192.168.1.10:8081'),
                                 ('192.168.1.10', 'https://192.168.1.10')]:
                p.write_text(json.dumps(dict(bind=bind, port=8081, origin=origin,
                                             internal_http=True, data_dir='db', session_hours=8)))
                with self.assertRaises(ValueError):
                    config(p)

    def test_https_team_and_private_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            work = Path(tmp)
            data = work / 'data'
            cert, key = work / 'server.pem', work / 'server.key'
            subprocess.run(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes',
                            '-subj', '/CN=Hub fixture', '-days', '1', '-addext',
                            'subjectAltName=IP:127.0.0.1', '-keyout', str(key), '-out', str(cert)],
                           check=True, capture_output=True)
            trusted = ssl.create_default_context(cafile=str(cert))
            users = {role: secrets.token_urlsafe(24) for role in ('agent', 'admin')}
            security.initialize(data)
            with security.control(data) as db:
                for role, password in users.items():
                    security.credentials(db, role, role, password, 'fixture')
            with socket.socket() as sock:
                sock.bind(('127.0.0.1', 0))
                port = sock.getsockname()[1]
            origin = f'https://127.0.0.1:{port}'
            cfg = work / 'server.json'
            cfg.write_text(json.dumps(dict(bind='127.0.0.1', port=port, origin=origin,
                                           tls_cert=str(cert), tls_key=str(key),
                                           data_dir=str(data), session_hours=1)))
            cmd = [sys.executable, '-I', '-S', '-B', str(ROOT / 'app.py'), '--config', str(cfg)]

            def call(path, body=None, headers=None, context=trusted):
                conn = http.client.HTTPSConnection('127.0.0.1', port, context=context, timeout=3)
                try:
                    conn.request('POST' if body is not None else 'GET', path,
                                 json.dumps(body) if body is not None else None,
                                 {'Origin': origin, 'X-Noc-Request': '1',
                                  'Content-Type': 'application/json', **(headers or {})})
                    response = conn.getresponse()
                    return response.status, json.loads(response.read()), response.getheader('Set-Cookie')
                finally:
                    conn.close()

            def cli(*args):
                return subprocess.run([*cmd, *args], capture_output=True, text=True, timeout=60)

            proc = subprocess.Popen([*cmd, 'serve'], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                for _ in range(150):
                    if proc.poll() is not None:
                        self.fail('HTTPS listener exited')
                    try:
                        if call('/health')[0] == 200:
                            break
                    except ConnectionRefusedError:
                        time.sleep(.04)
                else:
                    self.fail('HTTPS listener timed out')
                with self.assertRaises(ssl.SSLCertVerificationError):
                    call('/health', context=ssl.create_default_context())
                self.assertEqual(call('/api/status')[0], 401)
                for role, pwd in users.items():
                    status, _, cookie = call('/api/login', {'username': role, 'password': pwd})
                    self.assertEqual(status, 200)
                    self.assertIn('; Secure', cookie)
                    headers = {'Cookie': cookie.split(';')[0]}
                    status, session, _ = call('/api/session', headers=headers)
                    self.assertEqual(status, 200)
                    self.assertTrue(session['readOnly'])
                    headers['X-CSRF'] = session['token']
                    for route in ('preview', 'confirm', 'restore', 'accounts', 'backup', 'review'):
                        self.assertEqual(call('/api/admin/' + route, {}, headers)[0], 404)
                    self.assertEqual(call('/api/admin/history', headers=headers)[0], 404)
                book = fixtures(work)['Inventory'][1]
                preview = cli('preview-source', 'Inventory', str(book))
                self.assertEqual(preview.returncode, 0, preview.stderr)
                self.assertFalse(call('/api/status', headers=headers)[1]['ready'])
                publish = cli('publish-source', json.loads(preview.stdout)['preview'])
                self.assertEqual(publish.returncode, 0, publish.stderr)
                self.assertGreater(call('/api/search?q=test-api-01', headers=headers)[1]['total'], 0)
                bad = work / 'broken.xlsx'
                bad.write_bytes(b'invalid workbook')
                self.assertNotEqual(cli('preview-source', 'Inventory', str(bad)).returncode, 0)
                self.assertEqual(call('/api/session', headers=headers)[1]['snapshot'],
                                 json.loads(publish.stdout)['active'])
            finally:
                proc.terminate()
                proc.wait(timeout=12)
