"""Audit-only OpenAddresses inputs. Keep all raw coordinates out of the signed distribution."""
import csv,io,zipfile,tempfile,statistics,subprocess,sys,json,math,os
from pathlib import Path
from collections import Counter
from providers import CONTROL
from enrich import records,unique,dist
from joined import keys

def rows(code,stream):
    for r in csv.DictReader(stream):
        if code=='54':
            parts=r['Address'].rsplit(', ',1)
            if len(parts)!=2 or not r.get('FiasCode'):continue
            street,n=parts
            town=r['CityName'];pc=r['Postcode'];lat,lon=r['centroid_lat'],r['centroid_lon']
        else:
            town,street=r['CityParsed'],r['StreetParsed']
            n=r['Housenumber']+('к'+r['Unit'] if r['Unit'] else '')+('с'+r['Building'] if r['Building'] else '')
            pc='';lat,lon=r['lat'],r['lon']
        if not town or not street or not n or not lat or not lon or not (40<float(lat)<85 and 19<float(lon)<180):continue
        if any(len(s)>240 or set(s)&set('\n\r\t<>') for s in [town,street,n]):continue
        yield town.encode(),street.encode(),n.encode(),pc.encode(),round(float(lat)*100000),round(float(lon)*100000)

def check(root,code,stream,meta=None):
    batch=list(rows(code,stream))
    c=keys(b'c',(r[0] for r in batch));s=keys(b's',(r[1] for r in batch));n=keys(b'h',(r[2] for r in batch))
    index={}
    for town,street,no,pc,y,x in batch:
        if not n[no] or s[street].endswith(b'\t'):continue
        unique(index,(c[town],s[street],n[no]),(pc,y,x))
    measured={};changed=set()
    import gzip
    with gzip.open(root/(code+'.proof.gz'),'rb') as f:changed={line.split(b'\t')[0] for line in f}
    for r,h in records(root/(code+'.dhr')):
        k=(r[1],r[2]+b'\t'+r[3],h[5] or h[3])
        v=index.get(k)
        if not v or r[7]!=b'0' or (v[0] and h[2]!=v[0]) or len(h)!=9:continue
        unique(measured,k,(h[4],dist(v[1:],tuple(map(int,h[7:])))))
    hits=[v for v in measured.values() if v]
    if len(hits)<20000:raise ValueError('Small reference set')
    for label,ds in [('all',[d for oid,d in hits]),('new',[d for oid,d in hits if oid in changed])]:
        if not ds:continue
        outliers=sum(i>100 for i in ds)
        print('Control',code,label,len(ds),'median m',round(statistics.median(ds),2),'within 25 m',sum(i<=25 for i in ds),'over 100 m',outliers,flush=True)
        if len(ds)>100 and (outliers>.03*len(ds) or statistics.median(ds)>20):raise ValueError('Control regression '+code)

    if meta is not None:
        reject={oid for oid,d in hits if oid in changed and d>100}
        if not reject:return
        from joined import pack
        from enrich import pages
        proof=root/(code+'.proof.gz')
        keep=[]
        for line in gzip.decompress(proof.read_bytes()).splitlines(True):
            oid,reason,*other=line.split(b'\t')
            if oid not in reject:keep.append(line);continue
            meta['quality'][reason.decode()]-=1
        proof.write_bytes(gzip.compress(b''.join(keep),mtime=0))
        data=root/(code+'.dhr')
        def filtered():
            for page in pages(data):
                out=bytearray()
                for line in page:
                    if line[:2]==b'h\t':
                        row=line.split(b'\t')
                        if row[4] in reject:
                            if row[6]==b'2':meta['postal']-=1;meta['quality']['postalAdd']-=1
                            line=b'\t'.join(row[:6]+[b'0'])
                    out.extend(line+b'\n')
                yield out
        tmp=data.with_suffix('.tmp')
        pack(tmp,filtered());tmp.replace(data)
        meta['quality']['added']-=len(reject)
        meta['quality']['linked']-=len(reject)
        meta['linked']-=len(reject)
        meta['coverage'][code][0]-=len(reject)
        meta['quality']['quarantined']=meta['quality'].get('quarantined',0)+len(reject)

def audit(root,cache=None,meta=None):
    for code,source in CONTROL.items():
        if source.purpose!='audit':continue
        if cache:
            with (cache/('mow.csv' if code=='77' else 'nvs.csv')).open() as f:check(root,code,f,meta)
            continue
        with tempfile.TemporaryDirectory() as d:
            p=Path(d)/'control.zip'
            subprocess.run(['curl','-q','-fsSL','--proto','=https','--proto-redir','=https','--retry','2','--max-time','90',
                '--max-filesize','45000000',source.homepage,'-o',str(p)],check=True)
            with zipfile.ZipFile(p) as z:
                m,=[i for i in z.infolist() if i.filename.endswith('.csv') and i.file_size<150000000]
                with z.open(m) as raw:check(root,code,io.TextIOWrapper(raw,encoding='utf-8-sig'),meta)

if __name__=='__main__':audit(Path(sys.argv[1]),Path(sys.argv[2]) if len(sys.argv)>2 else None)
