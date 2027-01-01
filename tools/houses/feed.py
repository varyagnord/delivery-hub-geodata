"""Signed data-only distribution. One manifest for HTTPS and the stored OpenCart ZIP."""
import argparse
import base64
import hashlib
import json
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from release import checksum, inspect, validate_names, insert
from zipfile import ZipFile, ZipInfo, ZIP_STORED

UNIT=512*1024
HEADER=32768
NOTICE=Path('src/data/osm/NOTICE.txt')

def manifest(atlas,names,meta,key):
    if not re.fullmatch(r'\d{4}-\d\d-\d\d',meta['date']) or meta['count']<10000000:
        raise ValueError('Not a complete snapshot of Russia')
    files=[]
    for path in (atlas,names):
        with path.open('rb') as f:
            blocks=[hashlib.sha256(b).hexdigest() for b in iter(lambda:f.read(UNIT), b'')]
        files.append(dict(size=path.stat().st_size,sha256=checksum(path),blocks=blocks))
    data=json.dumps(dict(v=1,date=meta['date'],count=meta['count'],files=files),separators=(',',':')).encode()
    sig=subprocess.run(['openssl','dgst','-sha256','-sign',str(key)],input=data,stdout=subprocess.PIPE,check=True).stdout
    with TemporaryDirectory() as tmp:
        path=Path(tmp)/'signature'
        path.write_bytes(sig)
        subprocess.run(['openssl','dgst','-sha256','-verify','src/data/osm/atlas.pub','-signature',str(path)],input=data,check=True)
    raw=base64.b64encode(data)+b'.'+base64.b64encode(sig)
    if len(raw)>HEADER: raise ValueError('Manifest overflow')
    return raw.ljust(HEADER)

def build(src,out,key,archive):
    atlas,names=src/'ru.dha',src/'ru.dhs'
    validate_names(names)
    meta=inspect(atlas)
    data=manifest(atlas,names,meta,key)
    out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()): raise ValueError('Use an empty output directory')
    for n,path in enumerate((atlas,names)):
        with path.open('rb') as f:
            for i,b in enumerate(iter(lambda:f.read(8*UNIT),b'')):
                (out/f"geo-{meta['date']}-{n}-{i:03}.bin").write_bytes(b)
    (out/'NOTICE.txt').write_bytes(NOTICE.read_bytes())
    if archive:
        root='upload/system/library/dh_geo/'
        with ZipFile(out/'dh_geo.ocmod.zip','w',ZIP_STORED) as z:
            z.writestr(ZipInfo(root+'atlas.txt'),data)
            for path in (atlas,names,NOTICE): insert(z,root+path.name,path)
    (out/'atlas.txt').write_bytes(data)
    print(meta)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    for arg in ('src','out','key'): p.add_argument(arg,type=Path)
    p.add_argument('--archive',action='store_true',help='Also supply a combined ZIP for GitHub or manual installation')
    args=p.parse_args()
    build(args.src,args.out,args.key,args.archive)
