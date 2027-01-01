"""Generate reproducible OSM evidence. No customer data. Code crosswalks are dataset keys only."""
import gzip, hashlib, json, math, re, sys, subprocess
from collections import defaultdict, Counter
from itertools import islice
from pathlib import Path
import numpy as np
import shapely as geo
import join
from joined import keys
from gar_regions import REGIONS
CODES={'UA-43':'91','UA-40':'92','UA-23':'90','UA-65':'95','UA-14':'93','UA-09':'94'}
FILES={'ZAP':'90','KHE':'95','DNR':'93','LNR':'94'}
BOUNDARY='https://www.geoboundaries.org/data/snapshots/64c2d8ecd0fe8481558ab931dbeeb8a5f74353ee79406e3b10576d22fb4e03ed/gbOpen/UKR/ADM1/geoBoundaries-UKR-ADM1.geojson'
DIGEST='b14da9157392cef8840ac7e99d32c28e7dff17fe181c9a98cac93902983e65d3'

def fetch(file,url,limit):
    subprocess.run(['curl','-q','-fsSL','--proto','=https','--proto-redir','=https','--max-filesize',str(limit),
        '--retry','3','--max-time','360','--connect-timeout','20',url,'-o',str(file)],check=True)

def boundary(path):
    if not path.exists():fetch(path,BOUNDARY,9000000)
    if hashlib.sha256(path.read_bytes()).hexdigest()!=DIGEST:raise ValueError('Boundary digest')
    out={}
    for f in json.loads(path.read_bytes())['features']:
        c=CODES.get(f['properties']['shapeISO'])
        if c:
            poly=geo.from_geojson(json.dumps(f['geometry']))
            out[c]=poly if poly.is_valid else geo.make_valid(poly)
            geo.prepare(out[c])
    if len(out)!=6:raise ValueError('Incomplete ADM1')
    return out

def norm(src):
    a=src.lower().replace("’","'").replace('ё','е').split()
    if a and a[0] in ('вулиця','провулок','проїзд','площа','набережна','проспект','бульвар','шосе','вул.','пров.','улица','переулок','проезд','площадь','шоссе','набережная'):
        a=a[1:]+a[:1]
    return ' '.join(a)

class Names:
    """Only explicit road aliases in the same settlement and within 150 metres."""
    def __init__(self,path,cities):
        self.index=defaultdict(list)
        centers=[]
        for line in path.open():
            name,uk,ru,old,xy=line.rstrip('\n').split('\t')
            if len(ru)>128:continue
            aliases={norm(s) for s in [name,uk,*old.split(';')]}-{'',norm(ru)}
            if not aliases:continue
            coords=[(int(x)/1e7,int(y)/1e7) for x,y in [v.split(' ') for v in xy.strip(',').split(',')]]
            shape=geo.LineString(coords)
            if not shape.is_valid:continue
            for key in aliases:self.index[key].append((len(centers),shape,ru))
            centers.append(shape.interpolate(.5,normalized=True))
        self.areas=join.containers(cities,np.array(centers,dtype=object))
    def alternate(self,name,area,point):
        if area<0:return
        found=set()
        for i,line,ru in self.index.get(name,()):
            if self.areas[i]!=area or line.distance(point)>.004:continue
            x,y=list(geo.shortest_line(point,line).coords)[-1]
            if math.hypot((x-point.x)*math.cos(math.radians(point.y)),y-point.y)*111320<=150:found.add(ru)
        if len(found)==1:return found.pop()

def records(root,prefix,borders):
    towns,zones=join.geometries(root/(prefix+'.areas'))
    byTown=join.polygons(towns)
    byZone=join.polygons(zones)
    aliases=Names(root/(prefix+'.roads'),byTown)
    with (root/(prefix+'.tsv')).open() as stream:
        while lines:=list(islice(stream,60000)):
            block=[]
            for l in lines:
                row=l.rstrip('\n').split('\t')
                if len(row)!=10 or any(len(s)>240 or '<' in s or '>' in s for s in row):continue
                y,x,city,street,num,pc,tag,ref,oy,ox=row
                key=norm(street)
                if prefix=='ru' and tag=='s' and not oy and key not in aliases.index and not (440000000<=int(y)<=465000000 and 323000000<=int(x)<=368000000):continue
                block.append((*row,key))
            if not block:continue
            pts=geo.points(np.array([(r[1],r[0]) for r in block],dtype=float)/1e7)
            town=join.containers(byTown,pts)
            region=join.containers(byZone,pts)
            for (y,x,tagged,street,no,pc,tag,ref,oy,ox,key),pt,i,j in zip(block,pts,town,region):
                code=FILES.get(prefix)
                if prefix=='ru':
                    if j<0:continue
                    code=zones[j][2]
                if code in borders and not geo.contains(borders[code],pt):continue
                city=towns[i][1] if i>=0 else tagged
                if not city and code=='92':city='Севастополь'
                if not city:continue
                if not re.fullmatch('[1-9][0-9]{5}',pc):pc=''
                if tag!='s' or code in borders or oy:
                    yield code,city,street,no,pc,y,x,tag,ref,oy,ox
                if tag=='s' and key in aliases.index:
                    alias=aliases.alternate(key,i,pt)
                    if alias:yield code,city,alias,no,pc,y,x,'a',ref,'',''

def encode(rows,sinks):
    towns=keys(b'c',(s.encode() for r in rows for s in (r[1],r[2])))
    streets=keys(b's',(r[2].encode() for r in rows))
    nums=keys(b'h',(r[3].encode() for r in rows))
    for code,city,street,no,pc,y,x,tag,ref,oy,ox in rows:
        t=towns[city.encode()];name,ty=streets[street.encode()].split(b'\t');n=nums[no.encode()]
        if not t or not n or not 400000000<=int(y)<=850000000 or abs(int(x))>1800000000:continue
        if tag=='p' and towns[street.encode()]==t:name,ty=b'',b'@'
        if not ty:continue
        def grid(v):return str(int(math.copysign((abs(int(v))+50)//100,int(v)))).encode() if v else b''
        sinks[code].write(b'\t'.join([t,name,ty,n,pc.encode(),grid(y),grid(x),tag.encode(),ref.encode(),grid(oy),grid(ox)])+b'\n')

def build(root,out,date):
    out.mkdir(exist_ok=True,parents=True)
    borders=boundary(root/'gb.geojson')
    streams={};inputs={}
    try:
        for prefix in [*FILES,'ru']:
            if not (root/(prefix+'.tsv')).exists():
                pbf=root/(prefix+'.pbf') if prefix!='ru' else root/'russia.osm.pbf'
                if prefix!='ru':fetch(pbf,'https://www.osmlab.ru/regions/RU-'+prefix+'.pbf',400000000)
                subprocess.run([str(root/'extract'),str(pbf),str(root/prefix),'evidence'],check=True)
            data=records(root,prefix,borders)
            total=0
            while rows:=list(islice(data,80000)):
                for code in set(r[0] for r in rows):
                    if not re.fullmatch('[A-Z]{2,3}|9[0-5]',code):raise ValueError(code)
                    if code not in streams:streams[code]=(root/(code+'.add')).open('wb')
                encode(rows,streams);total+=len(rows)
            print(prefix,total,flush=True)
            inputs[prefix]=subprocess.check_output(['sha256sum',str(root/(prefix+'.tsv'))]).split()[0].decode()
    finally:
        for stream in streams.values():stream.close()
    files={}
    for code in sorted(streams):
        raw=b''.join(sorted(set((root/(code+'.add')).read_bytes().splitlines(True))))
        content=gzip.compress(raw,compresslevel=5,mtime=0)
        files[code]=[hashlib.sha256(content).hexdigest(),len(raw)]
        (out/(code+'.gz')).write_bytes(content)
    if not set(CODES.values())<=files.keys() or len(files)<85:raise ValueError('Missing regions')
    (out/'sources.json').write_text(json.dumps(dict(date=date,files=files,inputs=inputs,boundary=DIGEST),sort_keys=True))

if __name__=='__main__':build(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3])
