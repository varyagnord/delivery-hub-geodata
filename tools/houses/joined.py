"""GAR × OpenStreetMap. Only unique, region-scoped, complete address keys can receive a coordinate."""
from pathlib import Path
import math,collections,concurrent.futures,hashlib,struct,subprocess,re,sys,tempfile,json,zlib
from gar_regions import REGIONS
from gar_combine import combine,collect
from check_public import verify as osm_snapshot,ROOTS
PUB=Path('src/data/osm/atlas.pub')
def keys(kind,labels):
    rows=list(dict.fromkeys(labels))
    if not rows:return {}
    if any(b'\n' in s or b'\r' in s or b'\t' in s or len(s)>1024 for s in rows):raise ValueError('Unsafe address')
    body=b''.join(kind+s+b'\n' for s in rows)
    out=subprocess.check_output(['php','-d','display_errors=stderr',str(Path(__file__).with_name('join_keys.php'))],input=body)
    values=out.split(b'\n')
    if len(values)!=len(rows)+1 or values[-1]:raise ValueError('Bad key output')
    return dict(zip(rows,values))

def pages(file,base=8,n=4096):
    data=file.read_bytes()
    if data[:8]!=(b'DHREG01\n' if base==8 else b'DHADR01\n'):raise ValueError(file)
    offsets=struct.unpack_from('>'+str(n+1)+'I',data,base)
    if offsets[0]!=base+(n+1)*4 or offsets[-1]!=len(data):raise ValueError('Offsets')
    for a,b in zip(offsets,offsets[1:]):
        if a==b:yield [];continue
        d=zlib.decompressobj();raw=d.decompress(data[a:b],8388609)
        if b<a or not d.eof or d.unused_data or len(raw)>8388608:raise ValueError('Oversized page')
        yield raw.splitlines()

def pack(file,blocks):
    offsets=[]
    with file.open('wb') as f:
        f.seek(16396)
        for block in blocks:
            offsets.append(f.tell())
            if len(block)>8388608:raise ValueError('Page overflow')
            if block:f.write(zlib.compress(block,5))
        offsets.append(f.tell())
        if len(offsets)!=4097 or f.tell()>32*1024*1024:raise ValueError('File size '+file.name)
        f.seek(0);f.write(b'DHREG02\n'+struct.pack('>4097I',*offsets))

def split_osm(folder,atlas,work):
    names={json.loads((folder/(c+'.json')).read_bytes())['title'].encode():c for c in REGIONS}
    regions={k:names[label] for label,k in keys(b'z',names).items()}
    if len(regions)!=89 or b'' in regions:raise ValueError('Duplicate regions')
    streams={z:(work/(code+'.osm')).open('wb') for z,code in regions.items()}
    unknown=collections.Counter()
    try:
        for page in pages(atlas,1024,65536):
            for line in page:
                t,s,ty,z,_,n,post,y,x=line.split(b'\t')
                if not ty:continue
                if z not in streams:unknown[z]+=1;continue
                streams[z].write(b'\t'.join((t,s,ty,n,post,y,x))+b'\n')
    finally:
        for f in streams.values():f.close()
    print('No region match',unknown,flush=True)

def nearby(samples,town,pc,y,x):
    # The source uses hundred-thousandths of a degree. Three unique reference
    # positions must already exist in the baseline. Never chain new matches.
    scale=math.cos(math.radians(y/100000))
    found=set()
    for cy in range(y//300-1,y//300+2):
        for cx in range(x//3200-1,x//3200+2):
            for point in samples.get((town,pc,cy,cx),()):
                lat,lon=point
                if point!=(y,x) and math.hypot(lat-y,(lon-x)*scale)*1.112 <= 300:
                    found.add(point)
                    if len(found)==3: return True
    return False

def build_region(args):
    folder,work,target,code=args
    meta=json.loads((folder/(code+'.json')).read_bytes())
    cityrows=[line.split(b'\t') for line in (folder/(code+'.cities')).read_bytes().splitlines()]
    names=keys(b'c',(r[2] for r in cityrows))
    cities={r[1]:names[r[2]] for r in cityrows}
    frequency=collections.Counter(cities.values())
    if len(cities)!=meta['c']:raise ValueError('Duplicate place')
    with (target/(code+'.towns')).open('wb') as f:
        for r in cityrows:f.write(b'\t'.join([code.encode(),*r[1:],names[r[2]]])+b'\n')
    labels=set();numbers=set()
    path=folder/(code+'.dhr')
    for block in pages(path):
        for row in block:
            (labels if row[0]==115 else numbers).add(row.rsplit(b'\t',1)[1])
    streets=keys(b's',sorted(labels));nums=keys(b'h',sorted(numbers))
    # A missing type, namesake, or ambiguous street cannot establish a unique GAR object.
    roads={};indexes={};places={}
    for block in pages(path):
        for row in block:
            if row[0]!=115:continue
            _,place,road,label=row.split(b'\t')
            places[road]=place
            town=cities[place];name,kind=streets[label].split(b'\t')
            # The direct lookup contains the full key, not just its hash. Keep the
            # sorted house run with its street so lookup requires one regional page.
            tag=town+b'\t'+name
            bucket=int(hashlib.sha256(tag).hexdigest()[:3],16)
            indexes[road]=(bucket,b'\t'.join([b'r',tag,kind,road,place,label,b'1' if frequency[town]!=1 else b'0']))
            if not town or not kind or not name or frequency[town]!=1:continue
            key=(town,name,kind)
            roads[key]=None if key in roads else road
    osm={}
    with (work/(code+'.osm')).open('rb') as f:
        for line in f:
            town,name,kind,n,post,y,x=line.rstrip(b'\n').split(b'\t')
            road=roads.get((town,name,kind))
            if not road or not n:continue
            if not 4000000<=int(y)<=8500000 or abs(int(x))>18000000 or not re.fullmatch(rb'(?:[1-9]\d{5})?',post):raise ValueError('Bad coordinate')
            k=(road,n);value=(post,y,x)
            # Multiple independent positions are not a confidence score. Never pick the first.
            if k in osm and osm[k]!=value:osm[k]=None
            else:osm[k]=value
    ids=(folder/(code+'.ids')).read_bytes()
    if len(ids)!=meta['h']*4:raise ValueError('ID count '+code)
    stream=struct.iter_unpack('>I',ids)
    stats=collections.Counter()
    def blocks():
        chunks=[bytearray() for _ in range(4096)]
        samples=collections.defaultdict(list)
        pending=collections.defaultdict(list)
        for idx,page in enumerate(pages(path)):
            rows=[];seen=set();dupes=set()
            for row in page:
                if row[0]==115:
                    chunks[idx].extend(row+b'\t'+streets[row.rsplit(b'\t',1)[1]]+b'\n');continue
                _,road,post,house=row.split(b'\t')
                oid=next(stream)[0]
                if not oid:raise ValueError('Missing OBJECTID')
                number=nums[house];k=(road,number)
                if number and k in seen:dupes.add(k)
                seen.add(k)
                rows.append((row+b'\t'+str(oid).encode(),k,post,house))
            last=None
            for row,k,post,house in rows:
                if last!=k[0]:
                    last=k[0];bucket,label=indexes[last]
                    out=chunks[bucket];out.extend(label+b'\n')
                if k in dupes:q=b'X'
                elif k not in osm:q=b'0'
                else:
                    v=osm[k]
                    if v is None:q=b'X'
                    elif v[0] and post!=b'0' and v[0]!=post:
                        # Keep it blocked until all independent baseline positions are known.
                        q=b'?'
                    else:
                        if post!=b'0':
                            y,x=int(v[1]),int(v[2])
                            samples[places[k[0]],post,y//300,x//3200].append((y,x))
                        q=b'2' if v[0] and post==v[0] else b'1'
                        q+=b'\t'+v[1]+b'\t'+v[2]
                stats[q[:1].decode()]+=1
                normalized=b'' if k[1]==house else (k[1] or b'-')
                out.extend(row+b'\t'+normalized+b'\t')
                if q==b'?':
                    pending[bucket].append((len(out),places[k[0]],post,v[1],v[2]))
                    q=b'X'
                out.extend(q+b'\n')
        # Preserve joined1 compatibility. Address-only matches never overwrite the GAR
        # postcode. A newly admitted position must never corroborate another candidate.
        stats['X']+=stats.pop('?',0)
        for bucket,chunk in enumerate(chunks):
            if bucket not in pending:
                yield chunk
                continue
            start=0;result=bytearray()
            for offset,place,pc,y,x in pending[bucket]:
                if chunk[offset]!=88:raise ValueError('Bad house offset')
                if nearby(samples,place,pc,int(y),int(x)):
                    result.extend(chunk[start:offset])
                    result.extend(b'1\t'+y+b'\t'+x)
                    start=offset+1
                    stats['N']+=1;stats['X']-=1
            result.extend(chunk[start:])
            yield result
    pack(target/(code+'.dhr'),blocks())
    if next(stream,None) is not None or sum(stats.values())!=meta['h']:raise ValueError('Invalid house count')
    print(code,dict(stats),flush=True)
    return stats

def assemble(folder,atlas,target,meta,parallel=3,supp=None):
    target.mkdir(exist_ok=True,parents=True)
    with tempfile.TemporaryDirectory() as d:
        work=Path(d)
        split_osm(folder,atlas/'ru.dha',work)
        totals=collections.Counter()
        with concurrent.futures.ProcessPoolExecutor(parallel) as pool:
            for stats in pool.map(build_region,[(folder,work,target,c) for c in REGIONS]):totals+=stats
        if supp:
            import enrich
            with (atlas/'ru.dha').open('rb') as f:header=json.loads(f.read(1024)[8:])
            meta.update(osm=header['date'],linked=totals['1']+totals['2']+totals['N'],postal=totals['2'])
            enrich.run(folder,work,target,supp,meta,parallel)
            import controls
            controls.audit(target,meta=meta)
    blocks=[bytearray() for _ in range(4096)]
    for code in REGIONS:
        p=target/(code+'.towns')
        for row in p.read_bytes().splitlines():
            key=row.rsplit(b'\t',1)[1].decode()
            bucket=int(hashlib.sha256(key[:2].encode()).hexdigest()[:3],16)
            blocks[bucket].extend(row+b'\n')
            exact=int(hashlib.sha256(('='+key).encode()).hexdigest()[:3],16)
            blocks[exact].extend(b'='+row+b'\n')
        p.unlink()
    pack(target/'cities.dhr',blocks)
    with (atlas/'ru.dha').open('rb') as f:osm=json.loads(f.read(1024)[8:])
    meta.update(v='joined1',osm=osm['date'],atlas=hashlib.sha256((atlas/'ru.dha').read_bytes()).hexdigest(),
                nearby=totals['N'],conflicts=totals['X'])
    if not supp:meta.update(linked=totals['1']+totals['2']+totals['N'],postal=totals['2'])
    files={p.stem:[p.stat().st_size,hashlib.sha256(p.read_bytes()).hexdigest()] for p in sorted(target.glob('*.dhr'))}
    meta['files']=files
    if len(files)!=90 or sum(totals.values())!=meta['h'] or meta['linked']<3000000:raise ValueError('Coverage '+str(totals))
    print('Linked catalogue',meta['date'],meta['osm'],totals,'bytes',sum(s[0] for s in files.values()),flush=True)
    (target/'gar.json').write_text(json.dumps(meta,separators=(',',':')))

def validate(target):
    import base64
    data,sig=[base64.b64decode(v,validate=True) for v in (target/'gar.txt').read_bytes().split(b'.')]
    with tempfile.TemporaryDirectory() as tmp:
        path=Path(tmp)/'sig';path.write_bytes(sig)
        subprocess.run(['openssl','dgst','-sha256','-verify',str(PUB),'-signature',str(path)],input=data,check=True)
    m=json.loads(data)
    if m['v']!='joined1' or list(m['files'])!=REGIONS+['cities'] or not 0<m['postal']<=m['linked']<=m['h']:raise ValueError('Not a joined release')
    for c,(length,digest) in m['files'].items():
        p=target/(c+'.dhr')
        if p.is_symlink() or p.stat().st_size!=length or not 16396<=length<=33554432 or hashlib.sha256(p.read_bytes()).hexdigest()!=digest:raise ValueError(c)
    print('Verified',m['date'],m['osm'],m['linked'])
    return m

def sign(target,key):
    import base64
    data=(target/'gar.json').read_bytes()
    sig=subprocess.check_output(['openssl','dgst','-sha256','-sign',str(key)],input=data)
    raw=base64.b64encode(data)+b'.'+base64.b64encode(sig)
    if len(raw)>20000:raise ValueError('Large manifest')
    (target/'gar.txt').write_bytes(raw)
    validate(target)
    (target/'gar.json').unlink()

def build(target):
    with tempfile.TemporaryDirectory() as tmp:
        data=Path(tmp);atlas=data/'atlas';atlas.mkdir()
        osm=json.loads(osm_snapshot(ROOTS[0],atlas))
        folder=data/'src';folder.mkdir()
        collect(folder,ids=True)
        combine(folder,data/'legacy')
        meta=json.loads((data/'legacy/gar.json').read_bytes())
        if meta['date']<"2026-12-25" or osm['date']<"2026-12-31":raise ValueError('Stale upstream')
        supp=data/'evidence'
        subprocess.run(['git','clone','-q','--depth=1','--branch','evidence','--single-branch',
            'https://github.com/varyagnord/delivery-hub-geodata.git',str(supp)],check=True)
        assemble(folder,atlas,target,meta,3,supp)
        check=json.loads((target/'gar.json').read_bytes())
        if check['atlas']!=osm['files'][0]['sha256'] or check['osm']!=osm['date']:raise ValueError('Mixed OSM version')

if __name__=='__main__':
    cmd=sys.argv[1];target=Path(sys.argv[2])
    if cmd=='build':build(target)
    elif cmd=='sign':sign(target,sys.argv[3])
    elif cmd=='check':
        m=validate(target)
        if len(sys.argv)>3:
            old=validate(Path(sys.argv[3]))
            import gate
            gate.run(target,Path(sys.argv[3]),m,old)
    else:raise ValueError(cmd)
