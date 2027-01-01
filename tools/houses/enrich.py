"""Conservative second pass over joined1. Conflicts are final. Hints never become house points."""
from collections import Counter,defaultdict
from pathlib import Path
import concurrent.futures,gzip,hashlib,json,math,re,struct,sys,zlib
from providers import OSM,BUILDINGS
from joined import REGIONS,keys,nearby,pack

ISO=dict(zip(REGIONS,('AD BA BU AL DA IN KB KL KC KR KO ME MO SA SE TA TY UD KK CE CU ALT KDA KYA PRI STA KHA '
 'AMU ARK AST BEL BRY VLA VGG VLG VOR IVA IRK KGD KLU KAM KEM KIR KOS KGN KRS LEN LIP MAG MOS MUR NIZ NGR NVS '
 'OMS ORE ORL PNZ PER PSK ROS RYA SAM SAR SAK SVE SMO TAM TVE TOM TUL TYU ULY CHE ZAB YAR MOW SPE YEV NEN KHM CHU YAN 90 91 92 93 94 95').split()))
ESTATE='двлд. '.encode()
def pages(path):
    data=path.read_bytes()
    if data[:8]!=b'DHREG02\n':raise ValueError('Regional format')
    idx=struct.unpack_from('>4097I',data,8)
    for a,b in zip(idx,idx[1:]):
        yield zlib.decompress(data[a:b]).splitlines() if a!=b else []

def unique(table,key,value):
    table[key]=value if table.get(key,value)==value else None

def records(path):
    for page in pages(path):
        road=None
        for line in page:
            if line[:2]==b'r\t':
                road=line.split(b'\t')
            elif line[:2]==b'h\t':
                h=line.split(b'\t')
                if not road or h[1]!=road[4]:raise ValueError('Parent ID')
                yield road,h

def dist(a,b):
    return math.hypot(a[0]-b[0],(a[1]-b[1])*math.cos(math.radians(a[0]/100000)))*1.112

def history(folder,code):
    labels=[s.split(b'\t') for s in (folder/(code+'.history')).read_bytes().splitlines()]
    names=defaultdict(set)
    for kind in (b'c',b's'):
        normalized=keys(kind,(n for k,i,n in labels if k==kind))
        for k,i,n in labels:
            if k!=kind or not normalized[n] or not i.isdigit():continue
            names[k,i].add(normalized[n])
    return names

def source(root,code):
    name=ISO[code]
    for line in OSM.read(root,name):
        t,s,ty,n,pc,y,x,k,ref,oy,ox=line.split(b'\t')
        if not (4000000<=int(y)<=8500000 and abs(int(x))<=18000000 and re.fullmatch(rb'[nwr][0-9]+',ref)
                and re.fullmatch(rb'(?:[1-9][0-9]{5})?',pc) and k in (b's',b'a',b'r',b'p')):raise ValueError('Invalid evidence')
        yield (t,s,ty,n),(pc,int(y),int(x),k,ref, (int(oy),int(ox)) if oy else None)

def link(args):
    folder,osm,target,supp,code=args
    path=target/(code+'.dhr')
    six=code>='90'
    stats=Counter()
    # Full administrative parent IDs are retained even when two villages share a name.
    roads={};freq={};aliases={};old=history(folder,code)
    for page in pages(path):
        for row in page:
            if row[:2]!=b'r\t':continue
            _,t,s,ty,rd,city,label,dup=row.split(b'\t')
            roads[rd]=(t,s,ty,city,dup)
            unique(freq,(t,s,ty),rd)
            if dup!=b'0' or not ty:continue
            for alt in old.get((b's',rd),()):
                street,kind=alt.split(b'\t')
                if kind==ty and street!=s:unique(aliases,(t,street,ty),rd)
            for alt in old.get((b'c',city),()):
                if alt!=t:unique(aliases,(alt,s,ty),rd)
    extra={};correction={};primary={}
    for key,v in source(supp,code):
        if v[5]:unique(correction,key,v)
        if six or v[3]!=b's':unique(extra,key,v)
    del old
    catalogue={}
    for line in BUILDINGS.read(supp,code):
        t,s,ty,n,y,x,ref=line.split(b'\t')
        if not ref.isdigit() or not (4000000<=int(y)<=8500000 and abs(int(x))<=18000000):raise ValueError('Outline position')
        key=t,s,ty,n
        if key in catalogue:catalogue[key]=None
        else:catalogue[key]=(b'',int(y),int(x),b'b',b'b'+ref,None)
    roadpoints=defaultdict(list)
    for key,v in catalogue.items():
        if key not in extra:extra[key]=v
    # Only keep legacy atlas keys needed for namesakes, historical addresses and estates.
    with (osm/(code+'.osm')).open('rb') as f:
        for line in f:
            t,s,ty,n,p,y,x=line.rstrip(b'\n').split(b'\t')
            addr=t,s,ty
            rd=freq.get(addr)
            if addr not in freq and aliases.get(addr):
                r=aliases[addr]
                if freq.get(roads[r][:3])==r:
                    unique(extra,(*roads[r][:3],n),(p,int(y),int(x),b'h',b'gar'+r,None))
            if addr in freq and (not rd or roads[rd][4]==b'1' or n.isdigit() or (*addr,n) in extra):
                unique(primary,(*addr,n),(p,int(y),int(x),b'd',b'atlas',None))
    base=defaultdict(list);occupied=set();pending={};shifts={};estates={};blocked=set()
    townpoints=defaultdict(list);by_point=Counter()
    for r,h in records(path):
        _,t,s,ty,rd,city,_,dup=r
        _,_,pc,house,oid,num,state,*xy=h
        num=num or house
        stats['total']+=1
        key=t,s,ty,num
        if not ty and rd==city and dup==b'0':key=t,b'',b'@',num
        if num==b'-' and house.startswith(ESTATE):
            no=house[len(ESTATE):]
            if no.isdigit() and len(no)<=5 and dup==b'0' and ty and pc!=b'0' and freq.get((t,s,ty))==rd and state==b'0':
                unique(estates,(rd,no),(oid,city,pc,(t,s,ty,no)))
        else:
            if num.isdigit():blocked.add((rd,num))
            elif num==b'-':blocked.add((rd,house.split()[-1]))
        if xy:
            point=tuple(map(int,xy));v=correction.get(key)
            if v and v[5]==point and dist(point,v[1:3])<=45 and v[1:3]!=point:
                point=v[1:3];shifts[oid]=point;stats['surface']+=1
            occupied.add(point);townpoints[city].append(point)
            if catalogue:
                roadpoints[rd].append(point)
                if catalogue.get(key):
                    stats['control']+=1
                    if dist(point,catalogue[key][1:3])>100:stats['outlier']+=1
            if pc!=b'0':base[city,pc,point[0]//300,point[1]//3200].append(point)
            stats['baseline']+=1
        if num==b'-' or not key[2]:continue
        if key not in extra and (dup!=b'1' or key not in primary):continue
        if state!=b'0' or key in pending or (dup!=b'1' and key[2]!=b'@' and freq.get(key[:3])!=rd):
            pending[key]=None;continue
        v=extra.get(key) if key in extra else primary.get(key)
        if not v:continue
        if key in primary and (primary[key] is None or primary[key][1:3]!=v[1:3]):continue
        p,y,x,k,ref,_=v
        if p and pc!=b'0' and p!=pc:continue
        if k!=b'b' and catalogue.get(key) and dist((y,x),catalogue[key][1:3])>75:continue
        if k==b'b':
            if dup!=b'0' or pc==b'0' or key in primary:continue
            reason='building'
        elif dup==b'1':
            if not p or pc!=p:continue
            reason='namesake'
        elif key[2]==b'@':
            if pc==b'0':continue
            reason='place'
        elif six:reason='regional'
        elif k==b'h':reason='history'
        elif k==b'r':reason='relation'
        elif k==b'a':reason='alias'
        elif k==b'p':reason='territory'
        else:continue
        pending[key]=(oid,city,pc,v,reason,rd)
    support=defaultdict(set)
    for candidate in pending.values():
        if not candidate:continue
        oid,city,pc,(p,y,x,k,ref,_),reason,rd=candidate
        by_point[y,x]+=1
        if reason in ('regional','place','namesake') and (y,x) not in occupied:
            support[city,None if reason=='regional' else pc,y//300,x//3200].add((y,x))
    # A building mapped to multiple addresses cannot corroborate any of them.
    for cell in support: support[cell]={pos for pos in support[cell] if by_point[pos]==1}
    adds={};hints={};proof=[]
    for candidate in pending.values():
        if not candidate:continue
        oid,city,pc,(p,y,x,k,ref,_),reason,rd=candidate
        if by_point[y,x]!=1 or (y,x) in occupied:continue
        if reason in ('regional','place','namesake'):
            if not nearby(support,city,None if reason=='regional' else pc,y,x):continue
        elif pc==b'0' or not nearby(base,city,pc,y,x):continue
        if reason=='building':
            # Archive outlines need independent current neighbours on the SAME street.
            if stats['control']<500 or stats['outlier']>stats['control']*.006:continue
            if len({pos for pos in roadpoints[rd] if dist((y,x),pos)<180})<2:continue
            if any(dist((y,x),pos)<6 for pos in roadpoints[rd]):continue
        adds[oid]=(b'2' if pc==p else b'1',y,x)
        if pc==p:stats['postalAdd']+=1
        stats[reason]+=1;townpoints[city].append((y,x))
        proof.append((oid,reason.encode(),k,ref))
    for key,val in estates.items():
        if not val or key in blocked:continue
        oid,city,pc,address=val
        match=primary.get(address)
        if match and match[0]==pc and nearby(base,city,pc,*match[1:3]):
            hints[oid]=match[1:3];stats['estates']+=1
    # Centroids are hints only. A legacy reader simply ignores the new record types.
    centers=defaultdict(list)
    for city,points in townpoints.items():
        if len(points)<3:continue
        y,x=[sorted(axis)[len(points)//2] for axis in zip(*points)]
        if sum(dist((y,x),p)<25000 for p in points)<.8*len(points):continue
        centers[int(city)%4096].append(b't\t'+city+b'\t%d\t%d\n'%(y,x))
    def output():
        for i,page in enumerate(pages(path)):
            block=bytearray()
            for row in page:
                if row[:2]==b'h\t':
                    h=row.split(b'\t');oid=h[4]
                    if oid in adds:
                        if h[6]!=b'0':raise ValueError('Overwrite')
                        state,y,x=adds[oid]
                        row=row[:-1]+state+b'\t%d\t%d'%(y,x)
                    elif oid in shifts:row=b'\t'.join(h[:7])+b'\t%d\t%d'%shifts[oid]
                    elif oid in hints:block.extend(b'u\t'+oid+b'\t%d\t%d\n'%hints[oid])
                block.extend(row+b'\n')
            for item in sorted(centers[i]):block.extend(item)
            yield block
    stats['added']=len(adds);stats['linked']=stats['baseline']+len(adds)
    if not stats['linked'] or (six and stats['linked']<200):raise ValueError((code,stats))
    temp=path.with_suffix('.tmp')
    pack(temp,output());temp.replace(path)
    (target/(code+'.proof.gz')).write_bytes(gzip.compress(b''.join(b'\t'.join(row)+b'\n' for row in sorted(proof)),mtime=0))
    print(code,dict(stats),flush=True)
    return code,stats

def run(folder,osm,target,supp,meta,parallel):
    info=json.loads((supp/'sources.json').read_bytes())
    if info['date']!=meta['osm'] or set(info['files'])!=set(ISO.values()):raise ValueError('Inconsistent OSM editions')
    totals=Counter();regions={}
    with concurrent.futures.ProcessPoolExecutor(parallel) as pool:
        for code,stats in pool.map(link,[(folder,osm,target,supp,c) for c in REGIONS]):
            totals+=stats;regions[code]=[stats['linked'],stats['total']]
    if totals['baseline']!=meta['linked'] or totals['total']!=meta['h']:raise ValueError('Baseline mismatch')
    meta.update(linked=totals['linked'],postal=meta['postal']+totals['postalAdd'],coverage=regions,
        quality=dict(totals),sources=hashlib.sha256((supp/'sources.json').read_bytes()+(supp/'buildings.json').read_bytes()).hexdigest())
    if totals['control']<500000 or totals['outlier']>totals['control']*.03:raise ValueError('Building control '+str(totals))
    print('Extended',totals,flush=True)
