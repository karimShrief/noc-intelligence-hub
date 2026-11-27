"""Bounded evidence-first graph investigation. Never use ownership as a graph edge."""
from collections import defaultdict,deque
from . import queries
from .enrich import attach

SAME='Same CI or validated identity match'
PHYSICAL='Direct physical connection'
LOGICAL='Direct logical dependency'
INDIRECT='Indirect operational dependency'
SHARED='Shared infrastructure'
GENERAL='General association'
UNCERTAIN='Ambiguous or unverified relationship'
NONE='No documented relationship found'
GUIDANCE={SAME:'Validate that both alerts refer to this identity and compare event times.',
 PHYSICAL:'Validate both documented interfaces and their link state before creating separate incidents.',
 LOGICAL:'Validate the upstream and downstream service and actual impact.',
 INDIRECT:'Validate each intermediate dependency and event timing.',
 SHARED:'Investigate the shared component and validate the impact on each endpoint separately.',
 GENERAL:'Check the documented association with the responsible teams before assigning impact.',
 UNCERTAIN:'Compare the conflicting or incomplete source evidence with the technical team.',
 NONE:'Check aliases and source coverage. A missing path cannot rule out a real relationship.'}
IDENTITY={'Hardware serial match','Identifies ESXi chassis'}
LOGIC={'Website backend','Exported by','Member of cluster'}

def classify(edges,nodes):
    if any(e['kind']=='Controller records chassis serial' for e in edges):return GENERAL
    core=[(e,n) for e,n in zip(edges,nodes) if e['family']!='Identity' and e['kind']!='Has interface']
    if not core:
        return SAME if edges and all(e['kind'] in IDENTITY for e in edges) else GENERAL
    kinds=[e['kind'] for e,n in core]
    if all(k=='Cabled to' for k in kinds):
        return PHYSICAL if len(kinds)==1 else SHARED if len(kinds)==2 else GENERAL
    if all(k in LOGIC for k in kinds):
        if len(core)==1:return LOGICAL
        directions=[e['a']==n for e,n in core]
        if all(directions) or not any(directions):return INDIRECT
        if len(core)==2 and directions==[True,False]:return SHARED
    return GENERAL

def analyze(db,q):
    start,end=q['a'],q['b']
    limit=max(1,min(12,int(q.get('depth',8))))
    mode=q.get('mode','Operational')
    cis={c['id']:c for c in queries.rows(db,'SELECT * FROM ci')}
    if start not in cis or end not in cis:raise LookupError('Choose two current CIs.')
    edges={r['id']:r for r in queries.rows(db,'SELECT * FROM edge')}
    adj=defaultdict(list)
    for i,e in edges.items():
        if mode=='Physical' and e['family'] not in ('Identity','Physical'):continue
        adj[e['a']].append((e['b'],i));adj[e['b']].append((e['a'],i))
    dist={end:0};queue=deque([end])
    while queue:
        n=queue.popleft()
        if dist[n]>=limit:continue
        for peer,_ in adj[n]:
            if peer not in dist:dist[peer]=dist[n]+1;queue.append(peer)
    paths=[];visits=0
    if start!=end and start in dist:
        queue=deque([([start],[])])
        while queue and visits<6000 and len(paths)<18:
            nodes,steps=queue.popleft();visits+=1
            n=nodes[-1]
            if n==end:
                paths.append((classify([edges[i] for i in steps],nodes),nodes,steps));continue
            if len(steps)>=limit:continue
            if n!=start and mode!='All associations' and cis[n]['kind'] in ('Business service','Application','Backup target label','vCenter'):continue
            for peer,i in sorted(adj[n],key=lambda x:(dist.get(x[0],999),x[1])):
                if peer in nodes or dist.get(peer,limit+1)>limit-len(steps)-1:continue
                if len(queue)>=6000:break
                queue.append((nodes+[peer],steps+[i]))
    truncated=bool(start!=end and start in dist and queue)
    withheld=queries.rows(db,"""SELECT c.decision,c.meaning,l.status label,r.fields,r.excel_row,r.id record,s.title sheet,b.filename
        FROM cable c JOIN cable_label l ON c.record=l.record JOIN record r ON r.id=c.record JOIN sheet s ON s.id=r.sheet JOIN book b ON b.role=s.role
        WHERE c.decision LIKE 'Withheld%' AND ((? IN (c.device_a,c.port_a) AND ? IN (c.device_b,c.port_b))
        OR (? IN (c.device_a,c.port_a) AND ? IN (c.device_b,c.port_b))) LIMIT 20""",(start,end,end,start)) if start!=end else []
    if not paths:paths=[(SAME if start==end else UNCERTAIN if withheld else NONE,[start] if start==end else [start,end],[])]
    order=[SAME,PHYSICAL,LOGICAL,INDIRECT,SHARED,GENERAL,UNCERTAIN,NONE]
    paths.sort(key=lambda x:(order.index(x[0]),len(x[2])))
    def describe(item):
        category,nodes,steps=item;result=[]
        for n,i in zip(nodes,steps):
            e=dict(edges[i]);e.update(source=cis[e['a']]['name'],target=cis[e['b']]['name'],forward=e['a']==n,evidence=queries.evidence(db,{'id':i,'limit':6}))
            e['cables']=queries.rows(db,"""SELECT DISTINCT l.status label,r.fields,r.excel_row,c.decision FROM proof p
                JOIN cable c ON p.record=c.record JOIN cable_label l ON l.record=c.record JOIN record r ON r.id=c.record WHERE p.edge=?""",(i,))
            for c in e['cables']:c['fields']=__import__('json').loads(c['fields'])
            result.append(e)
        return dict(state=category,steps=result,nodes=[attach(db,dict(cis[n])) for n in nodes],guidance=GUIDANCE[category])
    found=[describe(p) for p in paths[:4]]
    return dict(**found[0],alternatives=found[1:],withheld=withheld,limit=limit,truncated=truncated,
                caution='A documented relationship does not establish a common root cause. Validate timing, live state and service impact.')
