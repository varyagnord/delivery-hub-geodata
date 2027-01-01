"""Combine complete partitions of one GAR snapshot. No shop data or executable from stage."""
import argparse,base64,hashlib,json,re,shutil,struct,subprocess,tempfile,zlib
from pathlib import Path
from gar_shards import GROUPS
from gar_regions import REGIONS
from gar_stage import git,repo
PUB=Path('src/data/osm/atlas.pub')
def collect(folder,ids=False):
    for i,codes in enumerate(GROUPS):
        with tempfile.TemporaryDirectory() as tmp:
            git('clone','-q','--single-branch','--branch','gar-part-'+str(i),'--depth=1',repo,tmp)
            for code in codes:
                for ext in ('.cities','.json','.dhr')+(('.ids','.history') if ids else ()):
                    file=Path(tmp)/(code+ext)
                    if file.is_symlink() or file.stat().st_size>16*1024*1024:raise ValueError(code)
                    shutil.copyfile(file,folder/file.name)

def combine(folder,target):
    target.mkdir(exist_ok=True,parents=True)
    records={};dates=set();cities=[bytearray() for _ in range(4096)]
    for code in REGIONS:
        meta=json.loads((folder/(code+'.json')).read_bytes())
        dates.add(meta['date'])
        if meta['code']!=code or not all(0<meta[k]<5000000 for k in ('c','s','h')):raise ValueError(code)
        counts={'s':0,'h':0,'c':0}
        for row in (folder/(code+'.cities')).read_text().splitlines():
            kind,oid,name,ty,area=row.split('\t')
            if kind!='c' or not oid.isdecimal() or len(name)>240 or re.search('[<>\x00-\x08]',row):raise ValueError(code)
            key=re.sub(r'^г\.(?=\w)|^(город|г\.?|поселок|село|пгт|пос\.?|деревня|станица|д\.|с\.|п\.) +','',name.lower().replace('ё','е').strip())
            key=re.sub('[\\s‐‑–—-]+',' ',key)
            if key=='спб' or key=='с петербург':key='санкт петербург'
            bucket=int(hashlib.sha256(key[:2].encode()).hexdigest()[:3],16)
            cities[bucket].extend((code+'\t'+row[2:]+'\n').encode())
            counts['c']+=1
        data=(folder/(code+'.dhr')).read_bytes()
        offsets=struct.unpack_from('>4097I',data,8)
        if data[:8]!=b'DHREG01\n' or offsets[0]!=16396 or offsets[-1]!=len(data):raise ValueError(code)
        for start,end in zip(offsets,offsets[1:]):
            if start==end:continue
            if end<start:raise ValueError('offset')
            decoder=zlib.decompressobj()
            block=decoder.decompress(data[start:end],8388609)
            if not decoder.eof or decoder.unused_data or len(block)>8388608 or b'<' in block or b'>' in block:raise ValueError('page')
            counts['h']+=block.count(b'\nh\t')+int(block.startswith(b'h\t'))
            counts['s']+=block.count(b'\ns\t')+int(block.startswith(b's\t'))
        if any(meta[k]!=v for k,v in counts.items()):raise ValueError('Incomplete data '+code)
        (target/(code+'.dhr')).write_bytes(data)
        records[code]=counts
    if len(dates)!=1 or len(records)!=89:raise ValueError('Mixed or missing versions')
    date=dates.pop()
    if not re.fullmatch(r'20\d\d-\d\d-\d\d',date):raise ValueError('date')
    totals={k:sum(r[k] for r in records.values()) for k in ('c','s','h')}
    if totals['c']<150000 or totals['s']<1000000 or totals['h']<25000000:raise ValueError(totals)
    with (target/'cities.dhr').open('wb') as f:
        f.seek(16396);offsets=[]
        for data in cities:
            offsets.append(f.tell())
            if len(data)>8388608:raise ValueError('cities')
            if data:f.write(zlib.compress(data,7))
        offsets.append(f.tell());f.seek(0)
        f.write(b'DHREG01\n'+struct.pack('>4097I',*offsets))
    files={p.stem:[p.stat().st_size,hashlib.sha256(p.read_bytes()).hexdigest()] for p in sorted(target.glob('*.dhr'))}
    if len(files)!=90:raise ValueError('Extra files')
    meta=dict(v='gar1',date=date,files=files,**totals)
    print(date,totals,sum(s[0] for s in files.values()))
    (target/'gar.json').write_text(json.dumps(meta,separators=(',',':')))

def sign(target,key):
    data=(target/'gar.json').read_bytes()
    sig=subprocess.check_output(['openssl','dgst','-sha256','-sign',str(key)],input=data)
    raw=base64.b64encode(data)+b'.'+base64.b64encode(sig)
    (target/'gar.txt').write_bytes(raw)
    verify(target)
    (target/'gar.json').unlink()

def verify(target):
    data,sig=[base64.b64decode(v,validate=True) for v in (target/'gar.txt').read_bytes().split(b'.')]
    with tempfile.TemporaryDirectory() as temp:
        f=Path(temp)/'sig';f.write_bytes(sig)
        subprocess.run(['openssl','dgst','-sha256','-verify',str(PUB),'-signature',str(f)],input=data,check=True)
    body=json.loads(data)
    if body['v']!='gar1' or set(body['files'])!=set(REGIONS+['cities']):raise ValueError('format')
    for code,(size,digest) in body['files'].items():
        f=target/(code+'.dhr')
        if f.is_symlink() or f.stat().st_size!=size or hashlib.sha256(f.read_bytes()).hexdigest()!=digest:raise ValueError(code)
    print('GAR',body['date'],body['h'])
    return body['date']
if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('target',type=Path)
    cli.add_argument('--local',type=Path)
    cli.add_argument('--sign',type=Path)
    cli.add_argument('--verify',action='store_true')
    a=cli.parse_args()
    if a.verify:verify(a.target)
    elif a.sign:sign(a.target,a.sign)
    elif a.local:combine(a.local,a.target)
    else:
        with tempfile.TemporaryDirectory() as d:
            collect(Path(d))
            combine(Path(d),a.target)
