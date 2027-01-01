"""GAR historical labels are aliases of the SAME active OBJECTID only."""
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
import sys

def extract(src,dest):
    old=defaultdict(set);active={}
    for _,v in ET.iterparse(src):
        if v.tag=='OBJECT' and v.get('LEVEL') in ('5','6','7','8'):
            label=v.get('NAME','')
            typ=v.get('TYPENAME','')
            oid=v.get('OBJECTID','')
            town=v.get('LEVEL') in ('5','6')
            if not town:label=typ+' '+label
            if oid.isdigit() and label and len(label)<180 and not set('<>\n\r\t')&set(label):
                k=('c' if town else 's',oid)
                if v.get('ISACTIVE')=='1' and v.get('ISACTUAL')=='1':active[k]=label
                elif v.get('ISACTUAL')=='0' and v.get('NEXTID','0')!='0':old[k].add(label)
        v.clear()
    with dest.open('w') as stream:
        for (kind,oid),values in sorted(old.items()):
            if (kind,oid) in active:
                for label in sorted(values-{active[kind,oid]}):print(kind,oid,label,sep='\t',file=stream)

if __name__=='__main__':
    for p in Path(sys.argv[1]).glob('??.xml'):extract(p,Path(sys.argv[2])/(p.stem+'.history'))
