import contextlib
import hashlib
import http.client
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import threading
import unittest
import zipfile

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from cmdb.dependencies import configure_excel_reader
configure_excel_reader()
from openpyxl import Workbook,load_workbook
from openpyxl.styles import PatternFill,Color
from cmdb import queries
from cmdb.model import exact_ip,backend_targets
from cmdb.physical import port_id,rack_id
from cmdb.reader import TABLES
from cmdb.store import build,connect,current,digest,writer_lock


def fixture(folder):
    """Small fictional workbook pair constructed for isolated regression tests."""
    fields=json.loads((ROOT/'cmdb/expected_headers.json').read_text())
    result={}
    for role,sheets in [('Inventory',[s for s in TABLES if s not in ('Master','Key')]),('Connectivity',['Key','Master'])]:
        w=Workbook()
        w.remove(w.active)
        for name in sheets:
            ws=w.create_sheet(name)
            ws.append(fields[name])
        def put(sheet,**data):
            ws=w[sheet]
            ws.append([data.get(k) for k in fields[sheet]])
            return ws.max_row
        if role=='Inventory':
            for i,name in enumerate(['test-api-01','test-app-02','test-app-03','test-app-04','test-app-05']):
                rec={'Server Host Name':name,'vCenter VM Name':'vm-'+name,'Server IP Address':f'192.0.2.{i+10}' if i<3 else '192.0.2.22','Environment':'Test','Virtual / Physical':'Virtual','vCenter Cluster':'test-cluster','vCenter IP':'192.0.2.99','Application Name':'Test App','Business Name':'Test Service','Service Owner':'Second team' if i==1 else 'Test operations','Responsibe Members':'Test contact','Code / UID':'42','Virtual IP':'192.0.2.70'}
                put('SDD (Shared-Internal)',**rec)
                if i==0:put('SDD (Shared-Internal)',**rec)
            put('ESXI Hosts',**{'Host name':'test-hv.example','Cluster name':'test-cluster','vCenter IP':'192.0.2.99','Server IP Address':'192.0.2.91'})
            put('IDRAC-MGT',**{'Host name':'test-hv-IDRAC','Serial No':'SERHV999','MMDC Location':'MMDC-1','Rack No':'01','IP Address':'192.0.2.90','System Information':'Lab chassis'})
            put('Decommissioned',**{'VM name':'test-retired','IP address':'192.0.2.10','Month / Year':'2024-06'})
            for i,backend in enumerate(['192.0.2.10','192.0.2.22','192.0.2.10-192.0.2.13','192.0.2.70','192.0.2.13']):
                put('Production URLs',**{'Web/App Name':f'test-{i}.example','DEPT':'Test agency' if i==0 else None,'Node-1':backend,'VS Address':'192.0.2.150'})
            w['Production URLs'].merge_cells('A2:A3')
            put('SMB, NFS, S3',**{'Share name':'test-share','Type':'SMB','Server Access':'test-api-01'})
            put('SDWAN Hardware',**{'Host Name':'rack-test-a','Service Tag':'ASSET123','Model':'Lab unit','IP Address':'192.0.2.210','Service Owner':'Test operations'})
        else:
            grey=PatternFill('solid',fgColor='FFF2F2F2')
            dark=PatternFill('solid',fgColor='FF1F4E79')
            for label,meaning,color in [('Light grey','No issue , connection confirmed',grey),('Dark blue','Label conflict (one or more ports)',dark),('No fill','Spare / unused port',None)]:
                n=put('Key',**{'Colour':label,'Meaning':meaning,'When it is used':'Fixture rule'})
                if color:w['Key'].cell(n,1).fill=color
            def cable(a,pa,b,pb,style,other=None):
                r=put('Master',**{'Source Rack':'MDC-1 Rack-01','Source Device':a,'Source Port':pa,'Destination Rack':'MDC-1 Rack-01' if b else None,'Destination Device':b,'Destination Port':pb,'Cable Type':'Fiber','Other Side Row':other})
                if style:
                    for c in w['Master'][r]:c.fill=style
            cable('rack-test-a','Ethernet1/1','rack-test-b','eth2/1',grey,'Row 3')
            cable('rack-test-b','Ethernet2/1','rack-test-a','eth1/1',grey,'Row 2')
            cable('rack-test-b','eth2/2','rack-test-c','eth1/1',grey)
            cable('rack-test-a','eth1/2','rack-test-d','eth1/1',dark)
            cable('rack-test-a','eth1/3',None,None,None)
            cable('rack-test-a','eth1/4','rack-test-e','eth1/1',grey)
            cable('rack-test-a','eth1/4','rack-test-f','eth1/1',grey)
            cable('rack-test-b','eth2/6','rack-test-f','eth1/7',grey,'Row 999')
            w.create_sheet('MMDC-1-Rack Layout')
            lay=w['MMDC-1-Rack Layout']
            lay.append([None,'Rack 01','Rack 01 Device'])
            lay.append([None,None,'Serial No'])
            lay.append(['U42','rack-test-a\nModel X','ASSET123'])
            lay.append(['U41','test-hv\nESXi appliance','SERHV999'])
        path=folder/(role+'.xlsx')
        w.save(path)
        result[role]=(path.name,path)
    return result

class HubTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp=tempfile.TemporaryDirectory()
        cls.root=Path(cls.tmp.name)
        cls.inputs=fixture(cls.root)
        cls.data=cls.root/'data'
        cls.hashes={k:digest(v[1]) for k,v in cls.inputs.items()}
        cls.item=build(cls.data,cls.inputs)
        cls.db=connect(cls.data)
    @classmethod
    def tearDownClass(cls):
        cls.db.close()
        cls.tmp.cleanup()
    def ci(self,name,kind):
        return self.db.execute('SELECT id FROM ci WHERE name=? AND kind=?',(name,kind)).fetchone()[0]
    def querypath(self,a,b,**more):
        return queries.relationship(self.db,dict(a=a,b=b,**more))
    def test_originals_preserved(self):
        for k,v in self.inputs.items():
            self.assertEqual(self.hashes[k],digest(v[1]))
            self.assertEqual(self.hashes[k],digest(self.data/self.item['books'][k]['archive']))
    def test_foreign_keys_and_integrity(self):
        self.assertEqual(self.db.execute('pragma integrity_check').fetchone()[0],'ok')
        self.assertFalse(self.db.execute('pragma foreign_key_check').fetchall())
    def test_noop_reimport_and_duplicate_row(self):
        self.assertTrue(build(self.data,self.inputs)['unchanged'])
        x=self.ci('test-api-01','VM')
        self.assertEqual(self.db.execute("select count(*) from ci where kind='VM' and name='test-api-01'").fetchone()[0],1)
        self.assertEqual(queries.origins(self.db,{'id':x})['total'],2)
    def test_search(self):
        for term in ['test-api-01','vm-test-api-01','192.0.2.10','eth1/1','test-0.example','Test agency','ASSET123','Test Service','Test operations']:
            with self.subTest(term=term):
                self.assertGreater(queries.search(self.db,{'q':term})['total'],0)
        self.assertEqual(queries.search(self.db,{'q':'%no_such%','kind':'VM'})['total'],0)
    def test_merged_dept(self):
        x=self.ci('test-1.example','Website')
        d=queries.detail(self.db,{'id':x})
        self.assertEqual(d['ci']['entity'],'Test agency')
        self.assertEqual(d['first']['raw']['A']['merged_from'],'A2')
    def test_unique_primary_excludes_retired(self):
        a=self.ci('test-0.example','Website')
        r=self.querypath(a,self.ci('test-api-01','VM'))
        self.assertEqual(r['state'],'Direct relationship')
        self.assertGreaterEqual(r['steps'][0]['evidence']['total'],2)
        self.assertFalse(self.querypath(a,self.ci('test-retired','Retired VM'))['steps'])
    def test_unresolved_ambiguous_vip_range(self):
        for i in [1,3,4]:
            w=self.ci(f'test-{i}.example','Website')
            self.assertEqual(queries.neighbors(self.db,{'id':w})['total'],0)
        for issue in ['Ambiguous reference','Shared virtual address','Unresolved reference']:
            self.assertGreater(queries.issues(self.db,{'kind':issue})['total'],0)
    def test_website_backend_range_and_node_details(self):
        website=self.ci('test-2.example','Website')
        backends=queries.detail(self.db,{'id':website})['backends']
        nodes={node['name']:node for node in backends['nodes']}
        self.assertEqual(set(nodes),{'test-api-01','test-app-02','test-app-03'})
        node=nodes['test-app-02']
        self.assertEqual(node['addresses'],['192.0.2.11'])
        self.assertEqual(node['owner'],'Second team')
        self.assertEqual(node['sources'][0]['fields']['Responsibe Members'],'Test contact')
        self.assertIn('192.0.2.10-192.0.2.13 → 192.0.2.11',node['websiteEvidence'][0]['detail'])
        self.assertTrue(any('→ 192.0.2.13' in issue['detail'] for issue in backends['exceptions']))

    def test_legacy_snapshot_rebuilds_from_archived_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            old=build(folder,self.inputs)
            legacy=current(folder)
            del legacy['import_revision']
            (folder/'current.json').write_text(json.dumps(legacy),encoding='utf-8')
            updated=build(folder,{})
            self.assertNotEqual(old['database'],updated['database'])
            self.assertEqual(old['books'],updated['books'])
            self.assertTrue(build(folder,{})['unchanged'])

    def test_cable_flags(self):
        c=queries.cables(self.db,{'limit':100})
        self.assertEqual(c['total'],8)
        decisions=[r['decision'] for r in c['items']]
        self.assertEqual(decisions.count('Documented cable'),3)
        self.assertIn('Spare / unused',decisions)
        for flag in ['Withheld · verification','Withheld · conflicting peer','Withheld · reverse reference mismatch']:
            self.assertIn(flag,decisions)
        self.assertEqual(self.db.execute("select count(*) from edge where kind='Cabled to'").fetchone()[0],2)
    def test_reciprocal_evidence(self):
        e=self.db.execute("select id from edge where kind='Cabled to' and (select count(*) from proof where edge=edge.id)=2").fetchone()
        self.assertEqual(queries.evidence(self.db,{'id':e[0]})['total'],2)
    def test_indirect_and_depth(self):
        a=self.ci('rack-test-a','Cable device');c=self.ci('rack-test-c','Cable device')
        r=self.querypath(a,c,mode='Physical')
        self.assertEqual(r['state'],'Indirect relationship')
        self.assertEqual(sum(e['kind']=='Cabled to' for e in r['steps']),2)
        self.assertFalse(self.querypath(a,c,depth=2)['steps'])
        self.assertEqual(self.querypath(a,a)['state'],'Same CI')
    def test_withheld_destination_does_not_bridge(self):
        a=self.ci('rack-test-a','Cable device');d=self.ci('rack-test-d','Cable device')
        self.assertFalse(self.querypath(a,d)['steps'])
    def test_virtualization_and_storage(self):
        vm=self.ci('test-api-01','VM')
        for other,kind in [('test-share','Storage share'),('test-cluster','Virtualization cluster'),('Test App','Application')]:
            self.assertEqual(self.querypath(vm,self.ci(other,kind))['state'],'Direct relationship')
        self.assertFalse(self.querypath(vm,self.ci('test-share','Storage share'),mode='Physical')['steps'])
    def test_corroborated_esxi_chassis(self):
        a=self.ci('test-hv','Rack placement')
        v=self.ci('test-hv.example','ESXi host')
        result=self.querypath(a,v)
        self.assertEqual(result['steps'][0]['kind'],'Identifies ESXi chassis')
        self.assertEqual(result['steps'][0]['evidence']['total'],3)
    def test_rack_serial_join(self):
        x=self.ci('rack-test-a','Rack placement')
        self.assertEqual(self.querypath(x,self.ci('rack-test-a','SD-WAN hardware'))['steps'][0]['kind'],'Hardware serial match')
    def test_bad_update_atomic(self):
        bad=self.root/'unreadable.xlsx';bad.write_bytes(b'broken')
        before=current(self.data)
        with self.assertRaises(zipfile.BadZipFile):build(self.data,{'Inventory':(bad.name,bad)})
        self.assertEqual(before,current(self.data))
    def test_changed_update_replaces_removed_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            first=build(folder,self.inputs)
            wb=load_workbook(self.inputs['Inventory'][1]);ws=wb['Production URLs'];ws.delete_rows(6);file=folder/'update.xlsx';wb.save(file)
            second=build(folder,{'Inventory':(file.name,file)})
            self.assertNotEqual(first['database'],second['database'])
            with contextlib.closing(connect(folder)) as db:
                self.assertEqual(queries.search(db,{'q':'test-4.example','kind':'Website'})['total'],0)
            self.assertEqual(first['books']['Connectivity'],second['books']['Connectivity'])
    def test_writer_exclusion(self):
        with writer_lock(self.data):
            with self.assertRaises(ValueError):build(self.data,self.inputs)
    def test_key_from_rendered_theme_and_unknown_fill(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            wb=load_workbook(self.inputs['Connectivity'][1])
            master=wb['Master']
            light=PatternFill('solid',fgColor=Color(theme=0,tint=-0.05))
            for cell in master[2]:cell.fill=light
            for cell in master[4]:cell.fill=PatternFill('solid',fgColor='FF123456')
            path=folder/'colours.xlsx';wb.save(path)
            build(folder,{**self.inputs,'Connectivity':(path.name,path)})
            with contextlib.closing(connect(folder)) as db:
                cable=queries.cables(db,{'limit':100})['items']
                self.assertEqual(cable[0]['colour'],'Light grey')
                self.assertEqual(cable[0]['decision'],'Documented cable')
                self.assertEqual(cable[2]['colour'],'Unmapped fill')
                self.assertTrue(cable[2]['decision'].startswith('Withheld'))
    def test_reordered_headers(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder=Path(tmp)
            wb=load_workbook(self.inputs['Inventory'][1])
            ws=wb['SDD (Shared-Internal)']
            ws.insert_rows(1,2)
            for rr in range(3,ws.max_row+1):
                first,second=ws.cell(rr,11),ws.cell(rr,12)
                first.value,second.value=second.value,first.value
            path=folder/'moved.xlsx';wb.save(path)
            build(folder,{**self.inputs,'Inventory':(path.name,path)})
            with contextlib.closing(connect(folder)) as db:
                self.assertEqual(queries.search(db,{'q':'test-api-01','kind':'VM'})['items'][0]['name'],'test-api-01')
    def test_missing_required_sheet_preserves_current(self):
        wb=load_workbook(self.inputs['Connectivity'][1]);del wb['Key']
        path=self.root/'missing-key.xlsx';wb.save(path)
        before=current(self.data)
        with self.assertRaises(ValueError):build(self.data,{'Connectivity':(path.name,path)})
        self.assertEqual(before,current(self.data))
    def test_identifier_boundaries(self):
        self.assertFalse(exact_ip('192.0.2.1-192.0.2.9'))
        self.assertFalse(exact_ip('192.0.2.99/24'))
        for source in ['192.0.2.9-192.0.2.1','192.0.2.1-192.0.2.100','192.0.2.254-192.0.3.1','192.0.2.1-9']:
            self.assertEqual(backend_targets(source),[source])
        self.assertEqual(port_id('[node-42]-[eth1/1]'),port_id('Ethernet1/1'))
        self.assertEqual(port_id('Gig1/1'),port_id('GigabitEthernet1/1'))
        self.assertEqual(rack_id('MMDC-1 Rack 01'),rack_id('MDC-1 Rack-1'))

if __name__=='__main__':unittest.main()
