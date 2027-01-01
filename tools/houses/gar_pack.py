"""One independently rebuildable file per region. Never place customer data in a build."""
from collections import defaultdict
from pathlib import Path
import concurrent.futures, json, os, re, struct, subprocess, sys, zlib
from html import unescape
from gar_fetch import KINDS,REGIONS,fetch,inflate
from gar_regions import display
import history
import xml.etree.ElementTree as ET

def pack(raw,out,code):
    snap=(raw/'gar-date').read_text()
    dest=out/(code+'.dhr')
    meta=out/(code+'.json')
    if dest.exists() and (out/(code+'.history')).exists() and (out/(code+'.ids')).is_file() and meta.exists() and json.loads(meta.read_bytes())['date']==snap:return
    xml=out/(code+'.xml')
    tmp=out/(code+'.tsv')
    with xml.open('wb') as f:inflate(raw/(code+'-ADDR_OBJ.deflate'),f)
    titles=set()
    for _,v in ET.iterparse(xml):
        if v.get('LEVEL')=='1' and v.get('ISACTIVE')=='1' and v.get('ISACTUAL')=='1':
            titles.add(display(code,v.get('NAME'),v.get('TYPENAME')))
        v.clear()
    history.extract(xml,out/(code+'.history'))
    xml.unlink()
    title,=titles
    with tmp.open('wb') as result,subprocess.Popen([str(out.resolve()/'join'),snap],stdin=subprocess.PIPE,stdout=result) as p:
        for kind in KINDS:
            inflate(raw/(code+'-'+kind+'.deflate'),p.stdin)
            p.stdin.write(b'\n#END>')
        p.stdin.close()
        if p.wait()!=0:raise ValueError('GAR join '+code)
    blocks=defaultdict(bytearray)
    ids=defaultdict(bytearray)
    counts=dict(c=0,s=0,h=0)
    cities=out/(code+'.cities')
    with tmp.open('rb') as stream,cities.open('wb') as city:
        for line in stream:
            kind=line[:1]
            if b'&' in line:
                line=unescape(line.decode()).encode()
                if any(c in line for c in (b'<',b'>',b'\r')) or line.count(b'\n')!=1: raise ValueError('Unsafe GAR entity')
            if kind==b'c':
                city.write(line);counts['c']+=1
            elif kind in (b's',b'h'):
                page=int(line.split(b'\t',2)[1])%4096
                if kind==b'h':
                    line,oid=line.rstrip(b'\n').rsplit(b'\t',1)
                    if not oid.isdigit() or not 0<int(oid)<2**32:raise ValueError('House object ID')
                    ids[page].extend(struct.pack('>I',int(oid)))
                    line+=b'\n'
                blocks[page].extend(line)
                counts['h' if kind==b'h' else 's']+=1
            else:raise ValueError('Unexpected record')
    tmp.unlink()
    if min(counts.values())==0:raise ValueError('Empty region')
    offsets=[]
    with dest.with_suffix('.tmp').open('wb') as f:
        f.seek(8+4097*4)
        for i in range(4096):
            offsets.append(f.tell())
            data=blocks.get(i)
            if data:
                if len(data)>8388608:raise ValueError('Large lookup block')
                f.write(zlib.compress(data,6))
        offsets.append(f.tell())
        f.seek(0)
        f.write(b'DHREG01\n'+struct.pack('>4097I',*offsets))
    dest.with_suffix('.tmp').replace(dest)
    # Parallel vector in canonical page order preserves the 0.30 binary layout.
    with (out/(code+'.ids')).open('wb') as f:
        for i in range(4096):f.write(ids.get(i,b''))
        if f.tell()!=4*counts['h']:raise ValueError('House count')
    result=dict(date=snap,code=code,title=title,**counts)
    meta.write_text(json.dumps(result,ensure_ascii=False)+'\n')
    print(code,counts,dest.stat().st_size,flush=True)

def build(raw,out,codes):
    out.mkdir(exist_ok=True,parents=True)
    subprocess.run(['g++','-std=c++17','-O3',str(Path(__file__).with_name('gar_join.cpp')),'-o',out/'join'],check=True)
    with concurrent.futures.ThreadPoolExecutor(2) as pool:
        list(pool.map(lambda code:pack(raw,out,code),codes))
if __name__=='__main__':
    build(Path(sys.argv[1]),Path(sys.argv[2]),sys.argv[3:] or REGIONS)
