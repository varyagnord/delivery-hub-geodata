"""Refuse regressions before release. Validate every linked coordinate and measure actual block lookup."""
from collections import Counter
import json,sys,resource,hashlib,time,statistics,zlib,struct,math
from pathlib import Path
from enrich import REGIONS,records,dist

def assess(code,root,previous,stats):
    oldpath=previous/(code+'.dhr');path=root/(code+'.dhr')
    before={h[4]:tuple(map(int,h[7:])) for _,h in records(oldpath) if h[7:]}
    stats['old']+=len(before)
    found=count=0
    for r,h in records(path):
        count+=1
        if h[6] in (b'0',b'X') and len(h)==7:continue
        if h[6] not in (b'1',b'2') or len(h)!=9 or not h[4].isdigit():raise ValueError('Bad link')
        y,x=int(h[7]),int(h[8])
        if not (4000000<=y<=8500000 and abs(x)<=18000000):raise ValueError('Outside coordinate range')
        found+=1
        prev=before.pop(h[4],None)
        if prev and prev!=(y,x):
            moved=dist(prev,(y,x));stats['moved']+=1
            if moved>100:stats['far']+=1
    stats['lost']+=len(before)
    return found,count

def bench(root):
    # Fixed pages of large and small regions. Charge the real zlib decompression and line split.
    batch=[];sizes=[]
    for code in ('50','77','83','54','65','91','93'):
        data=(root/(code+'.dhr')).read_bytes()
        idx=struct.unpack_from('>4097I',data,8)
        for i in range(0,4096,29):
            row=data[idx[i]:idx[i+1]]
            if row:batch.append(row);sizes.append(len(row))
    values=[]
    for _ in range(5):
        start=time.perf_counter_ns()
        for row in batch:zlib.decompress(row).splitlines()
        values.append((time.perf_counter_ns()-start)/1000000/len(batch))
    return statistics.median(values),statistics.mean(sizes)

def run(root,previous,meta,old):
    if any(old[k]>meta[k] for k in ('date','osm')):raise ValueError('Snapshot regression')
    if 'coverage' not in meta:raise ValueError('No quality report')
    stats=Counter()
    for c in REGIONS:
        count,total=assess(c,root,previous,stats)
        if [count,total]!=meta['coverage'][c] or not 0<count<=total:raise ValueError('Coverage '+c)
        if 'coverage' in old and count<old['coverage'][c][0]*.98:raise ValueError('Regional regression '+c)
    print('Compared',dict(stats),flush=True)
    if stats['old']!=old['linked'] or meta['linked']<old['linked']*.999 or stats['lost']>old['linked']*.005 or stats['far']>old['linked']*.0002:
        raise ValueError('Unexpected lost or moved buildings')
    if meta['date']==old['date'] and meta['osm']==old['osm'] and (stats['lost'] or stats['far']):raise ValueError('Same snapshot changed')
    if sum(f[0] for f in meta['files'].values())>1.10*sum(f[0] for f in old['files'].values()):raise ValueError('Footprint regression')
    a,oldbytes=bench(previous);b,newbytes=bench(root)
    peak=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print('Read milliseconds per block',a,b,'bytes',oldbytes,newbytes,'peak KiB',peak,flush=True)
    if b>max(a*1.6,a+.015) or newbytes>oldbytes*1.4 or peak>3500000:raise ValueError('Regional lookup regression')
