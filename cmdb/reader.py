"""Read both cached values and formula text without saving or calculating workbooks."""
import collections
import json
import re
from pathlib import Path
import zipfile
from dataclasses import dataclass
from datetime import date
from openpyxl import load_workbook
from openpyxl.utils import get_column_letter

def text(value):
    if value is None:
        return ''
    if isinstance(value, date):
        return value.isoformat()
    return str(value).strip()

def norm(value):
    return ' '.join(text(value).casefold().split())

def packed(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'))

def fill(cell):
    f = cell.fill
    if not f.patternType:
        return 'none'
    c = f.fgColor
    return f'{f.patternType}/{c.type}/{c.value}/{c.tint:g}'

# Required anchor headers allow row moves and column reordering.
TABLES = {
 'SDD (Shared-Internal)': ('Server Host Name','vCenter VM Name','Server IP Address','Virtual / Physical','Environment'),
 'Infrastructure Service': ('Server Host Name','vCenter / vCD VM Name','Server IP Address','Entity Name'),
 'Azure-AVS Hosted': ('Azure VM Name','Server Host Name','Private IP Address','Location'),
 'ESXI Hosts': ('Host name','Cluster name','Server IP Address'),
 'Storage': ('Host name','Cluster name','IP Address'),
 'IDRAC-MGT': ('Host name','IP Address','Serial No'),
 'SDWAN Hardware': ('Host Name','IP Address','Service Tag'),
 'Sharjah Contact Centre': ('Hostname','Services','IP Address'),
 'NVR Machines': ('Host Name','IP Address','Service Owner'),
 'Production URLs': ('Web/App Name','Node-1','Node-2','DEPT'),
 'Decommissioned': ('VM name','IP address','Month / Year'),
 'SMB, NFS, S3': ('Share name','Type','Server Access'),
 'HB Network & UIDs': ('Entity Code','Entity UID','HB Network','Entity Name'),
 'Master': ('Source Rack','Source Device','Source Port','Destination Rack','Destination Device','Destination Port','Other Side Row'),
 'Key': ('Colour','Meaning','When it is used'),
}
INFRA = set(TABLES) - {'Master','Key'}

@dataclass
class Row:
    id: int
    sheet: str
    num: int
    data: dict
    styles: dict
    def get(self, key):
        return self.data.get(norm(key),'')

def read_book(db, role, path, filename, digest):
    with zipfile.ZipFile(path) as archive:
        if len(archive.infolist())>3000 or sum(v.file_size for v in archive.infolist())>180_000_000:
            raise ValueError('Workbook exceeds local import limits.')
    values = load_workbook(path,data_only=True,keep_links=False)
    formulas = load_workbook(path,data_only=False,keep_links=False)
    required = INFRA if role=='Inventory' else {'Master','Key'}
    missing=required-set(values.sheetnames)
    if missing:
        raise ValueError(f'{role} workbook is missing sheets: '+', '.join(sorted(missing)))
    db.execute('INSERT INTO book VALUES(?,?,?)',(role,filename,digest))
    expected=json.loads(Path(__file__).with_name("expected_headers.json").read_text("utf-8"))
    result={}
    for ws in values:
        fs=formulas[ws.title]
        # Sparse iteration avoids expanding the styled trailing rectangle.
        byrow=collections.defaultdict(dict)
        for cell in fs._cells.values():
            if cell.value is not None:
                byrow[cell.row][cell.column]=cell
        merges={}
        for rng in ws.merged_cells.ranges:
            if rng.max_row-rng.min_row>15000:
                raise ValueError('Merged range exceeds local import limits.')
            if rng.min_col==rng.max_col:
                for n in range(rng.min_row+1,rng.max_row+1):
                    merges[(n,rng.min_col)]=rng.min_row
        header=0
        cols={}
        if ws.title in required:
            anchors={norm(v) for v in TABLES[ws.title]}
            for n,cells in sorted(byrow.items()):
                labels={j:' '.join(text(c.value).split()) for j,c in cells.items()}
                if anchors <= {norm(v) for v in labels.values()}:
                    cols,header=labels,n
                    break
            if not header:
                raise ValueError(f'Unrecognized headers in {ws.title}. Previous snapshot remains available.')
        layout='Table' if header else 'Rack diagram' if 'rack layout' in ws.title.lower() else 'Source only'
        stats={'visible':ws.sheet_state,'columns':{get_column_letter(j):v for j,v in cols.items()},'populated_rows':len(byrow),
               'merged_ranges':len(ws.merged_cells.ranges),'conditional_ranges':len(ws.conditional_formatting),'types':dict(collections.Counter(c.data_type for rr in byrow.values() for c in rr.values()))}
        sid=db.execute('INSERT INTO sheet(role,title,header,layout,stats) VALUES(?,?,?,?,?)',(role,ws.title,header,layout,packed(stats))).lastrowid
        rows=[]
        for n,cells in sorted(byrow.items()):
            raw={}
            for j,c in cells.items():
                item={'value':text(ws.cell(n,j).value),'type':c.data_type}
                if norm(cols.get(j))=='comments' and isinstance(ws.cell(n,j).value,str):item['value']=ws.cell(n,j).value
                if c.data_type=='f':
                    item['formula']=text(getattr(c.value,'text',c.value))
                    item['cached_type']=ws.cell(n,j).data_type
                raw[get_column_letter(j)]=item
            data={}
            styles={}
            if cols and n>header:
                for j,key in cols.items():
                    anchor=merges.get((n,j),n)
                    c=ws.cell(anchor,j)
                    if c.value is not None:
                        data[key]=c.value if isinstance(c.value,str) and norm(key)=='comments' else text(c.value)
                    if anchor!=n:
                        raw.setdefault(get_column_letter(j),{})['merged_from']=c.coordinate
                    if ws.title in ('Key','Master'):
                        styles[key]=fill(ws.cell(n,j))
            rid=db.execute('INSERT INTO record(sheet,excel_row,raw,fields,formatting) VALUES(?,?,?,?,?)',(sid,n,packed(raw),packed(data),packed(styles))).lastrowid
            if n==header and header:
                absent={norm(x) for x in expected.get(ws.title,[])}-{norm(x) for x in cols.values()}
                if absent:
                    db.execute('INSERT INTO issue(kind,record,detail) VALUES(?,?,?)',('Source columns missing',rid,', '.join(sorted(absent))))
            missing_caches=[col for col,item in raw.items() if item.get('formula') and not item.get('value') and item.get('cached_type')!='str']
            if missing_caches:
                db.execute('INSERT INTO issue(kind,record,detail) VALUES(?,?,?)',('Formula result unavailable',rid,'No cached value at '+', '.join(missing_caches)))
            errors=[col for col,item in raw.items() if item.get('cached_type',item.get('type'))=='e']
            if errors:
                db.execute('INSERT INTO issue(kind,record,detail) VALUES(?,?,?)',('Excel cell error',rid,'Inspect Excel error at '+', '.join(errors)))
            rows.append(Row(rid,ws.title,n,{norm(k):v for k,v in data.items()},styles))
        result[ws.title]=(header,rows,ws)
    formulas.close()
    return result,values
