"""Derive operational facts without altering workbook assertions."""
import collections
import json
import re
from functools import lru_cache
from pathlib import Path
from .model import exact_ip, usable
from .reader import norm
from . import queries

LABELS=('Label Present','MISSING LABEL','Incorrect or Outdated Label','LABEL STATUS REQUIRES VERIFICATION','Not Applicable')
OWN={'Service Owner':'Service owner','Responsible Technical Team':'Technical team','Responsible Team':'Technical team',
     'Responsible Member':'Responsible member','Responsibe Members':'Responsible member','SPOC':'SPOC',
     'Escalation Contact':'Escalation contact','Code / UID':'Entity code or UID','Entity Code UID':'Entity code or UID',
     'Entity UID':'Entity UID','Entity Code':'Entity code','DEPT':'Entity','Entity Name':'Entity','Department':'Entity',
     'Application Name':'Associated application','Business Name':'Associated service','Services':'Associated service'}

def label_status(fields,meaning,decision):
    existed,applied,label=[norm(fields.get(k)) for k in ('Label Existed','Label Applied','Label ID')]
    wrong='label exists but is wrong/outdated' in norm(meaning)
    if decision=='Spare / unused':
        return LABELS[4] if not (existed in ('yes','no') or applied) else LABELS[3]
    if ('label conflict' in norm(meaning) or 'mixed endpoint fills' in decision or
        (existed=='no' and wrong) or (existed=='yes' and applied=='pending')):
        return LABELS[3]
    if wrong or norm(fields.get('Remarks'))=='cable has an old device label; needs relabelling.':return LABELS[2]
    if existed=='no' and applied=='pending':return LABELS[1]
    if existed=='yes' or applied=='yes':return LABELS[0]
    return LABELS[3]

def prepare(db):
    db.executescript(Path(__file__).with_name('operations.sql').read_text())
    active=collections.defaultdict(set)
    retired=collections.defaultdict(set)
    corroborated=collections.defaultdict(set)
    for ci,kind,rid,title,raw in db.execute("""SELECT DISTINCT c.id,c.kind,r.id,s.title,r.fields FROM ci c JOIN origin o ON o.ci=c.id
        JOIN record r ON r.id=o.record JOIN sheet s ON s.id=r.sheet WHERE s.role='Inventory'"""):
        f=json.loads(raw)
        inventory=kind in ('VM','Cloud VM','Physical server','ESXi host','Storage device','SD-WAN hardware','NVR','Server record','Contact centre system','Management controller','Retired VM')
        if inventory:
            db.execute('INSERT OR IGNORE INTO inventory_status VALUES(?,?)',(ci,'Decommissioned' if kind=='Retired VM' else 'Active inventory'))
            ip=exact_ip(f.get('Server IP Address') or f.get('Private IP Address') or f.get('IP Address') or f.get('IP address'))
            for name in (f.get('VM name'),f.get('Server Host Name'),f.get('vCenter VM Name'),f.get('vCenter / vCD VM Name'),f.get('Azure VM Name')):
                if usable(name) and ip:(retired if kind=='Retired VM' else active)[norm(name),ip].add(ci)
        if inventory and title in ('Infrastructure Service','SDD (Shared-Internal)'):
            name=norm(f.get('Server Host Name'))
            vm=norm(f.get('vCenter VM Name') or f.get('vCenter / vCD VM Name'))
            if usable(name) and usable(vm) and ip:
                # All other technical assertions must also agree. Retain separate CI IDs
                # and the evidence for every differing human responsibility or comment.
                ignore={'comments','s no','responsibe members','responsible member','service owner','responsible technical team','responsible team','spoc','escalation contact'}
                signature=tuple(sorted((norm(k),norm(v)) for k,v in f.items() if norm(k) not in ignore))
                corroborated[(title,name,vm,ip,signature)].add(ci)
            comment=f.get('Comments','')
            if norm(comment) not in ('','-','--','n/a','na','none','nil'):
                db.execute('INSERT OR IGNORE INTO operational_comment VALUES(?,?,?)',(ci,rid,comment))
        for field,category in OWN.items():
            if not usable(f.get(field)):continue
            # Service/cluster CIs generated from a server row do not inherit its operational owner.
            if not inventory and kind not in ('Website','Published endpoint','Entity network','Storage share'):continue
            db.execute('INSERT OR IGNORE INTO responsibility VALUES(?,?,?,?,?)',(ci,rid,field,category,f[field]))
    for group in corroborated.values():
        if len(group)<2:continue
        notes=set();responsibilities=set()
        for ci in group:
            notes.update(db.execute('SELECT record,body FROM operational_comment WHERE ci=?',(ci,)))
            responsibilities.update(db.execute('SELECT record,field,category,value FROM responsibility WHERE ci=?',(ci,)))
        for ci in group:
            db.executemany('INSERT OR IGNORE INTO operational_comment VALUES(?,?,?)',[(ci,*n) for n in notes])
            db.executemany('INSERT OR IGNORE INTO responsibility VALUES(?,?,?,?,?)',[(ci,*r) for r in responsibilities])
        for category in ('Service owner','Technical team'):
            if len({r[3] for r in responsibilities if r[2]==category})>1:
                for record in {r[0] for r in responsibilities if r[2]==category}:
                    db.execute('INSERT INTO issue(kind,record,detail) VALUES(?,?,?)',('Conflicting ownership',record,category+' has multiple documented values for corroborated technical identifiers.'))
    for key in active.keys() & retired.keys():
        if len(active[key])==len(retired[key])==1:
            a,b=next(iter(active[key])),next(iter(retired[key]))
            db.execute('INSERT OR IGNORE INTO lifecycle_conflict VALUES(?,?,?)',(a,b,'Unique matching VM/host identifier and exact IP'))
            db.execute("INSERT INTO issue(kind,record,detail) SELECT 'Lifecycle conflict',min(record),? FROM origin WHERE ci=?",(key[0]+' · '+key[1],b))
    for rid,m,d,raw in db.execute('SELECT c.record,c.meaning,c.decision,r.fields FROM cable c JOIN record r ON r.id=c.record'):
        status=label_status(json.loads(raw),m,d)
        db.execute('INSERT INTO cable_label VALUES(?,?)',(rid,status))
        if status in (LABELS[1],LABELS[2],LABELS[3]):
            db.execute('INSERT INTO issue(kind,record,detail) VALUES(?,?,?)',(status,rid,'Review Label Existed, Label Applied, Label ID and the cable key.'))
        db.execute("UPDATE cable SET search=search||' '||? WHERE record=?",(norm(status+' '+d+' '+m),rid))
    db.execute('CREATE INDEX IF NOT EXISTS proof_record ON proof(record)')
    db.execute('CREATE INDEX IF NOT EXISTS cable_pa ON cable(port_a)')
    db.execute('CREATE INDEX IF NOT EXISTS cable_pb ON cable(port_b)')

def finish_lookup(db):
    for sql in [
        'SELECT ci,body FROM operational_comment','SELECT ci,value FROM responsibility',
        'SELECT ci,state FROM inventory_status','SELECT ci,body FROM monitoring_exception WHERE ci IS NOT NULL',
        "SELECT e.a,c.name||' '||c.owner||' '||c.entity FROM edge e JOIN ci c ON c.id=e.b WHERE e.kind='Website backend'",
        "SELECT e.a,x.value FROM edge e JOIN alias x ON x.ci=e.b WHERE e.kind='Website backend' AND x.role IN ('Primary IP','server host name','vcenter vm name','vcenter / vcd vm name')",
        "SELECT e.a,r.value FROM edge e JOIN responsibility r ON r.ci=e.b WHERE e.kind='Website backend'",
        "SELECT o.ci,json_extract(r.fields,'$.\u0022Label ID\u0022') FROM origin o JOIN record r ON r.id=o.record JOIN cable c ON c.record=r.id"]:
        db.executemany("UPDATE lookup SET body=body||char(10)||? WHERE id=?",((norm(v),ci) for ci,v in db.execute('SELECT DISTINCT * FROM ('+sql+')') if v))
    db.execute("UPDATE lookup SET body=body||char(10)||(SELECT lower(scope) FROM ci WHERE ci.id=lookup.id)")


@lru_cache(maxsize=1)
def routing_comments():
    path = Path(__file__).resolve().parents[1] / 'private-data' / 'routing-comments.json'
    return json.loads(path.read_text(encoding='utf-8-sig')) if path.is_file() else {}


def digital_scope(fields):
    values = [norm(fields.get(k)) for k in (
        'Business Name', 'Service Name', 'Services', 'Application Name', 'Department',
        'DEPT', 'Service Owner', 'Entity Name', 'Entity Abbreviation', 'Entity')]
    return any(value in ('digital sharjah', 'sharjah digital') or
               re.search(r'\bsdo\b', value) for value in values)


def service_route(names, digital):
    words = {word for name in names for word in re.findall(r'[a-z0-9]+', name)}
    if 'esb' in words:
        return 'esb'
    if 'bridge' in words:
        return 'sdo' if digital else 'esb'
    if 'flow' in names or 'zajel' in words:
        return 'zajel'
    if 'iaas' in words:
        return 'iaas'
    if digital:
        return 'sdo'


def owner_route(owner):
    words = set(re.findall(r'[a-z0-9]+', norm(owner)))
    if 'iasc' in words or norm(owner) == 'information security':
        return 'security'
    if ('access' in words and ('control' in words or 'controls' in words)) or words & {'camera', 'cameras'}:
        return 'cameras'
    if 'scsc' in words:
        return 'scsc'


def add_routing_comments(db, ci):
    messages = routing_comments()
    if not messages or ci['kind'] in ('vCenter', 'Virtualization cluster'):
        return
    sql = ('SELECT DISTINCT r.fields,' + queries.SOURCE + ' FROM origin o ' +
           queries.JOIN.format(record='o.record') + " WHERE o.ci=? AND s.role='Inventory' ORDER BY r.id")
    seen = set()
    for row in queries.rows(db, sql, (ci['id'],)):
        fields = json.loads(row.pop('fields'))
        names = {norm(fields.get(k)) for k in ('Service Name', 'Services', 'Business Name', 'Application Name')}
        if ci['kind'] == 'Business service':
            names = {norm(ci['name'])}
        digital = digital_scope(fields)
        if ci['kind'] in ('Website', 'Published endpoint'):
            host = norm(ci['name']).split('.')[0]
            names.add(host)
            if 'bridge' in re.findall(r'[a-z0-9]+', host) and not digital:
                backends = db.execute("""SELECT r.fields FROM edge e JOIN origin o ON o.ci=e.b
                    JOIN record r ON r.id=o.record WHERE e.a=? AND e.kind='Website backend'""", (ci['id'],))
                digital = any(digital_scope(json.loads(raw)) for raw, in backends)
        for route in (service_route(names, digital), owner_route(fields.get('Service Owner'))):
            if route in messages and route not in seen:
                ci['comments'].append(dict(row, body='Routing · ' + messages[route], routing=messages[route]))
                seen.add(route)


def attach(db,c):
    ident=c['id']
    c['comments']=queries.rows(db,'SELECT body,'+queries.SOURCE+' FROM operational_comment k '+queries.JOIN.format(record='k.record')+' WHERE k.ci=?',(ident,))
    add_routing_comments(db, c)
    c['ownership']=queries.rows(db,'SELECT category,value,field,'+queries.SOURCE+' FROM responsibility k '+queries.JOIN.format(record='k.record')+' WHERE k.ci=? ORDER BY category,k.record',(ident,))
    c['backendOwners']=queries.rows(db,"SELECT DISTINCT n.name,n.id,r.category,r.value FROM edge e JOIN ci n ON n.id=e.b JOIN responsibility r ON r.ci=n.id WHERE e.a=? AND e.kind='Website backend' AND r.category IN ('Service owner','Technical team','Responsible member','SPOC')",(ident,))
    c['hardwareOwners']=queries.rows(db,"""SELECT DISTINCT n.name,n.id,r.category,r.value FROM edge e JOIN ci n ON n.id=e.b JOIN responsibility r ON r.ci=n.id
          WHERE e.a=? AND e.kind IN ('Hardware serial match','Physical inventory name match','Identifies ESXi chassis')
          AND r.category IN ('Service owner','Technical team','Responsible member','SPOC')""",(ident,))
    c['exceptions']=queries.rows(db,'SELECT * FROM monitoring_exception WHERE ci=?',(ident,))
    from .monitoring import timing,classification
    for ex in c['exceptions']:ex.update(timing=timing(ex),classification=classification(ex))
    c['backendSignals']=[]
    if c.get('kind') in ('Website','Published endpoint'):
        for nid,name in db.execute("SELECT n.id,n.name FROM edge e JOIN ci n ON n.id=e.b WHERE e.a=? AND e.kind='Website backend'",(ident,)):
            notes=queries.rows(db,'SELECT body FROM operational_comment WHERE ci=?',(nid,))
            exceptions=queries.rows(db,'SELECT * FROM monitoring_exception WHERE ci=?',(nid,))
            for ex in exceptions:ex.update(timing=timing(ex),classification=classification(ex))
            if notes or exceptions:c['backendSignals'].append(dict(id=nid,name=name,comments=notes,exceptions=exceptions))
    c['lifecycle']=next((r[0] for r in db.execute('SELECT state FROM inventory_status WHERE ci=?',(ident,))),'')
    c['conflict']=bool(db.execute('SELECT 1 FROM lifecycle_conflict WHERE active=? OR historical=?',(ident,ident)).fetchone())
    c['labelWarnings']=queries.rows(db,"""SELECT DISTINCT l.status,labelrow.excel_row,l.record,s.title sheet,b.filename FROM cable c JOIN cable_label l ON l.record=c.record JOIN record labelrow ON labelrow.id=c.record JOIN sheet s ON s.id=labelrow.sheet JOIN book b ON b.role=s.role WHERE (c.port_a=? OR c.port_b=? OR c.device_a=? OR c.device_b=?) AND l.status IN ('MISSING LABEL','Incorrect or Outdated Label','LABEL STATUS REQUIRES VERIFICATION') ORDER BY c.record LIMIT 5""",(ident,)*4)
    return c
