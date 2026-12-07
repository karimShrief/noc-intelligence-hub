"""Central ASGI application, served by the bundled Uvicorn HTTP/1.1 server."""
import asyncio
import contextlib
from http.cookies import SimpleCookie
import json
import logging
from pathlib import Path
from datetime import datetime,timezone,timedelta
UAE=timezone(timedelta(hours=4))
import secrets
import sqlite3
import tempfile
from urllib.parse import parse_qsl,urlsplit,unquote
from xml.etree.ElementTree import ParseError
import zipfile

from . import queries,monitoring,repository as repo
from .analyzer import analyze
from .enrich import LABELS
from .preflight import validate
from .reader import packed
from .security import Denied,control,audit,credentials,login,user,token_hash
from .store import current,connect

WEB=Path(__file__).resolve().parents[1]/'web'
ASSETS={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','text/javascript; charset=utf-8'),'/app.css':('app.css','text/css; charset=utf-8'),'/icon.svg':('icon.svg','image/svg+xml')}
READ={'search':queries.search,'ci':queries.detail,'origins':queries.origins,'neighbors':queries.neighbors,'evidence':queries.evidence,'cables':queries.cables,'issues':queries.issues,'record':queries.record,'path':analyze,'rows':queries.source_rows,'exceptions':monitoring.exceptions}
LOG=logging.getLogger('noc')

def statistics(db):
    queries.register_comment_filter(db)
    result=queries.stats(db)
    metrics={name:db.execute(sql).fetchone()[0] for name,sql in {
        'Active inventory records':"SELECT count(*) FROM inventory_status WHERE state='Active inventory'",
        'Decommissioned records':"SELECT count(*) FROM inventory_status WHERE state='Decommissioned'",
        'Internal / shared':"SELECT count(*) FROM ci WHERE scope='Internal / shared'",
        'External entity':"SELECT count(*) FROM ci WHERE scope='External entity'",
        'CIs with comments':'SELECT count(DISTINCT ci) FROM operational_comment WHERE meaningful_comment(body)',
        'Websites':"SELECT count(*) FROM ci WHERE kind='Website'",
        'Missing physical labels':"SELECT count(*) FROM cable_label WHERE status='MISSING LABEL'",
        'Lifecycle conflict pairs':'SELECT count(*) FROM lifecycle_conflict',
        'Withheld cable observations':"SELECT count(*) FROM cable WHERE decision LIKE 'Withheld%'",
        'CIs with exceptions':'SELECT count(DISTINCT ci) FROM monitoring_exception'}.items()}
    exceptions=queries.rows(db,'SELECT * FROM monitoring_exception')
    result['exceptionStats']={'Documented exceptions':len(exceptions),'Affected CIs':metrics['CIs with exceptions'],
                'Unmatched':sum(e['state']=='Unmatched' for e in exceptions),'Ambiguous':sum(e['state']=='Ambiguous' for e in exceptions),
                'Expired':sum(monitoring.timing(e)=='Expired' for e in exceptions),
                'Explicit full CI exclusions':sum(monitoring.classification(e)=='Full CI exclusion' for e in exceptions),
                'Explicit alert-specific':sum(monitoring.classification(e) in ('Alert-specific','Availability','CPU utilization','Memory utilization','Storage or disk','Website-specific') for e in exceptions),
                'Interface-specific':sum(bool(e['interface']) for e in exceptions)}
    result['filters']={k:sorted(set(e[k] for e in exceptions if e[k])) for k in ('scope','category','tool')}
    result.update(metrics=metrics,labels=LABELS)
    return result

class Platform:
    def __init__(self,root,origin,session_hours,*,operator=False):
        self.operator = operator
        self.cookie = 'noc_operator' if operator else 'noc_session'
        self.root=root
        self.origin=origin.rstrip('/')
        self.host=urlsplit(self.origin).netloc.lower()
        self.secure=self.origin.startswith('https://')
        self.ttl=int(session_hours*3600)
        self.cache=None
        self.upload=asyncio.Semaphore(1)

    def authorize(self,method,path,h):
        if h.get('host','').lower()!=self.host:raise Denied(403,'Unrecognized application address.')
        if method not in ('GET','POST'):raise Denied(405,'Method unavailable.')
        if method=='POST' and (h.get('origin')!=self.origin or h.get('x-noc-request')!='1'):
            raise Denied(403,'Use the application at its configured internal URL.')
        if method=='GET' and (path in ASSETS or path=='/health'):return {},''
        if method=='POST' and path=='/api/login':return {},''
        if not self.operator and (path.startswith('/api/admin') or path in ('/manage', '/admin', '/api/import')):
            raise Denied(404, 'Unknown page.')
        cookie=SimpleCookie();cookie.load(h.get('cookie',''))
        t=cookie[self.cookie].value if self.cookie in cookie else ''
        if not t.startswith(self.cookie + '.'): t=''
        with control(self.root) as db:who=user(db,t)
        if (path.startswith('/api/admin') or path in ('/manage','/admin','/api/import')) and who['role']!='admin':
            raise Denied(403,'Administrator access required.')
        if method=='POST' and not secrets.compare_digest(who['csrf'],h.get('x-csrf','')):
            raise Denied(403,'Session verification failed.')
        return who,t

    def dispatch(self,method,path,q,h,body,peer):
        who,t=self.authorize(method,path,h)
        if method=='GET' and path in ASSETS:
            name,mime=ASSETS[path]
            return (WEB/name).read_bytes(),mime,[]
        if path=='/health' and method=='GET':
            with control(self.root) as db:
                g=repo.active(db)
                if g:
                    with contextlib.closing(connect(repo.location(self.root,g))) as snap:snap.execute('SELECT 1 FROM meta LIMIT 1').fetchone()
            return {'status':'ok'}
        def data():
            if h.get('content-type','').split(';')[0]!='application/json':raise Denied(415,'Use a JSON request.')
            obj=json.loads(body or b'{}')
            if not isinstance(obj,dict):raise ValueError('Expected a JSON object.')
            return obj
        suffix='; Path=/; HttpOnly; SameSite=Strict'+('; Secure' if self.secure else '')
        if method=='POST':
            if path=='/api/login':
                d=data();token=login(self.root,d.get('username'),d.get('password'),peer,self.ttl,self.cookie)
                return b'{}','application/json',[('set-cookie',self.cookie+'='+token+suffix)]
            if path=='/api/logout':
                with control(self.root) as db:
                    db.execute('DELETE FROM session WHERE token=?',(token_hash(t),))
                    if who['role']=='admin':audit(db,who['username'],'Sign out')
                return b'{}','application/json',[('set-cookie',self.cookie+'=; Max-Age=0'+suffix)]
            if path.startswith('/api/admin/'):
                action=path.split('/')[-1]
                try:return self.admin(action,q,h,body,who,data)
                except Exception:
                    with control(self.root) as db:
                        audit(db,who['username'],'Failed '+action,q.get('source',''))
                        if action=='preview' and q.get('source') in ('Inventory','Connectivity','Monitoring'):
                            db.execute('INSERT INTO source_event(role,filename,status,at,actor,detail) VALUES(?,?,?,?,?,?)',(q['source'],unquote(h.get('x-filename',''))[:200],'Failed validation',repo.now(),who['username'],'Published data retained'))
                    raise
            raise Denied(404,'Unknown action.')
        if path=='/api/admin/history':
            with control(self.root) as db:
                return {'sourceHistory':queries.rows(db,'SELECT * FROM source_event ORDER BY id DESC LIMIT 100'),'imports':queries.rows(db,'SELECT * FROM generation ORDER BY rowid DESC LIMIT 100'),
                        'audit':queries.rows(db,'SELECT * FROM audit ORDER BY id DESC LIMIT 150'),
                        'accounts':queries.rows(db,'SELECT username,role FROM account ORDER BY role'),
                        'reviews':queries.rows(db,'SELECT * FROM review WHERE generation=? ORDER BY rowid DESC',(repo.active(db),))}
        with control(self.root) as db:g=repo.active(db)
        base={'readOnly':not self.operator or who['role']!='admin','user':who['username'],'role':who['role'],'expires':who['expires'],'token':who['csrf'],'snapshot':g,'ready':bool(g)}
        if path=='/api/session':return base
        if path=='/api/status':
            if not g:return base
            if not self.cache or self.cache[0]!=g or self.cache[2]!=datetime.now(UAE).date():
                dest=repo.location(self.root,g)
                with contextlib.closing(connect(dest)) as db:stats=statistics(db)
                books=current(dest)['books']
                for b in stats['books']:
                    r=b['role']
                    b['updated']=books[r].get('updated',stats['created'])
                    with contextlib.closing(connect(dest)) as db:
                        b['counts']={k:db.execute(sql,(r,)).fetchone()[0] for k,sql in {
                            'Rows':'SELECT count(*) FROM record r JOIN sheet s ON s.id=r.sheet WHERE s.role=? AND r.excel_row>s.header',
                            'CIs':'SELECT count(DISTINCT o.ci) FROM origin o JOIN record r ON o.record=r.id JOIN sheet s ON s.id=r.sheet WHERE s.role=?',
                            'Relationships':'SELECT count(DISTINCT p.edge) FROM proof p JOIN record r ON p.record=r.id JOIN sheet s ON s.id=r.sheet WHERE s.role=?',
                            'Issues':'SELECT count(*) FROM issue i JOIN record r ON i.record=r.id JOIN sheet s ON s.id=r.sheet WHERE s.role=?'}.items()}
                entry=(g,stats,datetime.now(UAE).date());self.cache=entry
            else:entry=self.cache
            return {**entry[1],**base}
        action=path.removeprefix('/api/')
        if not path.startswith('/api/') or action not in READ:raise Denied(404,'Unknown page.')
        if not g:raise Denied(409,'No source has been imported.')
        if h.get('x-snapshot') and h['x-snapshot']!=g:raise Denied(409,'Inventory changed. Reload this page to use the current data.')
        with contextlib.closing(connect(repo.location(self.root,g))) as db:
            if action=='issues':
                with control(self.root) as ctl:q['_reviews']=queries.rows(ctl,'SELECT record,kind,note,actor FROM review WHERE generation=?',(g,))
            return READ[action](db,q)

    def admin(self,action,q,h,body,who,data):
        name=who['username']
        if action in ('inspect','preview'):
            if h.get('content-type','').split(';')[0]!='application/octet-stream':raise Denied(415,'Select an Excel workbook.')
            original=unquote(h.get('x-filename',''))
            if original!=Path(original.replace('\\','/')).name or not original.lower().endswith('.xlsx'):raise ValueError('Invalid workbook name.')
            with tempfile.TemporaryDirectory(dir=self.root) as d:
                file=Path(d)/'source.xlsx';file.write_bytes(body)
                if action=='inspect':
                    validate(file)
                    with control(self.root) as db:audit(db,name,'Inspect workbook headers',original)
                    return {'sheets':monitoring.inspect(file),'fields':monitoring.FIELDS}
                return repo.preview(self.root,q['source'],original,file,json.loads(unquote(h['x-mapping'])) if h.get('x-mapping') else None,name)
        obj=data()
        if action=='backup':
            with repo.writer_lock(self.root),control(self.root) as db:
                g=repo.active(db)
                if not g:raise ValueError('Publish a source first.')
                repo.backup(self.root,g)
                audit(db,name,'Create database backup',g)
            return {'backup':g}
        if action in ('confirm','restore'):return repo.apply(self.root,obj['id'],name,action=='restore')
        if action=='accounts':
            with control(self.root) as db:
                row=db.execute('SELECT salt,hash FROM account WHERE username=?',(name,)).fetchone()
                from .security import password
                if not secrets.compare_digest(password(obj['current'],row['salt']),row['hash']):raise Denied(403,'Check the current administrator password.')
                credentials(db,obj['role'],obj['username'],obj['password'],name)
            return {'updated':True}
        if action=='review':
            note=obj['note'].strip()
            if not 1<=len(note)<=2000:raise ValueError('Enter a review note (maximum 2000 characters).')
            with control(self.root) as db:
                db.execute('BEGIN IMMEDIATE');g=repo.active(db)
                if obj['generation']!=g or not g:raise Denied(409,'Refresh the data quality entry.')
                with contextlib.closing(connect(repo.location(self.root,g))) as snap:
                    if not snap.execute('SELECT 1 FROM issue WHERE record=? AND kind=?',(obj['record'],obj['kind'])).fetchone():raise ValueError('Unknown issue.')
                db.execute('INSERT OR REPLACE INTO review VALUES(?,?,?,?,?)',(g,obj['record'],obj['kind'],note,name))
                audit(db,name,'Review source issue',packed([g,obj['record'],obj['kind'],note]))
            return {'reviewed':True}
        raise Denied(404,'Unknown administrative action.')

    async def __call__(self,scope,receive,send):
        method,path=scope['method'],scope['path']
        h={k.decode('latin1'):v.decode('latin1') for k,v in scope['headers']}
        status=200;extra=[];mime='application/json; charset=utf-8'
        upload=path in ('/api/admin/preview','/api/admin/inspect') and method=='POST'
        acquired=False
        try:
            await asyncio.to_thread(self.authorize,method,path,h)
            if upload:
                if self.upload.locked():raise Denied(429,'An import is in progress.')
                await self.upload.acquire();acquired=True
            limit=24*1024**2 if upload else 16000
            if int(h.get('content-length',0))>limit:raise Denied(413,'Request size exceeds the limit.')
            body=bytearray()
            if method=='POST':
                while True:
                    ev=await asyncio.wait_for(receive(),25)
                    if ev['type']=='http.disconnect':return
                    if len(body)+len(ev['body'])>limit:raise Denied(413,'Request size exceeds the limit.')
                    body.extend(ev['body'])
                    if not ev.get('more_body'):break
            q=dict(parse_qsl(scope['query_string'].decode(),max_num_fields=32))
            payload=await asyncio.to_thread(self.dispatch,method,path,q,h,bytes(body),(scope.get('client') or ['local'])[0])
            if isinstance(payload,tuple):payload,mime,extra=payload
        except Denied as e:status=e.status;payload={'error':str(e)}
        except (ValueError,KeyError,TypeError,IndexError,zipfile.BadZipFile,ParseError,sqlite3.IntegrityError,TimeoutError) as e:
            status=400;payload={'error':str(e)[:350] or 'Invalid request.'}
        except LookupError as e:status=404;payload={'error':str(e)}
        except Exception:
            LOG.exception('Request failure on %s',path if path.startswith('/api/') else 'page')
            status=500;payload={'error':'Request could not be completed. Consult the server log.'}
        finally:
            if acquired:self.upload.release()
        raw=payload if isinstance(payload,bytes) else packed(payload).encode()
        headers=[('content-type',mime),('content-length',str(len(raw))),('cache-control','no-store'),
          ('x-content-type-options','nosniff'),('referrer-policy','no-referrer'),('x-frame-options','DENY'),
          ('content-security-policy',"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"),*extra]
        await send({'type':'http.response.start','status':status,'headers':[(k.encode(),v.encode()) for k,v in headers]})
        await send({'type':'http.response.body','body':raw})
