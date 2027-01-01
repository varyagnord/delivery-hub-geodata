"""Sanity-check a full snapshot before signing, without deploying the store."""
from pathlib import Path
import hashlib
import sys
import struct
import zlib
from release import inspect,validate_names

def page(f,base,index):
    f.seek(base+4*index)
    a,b=struct.unpack('>II',f.read(8))
    f.seek(a)
    return zlib.decompress(f.read(b-a)).decode()

def check(src):
    meta=inspect(src/'ru.dha')
    validate_names(src/'ru.dhs')
    if not 10000000<=meta['count']<=25000000: raise ValueError('Unexpected national coverage')
    with (src/'ru.dha').open('rb') as houses,(src/'ru.dhs').open('rb') as names:
        for town,street in [('москва','тверская'),('южно сахалинск','ленина'),('нарьян мар','октябрьская'),
                            ('искателей','губкина'),('владивосток','светланская'),('якутск','ленина')]:
            key=town+'\t'+street
            index=int(hashlib.sha256(key.encode()).hexdigest()[:4],16)
            if key+'\t' not in page(houses,1024,index): raise ValueError(key)
            for prefix in ['c'+town[:2],'s'+town]:
                i=int(hashlib.sha256(prefix.encode()).hexdigest()[:3],16)
                if '\t'+town+'\t' not in page(names,8,i): raise ValueError(prefix)
    print(meta['date'],meta['count'],'validated')

if __name__=='__main__': check(Path(sys.argv[1]))
