"""Package compact editions with a single optional national address catalogue."""
from argparse import ArgumentParser
import hashlib
import json
from pathlib import Path
from shutil import copyfile
from zipfile import ZipFile, ZipInfo, ZIP_STORED
import struct
import zlib

def digest(stream):
    h=hashlib.sha256()
    for data in iter(lambda:stream.read(1<<20),b''):
        h.update(data)
    return h.hexdigest()

def checksum(path):
    with path.open('rb') as f:
        return digest(f)

def inspect(atlas):
    with atlas.open('rb') as f:
        if f.read(8)!=b'DHADR01\n':
            raise ValueError('Unknown format')
        meta=json.loads(f.read(1016))
        if meta['scope']!='ru' or meta['license']!='ODbL-1.0':
            raise ValueError('Expected a national data pack')
        offsets=struct.unpack('>65537I',f.read(4*65537))
        if offsets[0]!=f.tell() or offsets[-1]!=atlas.stat().st_size:
            raise ValueError('Incomplete data')
        rows=0
        for start,end in zip(offsets,offsets[1:]):
            if not 0<=end-start<=4*1024*1024:
                raise ValueError('Bad offset')
            if start==end: continue
            block=zlib.decompress(f.read(end-start))
            if len(block)>4*1024*1024: raise ValueError('Page too large')
            rows+=block.count(b'\n')
        if rows!=meta['count']: raise ValueError('Address count mismatch')
        return meta

def insert(z,entry,path):
    info=ZipInfo(entry)
    info.external_attr=0o100644 << 16
    with z.open(info,'w') as dst, path.open('rb') as src:
        for chunk in iter(lambda:src.read(1<<20),b''):
            dst.write(chunk)

def validate_names(names):
    with names.open('rb') as src:
        if src.read(8)!=b'DHNAME1\n': raise ValueError('Bad prefix dictionary')
        spans=struct.unpack('>4097I',src.read(4*4097))
        if spans[0]!=src.tell() or spans[-1]!=names.stat().st_size: raise ValueError('Bad prefix length')
        for start,end in zip(spans,spans[1:]):
            if not 0<=end-start<=262144: raise ValueError('Invalid prefix page')
            if start<end and len(zlib.decompress(src.read(end-start)))>4194304: raise ValueError('Prefix page too large')
