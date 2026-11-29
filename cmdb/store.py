"""Immutable snapshots with a single atomically replaced pointer, also on Windows."""
import contextlib
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import tempfile
import uuid

from .reader import read_book, packed
from .model import Builder, CONFIG
from .physical import build_physical

IMPORT_REVISION = 20

def digest(path):
    h=hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda:stream.read(1024*1024),b''):
            h.update(block)
    return h.hexdigest()

@contextlib.contextmanager
def writer_lock(root):
    f=(root/'import.lock').open('a+b')
    try:
        if os.name=='nt':
            import msvcrt
            if not f.tell():
                f.write(b'0')
                f.flush()
            f.seek(0)
            msvcrt.locking(f.fileno(),msvcrt.LK_NBLCK,1)
        else:
            import fcntl
            fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)
    except OSError as ex:
        f.close()
        raise ValueError('Another import is running. Retry after it finishes.') from ex
    try:
        yield
    finally:
        f.close()

def current(root):
    pointer=root/'current.json'
    return json.loads(pointer.read_text('utf-8')) if pointer.exists() else {}

def connect(root):
    item=current(root)
    if not item:
        raise ValueError('Import the two source workbooks first.')
    db=sqlite3.connect((root/item['database']).resolve().as_uri()+'?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    return db

def build(root,inputs):
    root=Path(root)
    root.mkdir(parents=True,exist_ok=True)
    with writer_lock(root):
        old=current(root)
        with contextlib.ExitStack() as cleanup:
            if os.name == 'nt':
                # Renamed files retain their ACL. Inherit the restricted data
                # directory ACL so Local Service can read the operator's snapshot.
                stage = root / ('.build-' + uuid.uuid4().hex)
                stage.mkdir()
                cleanup.callback(shutil.rmtree, stage)
            else:
                stage = Path(cleanup.enter_context(tempfile.TemporaryDirectory(dir=root)))
            books={}
            staged={}
            for role in ('Inventory','Connectivity','Monitoring'):
                if role in inputs:
                    filename,path=inputs[role]
                    filename=Path(filename.replace('\\','/')).name
                    if not filename.lower().endswith('.xlsx'):
                        raise ValueError('Select an .xlsx workbook.')
                    staged[role]=stage/(role+'.xlsx')
                    shutil.copyfile(path,staged[role])
                    h=digest(staged[role])
                    books[role]={'filename':filename,'digest':h,'archive':f'sources/{h}.xlsx'}
                elif role in old.get('books',{}):
                    books[role]=old['books'][role]
                    staged[role]=root/books[role]['archive']
                    if digest(staged[role])!=books[role]['digest']:
                        raise ValueError('Archived workbook hash differs from the current manifest.')
                else:
                    continue
            if old.get('import_revision') == IMPORT_REVISION and set(old['books'])==set(books) and all(old['books'][k]['digest']==v['digest'] for k,v in books.items()):
                return dict(old,unchanged=True)
            path=stage/'new.sqlite'
            db=sqlite3.connect(path)
            try:
                db.executescript(Path(__file__).with_name('schema.sql').read_text('utf-8'))
                b=Builder(db)
                for role,meta in books.items():
                    if role=='Monitoring':continue
                    tables,wb=read_book(db,role,staged[role],meta['filename'],meta['digest'])
                    try:
                        if role=='Inventory':
                            for sheet,(header,rows,ws) in tables.items():
                                if not header:
                                    if rows:b.issue('Unmapped worksheet',rows[0],'All original cells retained.')
                                    continue
                                for r in rows:
                                    if r.num<=header:continue
                                    if sheet in CONFIG:b.inventory(r)
                                    else:b.logical(r)
                            if not b.profiles:
                                raise ValueError('Inventory contains no mappable active systems.')
                            b.resolve()
                        else:
                            count=build_physical(b,tables)
                            if not count:
                                raise ValueError('Cable master contains no rows.')
                            for sheet,(header,rows,ws) in tables.items():
                                if not header and 'rack layout' not in sheet.lower() and rows:
                                    b.issue('Unmapped worksheet',rows[0],'All original cells retained.')
                    finally:
                        wb.close()
                db.execute("""INSERT INTO lookup SELECT c.id,lower(c.name||char(10)||c.owner||char(10)||c.entity||char(10)||c.caption||char(10)||c.kind)||char(10)||coalesce((SELECT group_concat(value,char(10)) FROM alias WHERE ci=c.id),'') FROM ci c""")
                from .enrich import prepare,finish_lookup
                prepare(db)
                if 'Monitoring' in books:
                    from .monitoring import ingest
                    mapping=json.loads((root/'mapping.json').read_text('utf-8'))
                    ingest(db,staged['Monitoring'],books['Monitoring'],mapping)
                finish_lookup(db)
                created=dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')
                db.execute('INSERT INTO meta VALUES(?,?)',('created',created))
                db.commit()
                if db.execute('PRAGMA foreign_key_check').fetchone() or db.execute('PRAGMA quick_check').fetchone()[0]!='ok':
                    raise ValueError('Snapshot integrity check failed.')
            finally:
                db.close()
            (root/'sources').mkdir(exist_ok=True)
            for role,meta in books.items():
                dest=root/meta['archive']
                if not dest.exists() or digest(dest)!=meta['digest']:
                    os.replace(staged[role],dest)
            snapshot='snapshot-'+uuid.uuid4().hex+'.sqlite'
            os.replace(path,root/snapshot)
            item={'database':snapshot,'created':created,'books':books,'import_revision':IMPORT_REVISION}
            pointer=stage/'current.json'
            pointer.write_text(packed(item),'utf-8')
            os.replace(pointer,root/'current.json')
            return dict(item,unchanged=False)
