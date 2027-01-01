"""Read the current AS_ADDR_OBJ XML for each region. No network, shop access or publication."""
import argparse
import collections
import json
from pathlib import Path
import xml.etree.ElementTree as ET

# Article 65 profile. Former territories and code 99 are not extra regions.
REGIONS = [f'{n:02d}' for n in range(1,96) if n not in (80,81,82,84,85,88)]
def source(folder,code):
    files=list((folder/code).glob('AS_ADDR_OBJ_[0-9]*.XML'))
    if len(files)==1:return files[0]
    single=folder/(code+'.xml')
    if not files and single.is_file():return single
    raise ValueError(f'Expected a single current AS_ADDR_OBJ file for {code}')

def display(code,name,kind):
    if code=='21':return 'Чувашская Республика — Чувашия'
    if code=='86':return 'Ханты-Мансийский автономный округ — Югра'
    if code=='42':return 'Кемеровская область — Кузбасс'
    if kind=='респ.':
        return name+' Республика' if code in ('07','09','18','20','93','94') else 'Республика '+name
    return name+{'г.':'','край':' край','обл.':' область','а.обл.':' автономная область','а.окр.':' автономный округ'}[kind]

def read(path,code):
    regions=set()
    counts=collections.Counter()
    places={}
    events=ET.iterparse(path,events=('start','end'))
    _,root=next(events)
    if root.tag!='ADDRESSOBJECTS':raise ValueError(path)
    for event,item in events:
        if event!='end' or item.tag!='OBJECT':continue
        row=item.attrib
        if row.get('ISACTIVE')=='1' and row.get('ISACTUAL')=='1':
            name,kind,level=row['NAME'].strip(),row['TYPENAME'].strip(),row['LEVEL']
            if level=='1':regions.add(display(code,name,kind))
            counts[level]+=1
            if level in ('5','6') or (level in ('1','2') and kind in ('г.', 'г')):
                if not name or any(x in name+kind for x in '\t\r\n<>'):raise ValueError('Unsafe locality')
                places[row['OBJECTID']]=(name,kind)
        root.clear()
    if len(regions)!=1 or not places:raise ValueError(f'Incomplete region {code}')
    return dict(code=code,name=regions.pop(),places=len(places),street_objects=counts['8']),places

def build(directory,out):
    out.mkdir(parents=True,exist_ok=True)
    stats=[]
    samples=[]
    with (out/'places.tsv.building').open('w',encoding='utf-8') as output:
        for code in REGIONS:
            region,places=read(source(directory,code),code)
            stats.append(region)
            sample=min((kind!='г.',name) for name,kind in places.values() if 2<len(name)<=36 and not any(ch.isdigit() for ch in name))
            samples.append([sample[1],region['name']])
            for oid,(name,kind) in sorted(places.items()):
                print(code,region['name'],oid,name,kind,sep='\t',file=output)
    (out/'regions.json').write_text(json.dumps(stats,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    (out/'samples.json').write_text(json.dumps(samples,ensure_ascii=False)+'\n',encoding='utf-8')
    (out/'places.tsv.building').replace(out/'places.tsv')
    print(len(stats),'regions',sum(r['places'] for r in stats),'place objects',sum(r['street_objects'] for r in stats),'street objects')

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('xml',type=Path)
    cli.add_argument('out',type=Path)
    args=cli.parse_args()
    build(args.xml,args.out)
