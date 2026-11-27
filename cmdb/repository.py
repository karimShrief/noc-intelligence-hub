"""Stage immutable generations; one SQLite transaction publishes data and audit together."""
import collections
import contextlib
import datetime as dt
import json
import os
from pathlib import Path
import shutil
import sqlite3
import time
import uuid
from .reader import packed,norm
from .preflight import validate
from .security import control,audit,Denied
from .store import build,current,connect,digest,writer_lock
from .enrich import prepare,finish_lookup

def now():return dt.datetime.now(dt.timezone.utc).isoformat(timespec='seconds')

def active(db):
    row=db.execute("SELECT value FROM settings WHERE key='active'").fetchone()
    return row[0] if row else ''

def version(db):
    row=db.execute("SELECT value FROM settings WHERE key='revision'").fetchone()
    return row[0] if row else ''

def location(root,g):
    if len(g)!=32 or not all(c in '0123456789abcdef' for c in g):raise ValueError('Invalid snapshot reference.')
    return root/'generations'/g

def link(src,dst):
    dst.parent.mkdir(parents=True,exist_ok=True)
    try:os.link(src,dst)
    except OSError:shutil.copy2(src,dst)

def copy_sources(source,dest,manifest,independent=False):
    for m in manifest['books'].values():
        path=source/m['archive']
        if path.resolve().parent!=(source/'sources').resolve() or digest(path)!=m['digest']:
            raise ValueError('Source archive failed validation.')
        if independent:
            (dest/'sources').mkdir(exist_ok=True)
            shutil.copy2(path,dest/m['archive'])
        else:link(path,dest/m['archive'])
    if (source/'mapping.json').exists():shutil.copy2(source/'mapping.json',dest/'mapping.json')

def integrity(db):
    if db.execute('PRAGMA integrity_check').fetchone()[0]!='ok' or db.execute('PRAGMA foreign_key_check').fetchone():
        raise ValueError('Snapshot integrity or foreign-key validation failed.')

def previous_ids(db,old):
    """Reuse an older ID only for unique same-sheet class, name and primary IP or serial."""
    def keys(conn):
        out=collections.defaultdict(set)
        for ci,kind,name,sheet,role,val in conn.execute("""SELECT DISTINCT c.id,c.kind,c.name,s.title,a.role,a.value
              FROM ci c JOIN alias a ON c.id=a.ci JOIN origin o ON c.id=o.ci JOIN record r ON r.id=o.record JOIN sheet s ON s.id=r.sheet
              WHERE s.role='Inventory' AND a.role IN ('Primary IP','service tag','serial no')"""):
            out[(kind,norm(name),sheet,role,val)].add(ci)
        return out
    orig,new=keys(old),keys(db)
    candidates=collections.defaultdict(set)
    for k in orig.keys() & new.keys():
        if len(orig[k])==len(new[k])==1:candidates[next(iter(new[k]))].update(orig[k])
    targets=collections.Counter(v for vs in candidates.values() for v in vs)
    mapping=[(x,next(iter(vs))) for x,vs in candidates.items() if len(vs)==1 and targets[next(iter(vs))]==1 and x not in vs]
    refs=[(table,col[3]) for table, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")
          for col in db.execute('PRAGMA foreign_key_list('+table+')') if col[2]=='ci']
    db.execute('PRAGMA defer_foreign_keys=ON')
    for new_id,old_id in mapping:
        if db.execute('SELECT 1 FROM ci WHERE id=?',(old_id,)).fetchone():continue
        db.execute('UPDATE ci SET id=? WHERE id=?',(old_id,new_id))
        for t,c in refs:db.execute(f'UPDATE "{t}" SET "{c}"=? WHERE "{c}"=?',(old_id,new_id))

def rowmap(db):
    result={}
    if db:
        for role,sheet,row,raw,fields,fmt in db.execute('SELECT s.role,s.title,r.excel_row,r.raw,r.fields,r.formatting FROM record r JOIN sheet s ON r.sheet=s.id WHERE r.excel_row>s.header'):
            result[(role,sheet,row)]=(raw,fields,fmt)
    return result

def exception_delta(before,after):
    def keys(db):
        data={}
        if db:
            for r in db.execute("""SELECT DISTINCT m.id,s.title,m.identity,m.category,m.scope,m.tool,m.interface,m.component
                 FROM monitoring_exception m JOIN exception_evidence e ON e.exception=m.id JOIN record r ON r.id=e.record JOIN sheet s ON s.id=r.sheet"""):
                data[r[0]]=tuple(norm(v) for v in r[1:])
        return data
    a,b=keys(before),keys(after)
    removed=a.keys()-b.keys();added=b.keys()-a.keys()
    old_counts=collections.Counter(a.values());new_counts=collections.Counter(b.values())
    old_keys={a[i] for i in removed};new_keys={b[i] for i in added}
    changed=sum(old_counts[k]==new_counts[k]==1 for k in old_keys&new_keys)
    return {'added':len(added)-changed,'changed':changed,'removed':len(removed)-changed}

def counts(db):
    return {k:db.execute('SELECT count(*) FROM '+k).fetchone()[0] for k in ('ci','edge','cable','issue','monitoring_exception')}

def preview(root,role,name,file,mapping,actor):
    if role not in ('Inventory','Connectivity','Monitoring'):raise ValueError('Select a supported source category.')
    if not name.lower().endswith('.xlsx') or len(name)>200:raise ValueError('Choose an .xlsx workbook.')
    validate(file)
    with writer_lock(root):
        with control(root) as ctl:g,base=active(ctl),version(ctl)
        token=uuid.uuid4().hex
        dest=location(root,token);dest.mkdir(parents=True)
        try:
            if g:
                old=location(root,g)
                meta=current(old)
                copy_sources(old,dest,meta)
                # Force rebuilding in the private staging folder even for identical uploads.
                (dest/'current.json').write_text(packed(dict(meta,import_revision=-1)),'utf-8')
            if role=='Monitoring':
                if mapping is None and not (dest/'mapping.json').exists():raise ValueError('Select worksheet and map actual headers before preview.')
                if mapping is not None:(dest/'mapping.json').write_text(packed(mapping),'utf-8')
            result=build(dest,{role:(name,file)})
            times={k:(now() if k==role else meta['books'][k].get('updated',meta['created'])) for k in result['books']}
            for k,v in times.items():result['books'][k]['updated']=v
            (dest/'current.json').write_text(packed(result),'utf-8')
            with contextlib.ExitStack() as stack:
                before=stack.enter_context(contextlib.closing(connect(old))) if g else None
                db=stack.enter_context(contextlib.closing(sqlite3.connect(dest/result['database'])))
                db.execute('PRAGMA foreign_keys=ON')
                if before:
                    db.execute("BEGIN IMMEDIATE")
                    previous_ids(db,before)
                db.commit();integrity(db)
                a,b=rowmap(before),rowmap(db)
                summary={'addedRows':len(b.keys()-a.keys()),'removedRows':len(a.keys()-b.keys()),
                         'changedRows':sum(a[k]!=b[k] for k in a.keys()&b.keys()),'after':counts(db),
                         'before':counts(before) if before else {},'source':name}
                summary['exceptionChanges']=exception_delta(before,db)
                summary['sample']={'firstAdded':sorted(b.keys()-a.keys())[:15],'firstRemoved':sorted(a.keys()-b.keys())[:15],
                    'firstChanged':sorted(k for k in a.keys()&b.keys() if a[k]!=b[k])[:15],
                    'issueCategories':dict(db.execute('SELECT kind,count(*) FROM issue GROUP BY kind ORDER BY count(*) DESC'))}
                for table,col in [('monitoring_exception','id'),('ci','id')]:
                    after={r[0] for r in db.execute(f'SELECT {col} FROM {table}')}
                    prior={r[0] for r in before.execute(f'SELECT {col} FROM {table}')} if before else set()
                    summary[table]={'added':len(after-prior),'removed':len(prior-after)}
            with control(root) as ctl:
                ctl.execute('INSERT INTO generation VALUES(?,?,?,?,?,?)',(token,now(),role,base,'preview',packed(summary)))
                ctl.execute('INSERT INTO source_event(role,filename,status,at,actor,detail) VALUES(?,?,?,?,?,?)',(role,name,'Validated preview',now(),actor,token))
                audit(ctl,actor,'Import preview',role+' '+token)
            cleanup(root)
            return {'preview':token,**summary}
        except BaseException:
            shutil.rmtree(dest,ignore_errors=True)
            raise

def backup(root,g):
    dest=root/'backups'/g
    if dest.is_dir():return
    src=location(root,g); info=current(src)
    dest.parent.mkdir(exist_ok=True)
    stage=dest.with_name('.'+uuid.uuid4().hex)
    stage.mkdir()
    try:
        copy_sources(src,stage,info,independent=True)
        with contextlib.closing(connect(src)) as db,contextlib.closing(sqlite3.connect(stage/info['database'])) as out:
            db.backup(out);integrity(out)
        shutil.copyfile(src/'current.json',stage/'current.json')
        os.replace(stage,dest)
    finally:shutil.rmtree(stage,ignore_errors=True)

def carry_reviews(ctl,root,prior,dest):
    reviews=ctl.execute('SELECT record,kind,note,actor FROM review WHERE generation=?',(prior,)).fetchall()
    if not reviews:return
    with contextlib.closing(connect(location(root,prior))) as old,contextlib.closing(connect(location(root,dest))) as new:
        for rid,kind,note,actor in reviews:
            row=old.execute('SELECT s.role,s.title,r.excel_row,r.raw,r.fields,r.formatting FROM record r JOIN sheet s ON s.id=r.sheet WHERE r.id=?',(rid,)).fetchone()
            if not row:continue
            same=new.execute('SELECT r.id FROM record r JOIN sheet s ON s.id=r.sheet WHERE s.role=? AND s.title=? AND r.excel_row=? AND r.raw=? AND r.fields=? AND r.formatting=?',tuple(row)).fetchone()
            if not same:continue
            def reasons(db,r):return sorted(v[0] for v in db.execute('SELECT detail FROM issue WHERE record=? AND kind=?',(r,kind)))
            if reasons(old,rid)==reasons(new,same[0]):
                ctl.execute('INSERT INTO review VALUES(?,?,?,?,?)',(dest,same[0],kind,note,actor))

def apply(root,key,actor,restore=False):
    with writer_lock(root):
        with control(root) as db:
            db.execute('BEGIN IMMEDIATE')
            prior=active(db)
            row=db.execute('SELECT * FROM generation WHERE id=?',(key,)).fetchone()
            if not row:raise ValueError('Unknown selection.')
            if restore:
                if row['status'] not in ('active','backup') or not (root/'backups'/key).is_dir():raise ValueError('Select a retained backup.')
                src=root/'backups'/key
                new=uuid.uuid4().hex
                shutil.copytree(src,location(root,new))
                db.execute('INSERT INTO generation VALUES(?,?,?,?,?,?)',(new,now(),'Recovery',version(db),'preview',row['summary']))
                db.execute('INSERT INTO review SELECT ?,record,kind,note,actor FROM review WHERE generation=?',(new,key))
                key=new
            elif row['status']!='preview' or row['base']!=version(db):
                raise Denied(409,'Data changed since preview. Preview the workbook again.')
            with contextlib.closing(connect(location(root,key))) as snap:integrity(snap)
            if prior:
                if not restore:carry_reviews(db,root,prior,key)
                backup(root,prior)
                db.execute("UPDATE generation SET status='backup' WHERE id=?",(prior,))
            db.execute("UPDATE generation SET status='active' WHERE id=?",(key,))
            db.executemany('INSERT OR REPLACE INTO settings VALUES(?,?)',[('active',key),('revision',uuid.uuid4().hex)])
            if not restore:
                db.execute('INSERT INTO source_event(role,filename,status,at,actor,detail) VALUES(?,?,?,?,?,?)',(row['source'],json.loads(row['summary']).get('source',''),'Published',now(),actor,key))
            audit(db,actor,'Recover backup' if restore else 'Confirm import',key)
        cleanup(root)
    return {'active':key}

def cleanup(root):
    # Keep 5 rollback points, max 3 staged imports; never delete the live generation.
    with control(root) as db:
        for status,limit in [('backup',5),('preview',3)]:
            for key, in db.execute('SELECT id FROM generation WHERE status=? ORDER BY rowid DESC LIMIT -1 OFFSET ?',(status,limit)).fetchall():
                db.execute("UPDATE generation SET status='archived' WHERE id=?",(key,))
                for p in (location(root,key),root/'backups'/key):shutil.rmtree(p,ignore_errors=True)

def restore_original_comments(db,archive):
    # V1 stripped whitespace from every source field. Restore literal comment text
    # from the archived workbook while preserving every existing CI and edge key.
    from openpyxl import load_workbook
    from openpyxl.utils import get_column_letter
    validate(archive)
    wb=load_workbook(archive,read_only=True,data_only=True,keep_links=False)
    try:
        for sid,title,header in db.execute("SELECT id,title,header FROM sheet WHERE title IN ('SDD (Shared-Internal)','Infrastructure Service')"):
            ws=wb[title]
            columns=next(ws.iter_rows(min_row=header,max_row=header,values_only=True))
            index=next((i for i,k in enumerate(columns) if norm(k)=='comments'),None)
            if index is None:continue
            for n,(value,) in enumerate(ws.iter_rows(min_row=header+1,min_col=index+1,max_col=index+1,values_only=True),header+1):
                if not isinstance(value,str):continue
                row=db.execute('SELECT id,fields,raw FROM record WHERE sheet=? AND excel_row=?',(sid,n)).fetchone()
                if not row:continue
                fields,raw=json.loads(row[1]),json.loads(row[2])
                fields['Comments']=value
                raw.setdefault(get_column_letter(index+1),{})['value']=value
                db.execute('UPDATE record SET fields=?,raw=? WHERE id=?',(packed(fields),packed(raw),row[0]))
    finally:wb.close()

def migrate(root,source,actor):
    """Offline one-time additive migration of a copy of a V1 administrator snapshot."""
    info=current(source)
    if not info or not info.get('books'):raise ValueError('Select the V1 administrator data directory with archived workbooks.')
    if Path(info['database']).name!=info['database']:raise ValueError('Invalid legacy manifest.')
    with writer_lock(root):
        with control(root) as ctl:
            if active(ctl):raise ValueError('Migration requires an empty V2 workspace.')
        key=uuid.uuid4().hex
        dest=location(root,key);dest.mkdir(parents=True)
        try:
            copy_sources(source,dest,info)
            with contextlib.closing(connect(source)) as old,contextlib.closing(sqlite3.connect(dest/info['database'])) as db:
                old.backup(db)
                if 'Inventory' in info['books']:restore_original_comments(db,dest/info['books']['Inventory']['archive'])
                prepare(db);finish_lookup(db);db.commit();integrity(db)
            info['import_revision']=20
            (dest/'current.json').write_text(packed(info),'utf-8')
            with control(root) as ctl:
                ctl.execute('INSERT INTO generation VALUES(?,?,?,?,?,?)',(key,now(),'V1 migration','','active','{}'))
                ctl.executemany('INSERT INTO settings VALUES(?,?)',[('active',key),('revision',key)])
                audit(ctl,actor,'Migrate V1 database',key)
        except BaseException:shutil.rmtree(dest,ignore_errors=True);raise
