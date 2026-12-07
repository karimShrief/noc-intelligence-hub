import collections
import json
from .reader import norm

def rows(db,sql,args=()):
    return [dict(r) for r in db.execute(sql,args)]

def one(db,sql,args=()):
    result=rows(db,sql,args)
    if not result:raise LookupError('Record unavailable in this snapshot.')
    return result[0]

def page(db,sql,args,order,q):
    start=max(0,int(q.get('offset','0')))
    size=max(1,min(100,int(q.get('limit','30'))))
    total=db.execute('SELECT COUNT(*) FROM ('+sql+')',args).fetchone()[0]
    return {'items':rows(db,sql+' ORDER BY '+order+' LIMIT ? OFFSET ?',(*args,size,start)), 'total':total,'offset':start,'limit':size}

def stats(db):
    kinds=rows(db,'SELECT kind,count(*) n FROM ci GROUP BY kind ORDER BY n DESC')
    return {'ready':True,'ci':sum(v['n'] for v in kinds),'kinds':kinds,
            'edges':db.execute('SELECT COUNT(*) FROM edge').fetchone()[0],
            'cables':db.execute('SELECT COUNT(*) FROM cable').fetchone()[0],
            'issues':db.execute('SELECT COUNT(*) FROM issue').fetchone()[0],
            'created':db.execute("SELECT value FROM meta WHERE key='created'").fetchone()[0],
            'issuesByKind':rows(db,'SELECT kind,count(*) n FROM issue GROUP BY kind ORDER BY n DESC'),
            'decisions':rows(db,'SELECT decision,count(*) n FROM cable GROUP BY decision ORDER BY n DESC'),
            'books':rows(db,'SELECT * FROM book ORDER BY role'),
            'sheets':rows(db,'SELECT id,title,role,header,layout,stats FROM sheet ORDER BY id'),
            'legend':rows(db,'SELECT * FROM legend ORDER BY record')}

def register_comment_filter(db):
    placeholders = {'', '-', '--', '—', 'none', 'nil', 'null', 'na', 'n/a', 'not applicable',
                    'no comment', 'no comments', 'no remarks'}
    db.create_function('meaningful_comment', 1, lambda value: norm(value).rstrip('.').strip() not in placeholders)

def search(db,q):
    s=norm(q.get('q',''))
    terms=s.split()
    suggest = q.get('suggest') == '1'
    columns = 'c.id,c.name,c.kind,c.scope,c.entity' if suggest else 'c.*'
    sql='SELECT '+columns+' FROM ci c JOIN lookup l ON l.id=c.id WHERE 1'
    args=[]
    for t in terms:
        sql+=' AND instr(l.body,?)>0'
        args.append(t)
    if q.get('kind'):
        sql+=' AND c.kind=?'
        args.append(q['kind'])
    if q.get('comments')=='1':
        register_comment_filter(db)
        sql+=' AND EXISTS(SELECT 1 FROM operational_comment k WHERE k.ci=c.id AND meaningful_comment(k.body))'
    if q.get('exceptions')=='1':sql+=' AND EXISTS(SELECT 1 FROM monitoring_exception k WHERE k.ci=c.id)'
    if q.get('lifecycle'):
        if q['lifecycle']=='Conflict':
            sql+=' AND EXISTS(SELECT 1 FROM lifecycle_conflict k WHERE k.active=c.id OR k.historical=c.id)'
        else:
            sql+=' AND EXISTS(SELECT 1 FROM inventory_status k WHERE k.ci=c.id AND k.state=?)';args.append(q['lifecycle'])
    if q.get('scope'):
        sql+=' AND c.scope=?';args.append(q['scope'])
    for field,category in [('owner','Service owner'),('team','Technical team'),('member','Responsible member'),('entity','Entity')]:
        if q.get(field):
            sql+=" AND (EXISTS(SELECT 1 FROM responsibility k WHERE k.ci=c.id AND k.category=? AND instr(lower(k.value),?)>0) OR (c.kind IN ('Website','Published endpoint') AND EXISTS(SELECT 1 FROM edge e JOIN responsibility k ON k.ci=e.b WHERE e.a=c.id AND e.kind='Website backend' AND k.category=? AND instr(lower(k.value),?)>0)))"
            args.extend([category,norm(q[field])]*2)
    if q.get('group')=='Service':
        sql+=" AND c.kind IN ('Website','Published endpoint','Application','Business service','Storage share','Backup target label','Virtualization cluster','vCenter')"
    # Bind ranking separately from the count query.
    start=max(0,int(q.get('offset',0)))
    size=max(1,min(100,int(q.get('limit',30))))
    if suggest:
        size=min(size,8)
    total=db.execute('SELECT count(*) FROM ('+sql+')',args).fetchone()[0]
    order=""" CASE WHEN lower(c.name)=? THEN 0 WHEN EXISTS (SELECT 1 FROM alias a WHERE a.ci=c.id AND a.value=?) THEN 1 WHEN instr(lower(c.name),?)=1 THEN 2 ELSE 3 END, c.kind='Retired VM', c.name COLLATE NOCASE,c.kind,c.id"""
    items=rows(db,sql+' ORDER BY '+order+' LIMIT ? OFFSET ?',(*args,s,s,s,size,start))
    from .enrich import attach
    for c in items:
        r=db.execute("SELECT value FROM alias WHERE ci=? AND role='Primary IP' ORDER BY value LIMIT 1",(c['id'],)).fetchone()
        c['address']=r[0] if r else ''
        if suggest:
            continue
        attach(db,c)
        r=db.execute('SELECT s.title,r.excel_row FROM origin o JOIN record r ON o.record=r.id JOIN sheet s ON s.id=r.sheet WHERE o.ci=? ORDER BY o.record LIMIT 1',(c['id'],)).fetchone()
        c['reference']=f'{r[0]} · {r[1]}' if r else ''
        if s:
            r=db.execute('SELECT role,value FROM alias WHERE ci=? AND instr(value,?)>0 ORDER BY value=? DESC,length(value) LIMIT 1',(c['id'],s,s)).fetchone()
            c['match']=f'{r[0]} · {r[1]}' if r else ''
    return dict(items=items,total=total,offset=start,limit=size)

SOURCE=""" r.id record,r.excel_row,s.title sheet,s.role,b.filename """
JOIN=""" JOIN record r ON r.id={record} JOIN sheet s ON s.id=r.sheet JOIN book b ON b.role=s.role """
def record(db,q):
    r=one(db,'SELECT '+SOURCE+',r.raw,r.fields,r.formatting FROM record r JOIN sheet s ON s.id=r.sheet JOIN book b ON b.role=s.role WHERE r.id=?',(q['id'],))
    for k in ('raw','fields','formatting'):r[k]=json.loads(r[k])
    r['issues']=rows(db,'SELECT kind,detail FROM issue WHERE record=?',(q['id'],))
    return r

def origins(db,q):
    return page(db,'SELECT '+SOURCE+',group_concat(DISTINCT o.field) field FROM origin o '+JOIN.format(record='o.record')+' WHERE o.ci=? GROUP BY r.id',(q['id'],),'s.id,r.excel_row',q)

def website_backends(db, ident):
    nodes = rows(db, """SELECT c.*, e.id edge FROM edge e JOIN ci c ON c.id=e.b
                      WHERE e.a=? AND e.kind='Website backend'
                      ORDER BY c.name COLLATE NOCASE, c.id""", (ident,))
    from .enrich import attach
    for node in nodes:
        attach(db,node)
        node['sources'] = rows(db, 'SELECT '+SOURCE+',r.fields FROM origin o '+JOIN.format(record='o.record')+
                              ' WHERE o.ci=? GROUP BY r.id ORDER BY s.id,r.excel_row', (node['id'],))
        for source in node['sources']:
            source['fields'] = json.loads(source['fields'])
        node['addresses'] = [r['value'] for r in rows(db,
            "SELECT value FROM alias WHERE ci=? AND role='Primary IP' ORDER BY value", (node['id'],))]
        node['websiteEvidence'] = rows(db, 'SELECT '+SOURCE+',p.detail FROM proof p '+JOIN.format(record='p.record')+
            " WHERE p.edge=? AND s.title='Production URLs' ORDER BY r.excel_row,p.detail", (node['edge'],))
    exceptions = rows(db, 'SELECT DISTINCT '+SOURCE+',i.kind,i.detail FROM issue i '+JOIN.format(record='i.record')+
        """ WHERE EXISTS (SELECT 1 FROM origin o WHERE o.record=i.record AND o.ci=?)
        AND i.kind IN ('Backend not supplied','Shared virtual address','Ambiguous reference','Unresolved reference')
        ORDER BY r.excel_row,i.detail""", (ident,))
    return {'nodes': nodes, 'exceptions': exceptions}

def detail(db,q):
    d=one(db,'SELECT * FROM ci WHERE id=?',(q['id'],))
    from .enrich import attach
    attach(db,d)
    src=origins(db,{**q,'limit':1})
    first=record(db,{'id':src['items'][0]['record']})
    backends = website_backends(db, q['id']) if d['kind'] in ('Website', 'Published endpoint') else None
    return dict(ci=d,first=first,originCount=src['total'],backends=backends,
                alias=rows(db,'SELECT value,role FROM alias WHERE ci=? ORDER BY role,value',(q['id'],)),
                connections=db.execute('SELECT COUNT(*) FROM cable WHERE ? IN(device_a,port_a,device_b,port_b)',(q['id'],)).fetchone()[0])

def neighbors(db,q):
    ident=q['id']
    sql="""SELECT c.*,e.id edge,e.kind relation,e.family,e.a,e.b,
    (SELECT COUNT(*) FROM proof p WHERE p.edge=e.id) proofs
    FROM edge e JOIN ci c ON c.id=CASE WHEN e.a=? THEN e.b ELSE e.a END WHERE (e.a=? OR e.b=?)"""
    args=[ident]*3
    if q.get('family'):
        sql+=' AND e.family=?'
        args.append(q['family'])
    if q.get('q'):
        sql+=' AND instr(lower(c.name),?)>0'
        args.append(norm(q['q']))
    from .enrich import attach
    result=page(db,sql,args,'e.kind,c.name COLLATE NOCASE,c.id',q)
    for c in result['items']:
        attach(db,c)
        cable=rows(db,'SELECT DISTINCT ca.decision,l.status FROM proof p JOIN cable ca ON ca.record=p.record JOIN cable_label l ON l.record=p.record WHERE p.edge=?',(c['edge'],))
        c['verification']=' / '.join(sorted({r['decision']+' · '+r['status'] for r in cable})) or 'Source documented'
    return result

def evidence(db,q):
    return page(db,'SELECT '+SOURCE+',p.detail FROM proof p '+JOIN.format(record='p.record')+' WHERE p.edge=?',(q['id'],),'s.title,r.excel_row,p.detail',q)

def cables(db,q):
    sql="""SELECT c.*,l.status label,r.excel_row,r.fields,s.title sheet FROM cable c JOIN cable_label l ON l.record=c.record JOIN record r ON r.id=c.record JOIN sheet s ON s.id=r.sheet WHERE 1"""
    args=[]
    if q.get('label'):
        sql+=' AND l.status=?';args.append(q['label'])
    if q.get('decision'):
        sql+=' AND c.decision=?'
        args.append(q['decision'])
    if q.get('id'):
        sql+=' AND ? IN (device_a,port_a,device_b,port_b)'
        args.append(q['id'])
    for t in norm(q.get('q','')).split():
        sql+=' AND instr(c.search,?)>0'
        args.append(t)
    result=page(db,sql,args,'r.excel_row',q)
    for r in result['items']:
        r['fields']=json.loads(r['fields'])
        del r['search']
        from .enrich import attach
        r['endpoints']={ident:attach(db,one(db,'SELECT * FROM ci WHERE id=?',(ident,))) for ident in set(r[k] for k in ('device_a','port_a','device_b','port_b') if r[k])}
    return result

def issues(db,q):
    sql='SELECT i.kind,i.detail,'+SOURCE+' FROM issue i '+JOIN.format(record='i.record')+' WHERE 1'
    args=[]
    if q.get('kind'):
        sql+=' AND i.kind=?'
        args.append(q['kind'])
    if q.get('q'):
        sql+=" AND instr(lower(i.detail||' '||s.title||' '||i.kind||' '||b.filename||' '||r.fields),?)>0"
        args.append(norm(q['q']))
    reviews=q.get('_reviews',[])
    if q.get('resolution') in ('Reviewed','Open'):
        test='EXISTS' if q['resolution']=='Reviewed' else 'NOT EXISTS'
        sql+=' AND '+test+" (SELECT 1 FROM json_each(?) j WHERE json_extract(j.value,'$.record')=i.record AND json_extract(j.value,'$.kind')=i.kind)"
        args.append(json.dumps(reviews))
    result=page(db,sql,args,'s.title,r.excel_row,i.id',q)
    notes={(r['record'],r['kind']):r for r in reviews}
    for item in result['items']:item['review']=notes.get((item['record'],item['kind']))
    return result

def source_rows(db,q):
    sql='SELECT '+SOURCE+' FROM record r JOIN sheet s ON r.sheet=s.id JOIN book b ON b.role=s.role WHERE 1'
    args=[]
    if q.get('sheet'):
        sql+=' AND s.id=?'
        args.append(q['sheet'])
    for token in norm(q.get('q','')).split():
        sql+=' AND instr(lower(r.raw),?)>0'
        args.append(token)
    return page(db,sql,args,'s.id,r.excel_row',q)

def relationship(db,q):
    a,b=q['a'],q['b']
    mode=q.get('mode','Operational')
    if mode not in ('Operational','Physical','All associations'):
        raise ValueError('Unknown path scope.')
    limit=max(1,min(12,int(q.get('depth',8))))
    kinds=dict(db.execute('SELECT id,kind FROM ci'))
    if a not in kinds or b not in kinds:raise LookupError('Select two CIs from this snapshot.')
    if a==b:return dict(state='Same CI',steps=[],limit=limit)
    adj=collections.defaultdict(list)
    for eid,x,y,kind,family in db.execute('SELECT id,a,b,kind,family FROM edge ORDER BY id'):
        if mode=='Physical' and family not in ('Physical','Identity'):continue
        adj[x].append((y,eid))
        adj[y].append((x,eid))
    broad={'Application','Business service','Backup target label','vCenter'}
    queue=collections.deque([(a,0)])
    parent={a:None}
    while queue and b not in parent:
        node,dist=queue.popleft()
        if dist>=limit or (node!=a and mode=='Operational' and kinds[node] in broad):
            continue
        for other,eid in adj[node]:
            if other in parent:continue
            parent[other]=(node,eid)
            if other==b:break
            queue.append((other,dist+1))
    if b not in parent:return dict(state='No documented path in scope',steps=[],limit=limit)
    steps=[]
    cursor=b
    while cursor!=a:
        prev,eid=parent[cursor]
        e=one(db,'SELECT e.*,x.name source,y.name target FROM edge e JOIN ci x ON x.id=e.a JOIN ci y ON y.id=e.b WHERE e.id=?',(eid,))
        e['forward']=prev==e['a']
        e['evidence']=evidence(db,{'id':eid,'limit':3})
        steps.append(e)
        cursor=prev
    return dict(state='Direct relationship' if len(steps)==1 else 'Indirect relationship',steps=steps[::-1],limit=limit)
