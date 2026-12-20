#!/usr/bin/env python3
"""Write all hydrometric stations with their coordinates to a JSON file (source: Hub'Eau, the open API of the
service that runs Vigicrues).  Standard library only.

    python3 vigicrues_stations.py                          # writes stations.json
    python3 vigicrues_stations.py --geojson stations.geojson
    python3 vigicrues_stations.py --in-service-only
"""
import argparse, json, urllib.request

URL = 'https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/stations?format=json&size=5000'


def fetch_all():
    url = URL
    while url:
        req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'})
        with urllib.request.urlopen(req, timeout=60) as r:
            page = json.load(r)
        yield from page.get('data', [])
        url = page.get('next')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('-o', '--output', default='stations.json')
    ap.add_argument('--geojson', metavar='FILE', help='also write a GeoJSON FeatureCollection')
    ap.add_argument('--in-service-only', action='store_true', help='skip stations marked as no longer in service')
    a = ap.parse_args()

    stations = []
    for s in fetch_all():
        lon, lat = s.get('longitude_station'), s.get('latitude_station')
        if lon is None or lat is None:
            continue
        if a.in_service_only and not s.get('en_service'):
            continue
        stations.append({'id': s['code_station'], 'name': s.get('libelle_station'),
                         'river': s.get('libelle_cours_eau'), 'lat': round(lat, 6), 'lon': round(lon, 6),
                         'in_service': bool(s.get('en_service'))})
    stations.sort(key=lambda s: s['id'])

    json.dump(stations, open(a.output, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'Wrote {len(stations)} stations to {a.output}')

    if a.geojson:
        fc = {'type': 'FeatureCollection', 'features': [
            {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [s['lon'], s['lat']]},
             'properties': {k: s[k] for k in ('id', 'name', 'river', 'in_service')}} for s in stations]}
        json.dump(fc, open(a.geojson, 'w', encoding='utf-8'), ensure_ascii=False)
        print(f'Wrote {a.geojson}')


if __name__ == '__main__':
    main()
