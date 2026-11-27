"""Administrator maps observed workbook headers. Original cells and terminology remain evidence."""
import collections
import datetime as dt
import json
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter
from .reader import text,norm,packed,fill
from .model import identity,usable,exact_ip
from . import queries

FIELDS=('hostname','ip','website','identifier','interface','component','category','scope','reason','tool','team','requester','approval','effective','expires','remarks')
IDENTIFIERS={
 'server host name','vcenter vm name','vcenter / vcd vm name','azure vm name','host name','hostname',
 'vm name','service tag','serial no','serial','published label','primary ip','ip address','private ip address','server ip address'
}

def inspect(path):
    w=load_workbook(path,read_only=True,data_only=True,keep_links=False)
    try:
        return [{'sheet':s.title,'rows':[{'row':n,'values':[text(c) for c in r]} for n,r in enumerate(s.iter_rows(max_row=min(s.max_row or 20,30),values_only=True),1) if any(v is not None for v in r)]} for s in w]
    finally:w.close()

def indices(db):
    by=collections.defaultdict(set)
    for ci,name,kind in db.execute('SELECT id,name,kind FROM ci'):
        by[norm(name)].add(ci)
    for ci,val,role in db.execute('SELECT ci,value,role FROM alias'):
        if norm(role) in IDENTIFIERS:by[norm(val)].add(ci)
    vip={v for v, in db.execute("SELECT value FROM alias WHERE role='virtual ip'")}
    return by,vip

def match(db,fields,index):
    keys=[norm(fields[k]) for k in ('hostname','ip','website','identifier') if usable(fields.get(k))]
    if not keys:return None,'Unmatched'
    by,vips=index
    if any(k in vips for k in keys):return None,'Ambiguous'
    groups=[by.get(k,set()) for k in keys]
    hits=set.intersection(*groups)
    if len(hits)==1:
        ci=next(iter(hits))
        if fields.get('interface'):
            # Resolve on this device only. An undocumented port remains visible on the
            # matched CI as a scoped assertion, never expanded to a whole-device exception.
            from .physical import port_id
            port=port_id(fields['interface'])
            ports={r[0] for r in db.execute("""SELECT e.b FROM edge e JOIN alias a ON a.ci=e.b
                    WHERE e.a=? AND e.kind='Has interface' AND a.role='Port' AND a.value=?""",(ci,port))}
            if len(ports)==1:ci=next(iter(ports))
        return ci,'Matched'
    return None,'Ambiguous' if len(hits)>1 or all(groups) else 'Unmatched'

def ingest(db,path,meta,mapping):
    if not isinstance(mapping,list) or not mapping:raise ValueError('Map at least one actual worksheet.')
    db.execute('INSERT INTO book VALUES(?,?,?)',('Monitoring',meta['filename'],meta['digest']))
    index=indices(db)
    w=load_workbook(path,data_only=True,keep_links=False)
    try:
        for spec in mapping:
            ws=w[spec['sheet']]
            header=int(spec['header'])
            if not 1<=header<=ws.max_row:raise ValueError('Invalid header row.')
            columns={c.column:text(c.value) for c in ws[header] if c.value is not None}
            fields=spec['fields']
            if not set(fields)<=set(FIELDS) or not {'hostname','ip','website','identifier'} & set(fields):
                raise ValueError('Map at least one identity column.')
            if not set(fields)&{'category','scope','reason','component','interface','remarks'}:
                raise ValueError('Map at least one exception detail.')
            if any(list(columns.values()).count(k)!=1 for k in fields.values()):
                raise ValueError('Mapped header missing or repeated.')
            sid=db.execute("INSERT INTO sheet(role,title,header,layout,stats) VALUES('Monitoring',?,?,'Mapped exceptions',?)",(ws.title,header,packed({'columns':columns,'populated_rows':ws.max_row-header}))).lastrowid
            for n in sorted({c.row for c in ws._cells.values() if c.row>header and c.value is not None}):
                cells=[ws.cell(n,j) for j in columns]
                raw={c.column_letter:{'value':text(c.value),'type':c.data_type} for c in cells if c.value is not None and hasattr(c,'column_letter')}
                vals={k:text(ws.cell(n,j).value) for j,k in columns.items()}
                f={k:vals[v] for k,v in fields.items()}
                if not any(f.values()):continue
                rid=db.execute('INSERT INTO record(sheet,excel_row,raw,fields,formatting) VALUES(?,?,?,?,?)',(sid,n,packed(raw),packed(vals),packed({get_column_letter(c.column):fill(c) for c in cells if c.has_style}))).lastrowid
                ci,state=match(db,f,index)
                key=identity(ws.title,packed(sorted(f.items())))
                db.execute('INSERT OR IGNORE INTO monitoring_exception VALUES('+','.join('?'*17)+')',
                      (key,ci,state,' · '.join(f[k] for k in ('hostname','ip','website','identifier') if f.get(k)),
                       *(f.get(k,'') for k in ('category','scope','reason','tool','interface','component','team','approval','requester','effective','expires','remarks')),norm(' '.join(f.values()))))
                if db.execute('SELECT 1 FROM exception_evidence WHERE exception=?',(key,)).fetchone():
                    db.execute('INSERT INTO issue(kind,record,detail) VALUES(?,?,?)',('Duplicate exception row',rid,'Identical mapped assertions retain separate evidence rows.'))
                db.execute('INSERT INTO exception_evidence VALUES(?,?)',(key,rid))
                if classification(f)=='Conflicting scope — validate':
                    db.execute('INSERT INTO issue(kind,record,detail) VALUES(?,?,?)',('Conflicting monitoring scope',rid,'Component-specific information and a full CI exclusion occur together.'))
                if state!='Matched':db.execute('INSERT INTO issue(kind,record,detail) VALUES(?,?,?)',(state+' monitoring exception',rid,'Inspect the identifiers and scope before operational use.'))
    finally:w.close()

SCOPE_CLASSES={
    'full ci monitoring exclusion':'Full CI exclusion','full ci exclusion':'Full CI exclusion',
    'full node exclusion':'Full CI exclusion','node down':'Availability','availability':'Availability',
    'cpu':'CPU utilization','cpu utilization':'CPU utilization','memory':'Memory utilization',
    'memory utilization':'Memory utilization','disk':'Storage or disk','storage':'Storage or disk',
    'interface':'Interface-specific','website':'Website-specific','temporary':'Temporary','permanent':'Permanent',
    'alert-specific':'Alert-specific','alert specific':'Alert-specific'
}

def classification(f):
    scope=SCOPE_CLASSES.get(norm(f.get('scope')))
    category=SCOPE_CLASSES.get(norm(f.get('category')))
    component=bool(f.get('interface') or f.get('component'))
    if scope=='Full CI exclusion' and (component or category in ('Availability','CPU utilization','Memory utilization','Storage or disk','Interface-specific','Website-specific')):
        return 'Conflicting scope — validate'
    if f.get('interface'):return 'Interface-specific'
    return scope if scope=='Full CI exclusion' else category or scope or ('Custom' if f.get('category') else 'Unknown or ambiguous scope')

def timing(row):
    today=dt.datetime.now(dt.timezone(dt.timedelta(hours=4))).date()
    try:
        if row['expires'] and dt.date.fromisoformat(row['expires'][:10])<today:return 'Expired'
        if row['effective'] and dt.date.fromisoformat(row['effective'][:10])>today:return 'Future'
        return 'Within documented dates' if row['expires'] else 'Expiry requires validation'
    except ValueError:return 'Date requires validation'

def exceptions(db,q):
    sql="""SELECT m.*,c.name,c.owner,c.entity FROM monitoring_exception m LEFT JOIN ci c ON c.id=m.ci WHERE 1"""
    args=[]
    for k in ('category','scope','tool','state','ci'):
        if q.get(k):sql+=' AND m.'+k+'=?';args.append(q[k])
    for k in ('effective','expires'):
        if q.get(k):sql+=' AND substr(m.'+k+',1,10)=?';args.append(q[k])
    for token in norm(q.get('q')).split():
        sql+=" AND instr(m.body||' '||lower(coalesce(c.name,'')),?)>0";args.append(token)
    result=queries.page(db,sql,args,'m.identity,m.id',q)
    for r in result['items']:
        r['timing']=timing(r);r['classification']=classification(r)
        if r['ci']:
            from .enrich import attach
            r['responsibility']=attach(db,queries.one(db,'SELECT * FROM ci WHERE id=?',(r['ci'],)))
        r['sources']=queries.rows(db,'SELECT '+queries.SOURCE+' FROM exception_evidence e '+queries.JOIN.format(record='e.record')+' WHERE e.exception=?',(r['id'],))
    return result
