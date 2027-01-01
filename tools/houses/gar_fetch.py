"""Read selected GAR members over HTTPS. Keep deflated bytes and CRC, never extract archive paths."""
import argparse, concurrent.futures, io, json, os, re, struct, time, zipfile, zlib
from pathlib import Path
import requests
from gar_regions import REGIONS
API='https://fias.nalog.ru/WebServices/Public/GetLastDownloadFileInfo'
KINDS=['ADDR_OBJ','HOUSES','HOUSES_PARAMS','ADM_HIERARCHY','MUN_HIERARCHY']

def latest():
    r=requests.get(API,allow_redirects=False,timeout=35)
    r.raise_for_status()
    url=r.json()['GarXMLFullURL']
    if not re.fullmatch(r'https://fias-file\.nalog\.ru/downloads/\d{4}\.\d\d\.\d\d/gar_xml\.zip',url):
        raise ValueError('Unexpected public registry URL')
    return url

def byte_range(url,a,b,size=None):
    if not 0<=b-a<=16777216:raise ValueError('Range size')
    for attempt in range(5):
        try:
            with requests.get(url,headers={'Range':f'bytes={a}-{b}','Accept-Encoding':'identity'},
                              stream=True,timeout=(15,75),allow_redirects=False) as r:
                m=re.fullmatch(fr'bytes {a}-{b}/(\d+)',r.headers.get('Content-Range',''))
                if r.status_code!=206 or not m or (size and int(m[1])!=size):
                    raise ValueError('Bad range response '+str(r.status_code))
                data=r.raw.read(b-a+2)
                if len(data)!=b-a+1:raise IOError('Short response')
                return data,int(m[1])
        except Exception:
            if attempt==4:raise
            time.sleep(2**attempt)

class Tail(io.BytesIO):
    def __init__(self,url):
        _,self.size=byte_range(url,0,9)
        self.offset=self.size-2097152
        super().__init__(byte_range(url,self.offset,self.size-1,self.size)[0])
    def tell(self):return self.offset+super().tell()
    def seek(self,where,whence=0):
        return self.offset+super().seek(where-self.offset if not whence else where,whence)

def extract(item,root,url,size):
    code,kind,i=item
    path=root/(code+'-'+kind+'.deflate')
    if i.compress_type!=8 or i.compress_size>1500000000 or i.file_size>20000000000:raise ValueError(i.filename)
    if path.exists() and path.stat().st_size==i.compress_size and path.with_suffix('.crc').read_text()==str(i.CRC):return
    tmp=path.with_suffix('.part')
    pos=i.header_offset
    end=pos+i.compress_size+1024
    first=True
    with tmp.open('wb') as out:
        while pos<end:
            stop=min(end,pos+16777216)
            data,_=byte_range(url,pos,stop-1,size)
            if first:
                if data[:4]!=b'PK\x03\x04':raise ValueError('Invalid local header')
                n,m=struct.unpack_from('<HH',data,26)
                if 30+n+m>1024 or data[30:30+n].decode()!=i.filename:raise ValueError('Mismatched GAR file')
                data=data[30+n+m:];end=pos+30+n+m+i.compress_size;first=False
            out.write(data[:i.compress_size-out.tell()])
            pos=stop
        if out.tell()!=i.compress_size:raise ValueError('Member size')
    path.with_suffix('.crc').write_text(str(i.CRC))
    tmp.replace(path)
    print(code,kind,i.compress_size,flush=True)

def inflate(path,stream):
    decoder=zlib.decompressobj(-15)
    crc=0
    with path.open('rb') as src:
        for chunk in iter(lambda:src.read(131072),b''):
            data=decoder.decompress(chunk,16777216)
            if decoder.unconsumed_tail:raise ValueError('Invalid compression ratio')
            stream.write(data)
            crc=zlib.crc32(data,crc)
    if not decoder.eof or decoder.unused_data or str(crc)!=path.with_suffix('.crc').read_text():
        raise ValueError('GAR CRC mismatch '+str(path))

def fetch(root,codes,workers,kinds=KINDS):
    url=latest()
    snap=url.split('/')[-2].replace('.','-')
    root.mkdir(exist_ok=True,parents=True)
    date=root/'gar-date'
    if date.exists() and date.read_text()!=snap:raise ValueError('Do not mix snapshots')
    date.write_text(snap)
    index=Tail(url)
    with zipfile.ZipFile(index) as archive:
        files=[]
        for code in codes:
            for kind in kinds:
                i,=[m for m in archive.infolist() if re.fullmatch(code+'/AS_'+kind+r'_\d{8}_[\w-]+\.XML',m.filename)]
                files.append((code,kind,i))
    with concurrent.futures.ThreadPoolExecutor(workers) as pool:
        list(pool.map(lambda job:extract(job,root,url,index.size),files))
if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('directory',type=Path)
    cli.add_argument('--codes',nargs='+',choices=REGIONS)
    cli.add_argument('--workers',type=int,choices=range(1,6),default=3)
    args=cli.parse_args()
    fetch(args.directory,args.codes or REGIONS,args.workers)
