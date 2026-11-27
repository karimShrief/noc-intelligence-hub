"""Bound workbook expansion before openpyxl allocates styled cells or merged ranges."""
import re
from pathlib import PurePosixPath
from zipfile import ZipFile
from xml.etree import ElementTree as ET
from openpyxl.utils.cell import range_boundaries

def validate(path):
    if path.stat().st_size > 24*1024**2:
        raise ValueError('Maximum workbook size is 24 MiB.')
    with ZipFile(path) as z:
        entries=z.infolist()
        names=set(z.namelist())
        if len(entries)>1500 or len(names)!=len(entries) or sum(i.file_size for i in entries)>96*1024**2:
            raise ValueError('Workbook exceeds the expansion limits.')
        if not {'[Content_Types].xml','xl/workbook.xml'} <= names:
            raise ValueError('Expected an Excel .xlsx workbook.')
        cells=merged=0
        for i in entries:
            if (i.flag_bits & 1 or i.file_size>32*1024**2 or '..' in PurePosixPath(i.filename).parts
                or i.filename.startswith(('/','xl/embeddings/','xl/activeX/')) or (i.filename.lower().endswith('.bin') and not re.fullmatch(r'xl/printerSettings/printerSettings[0-9]+\.bin',i.filename))):
                raise ValueError('Unsupported workbook content.')
            if not i.filename.endswith(('.xml','.rels')):continue
            data=z.read(i)
            if b'\x00' in data or re.search(br'<!\s*(DOCTYPE|ENTITY)',data,re.I):
                raise ValueError('XML entities and non-UTF-8 encodings are unsupported.')
            if not i.filename.startswith('xl/worksheets/sheet'):continue
            for _,node in ET.iterparse(__import__('io').BytesIO(data),events=('end',)):
                tag=node.tag.rsplit('}',1)[-1]
                if tag in ('c','mergeCell','dimension'):
                    ref=node.get('r' if tag=='c' else 'ref')
                    if not ref:raise ValueError('Cell coordinates are required.')
                    x,y,X,Y=range_boundaries(ref.replace('$',''))
                    if None in (x,y,X,Y) or x<1 or y<1 or X>256 or Y>120000 or X<x or Y<y:
                        raise ValueError('Unsupported worksheet bounds.')
                    cells+=tag=='c'
                    if tag=='mergeCell':merged+=(X-x+1)*(Y-y+1)
                    if cells>450000 or merged>180000:raise ValueError('Worksheet cell limit exceeded.')
                node.clear()
