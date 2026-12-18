"""Street-level flood reports from cities that publish their 311 calls, used to sharpen the national ratings there.

National data rates neighborhoods; these reports say which streets residents saw flood, as Get It Done does in San Diego.

Run, in order:
  .venv/bin/python ml/cities.py download   # ml/raw/cities/
  .venv/bin/python ml/cities.py test       # each city's FEMA floods, rated from reports made before them

A city stays in CITIES only if its 311 rating beat national data on its own FEMA floods (mean AUC, 3 or more homes, above 0.6).
Tried and not used (AUC of 311 rating vs national data only):
  New Orleans (data.nola.gov 2jgv-pqrq, drainage and catch basin requests since 2019): Zeta 0.35 vs 0.28, Ida 0.29 vs 0.40; worse than guessing.
  Baton Rouge (data.brla.gov 7ixm-mnvx, flooding, standing water, drainage since 2016): August 2016 0.57 vs 0.86 (7 months of reports),
    May 2021 0.45 vs 0.58, Ida 0.51 vs 0.50.
  Nashville (hubNashville 311 on ArcGIS, flooding issues and blocked drains since 2017): March 2021 0.51 vs 0.56.
  San Francisco (data.sfgov.org vw6y-z8j6, sewer flooding since 2008): no FEMA household aid for a flood in San Francisco County.
  Pittsburgh, Baltimore: no FEMA household aid for a flood in Allegheny County or Baltimore City since 2014, so nothing to test on.
"""
import json
import sys
import time

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from download import RAW, get
from national import US, homes, load, near, rate, with_records, xyz

CITIES_RAW = RAW / "cities"
# Socrata 311 tables, only the request types that mean water where it should not be
CITIES = {
    "New York City": {
        "counties": ["36005", "36047", "36061", "36081", "36085"],
        "tables": ["https://data.cityofnewyork.us/resource/76ig-c548.json", "https://data.cityofnewyork.us/resource/erm2-nwe9.json"],
        "select": "created_date,latitude,longitude,descriptor as kind",
        "where": "complaint_type='Sewer' AND descriptor in('Street Flooding (SJ)','Catch Basin Clogged/Flooding (Use Comments) (SC)',"
                 "'Sewer Backup (Use Comments) (SA)','Manhole Overflow (Use Comments) (SA1)','Highway Flooding (SH)') AND latitude IS NOT NULL",
        "floods": {4615: ("Ida", "2021-09-01")},
    },
    "Chicago": {
        "counties": ["17031"],
        "tables": ["https://data.cityofchicago.org/resource/v6vf-nfxy.json"],
        "select": "created_date,latitude,longitude,sr_short_code as kind",
        "where": "sr_short_code in('AAE','AAF') AND duplicate=false AND latitude IS NOT NULL",  # water on street, water in basement
        "floods": {4728: ("July 2023", "2023-06-29"), 4749: ("September 2023", "2023-09-17"), 4819: ("July 2024", "2024-07-13")},
    },
    "Dallas": {
        "counties": ["48113", "48085", "48121"],
        "tables": ["https://www.dallasopendata.com/resource/4n3h-rfqm.json"],
        "select": "created_date,lat_long_location as location,service_request_type as kind",  # location reads "(lat,lon)"
        "where": "service_request_type in('Flooding - Emergency - PBW','Flooding - Emergency - TPW','Storm Drainage/Flooding Complaint - DWU',"
                 "'Inlet/Storm Drain Stopped Up - Hazardous - DWU') AND lat_long_location IS NOT NULL",
        "floods": {4781: ("April 2024", "2024-04-26")},
    },
    "Philadelphia": {
        "counties": ["42101"],
        "carto": "SELECT requested_datetime AS created_date, lat AS latitude, lon AS longitude, service_name AS kind FROM public_cases_fc "
                 "WHERE service_name = 'Inlet Cleaning' AND lat IS NOT NULL ORDER BY cartodb_id",
        "floods": {4618: ("Ida", "2021-08-31")},
    },
    "Oakland": {
        "counties": ["06001"],
        "tables": ["https://data.oaklandca.gov/resource/quth-gb8e.json"],
        "select": "datetimeinit as created_date,sry as latitude,srx as longitude,description as kind",  # reqaddress holds broken points
        "where": "description in('Storm Drains - Clogged (Flooding)','Streets/Sidewalks - Pooling Water','Watershed - Overflow from a Creek') "
                 "AND sry IS NOT NULL",
        "floods": {4683: ("New Year's 2023", "2022-12-27")},
    },
    "Detroit": {
        "counties": ["26163"],
        "arcgis": "https://services2.arcgis.com/qvkbeam7Wirps6zC/arcgis/rest/services/improve_detroit/FeatureServer/0/query",
        "where": "request_type = 'Blocked Catch Basin' OR request_type = 'Investigate Blocked Basin Street' "  # this server refuses IN (...)
                 "OR request_type = 'Investigate Blocked Basin Alley'",
        "fields": {"created_at": "created_date", "latitude": "latitude", "longitude": "longitude", "request_type": "kind"},
        "order": "ObjectId",
        "floods": {4607: ("June 2021", "2021-06-25"), 4757: ("August 2023", "2023-08-24")},
    },
}
CARTO = "https://phl.carto.com/api/v2/sql"
PAGE = 50000


def reports(city):
    """Every flood-type 311 report in the city: date, place, kind."""
    spec, out = CITIES[city], []
    while "carto" in spec:  # Philadelphia publishes through Carto, not Socrata
        page = get(CARTO, q=f"{spec['carto']} LIMIT {PAGE} OFFSET {len(out)}").json()["rows"]
        out += page
        if len(page) < PAGE:
            break
    while "arcgis" in spec:  # Detroit publishes through ArcGIS, a page of 1,000 at most
        for wait in (30, 60, 120, None):  # Detroit's server sometimes answers a slow query with an error, then serves it on a retry
            page = get(spec["arcgis"], where=spec["where"], outFields=",".join(spec["fields"]), orderByFields=spec["order"], returnGeometry="false",
                       resultOffset=len(out), resultRecordCount=1000, f="json").json()
            if "features" in page or not wait:
                break
            time.sleep(wait)
        page = page["features"]
        out += [{spec["fields"][k]: v for k, v in f["attributes"].items()} for f in page]
        print(f"  {city}: {len(out):,}", flush=True)
        if len(page) < 1000:
            out = [{**x, "created_date": str(pd.to_datetime(x["created_date"], unit="ms"))} for x in out]  # epoch milliseconds, UTC
            break
    for table in spec.get("tables", []):
        rows = []
        while True:
            page = get(table, **{"$select": spec["select"], "$where": spec["where"], "$order": ":id", "$limit": PAGE, "$offset": len(rows)}).json()
            rows += page
            print(f"  {city}: {len(out) + len(rows):,}", flush=True)
            if len(page) < PAGE:
                break
        out += rows
    d = pd.DataFrame(out)
    if "location" in d:
        d[["latitude", "longitude"]] = d.location.str.strip("()").str.split(",", expand=True)
    return pd.DataFrame({"date": d.created_date.str[:10], "lat": pd.to_numeric(d.latitude), "lon": pd.to_numeric(d.longitude), "kind": d.kind}).dropna()


def download():
    CITIES_RAW.mkdir(parents=True, exist_ok=True)
    for city, spec in CITIES.items():
        jobs = {city: lambda city=city: reports(city), **{f"homes_{n}": (lambda n=n: homes(n)) for n in spec["floods"]}}
        for name, job in jobs.items():
            path = (CITIES_RAW if name == city else US) / f"{name.replace(' ', '_')}.csv.gz"
            if path.exists():
                continue
            d = job()
            d.to_csv(path.with_suffix(".tmp"), index=False, compression="gzip")
            path.with_suffix(".tmp").rename(path)
            print(f"{name}: {len(d):,} rows", flush=True)


def load_reports(city):
    return pd.read_csv(CITIES_RAW / f"{city.replace(' ', '_')}.csv.gz", dtype={"date": str})


def in_city(lat, lon, r):
    """Places within 1 km of any report the city ever took: where its 311 covers. Only where, never when, so no flood leaks in."""
    return cKDTree(xyz(r.lat, r.lon)).query(xyz(lat, lon), distance_upper_bound=1.0)[0] < np.inf


def per_home(at, g, r, km):
    """311 flood reports per home around each place, as the claims are counted in national.rate."""
    homes = cKDTree(xyz(g.lat, g.lon))
    return near(at, cKDTree(xyz(r.lat, r.lon)), np.ones(len(r)), km=km) / (near(at, homes, g.homes.to_numpy(float), km=km) + 50)


SPREAD = 0.5  # km a report's weight spreads; chosen on New York's Ida test, then checked on Chicago's three floods


def ratings(c, at, g):
    """For the 1 km squares in each city: the share of the city's homes in squares with fewer 311 flood reports per home, and the
    reports within SPREAD. This replaces the national rating there, which ranked city neighborhoods worse than guessing."""
    out = []
    for city, spec in CITIES.items():
        r = load_reports(city)
        k = np.flatnonzero(c.bg.str[:5].isin(spec["counties"]).to_numpy() & in_city(c.lat, c.lon, r))
        m, w = per_home(at[k], g, r, SPREAD), c.homes.to_numpy(float)[k]
        order = np.argsort(m)
        share = np.r_[0, np.cumsum(w[order])][np.searchsorted(m[order], m)] / w.sum()
        out.append((city, k, share, near(at[k], cKDTree(xyz(r.lat, r.lon)), np.ones(len(r)), within=SPREAD), r.date.min()[:4]))
    return out


def tested(city):
    """Mean ranking accuracy of the 311 rating on the city's floods, from `test`."""
    rows = [x for x in json.loads((RAW / "city_checks.json").read_text())
            if x["test"].startswith(city + ",") and "3 or more" in x["test"] and x["model"] == f"311 flood reports per home ({SPREAD} km)"]
    return np.mean([x["value"] for x in rows]), [x["test"].split(": ")[0].split(", ", 1)[1] for x in rows]


def blend(national, city):
    """Equal parts national standing and city reports, each as a share of the places being compared."""
    return pd.Series(national).rank(pct=True).to_numpy() + pd.Series(city).rank(pct=True).to_numpy()


def test():
    from sklearn.metrics import roc_auc_score
    from validate import AUC, check
    g, claims, logs = load()
    out = []
    for city, spec in CITIES.items():
        r = load_reports(city)
        for n, (name, date) in spec["floods"].items():
            h = pd.read_csv(US / f"homes_{n}.csv.gz", dtype={"geoid": str}).dropna(subset=["geoid"])
            h = h[h.flooded.fillna(False).astype(bool) & (h.water_in > 0)]
            before = with_records(g, claims, date)
            a = before[before.geoid.str[:5].isin(spec["counties"]) & (before.homes > 50)].reset_index(drop=True)
            a = a[in_city(a.lat, a.lon, r)].reset_index(drop=True)
            at, rb = xyz(a.lat, a.lon), r[r.date < date]
            y = (h.geoid.value_counts().reindex(a.geoid).fillna(0) >= 3).to_numpy()
            deep = h[h.water_in >= 12].geoid.value_counts().reindex(a.geoid).fillna(0).to_numpy() / a.homes.to_numpy() >= 0.01
            national = rate(at, before, logs[logs.valid < date])
            scores = {"Floodless, national data only": national}
            for km in (0.5, 1.5):
                scores[f"311 flood reports per home ({km} km)"] = per_home(at, before, rb, km)
                scores[f"Both ({km} km)"] = blend(national, scores[f"311 flood reports per home ({km} km)"])
            print(f"\n{city}, {name}: {len(a):,} block groups, {len(rb):,} reports before it")
            square = pd.factorize(pd.Series(list(zip(a.lat // 0.03, a.lon // 0.03))))[0]
            for test, target in ((f"{city}, {name}: neighborhoods where 3 or more homes flooded", y),
                                 (f"{city}, {name}: neighborhoods where 1 in 100 homes got a foot of water or more", deep)):
                out += check(test, f"Ranking accuracy ({AUC})", target.sum(), square, scores,
                             lambda s, i: roc_auc_score(target[i], s[i]) if 0 < target[i].sum() < len(target[i]) else np.nan)
    (RAW / "city_checks.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    {"download": download, "test": test}[sys.argv[1]]()
