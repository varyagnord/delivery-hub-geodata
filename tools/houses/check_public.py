"""Verify the public endpoints without repository credentials or a signing key."""
import base64, hashlib, io, json, re, subprocess, tempfile, gzip
from pathlib import Path
from check import check

REPO = 'varyagnord/delivery-hub-geodata'
ROOTS = ('https://github.com/'+REPO+'/releases', 'https://gitverse.ru/'+REPO+'/releases')
UNIT = 512*1024

def require(test, label):
    if not test:
        raise ValueError(label)

def get(url, maximum):
    result = subprocess.run(['curl','-q','--fail','--silent','--show-error','--location',
        '--proto','=https','--proto-redir','=https','--max-redirs','4','--retry','2',
        '--max-filesize',str(maximum),'--connect-timeout','12','--max-time','60',url],
        stdout=subprocess.PIPE,check=True)
    require(0 < len(result.stdout) <= maximum, 'Unexpected length')
    return result.stdout

def verify(root, directory):
    mirror = root == ROOTS[1]
    raw = get(root+'/latest/download/atlas.txt',32768)
    require(len(raw)==32768,'Incomplete manifest')
    data,sig = [base64.b64decode(v, validate=True) for v in raw.strip().split(b'.')]
    path = directory/'signature'
    path.write_bytes(sig)
    subprocess.run(['openssl','dgst','-sha256','-verify','src/data/osm/atlas.pub','-signature',str(path)],input=data,check=True)
    meta = json.loads(data)
    snapshot = meta['date']
    require(meta['v']==1 and len(meta['files'])==2 and re.fullmatch(r'\d{4}-\d\d-\d\d', snapshot), 'Unexpected format')
    prefix = root+'/download/osm-'+snapshot+'/geo-'+snapshot
    for i,filename in enumerate(('ru.dha','ru.dhs')):
        f = meta['files'][i]
        require(0 < f['size'] <= 192*1024*1024, filename)
        digest = hashlib.sha256()
        hashes = []
        with (directory/filename).open('wb') as out:
            for n,pos in enumerate(range(0,f['size'],8*UNIT)):
                length = min(f['size']-pos,8*UNIT)
                url = prefix+f'-{i}-{n:03}.bin'
                payload = get(url+('.gz' if mirror else ''), length+(8192 if mirror else 0))
                if mirror:
                    with gzip.GzipFile(fileobj=io.BytesIO(payload)) as stream:
                        payload = stream.read(length+1)
                require(len(payload)==length,filename)
                digest.update(payload)
                hashes.extend(hashlib.sha256(payload[j:j+UNIT]).hexdigest() for j in range(0,length,UNIT))
                out.write(payload)
        require(digest.hexdigest()==f['sha256'] and hashes==f['blocks'], 'Checksum error '+filename)
        print(filename,digest.hexdigest(),flush=True)
    check(directory)
    return data

if __name__=='__main__':
    with tempfile.TemporaryDirectory() as work:
        results = []
        for root in ROOTS:
            print(root,flush=True)
            results.append(verify(root,Path(work)))
        require(results[0]==results[1],'The mirrors are serving different snapshots')
        print('Matching signed releases on GitHub and GitVerse')
