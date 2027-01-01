"""ODbL regional building outlines. Offline, pinned edition. Never use an adjacent outline."""
from collections import defaultdict,Counter
from pathlib import Path
import sqlite3,math,sys,re,hashlib,gzip,json
from itertools import islice
from joined import keys
import shapely as geo
import numpy as np
DIGEST="460eb74f35bb9be43ad095ca61738fd3402fad976949639e94563839e91f0fc8"
CITIES={
    'Архангельск':'29',
    'Астрахань':'30',
    'Балашиха':'50',
    'Барнаул':'22',
    'Белгород':'31',
    'Брянск':'32',
    'Владивосток':'25',
    'Владикавказ':'15',
    'Владимир':'33',
    'Волгоград':'34',
    'Волжский':'34',
    'Вологда':'35',
    'Воронеж':'36',
    'Грозный':'20',
    'Екатеринбург':'66',
    'Иваново':'37',
    'Ижевск':'18',
    'Иркутск':'38',
    'Йошкар-Ола':'12',
    'Казань':'16',
    'Калининград':'39',
    'Калуга':'40',
    'Кемерово':'42',
    'Киров':'43',
    'Кострома':'44',
    'Краснодар':'23',
    'Красноярск':'24',
    'Курган':'45',
    'Курск':'46',
    'Липецк':'48',
    'Магнитогорск':'74',
    'Махачкала':'05',
    'Москва (старая)':'77',
    'Мурманск':'51',
    'Набережные Челны':'16',
    'Нижневартовск':'86',
    'Нижний Новгород':'52',
    'Нижний Тагил':'66',
    'Новая Москва':'77',
    'Новодвинск':'29',
    'Новокузнецк':'42',
    'Новороссийск':'23',
    'Новосибирск':'54',
    'Омск':'55',
    'Оренбург':'56',
    'Орёл':'57',
    'Пенза':'58',
    'Пермь':'59',
    'Петрозаводск':'10',
    'Подольск':'50',
    'Ростов-на-Дону':'61',
    'Рязань':'62',
    'Самара':'63',
    'Санкт-Петербург':'78',
    'Саранск':'13',
    'Саратов':'64',
    'Северодвинск':'29',
    'Смоленск':'67',
    'Сочи':'23',
    'Ставрополь':'26',
    'Стерлитамак':'02',
    'Сургут':'86',
    'Таганрог':'61',
    'Тамбов':'68',
    'Тверь':'69',
    'Тольятти':'63',
    'Томск':'70',
    'Тула':'71',
    'Тюмень':'72',
    'Улан-Удэ':'03',
    'Ульяновск':'73',
    'Уфа':'02',
    'Хабаровск':'27',
    'Химки':'50',
    'Чебоксары':'21',
    'Челябинск':'74',
    'Череповец':'35',
    'Чита':'75',
    'Якутск':'14',
    'Ярославль':'76',
}

def surface(items):
    shapes=geo.from_wkb([r[-1] for r in items],on_invalid='ignore')
    mask=geo.is_valid(shapes)&(geo.get_num_geometries(shapes)==1)&(geo.area(shapes)>6)&(geo.area(shapes)<200000)
    shapes=shapes[mask]
    pts=geo.point_on_surface(shapes)
    x,y=geo.get_x(pts)/6378137,geo.get_y(pts)/6378137
    lat=np.rint(np.rad2deg(np.arctan(np.sinh(y)))*1e5)
    lon=np.rint(np.rad2deg(x)*1e5)
    check=geo.points(np.deg2rad(lon/1e5)*6378137,np.arcsinh(np.tan(np.deg2rad(lat/1e5)))*6378137)
    for i,ok,a,b in zip(np.flatnonzero(mask),geo.contains(shapes,check),lat,lon):
        if ok and 4000000<=a<=8500000 and 0<b<18000000:yield *items[i][:-1],int(a),int(b)

def parse(stream):
    for fid,city,address,blob in stream:
        if not blob or len(blob)>500000 or blob[:2]!=b'GP' or not address or len(address)>300:continue
        town='Москва' if CITIES[city]=='77' else city
        parts=[s.strip() for s in address.split(',')]
        if len(parts)<3 or not re.fullmatch(r'(?:(?:г\.?|город|городской округ)\s*)?'+re.escape(town),parts[-3],re.I):continue
        if not re.fullmatch(r'[а-яёА-ЯЁa-zA-Z0-9 .«»/-]+',parts[-1]):continue
        idx=(blob[3]>>1)&7
        if idx>4 or any(c in address for c in '\n\r\t<>'):continue
        yield fid,CITIES[city],town.encode(),parts[-2].encode(),parts[-1].encode(),blob[8+(0,32,48,48,64)[idx]:]

def build(src,target):
    with src.open('rb') as f:
        if hashlib.file_digest(f,'sha256').hexdigest()!=DIGEST:raise ValueError('Check building edition')
    conn=sqlite3.connect('file:'+str(src.resolve())+'?mode=ro&immutable=1',uri=True)
    conn.execute('PRAGMA trusted_schema=OFF')
    cursor=conn.execute('SELECT fid,city_russian,r_adress,geom FROM all_cities_181123 WHERE r_adress IS NOT NULL')
    reader=parse(cursor)
    target.mkdir(exist_ok=True)
    out={c:(target/(c+'.tmp')).open('wb') for c in set(CITIES.values())}
    n=0
    while group:=list(islice(reader,35000)):
        names=keys(b'c',(r[2] for r in group))
        roads=keys(b's',(r[3] for r in group))
        nums=keys(b'h',(r[4] for r in group))
        for fid,code,town,road,no,y,x in surface(group):
            if not names[town] or not nums[no] or roads[road].endswith(b'\t'):continue
            out[code].write(b'\t'.join([names[town],roads[road],nums[no]])+b'\t%d\t%d\t%d\n'%(y,x,fid))
            n+=1
        print(n,flush=True)
    files={}
    for code,f in out.items():
        f.close()
        p=target/(code+'.tmp')
        raw=b''.join(sorted(p.read_bytes().splitlines(True)))
        zipped=gzip.compress(raw,compresslevel=5,mtime=0)
        files[code]=[hashlib.sha256(zipped).hexdigest(),len(raw)]
        (target/(code+'.bld.gz')).write_bytes(zipped)
        p.unlink()
    (target/'buildings.json').write_text(json.dumps(dict(date='2023-11-18',digest=DIGEST,files=files),sort_keys=True))

if __name__=='__main__':build(Path(sys.argv[1]),Path(sys.argv[2]))
