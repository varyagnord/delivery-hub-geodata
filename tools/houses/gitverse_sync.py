"""Verify the signed GitHub release on a GitVerse runner, then mirror only catalogue assets."""
import argparse, base64, hashlib, json, os, re, subprocess, sys
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile,ZipInfo
import requests, gzip

REPO='varyagnord/delivery-hub-geodata'
API='https://api.gitverse.ru/repos/'+REPO
GH='https://github.com/'+REPO+'/releases/download/'
PUB=Path(__file__).resolve().parents[2]/'src/data/osm/atlas.pub'
MARKER='Delivery Hub · автоматическое зеркало v1'
PUBLIC_GV='https://gitverse.ru/'+REPO+'/releases/'
PUBLIC_GH='https://github.com/'+REPO+'/releases/'

def ensure(ok, text):
    if not ok: raise RuntimeError(text)

def secret():
    token=os.environ.get('DH_MIRROR_TOKEN','')
    ensure(bool(token),'GitVerse repository secret is missing')
    return token

def gv(path='',method='GET',missing=False,**options):
    r=requests.request(method,API+path,headers={'Accept':'application/vnd.gitverse.object+json;version=1',
            'Authorization':'Bearer '+secret()},timeout=(10,140),allow_redirects=False,**options)
    if r.status_code==404 and missing: return None
    if method=='DELETE' and r.status_code in (200,204): return None
    ensure(r.status_code in (200,201),'GitVerse '+path+' HTTP '+str(r.status_code))
    return r.json()

def archive_parts(url,limit):
    # The release is immutable. A connection reset loses at most one range.
    import time
    from concurrent.futures import ThreadPoolExecutor
    step=4*1024*1024
    def part(start,total=None):
        end=min(total or limit,start+step)-1
        for attempt in range(4):
            try:
                with requests.get(url,headers={'Range':f'bytes={start}-{end}','Accept-Encoding':'identity'},
                                  stream=True,timeout=(12,45)) as response:
                    match=re.fullmatch(fr'bytes {start}-{end}/(\d+)',response.headers.get('Content-Range',''))
                    ensure(response.status_code==206 and match and 0<int(match[1])<=limit and
                           (not total or int(match[1])==total),'Bad ZIP range')
                    payload=response.raw.read(end-start+2)
                    ensure(len(payload)==end-start+1,'Incomplete range')
                    return payload,int(match[1])
            except Exception:
                if attempt==3:raise
                time.sleep(2**attempt)
    first,total=part(0)
    with ThreadPoolExecutor(4) as pool:
        return first+b''.join(pool.map(lambda n:part(n,total)[0],range(step,total,step)))

def get(url,limit):
    if url.startswith(GH) and url.endswith('/dh_geo.ocmod.zip'):
        return archive_parts(url,limit)
    with requests.get(url,timeout=(15,100),stream=True) as response:
        response.raise_for_status()
        result=bytearray()
        for block in response.iter_content(262144):
            result.extend(block)
            ensure(len(result)<=limit,'Oversize release file')
        return bytes(result)

def prepare(archive,tag,tmp):
    # No ZIP path is extracted. Only two predefined entries with signed lengths are read.
    base='upload/system/library/dh_geo/'
    with ZipFile(archive) as z:
        ensure(len(z.infolist())==4 and set(z.namelist())=={base+n for n in ('atlas.txt','NOTICE.txt','ru.dha','ru.dhs')},'Unexpected archive entries')
        def read(name,limit):
            member=z.getinfo(base+name)
            ensure(member.file_size<=limit and member.compress_type==0,'Unexpected ZIP layout')
            return z.read(member)
        raw=read('atlas.txt',32768)
        data,sig=[base64.b64decode(v,validate=True) for v in raw.strip().split(b'.')]
        signature=tmp/'signature'
        signature.write_bytes(sig)
        subprocess.run(['openssl','dgst','-sha256','-verify',str(PUB),'-signature',str(signature)],input=data,check=True)
        meta=json.loads(data)
        ensure(meta['v']==1 and tag=='osm-'+meta['date'] and len(meta['files'])==2,'Unexpected release date or format')
        out=tmp/'assets';out.mkdir()
        (out/'atlas.txt').write_bytes(raw)
        notice=read('NOTICE.txt',30000)
        ensure(notice==(PUB.parent/'NOTICE.txt').read_bytes(),'Unexpected licence or notice')
        (out/'NOTICE.txt').write_bytes(notice)
        for i,name in enumerate(('ru.dha','ru.dhs')):
            f=meta['files'][i]
            buf=read(name,192*1024*1024)
            ensure(len(buf)==f['size'] and hashlib.sha256(buf).hexdigest()==f['sha256'],'Invalid signed data')
            unit=512*1024
            hashes=[hashlib.sha256(buf[j:j+unit]).hexdigest() for j in range(0,len(buf),unit)]
            ensure(hashes==f['blocks'],'Invalid signed chunks')
            for n,j in enumerate(range(0,len(buf),8*unit)):
                part=buf[j:j+8*unit]
                (out/f"geo-{meta['date']}-{i}-{n:03}.bin.gz").write_bytes(gzip.compress(part,compresslevel=0,mtime=0))
        del buf
    # The manual alternative uses two volumes, each smaller than the GitVerse limit.
    with archive.open('rb') as f:
        n=1
        while part:=f.read(72*1024*1024):
            with ZipFile(out/f'addresses-part-{n}.zip','w') as package:
                package.writestr(ZipInfo(f'dh_geo.ocmod.zip.{n:03}'),part)
            n+=1
    def line(p):return hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n'
    (out/'SHA256SUMS.txt').write_text(''.join(line(p) for p in sorted(out.glob('addresses-part-*.zip')))+line(archive))
    return out,meta

def manifest(url,tmp):
    raw=get(url,32768)
    ensure(len(raw)==32768,'Invalid manifest size')
    data,sig=[base64.b64decode(v,validate=True) for v in raw.strip().split(b'.')]
    path=tmp/'signature'
    path.write_bytes(sig)
    subprocess.run(['openssl','dgst','-sha256','-verify',str(PUB),'-signature',str(path)],input=data,check=True)
    parsed=json.loads(data)
    ensure(parsed['v']==1 and len(parsed['files'])==2 and re.fullmatch(r'\d{4}-\d\d-\d\d',parsed['date']),'Invalid signed header')
    return raw,parsed

def ensure_equal(tag,raw,tmp):
    actual,meta=manifest(PUBLIC_GV+'download/'+tag+'/atlas.txt',tmp)
    ensure(actual==raw and 'osm-'+meta['date']==tag,'Different GitVerse snapshot')

def prune(tmp,tag,raw):
    # Only disposable replicas created by this workflow. Preserve originals and manual releases.
    import datetime as dt
    from check_public import verify,ROOTS
    releases=gv('/releases')
    managed=sorted((r for r in releases if not r['draft'] and not r['prerelease'] and
        r.get('body','').startswith(MARKER+'\n') and re.fullmatch(r'osm-\d{4}-\d\d-\d\d',r['tag_name'])),key=lambda r:r['tag_name'],reverse=True)
    if len(managed)<=3 or managed[0]['tag_name']!=tag:return
    ensure(verify(ROOTS[1],tmp)==base64.b64decode(raw.split(b'.')[0]),'Check the latest mirror before rotation')
    for candidate in managed[3:]:
        old=candidate['tag_name']
        if (dt.date.fromisoformat(tag[4:])-dt.date.fromisoformat(old[4:])).days<21:continue
        origin,info=manifest(GH+old+'/atlas.txt',tmp)
        ensure_equal(old,origin,tmp)
        original=get(GH+old+'/dh_geo.ocmod.zip',195*1024*1024)
        sha=hashlib.sha256(original).hexdigest()
        sums=get(PUBLIC_GV+'download/'+old+'/SHA256SUMS.txt',4000).decode().splitlines()
        ensure(sha+'  dh_geo.ocmod.zip' in sums,'Archival copy cannot be verified')
        path='/releases/'+str(int(candidate['id']))
        now=gv(path)
        ensure(now['tag_name']==old and now['body']==candidate['body'] and not now['draft'],'Changed mirror')
        ensure(all(re.fullmatch(r'(?:atlas\.txt|NOTICE\.txt|SHA256SUMS\.txt|addresses-part-\d+\.zip|geo-'+re.escape(old[4:])+r'-[01]-\d{3}\.bin\.gz)',a['name']) for a in now['assets']),'Unmanaged files')
        gv(path,'DELETE')
        print('Expired replica',old)

def sync(tmp,rehearse=False,rotate=False):
    raw,header=manifest(PUBLIC_GH+'latest/download/atlas.txt',tmp)
    tag='osm-'+header['date']
    repo=gv()
    ensure(repo['full_name']==REPO and repo['id']==487015 and repo['private'] is False,'Wrong repository')
    existing=gv('/releases/tags/'+tag,missing=True)
    ready=existing and not existing['draft']
    if ready:
        ensure_equal(tag,raw,tmp)
        print('Verified existing mirror',tag)
        if not rehearse:
            if rotate:prune(tmp,tag,raw)
            return
    archive=tmp/'dh_geo.ocmod.zip'
    archive.write_bytes(get(GH+tag+'/dh_geo.ocmod.zip',195*1024*1024))
    out,meta=prepare(archive,tag,tmp)
    ensure((out/'atlas.txt').read_bytes()==raw,'Release mismatch')
    if ready:
        ensure({a['name']:a['size'] for a in existing['assets']}=={p.name:p.stat().st_size for p in out.iterdir()},'Different assets')
        print('Rehearsal verified',len(existing['assets']),'assets for',tag)
        return
    published=[item['tag_name'] for item in gv('/releases') if not item['draft'] and re.fullmatch(r'osm-\d{4}-\d\d-\d\d',item['tag_name'])]
    ensure(not published or max(published)<=tag,'Refusing a rollback')
    body=MARKER+'\nАдреса России · '+str(meta['count'])+' записей. В магазине используйте кнопку загрузки. Для ручной установки распакуйте оба addresses-part-*.zip. Объедините dh_geo.ocmod.zip.001 и .002 в двоичном режиме, затем проверьте SHA256SUMS.txt. Файлы .bin.gz для автоматической загрузки. Данные © OpenStreetMap contributors, ODbL 1.0. https://www.openstreetmap.org/copyright · https://download.geofabrik.de/russia.html'
    fields={'tag_name':tag,'name':'Адреса России · '+meta['date'],'body':body,'prerelease':False,'is_authorized_only':False}
    release=existing or gv('/releases','POST',json=dict(fields,target_commitish='main',draft=True))
    ensure(release['draft'] and release['tag_name']==tag,'Wrong draft')
    path='/releases/'+str(int(release['id']))
    known={item['name']:item for item in release.get('assets',[])}
    for file in sorted(out.iterdir(),key=lambda f:(f.name=='atlas.txt',f.name)):
        if file.name in known:
            ensure(known[file.name]['size']==file.stat().st_size,'Different existing asset '+file.name)
            continue
        print('Sending',file.name,flush=True)
        with file.open('rb') as stream:
            info=gv(path+'/assets','POST',params={'name':file.name},files={'attachment':(file.name,stream,'application/octet-stream')})
        ensure(info['size']==file.stat().st_size,'Upload error')
        print('OK',file.name,flush=True)
    actual=gv(path)
    ensure({a['name']:a['size'] for a in actual['assets']}=={p.name:p.stat().st_size for p in out.iterdir()},'Incomplete mirror')
    result=gv(path,'PATCH',json=dict(fields,draft=False))
    ensure(not result['draft'],'Not published')
    print(result['html_url'])
    ensure_equal(tag,raw,tmp)
    if rotate:prune(tmp,tag,raw)

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('--rehearse',action='store_true')
    p.add_argument('--rotate',action='store_true')
    args=p.parse_args()
    with TemporaryDirectory() as d:
        sync(Path(d),args.rehearse,args.rotate)
