#!/usr/bin/env python3
"""Write the Vigicrues measuring stations with their coordinates to a JSON file.  Standard library only.

The station list comes from Vigicrues (StaEntVigiCru.json, which has no positions); the positions come from
Hub'Eau, the open API of the service that runs Vigicrues, matched on the station code.

    python3 vigicrues_stations.py                          # writes stations.json
    python3 vigicrues_stations.py --geojson stations.geojson
    python3 vigicrues_stations.py --in-service-only
"""
import argparse, json, sys, urllib.request

VIGI = 'https://www.vigicrues.gouv.fr/services/v1.1/StaEntVigiCru.json'
HUBEAU = 'https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/stations?format=json&size=5000'


def get_json(url):
    req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0', 'Accept': 'application/json'})
    with urllib.request.urlopen(req, timeout=60) as r:
        return json.loads(r.read().decode('utf-8-sig'))


def vigicrues_stations():
    """{code: {'name', 'river'}} for every entry of the Vigicrues list (non-station entries never match Hub'Eau codes)."""
    return {e['CdEntVigiCru']: {'name': e.get('LbEntVigiCru'), 'river': e.get('LbCoursEau')}
            for e in get_json(VIGI).get('ListEntVigiCru', []) if e.get('CdEntVigiCru')}


def hubeau_stations():
    url = HUBEAU
    while url:
        page = get_json(url)
        yield from page.get('data', [])
        url = page.get('next')


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('-o', '--output', default='stations.json')
    ap.add_argument('--geojson', metavar='FILE', help='also write a GeoJSON FeatureCollection')
    ap.add_argument('--in-service-only', action='store_true', help='skip stations marked as no longer in service')
    a = ap.parse_args()

    vigi = vigicrues_stations()
    print(f'{len(vigi)} entries in the Vigicrues list')

    stations, seen = [], set()
    for s in hubeau_stations():
        code, lon, lat = s['code_station'], s.get('longitude_station'), s.get('latitude_station')
        if code not in vigi or lon is None or lat is None:
            continue
        if a.in_service_only and not s.get('en_service'):
            continue
        seen.add(code)
        v = vigi[code]
        stations.append({'id': code, 'name': v['name'] or s.get('libelle_station'),
                         'river': v['river'] or s.get('libelle_cours_eau'),
                         'lat': round(lat, 6), 'lon': round(lon, 6), 'in_service': bool(s.get('en_service'))})
    stations.sort(key=lambda s: s['id'])

    json.dump(stations, open(a.output, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'Wrote {len(stations)} stations to {a.output}')
    print(f'{len(vigi) - len(seen)} Vigicrues entries have no match in Hub\'Eau (not stations, or no position)')

    if a.geojson:
        fc = {'type': 'FeatureCollection', 'features': [
            {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [s['lon'], s['lat']]},
             'properties': {k: s[k] for k in ('id', 'name', 'river', 'in_service')}} for s in stations]}
        json.dump(fc, open(a.geojson, 'w', encoding='utf-8'), ensure_ascii=False)
        print(f'Wrote {a.geojson}')


if __name__ == '__main__':
    main()
