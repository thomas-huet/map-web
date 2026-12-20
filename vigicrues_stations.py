#!/usr/bin/env python3
"""Build a JSON file of all Vigicrues measuring stations with their coordinates.  Standard library only.

Station list (first source that returns something wins):
  1. Vigicrues StaEntVigiCru.json
  2. Vigicrues, territory by territory (TerEntVigiCru.json, then StaEntVigiCru.json?CdEntVigiCru=..)
  3. Opendatasoft "referentiel-des-stations-du-reseau-vigicrues"
  4. Hub'Eau hydrometry referential (every station in service, not only Vigicrues ones)
Positions (first one that has the station wins):
  Opendatasoft referential, Hub'Eau referential (lat/lon), Vigicrues station.json (Lambert-93, converted here)

When a source returns nothing, its raw response is saved to debug_<source>.json so it can be inspected.

    python3 vigicrues_stations.py                      # writes stations.json
    python3 vigicrues_stations.py --geojson stations.geojson
"""
import argparse, json, math, sys, time, urllib.request, urllib.error
from concurrent.futures import ThreadPoolExecutor

VIGI = 'https://www.vigicrues.gouv.fr/services'
VIGI_LIST = VIGI + '/v1.1/StaEntVigiCru.json'
VIGI_TER = VIGI + '/v1.1/TerEntVigiCru.json'
VIGI_TER_STATIONS = VIGI + '/v1.1/StaEntVigiCru.json?CdEntVigiCru={}&TypEntVigiCru=5'
VIGI_STATION = VIGI + '/station.json?CdStationHydro={}'
ODS = 'https://public.opendatasoft.com/api/explore/v2.1/catalog/datasets/referentiel-des-stations-du-reseau-vigicrues/exports/json'
HUBEAU = "https://hubeau.eaufrance.fr/api/v2/hydrometrie/referentiel/stations?format=json&size=5000"
UA = {'User-Agent': 'Mozilla/5.0 (vigicrues-stations-script)', 'Accept': 'application/json'}


def get_json(url, retries=3):
    for n in range(retries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.loads(r.read().decode('utf-8-sig'))
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError, ConnectionError) as e:
            if n == retries - 1:
                raise
            time.sleep(1.5 * (n + 1))


def walk(node, key):
    """Yield every dict (at any depth) that contains `key`."""
    if isinstance(node, dict):
        if key in node:
            yield node
        for v in node.values():
            yield from walk(v, key)
    elif isinstance(node, list):
        for v in node:
            yield from walk(v, key)


def dump_debug(name, data):
    fn = f'debug_{name}.json'
    json.dump(data, open(fn, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    top = list(data.keys()) if isinstance(data, dict) else f'list of {len(data)}'
    print(f'    nothing usable; raw response saved to {fn} (top level: {top})', file=sys.stderr)


def lambert93_to_wgs84(x, y):
    """RGF93 / Lambert-93 (EPSG:2154) -> (lon, lat) in WGS84 degrees."""
    a, e2 = 6378137.0, 0.00669438002290
    e = math.sqrt(e2)
    lat1, lat2, lat0, lon0 = map(math.radians, (49.0, 44.0, 46.5, 3.0))
    x0, y0 = 700000.0, 6600000.0
    m = lambda p: math.cos(p) / math.sqrt(1 - e2 * math.sin(p) ** 2)
    t = lambda p: math.tan(math.pi / 4 - p / 2) / ((1 - e * math.sin(p)) / (1 + e * math.sin(p))) ** (e / 2)
    n = (math.log(m(lat1)) - math.log(m(lat2))) / (math.log(t(lat1)) - math.log(t(lat2)))
    F = m(lat1) / (n * t(lat1) ** n)
    r0 = a * F * t(lat0) ** n
    dx, dy = x - x0, r0 - (y - y0)
    r = math.hypot(dx, dy)
    tp = (r / (a * F)) ** (1 / n)
    lon = math.atan2(dx, dy) / n + lon0
    lat = math.pi / 2 - 2 * math.atan(tp)
    for _ in range(10):
        lat = math.pi / 2 - 2 * math.atan(tp * ((1 - e * math.sin(lat)) / (1 + e * math.sin(lat))) ** (e / 2))
    return math.degrees(lon), math.degrees(lat)


def in_france(lon, lat):
    return lon is not None and lat is not None and -6 < lon < 10 and 41 < lat < 52


# ---------- sources: each returns {code: {'name','river','lon','lat'}} (lon/lat may be None) ----------

def src_vigicrues_list():
    data = get_json(VIGI_LIST)
    out = {d['CdStationHydro']: {'name': d.get('LbStationHydro'), 'river': d.get('LbCoursEau')}
           for d in walk(data, 'CdStationHydro') if isinstance(d['CdStationHydro'], str)}
    if not out:
        dump_debug('vigicrues_list', data)
    return out


def src_vigicrues_territories():
    ter = get_json(VIGI_TER)
    codes = sorted({str(d['CdEntVigiCru']) for d in walk(ter, 'CdEntVigiCru')})
    if not codes:
        dump_debug('vigicrues_territories', ter)
        return {}

    def one(c):
        try:
            return get_json(VIGI_TER_STATIONS.format(c))
        except Exception:
            return {}
    out = {}
    with ThreadPoolExecutor(4) as ex:
        for data in ex.map(one, codes):
            for d in walk(data, 'CdStationHydro'):
                if isinstance(d['CdStationHydro'], str):
                    out[d['CdStationHydro']] = {'name': d.get('LbStationHydro'), 'river': d.get('LbCoursEau')}
    if not out:
        print('    territories found but no stations in them', file=sys.stderr)
    return out


def _lonlat(rec):
    """Find a longitude/latitude pair in an Opendatasoft-style record."""
    for k in ('geo_point_2d', 'geo_point', 'coordinates', 'geometry', 'geo_shape'):
        v = rec.get(k)
        if isinstance(v, dict):
            if 'lon' in v and 'lat' in v:
                return float(v['lon']), float(v['lat'])
            if isinstance(v.get('geometry'), dict):
                v = v['geometry']
            c = v.get('coordinates')
            if isinstance(c, list) and len(c) == 2 and all(isinstance(q, (int, float)) for q in c):
                return float(c[0]), float(c[1])
    return None, None


def src_ods():
    data = get_json(ODS)
    recs = data if isinstance(data, list) else data.get('results') or data.get('records') or []
    out = {}
    for r in recs:
        r = r.get('fields', r) if isinstance(r, dict) else {}
        low = {k.lower(): v for k, v in r.items()}
        code = next((low[k] for k in low if 'cdstation' in k and isinstance(low[k], str)), None) \
            or low.get('id') or low.get('code')
        if not isinstance(code, str):
            continue
        lon, lat = _lonlat(low)
        out[code] = {'name': next((v for k, v in low.items() if 'lbstation' in k or k in ('nom', 'libelle')), None),
                     'river': next((v for k, v in low.items() if 'lbcours' in k or 'cours' in k), None),
                     'lon': lon, 'lat': lat}
    if not out:
        dump_debug('opendatasoft', data)
    return out


def src_hubeau(in_service_only=False):
    out, url = {}, HUBEAU + ('&en_service=1' if in_service_only else '')
    while url:
        page = get_json(url)
        for s in page.get('data', []):
            out[s['code_station']] = {'name': s.get('libelle_station'), 'river': s.get('libelle_cours_eau'),
                                      'lon': s.get('longitude_station'), 'lat': s.get('latitude_station')}
        url = page.get('next')
    if not out:
        dump_debug('hubeau', page)
    return out


def vigicrues_position(code):
    try:
        data = get_json(VIGI_STATION.format(code))
    except Exception as e:
        print(f'    {code}: {e}', file=sys.stderr)
        return code, None
    for d in walk(data, 'CoordStationHydro'):
        c = d['CoordStationHydro']
        try:
            lon, lat = lambert93_to_wgs84(float(c['CoordXStationHydro']), float(c['CoordYStationHydro']))
        except (KeyError, TypeError, ValueError):
            continue
        if in_france(lon, lat):
            return code, (lon, lat)
    return code, None


def attempt(label, fn):
    print(f'{label}…')
    try:
        r = fn()
        print(f'    {len(r)} stations')
        return r
    except Exception as e:
        print(f'    failed: {e}', file=sys.stderr)
        return {}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('-o', '--output', default='stations.json')
    ap.add_argument('--geojson', metavar='FILE', help='also write a GeoJSON FeatureCollection')
    ap.add_argument('--workers', type=int, default=6)
    a = ap.parse_args()

    stations = attempt('Vigicrues station list', src_vigicrues_list) \
        or attempt('Vigicrues stations by territory', src_vigicrues_territories)
    ods = attempt('Opendatasoft Vigicrues referential', src_ods)
    hub = attempt("Hub'Eau hydrometry referential", src_hubeau)

    if not stations:
        stations = ods
        if stations:
            print('Using the Opendatasoft referential as the station list')
    if not stations:
        stations = {c: v for c, v in hub.items() if in_france(v['lon'], v['lat'])}
        if stations:
            print("Using every Hub'Eau station (could not get the Vigicrues list; includes non-Vigicrues stations)")
    if not stations:
        sys.exit('No station list could be obtained from any source. See debug_*.json files.')

    found = {}
    for code, s in stations.items():
        for src, tag in ((ods, 'opendatasoft'), (hub, 'hubeau'), (stations, 'vigicrues-list')):
            p = src.get(code)
            if p and in_france(p.get('lon'), p.get('lat')):
                found[code] = (float(p['lon']), float(p['lat']), tag)
                break
    missing = [c for c in stations if c not in found]
    if missing:
        print(f'Fetching {len(missing)} remaining positions from Vigicrues station.json…')
        with ThreadPoolExecutor(a.workers) as ex:
            for code, p in ex.map(vigicrues_position, missing):
                if p:
                    found[code] = (p[0], p[1], 'vigicrues')

    result = []
    for code in sorted(found):
        lon, lat, tag = found[code]
        s = stations[code]
        alt = ods.get(code) or hub.get(code) or {}
        result.append({'id': code, 'name': s.get('name') or alt.get('name'), 'river': s.get('river') or alt.get('river'),
                       'lat': round(lat, 6), 'lon': round(lon, 6), 'source': tag})
    json.dump(result, open(a.output, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print(f'Wrote {len(result)} stations to {a.output}; {len(stations) - len(result)} without position')

    if a.geojson:
        fc = {'type': 'FeatureCollection', 'features': [
            {'type': 'Feature', 'geometry': {'type': 'Point', 'coordinates': [s['lon'], s['lat']]},
             'properties': {k: s[k] for k in ('id', 'name', 'river')}} for s in result]}
        json.dump(fc, open(a.geojson, 'w', encoding='utf-8'), ensure_ascii=False)
        print(f'Wrote {a.geojson}')


if __name__ == '__main__':
    main()
