"""Translate the workbook legend, check both endpoints, and preserve every cable observation."""
import collections
import colorsys
from xml.etree import ElementTree as ET
from openpyxl.styles.colors import COLOR_INDEX
import re
from .model import usable, machine_token
from .reader import norm,fill

def colour_keys(workbook):
    theme={}
    if workbook.loaded_theme:
        root=ET.fromstring(workbook.loaded_theme)
        scheme=root.find('.//{*}clrScheme')
        if scheme is not None:
            for item in scheme:
                c=next(iter(item),None)
                if c is not None:
                    theme[item.tag.split('}')[-1]]=c.get('lastClr') or c.get('val')
    order=('lt1','dk1','lt2','dk2','accent1','accent2','accent3','accent4','accent5','accent6','hlink','folHlink')
    def resolve(sig):
        if not sig or sig=='none':return sig
        pattern,mode,value,tint=sig.split('/')
        if mode=='rgb': color=value[-6:]
        elif mode=='theme' and int(value)<len(order): color=theme.get(order[int(value)])
        elif mode=='indexed' and int(value)<len(COLOR_INDEX): color=COLOR_INDEX[int(value)][-6:]
        else:return sig
        if not color or not re.fullmatch(r'[0-9a-fA-F]{6}',color):return sig
        h,l,s=colorsys.rgb_to_hls(*(int(color[i:i+2],16)/255 for i in (0,2,4)))
        t=float(tint)
        lum=l*(1+t) if t<0 else l*(1-t)+t
        rgb=colorsys.hls_to_rgb(h,lum,s)
        return pattern+'/#'+''.join(f'{round(x*255):02X}' for x in rgb)
    return resolve

def rack_id(v):
    m=re.fullmatch(r'm?mdc[- ]?(\d+)\s+rack[- ]?(\d+)',norm(v))
    return f'mdc-{int(m[1])} rack-{int(m[2]):02}' if m else norm(v)

def port_id(v):
    s=norm(v)
    s=re.sub(r'^\[node-\d+\]-\[([^\]]+)\]$',r'\1',s).strip('[]')
    for long,short in [('tengigabitethernet','te'),('gigabitethernet','gi'),('ethernet','eth'),('gig','gi')]:
        if re.fullmatch(long+r'\d+(?:/\d+)*',s):
            return short+s[len(long):]
    return s

def endpoint(v):
    return usable(v) and norm(v) not in {'not identified','tbc','not found','unidentified','not connected','no cable','n.a.','pending','not known','not in use'} and '?' not in v

def port_ok(v):
    return v.strip()=='0' or endpoint(v)

def placements(b,sheet,rows,ws,layout_index,serial_counts,active_short):
    site=re.search(r'MMDC[- ]?(\d+)',sheet,re.I)
    if not site:
        return
    serial_cols=[j for j in range(2,ws.max_column+1) if norm(ws.cell(2,j).value)=='serial no']
    for row in rows:
        unit=ws.cell(row.num,1).value
        if not re.fullmatch(r'U\d+',str(unit),re.I):
            continue
        prev=1
        for serial_col in serial_cols:
            rack_text=str(ws.cell(1,serial_col).value or '')
            num=re.search(r'rack\s*(\d+)',rack_text,re.I)
            loc=f'MDC-{site[1]} Rack-{int(num[1]):02}' if num else sheet
            populated=[ws.cell(row.num,j) for j in range(prev+1,serial_col) if ws.cell(row.num,j).value]
            serial=str(ws.cell(row.num,serial_col).value or '').strip()
            prev=serial_col
            if serial and len(populated)!=1:
                b.issue('Rack serial alignment',row,'Check '+ws.cell(row.num,serial_col).coordinate+' before linking a serial number.')
            for c in populated:
                label=str(c.value).strip()
                if not label:
                    continue
                first=label.splitlines()[0].strip() or label
                ci=b.ci([sheet,c.coordinate],first,'Rack placement',row,c.coordinate,caption=f'{loc} · {unit}')
                b.alias(ci,label,'Rack label')
                b.alias(ci,loc,'Rack')
                layout_index[(norm(first),rack_id(loc))].add(ci)
                if len(populated)==1 and machine_token(serial):
                    b.alias(ci,serial,'Serial')
                    hits=b.serials.get(norm(serial),set())
                    if serial_counts[norm(serial)]>1:
                        b.issue('Duplicate placement serial',row,serial+' appears on multiple rack placements.')
                    elif len(hits)==1:
                        target=next(iter(hits))
                        rel='Controller records chassis serial' if b.profiles[target][0]=='Management controller' else 'Hardware serial match'
                        detail=f'{c.coordinate} · {ws.cell(row.num,serial_col).coordinate} = {serial}'
                        b.edge(ci,target,rel,'Identity',row,detail)
                        b.edge(ci,target,rel,'Identity',b.profiles[target][1],'Inventory serial = '+serial)
                        if b.profiles[target][0]=='Management controller':
                            mgmt=b.profiles[target][1]
                            label=norm(first).split('.')[0]
                            mgmt_name=norm(mgmt.get('Host name')).split('.')[0]
                            mgmt_rack=rack_id(mgmt.get('MMDC Location')+' Rack-'+mgmt.get('Rack No'))
                            hosts=active_short.get(label,set())
                            if len(hosts)==1 and mgmt_name in {label+'-idrac',label+'-ilo'} and mgmt_rack==rack_id(loc):
                                host=next(iter(hosts))
                                if b.profiles[host][0]=='ESXi host':
                                    why='Matching short hostname, management hostname stem, chassis serial and rack'
                                    b.edge(ci,host,'Identifies ESXi chassis','Identity',row,why+' · '+c.coordinate)
                                    b.edge(ci,host,'Identifies ESXi chassis','Identity',mgmt,'Controller serial '+serial+' · '+mgmt_rack)
                                    b.edge(ci,host,'Identifies ESXi chassis','Identity',b.profiles[host][1],'Unique inventory hostname stem = '+label)

                    elif len(hits)>1:
                        b.issue('Ambiguous rack serial',row,serial)

def build_physical(b,book):
    _,keyrows,ws=book['Key']
    resolve_colour=colour_keys(ws.parent)
    legend={}
    for r in keyrows:
        if r.get('Meaning') and r.get('Colour'):
            sig=resolve_colour(r.styles.get('Colour'))
            val=(r.get('Colour'),r.get('Meaning'))
            if sig in legend and legend[sig]!=val:
                raise ValueError('Colour key gives conflicting meanings to the same fill.')
            legend[sig]=val
            b.db.execute('INSERT INTO legend VALUES(?,?,?,?,?)',(*val,r.get('When it is used'),sig,r.id))
    if len(book['Master'][2].conditional_formatting):
        raise ValueError('Master uses conditional formatting. Validate the colour mapping before import.')
    if len(ws.conditional_formatting):
        raise ValueError('Key uses conditional formatting. Validate its colour mapping before import.')
    layout_index=collections.defaultdict(set)
    diagrams=[(s,rows,ws) for s,(_,rows,ws) in book.items() if 'rack layout' in s.lower()]
    serial_counts=collections.Counter()
    for sheet,rows,ws in diagrams:
        cols=[j for j in range(2,ws.max_column+1) if norm(ws.cell(2,j).value)=='serial no']
        for r in rows:
            if re.fullmatch(r'u\d+',norm(ws.cell(r.num,1).value)):
                serial_counts.update(norm(ws.cell(r.num,j).value) for j in cols if ws.cell(r.num,j).value)
    active_short=collections.defaultdict(set)
    for label,ids in b.names.items():
        active_short[label.split('.')[0]].update(ids)
    for sheet,rows,ws in diagrams:
        placements(b,sheet,rows,ws,layout_index,serial_counts,active_short)
    header,rows,master=book['Master']
    rows=[r for r in rows if r.num>header]
    names=collections.defaultdict(set)
    for r in rows:
        for side in ('Source','Destination'):
            name,rack=r.get(side+' Device'),rack_id(r.get(side+' Rack'))
            if endpoint(name) and rack:
                names[norm(name)].add(rack)
    def device_port(r,side):
        name,loc,port=[r.get(side+' '+s) for s in ('Device','Rack','Port')]
        if not endpoint(name):
            return None,None
        # A blank rack does not establish that the label is the same as another occurrence.
        locid=rack_id(loc) or f'undocumented rack {r.num} {side}'
        dev=b.ci([name,locid],name,'Cable device',r,side+' Device',caption=loc or 'Rack undocumented')
        b.alias(dev,loc,'Rack')
        links=layout_index.get((norm(name),locid),set())
        if len(links)==1:
            b.edge(dev,next(iter(links)),'Rack label match','Identity',r,side+' Device + Rack = '+name+' / '+loc)
        physical=b.physical.get(norm(name),set())
        if loc and machine_token(name) and len(names[norm(name)])==1 and len(physical)==1 and len(b.names[norm(name)])==1:
            target=next(iter(physical))
            b.edge(dev,target,'Physical inventory name match','Identity',r,'Unique exact physical identifier = '+name)
            b.edge(dev,target,'Physical inventory name match','Identity',b.profiles[target][1],'Physical inventory identifier = '+name)
        if not port_ok(port):
            return dev,None
        interface=b.ci([dev,port_id(port)],name+' / '+port,'Interface',r,side+' Port',caption=loc)
        b.alias(interface,port_id(port),'Port')
        if side=='Source':
            b.edge(dev,interface,'Has interface','Physical',r,side+' Port = '+port)
        return dev,interface

    observations=[]
    peers=collections.defaultdict(set)
    blocked=set()
    for r in rows:
        a,pa=device_port(r,'Source')
        d,pd=device_port(r,'Destination')
        signature=resolve_colour(r.styles.get('Source Device'))
        colour,meaning=legend.get(signature,('Unmapped fill','Colour is absent from the key'))
        if not a:
            b.issue('Missing source device',r,'Review source endpoint.')
        # Only source key meanings explicitly documenting the connection qualify.
        good=norm(meaning) in {'no issue , connection confirmed','no issue, connection confirmed','label exists but is wrong/outdated','destination not in rack layout','port down at both ends, cable connected'}
        decision='Documented cable'
        if not good:
            decision='Spare / unused' if 'spare / unused' in norm(meaning) and not d else 'Withheld · verification'
        elif not (pa and pd and a!=d):
            decision='Withheld · incomplete endpoints'
        if len({resolve_colour(r.styles.get(k)) for k in ('Source Device','Source Port','Destination Device','Destination Port')})>1:
            decision='Withheld · mixed endpoint fills'
        if not (r.get('Source Rack') and r.get('Destination Rack')) and decision=='Documented cable':
            decision='Withheld · rack undocumented'
        if pa and pd:
            peers[pa].add(pd)
            peers[pd].add(pa)
        if decision.startswith('Withheld') or decision.startswith('Spare'):
            if pa: blocked.add(pa)
            if pd: blocked.add(pd)
        observations.append([r,a,pa,d,pd,colour,meaning,decision])
    bynum={x[0].num:x for x in observations}
    for x in observations:
        r,a,pa,d,pd,colour,meaning,decision=x
        ref=r.get('Other Side Row')
        if decision=='Documented cable' and usable(ref):
            match=re.fullmatch(r'row\s+(\d+)',ref,re.I)
            refrow=bynum.get(int(match[1])) if match else None
            if not refrow or (pa,pd)!=(refrow[4],refrow[2]):
                x[-1]='Withheld · reverse reference mismatch'
                blocked.update((pa,pd))
    for r,a,pa,d,pd,colour,meaning,decision in observations:
        if decision=='Documented cable':
            if len(peers[pa])>1 or len(peers[pd])>1:
                decision='Withheld · conflicting peer'
            elif pa in blocked or pd in blocked:
                decision='Withheld · conflicting endpoint evidence'
        if decision=='Documented cable':
            b.edge(d,pd,'Has interface','Physical',r,'Destination Port = '+r.get('Destination Port'))
            b.edge(pa,pd,'Cabled to','Physical',r,colour+' · '+meaning+' · '+r.get('Source Port')+' ↔ '+r.get('Destination Port'))
        elif decision!='Spare / unused':
            b.issue(decision,r,colour+' · '+meaning)
        b.db.execute('INSERT INTO cable VALUES(?,?,?,?,?,?,?,?,?)',(r.id,a,pa,d,pd,colour,meaning,decision,' '.join(norm(v) for v in r.data.values())))
    actual=collections.Counter(x[5] for x in observations)
    for r in keyrows:
        if r.get('Meaning') and r.get('Rows').isdigit() and int(r.get('Rows'))!=actual[r.get('Colour')]:
            b.issue('Legend count differs from master',r,f"{r.get('Colour')}: key lists {r.get('Rows')}, observed {actual[r.get('Colour')]}.")
    return len(rows)
