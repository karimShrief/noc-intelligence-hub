"""Build source-backed inventory, track identity candidates and retain row evidence."""
import collections
import hashlib
import ipaddress
import re
from .reader import norm, packed, text

EMPTY={'','-','--','n/a','na','none','unknown','tbd','nil','spare','unused','not available','not applicable','no record found','to be updated','not required','not backed up','no','0','?'}
def usable(v):
    return norm(v) not in EMPTY

def exact_ip(v):
    if not isinstance(v,str) or '.' not in v and ':' not in v:
        return ''
    try:
        return str(ipaddress.ip_address(v.strip()))
    except ValueError:
        return ''

def tokens(value):
    return [s.strip() for s in re.split(r'[,;\n]+',value) if usable(s)]

def backend_targets(value):
    """Expand an explicit, small IPv4 range within its documented /24."""
    left, separator, right = value.partition('-')
    start, end = exact_ip(left), exact_ip(right)
    if not separator or not start or not end or ':' in start or ':' in end:
        return [value]
    low, high = int(ipaddress.IPv4Address(start)), int(ipaddress.IPv4Address(end))
    if low >> 8 != high >> 8 or not 0 <= high - low < 64:
        return [value]
    return [str(ipaddress.IPv4Address(address)) for address in range(low, high + 1)]

def identity(*parts):
    return hashlib.sha256(packed([norm(s) for s in parts]).encode()).hexdigest()[:24]

def machine_token(s):
    return bool(re.fullmatch(r'[\w][\w.-]*',s)) and usable(s) and not s.isdigit()

# Sheet, type, primary identifier, secondary identifier, address, data-region marker.
CONFIG={
 'SDD (Shared-Internal)':('Server','Server Host Name','vCenter VM Name','Server IP Address','Virtual / Physical'),
 'Infrastructure Service':('VM','Server Host Name','vCenter / vCD VM Name','Server IP Address','vCD Network'),
 'Azure-AVS Hosted':('Cloud VM','Server Host Name','Azure VM Name','Private IP Address','Location'),
 'ESXI Hosts':('ESXi host','Host name','','Server IP Address','Cluster name'),
 'Storage':('Storage device','Host name','','IP Address','Cluster name'),
 'IDRAC-MGT':('Management controller','Host name','','IP Address','System Information'),
 'SDWAN Hardware':('SD-WAN hardware','Host Name','','IP Address','Model'),
 'Sharjah Contact Centre':('Contact centre system','Hostname','','IP Address','Type'),
 'NVR Machines':('NVR','Host Name','','IP Address','Description'),
 'Decommissioned':('Retired VM','VM name','','IP address','Month / Year'),
}
class Builder:
    def __init__(self,db):
        self.db=db
        self.names=collections.defaultdict(set)
        self.ips=collections.defaultdict(set)
        self.physical=collections.defaultdict(set)
        self.serials=collections.defaultdict(set)
        self.profiles={}
        self.refs=[]
        self.vip=set()
        self.cis=set()
        self.edges={}
        self.source_ids=collections.defaultdict(set)

    def issue(self,kind,row,detail):
        self.db.execute('INSERT INTO issue(kind,record,detail) VALUES(?,?,?)',(kind,row.id,detail))

    def alias(self,ci,value,role):
        if usable(value):
            self.db.execute('INSERT OR IGNORE INTO alias VALUES(?,?,?)',(ci,norm(value),role))

    def ci(self,key,name,kind,row,field,owner='',entity='',scope='Unclassified',caption=''):
        key=identity(kind,*key)
        if key not in self.cis:
            self.db.execute('INSERT INTO ci VALUES(?,?,?,?,?,?,?)',(key,name,kind,owner,entity,scope,caption))
            self.cis.add(key)
        self.db.execute('INSERT OR IGNORE INTO origin VALUES(?,?,?)',(key,row.id,field))
        self.source_ids[key].add(row.id)
        return key

    def edge(self,a,b,kind,family,row,detail):
        if not a or not b or a==b:
            return
        if kind=='Cabled to':
            a,b=sorted((a,b))
        key=(a,b,kind)
        if key not in self.edges:
            self.edges[key]=self.db.execute('INSERT INTO edge(a,b,kind,family) VALUES(?,?,?,?)',(*key,family)).lastrowid
        self.db.execute('INSERT OR IGNORE INTO proof VALUES(?,?,?)',(self.edges[key],row.id,detail))

    def context(self,ci,row,field,kind,relation,scope=()):
        value=row.get(field)
        if usable(value):
            target=self.ci([*scope,value],value,kind,row,field,caption=' · '.join(filter(None,scope)))
            self.edge(ci,target,relation,'Service',row,field+' = '+value)
            self.alias(ci,value,field)
        else:
            return None
        return target

    def inventory(self,row):
        g=row.get
        kind,f,alt,addr,marker=CONFIG[row.sheet]
        if not g(marker):
            self.issue('Outside table or missing row context',row,'Inspect source row before assigning an identity.')
            return
        name=next((v for v in [g(f),g(alt)] if usable(v)),'')
        ips=[exact_ip(t) for t in tokens(g(addr))]
        vip=g('Virtual IP')
        self.vip.update(exact_ip(t) for t in tokens(vip) if exact_ip(t))
        if not name or (row.sheet=='Azure-AVS Hosted' and not usable(g(f)) and not machine_token(name)):
            vals=next((v for v in (vip,g(addr)) if usable(v)),'')
            if not vals:
                self.issue('Missing identifier',row,'No usable hostname, VM name or address.')
                return
            name=vals
            kind='Address record'
        if row.sheet=='SDD (Shared-Internal)' and kind!='Address record':
            kind={'virtual':'VM','physical':'Physical server'}.get(norm(g(marker)),'Server record')
        scope={'SDD (Shared-Internal)':'Internal / shared','Infrastructure Service':'External entity'}.get(row.sheet,'Unclassified')
        owner=g('Service Owner') if usable(g('Service Owner')) else ''
        entity=next((v for v in (g('Entity Name'),g('Department')) if usable(v)),'')
        # Independent rows with different assertions stay separate. Exact repeated rows coalesce.
        signature=packed(sorted(row.data.items()))
        key=[row.sheet,signature]
        # A vertically merged hardware identity can document multiple addresses.
        if row.sheet=='SDWAN Hardware' and usable(g('Service Tag')):
            key=[row.sheet,g('Service Tag'),name]
        ident=self.ci(key,name,kind,row,f if usable(g(f)) else alt or addr,owner,entity,scope,caption=next((v for v in (g('Server Description'),g('Application Description'),g('Role of Server'),g('Description'),g('OS Version')) if usable(v)),''))
        for field,value in row.data.items():
            if field in {norm(i) for i in [f,alt,addr,'Virtual IP','Public IP Address','vMotion / Heartbeat IPs','vSAN IP','Storage IP (FlexData1)','Storage IP (FlexData2)','Replication IP','IDRAC IP','Serial No','Service Tag','Entity Abbreviation','Entity Code UID','Code / UID','Business Name','Application Name','Services','SPOC','Responsible Member','Responsibe Members','Application Description','Service Maping','Service Owner','vCenter Cluster','Environment']}:
                self.alias(ident,value,field)
        if kind in ('Retired VM','Address record'):
            return
        for t in ips:
            if t:
                self.ips[t].add(ident)
                self.alias(ident,t,'Primary IP')
        if usable(g(addr)) and not all(ips):
            self.issue('Non-atomic address',row,addr+' = '+g(addr))
        for v in [g(f),g(alt)]:
            if machine_token(v):
                self.names[norm(v)].add(ident)
                if kind in ('Physical server','ESXi host','Storage device','SD-WAN hardware','NVR'):
                    self.physical[norm(v)].add(ident)
        serial=g('Service Tag') or g('Serial No')
        if usable(serial) and machine_token(serial):
            self.serials[norm(serial)].add(ident)
        self.profiles[ident]=(kind,row)
        cluster=g('vCenter Cluster') or g('Cluster name')
        vc=exact_ip(g('vCenter IP') or g('vCenter'))
        if vc:
            target=self.ci([vc],vc,'vCenter',row,'vCenter address')
            self.edge(ident,target,'Managed by vCenter','Virtualization',row,'vCenter address = '+vc)
        if usable(cluster) and vc and kind!='Storage device':
            target=self.ci([vc,cluster],cluster,'Virtualization cluster',row,'Cluster name / vCenter Cluster',caption=vc)
            self.edge(ident,target,'Member of cluster','Virtualization',row,cluster+' @ '+vc)
        if row.sheet=='SDD (Shared-Internal)':
            for field in ('Application Name','Business Name'):
                self.context(ident,row,field,'Application' if field.startswith('Application') else 'Business service','Supports '+field.split()[0].lower(),(g('Code / UID'),g('Business Name')) if field.startswith('Application') else (g('Code / UID'),))
        if row.sheet=='Sharjah Contact Centre':
            self.context(ident,row,'Services','Business service','Supports service',(row.sheet,))
        if usable(g('Backup Target')) and len(g('Backup Target'))>1:
            self.context(ident,row,'Backup Target','Backup target label','Lists backup target',(row.sheet,))

    def logical(self,row):
        g=row.get
        if row.sheet=='Production URLs':
            site_names=[t.strip() for raw in tokens(g('Web/App Name')) for t in re.split(r'\s+and\s+',raw,flags=re.I)]
            if not site_names:
                self.issue('Missing website identifier',row,'Review Web/App Name.')
            for site in site_names:
                name=re.split(r'\s*\(|\s+-\s+|\t+',site,maxsplit=1)[0].strip()
                dns=bool(re.fullmatch(r'(?:https?://)?(?:\*\.)?[\w-]+(?:\.[\w-]+)+(?:[/:?#]\S*)?',name,re.I))
                if not dns:
                    self.issue('Published endpoint lacks website name',row,site)
                    name=site
                ci=self.ci([name,g('DEPT'),g('VS Address')],name,'Website' if dns else 'Published endpoint',row,'Web/App Name',entity=g('DEPT'),caption=g('VS Address'))
                self.alias(ci,site,'Published label')
                for field in ('New Public IP','VS Address','DEPT'):
                    self.alias(ci,g(field),field)
                for field in ('Node-1','Node-2'):
                    for t in tokens(g(field)):
                        self.alias(ci,t,'Backend reference')
                        self.refs.append((ci,row,field,t,'Website backend'))
                if not any(usable(g(f)) for f in ('Node-1','Node-2')):
                    self.issue('Backend not supplied',row,site)
        elif row.sheet=='SMB, NFS, S3' and usable(g('Share name')) and g('Type').upper() in ('SMB','NFS','S3'):
            ci=self.ci([g('Type'),g('Share name'),g('File Directory'),g('Entity')],g('Share name'),'Storage share',row,'Share name',entity=g('Entity'),caption=g('Type'))
            self.alias(ci,g('File Directory'),'Directory')
            for t in tokens(g('Server Access')):
                self.alias(ci,t,'Access reference')
                self.refs.append((ci,row,'Server Access',t,'Grants server access'))
            export=re.match(r'^([\w.-]+):/',g('Share name'))
            if export:
                self.refs.append((ci,row,'Share name',export[1],'Exported by'))
        elif row.sheet=='HB Network & UIDs' and usable(g('Entity Name')):
            name=g('Entity Name')
            ci=self.ci([name,g('Entity UID'),g('HB Network')],name,'Entity network',row,'Entity Name',entity=name,caption=g('HB Network'))
            for f in ('Entity UID','Entity Code','Sub Entity','HB Network','Gateway'):
                self.alias(ci,g(f),f)
        else:
            self.issue('Unmapped source row',row,'Retained for inspection.')

    def resolve(self):
        for ci,row,field,value,rel in self.refs:
            candidates = backend_targets(value) if rel == 'Website backend' else [value]
            for target in candidates:
                if target != value:
                    self.alias(ci, target, 'Backend reference')
                self.resolve_reference(ci, row, field, value, target, rel)
        for field,index in [('hostname',self.names),('primary IP',self.ips),('serial',self.serials)]:
            for val,hits in index.items():
                if len(hits)>1:
                    for ci in hits:
                        self.issue('Duplicate '+field,self.profiles[ci][1],f'{val} appears on {len(hits)} active inventory CIs.')

    def resolve_reference(self, ci, row, field, value, target, relation):
        ip = exact_ip(target)
        hits = self.ips.get(ip, set()) if ip else self.names.get(norm(target), set()) if machine_token(target) else set()
        reference = f'{field} = {value}'
        if target != value:
            reference += f' → {target}'
        if ip and ip in self.vip:
            self.issue('Shared virtual address', row, reference + '. Address also appears in Virtual IP.')
        elif len(hits) == 1:
            other = next(iter(hits))
            match = 'primary IP' if ip else 'name'
            self.edge(ci, other, relation, 'Service', row, f'{reference}; unique active {match}')
            self.edge(ci, other, relation, 'Service', self.profiles[other][1], 'Target inventory row for ' + target)
        else:
            self.issue('Ambiguous reference' if hits else 'Unresolved reference', row, f'{reference} ({len(hits)} active matches)')
