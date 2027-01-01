"""Assign an OSM house to a settlement and a region by polygon containment.
Requires numpy and shapely 2. Run offline on output from extract.cpp.
"""
import argparse
import json
from itertools import islice
from pathlib import Path
import numpy as np
import shapely as geo

def geometries(path):
    settlements, regions = [], []
    for line in path.open(encoding='utf-8'):
        name, code, wkt = line.rstrip('\n').split('\t')
        polygon = geo.from_wkt(wkt, on_invalid='ignore')
        if polygon is None or polygon.is_empty:
            continue
        if code:
            if code in {'UA-43','UA-40'}:
                regions.append((polygon, name, '91' if code=='UA-43' else '92'))
            if code.startswith('RU-'):
                regions.append((polygon, name, code[3:]))
        else:
            settlements.append((polygon, name, ''))
    return settlements, regions

def polygons(records):
    # For nested areas a smaller named settlement takes precedence over its parent.
    records.sort(key=lambda row: -row[0].area)
    shapes = np.array([r[0] for r in records], dtype=object)
    geo.prepare(shapes)
    return shapes, geo.STRtree(shapes)

def containers(source, points):
    shapes, tree = source
    result = np.full(len(points), -1, dtype=np.int32)
    objects, polygons = tree.query(points)
    inside = geo.contains(shapes[polygons], points[objects])
    np.maximum.at(result, objects[inside], polygons[inside])
    return result

def rows(prefix, fallback_region):
    cities, regions = geometries(Path(prefix+'.areas'))
    by_city, by_region = polygons(cities), polygons(regions)
    with open(prefix+'.tsv', encoding='utf-8') as f:
        while lines := list(islice(f, 80000)):
            block = [line.rstrip('\n').split('\t') for line in lines]
            points = geo.points(np.array([(r[1], r[0]) for r in block], dtype=float) / 1e7)
            city, region = containers(by_city, points), containers(by_region, points)
            for item, i, j in zip(block, city, region):
                y, x, tagged, street, number, postcode = item[:6]
                name = cities[i][1] if i >= 0 else tagged
                if j >= 0:
                    _, zone, code = regions[j]
                else:
                    zone, code = fallback_region
                if not name and code in ('MOW','SPE','SEV'):
                    name = zone
                if not name or not street:
                    continue
                yield name, street, number, zone, code, postcode, y, x
                # Some metropolitan addresses explicitly use the parent city.
                if tagged and tagged != name:
                    yield tagged, street, number, zone, code, postcode, y, x

if __name__ == '__main__':
    ap = argparse.ArgumentParser()
    ap.add_argument('prefix')
    ap.add_argument('--region', nargs=2, default=('',''))
    ap.add_argument('--local-nao', type=Path)
    args = ap.parse_args()
    for row in rows(args.prefix, args.region):
        print(*row, sep='\t')
    if args.local_nao:
        for town, street, number, lat, lon, tagged in json.loads(args.local_nao.read_text())['addresses']:
            if tagged:
                print(town, street, number, 'Ненецкий автономный округ', 'NEN', '',
                      round(lat*1e7), round(lon*1e7), sep='\t')
