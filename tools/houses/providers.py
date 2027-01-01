"""Contract for offline address sources. Only an explicit ODbL allowlist can feed a release."""
from dataclasses import dataclass
from collections import Counter
import gzip,hashlib,json,re

@dataclass(frozen=True)
class Provider:
    label:str
    license:str
    homepage:str
    purpose:str
    manifest:str=''
    suffix:str=''

    def read(self,folder,key):
        if self not in (OSM,BUILDINGS) or self.purpose!='publish' or self.license!='ODbL-1.0':
            raise ValueError('No redistribution approval')
        info=json.loads((folder/self.manifest).read_bytes())
        if self==BUILDINGS and (info.get('digest')!='460eb74f35bb9be43ad095ca61738fd3402fad976949639e94563839e91f0fc8' or info.get('date')!='2023-11-18'):
            raise ValueError('Unknown edition')
        if key not in info['files'] and self==BUILDINGS:return
        sha,size=info['files'][key]
        p=folder/(key+self.suffix)
        if p.is_symlink() or not 0<=size<=100000000 or p.stat().st_size>50000000 or hashlib.sha256(p.read_bytes()).hexdigest()!=sha:
            raise ValueError('Source integrity '+key)
        with gzip.open(p) as stream:
            raw=stream.read(size+1)
        if len(raw)!=size:raise ValueError('Source length '+key)
        yield from raw.splitlines()

OSM=Provider('OpenStreetMap contributors · Geofabrik / OSM Lab','ODbL-1.0','https://www.openstreetmap.org/copyright','publish','sources.json','.gz')
BUILDINGS=Provider('© how-old-is-this.house, 2024','ODbL-1.0','https://kontikimaps.ru/how-old/cities250/datasets/','publish','buildings.json','.bld.gz')
CONTROL={
    '54':Provider('Новосибирская область · OpenAddresses','unconfirmed','https://data.openaddresses.io/cache/uploads/sergiyprotsiv/65f9c7/ru-ns_centr.csv.zip','audit'),
    '77':Provider('Москва · OpenAddresses','unconfirmed','https://data.openaddresses.io/cache/uploads/sergiyprotsiv/cfbc25/ru-msk.csv.zip','audit'),
    '83':Provider('ГИСОГД НАО','unconfirmed','https://gisogd.adm-nao.ru/help/user/usages/ias/ias.thematic_reestr/help.address.html','pending')
}
