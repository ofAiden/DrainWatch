"""Floodless for the rest of the United States: ratings from past floods nearby, the method used outside the City of San Diego.

Only national data: flood insurance claims, floods the National Weather Service logged, and census counts of homes.
There are no national flood reports, drain maps or street depths, so ratings are for the neighborhood, not the street,
and deep water is not estimated. FEMA flood zones are too big to get for the whole country, so they are used only to
compare against in the tests.
Cities that publish their 311 flood and storm-drain reports (cities.py: New York City, Chicago, Dallas, Philadelphia)
are rated from those instead,
as national data ranked their neighborhoods worse than guessing. Run cities.py download and test before export.

Run, in order (downloads are skipped once they are in ml/raw/us/):
  .venv/bin/python ml/national.py download
  .venv/bin/python ml/national.py test     # floods in other states, rated from records made before each one
  .venv/bin/python ml/national.py export   # site-data/us/
"""
import io
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from download import FEMA_HOMES, FLOOD_CLAIMS, RAW, get

US = RAW / "us"
TIGER = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/{}/MapServer/{}/query"
LSR = "https://mesonet.agron.iastate.edu/cgi-bin/request/gis/lsr.py"
CELL = 0.01  # degrees, the 1 km squares used outside the City of San Diego
SINCE, LOGGED_SINCE = 1998, 2018
KM = 1.5  # how far a past flood's influence spreads, as in county.py
EARTH_KM = 6371.0

# Chosen before any test was run: federal disasters since 2018 with aid to households, where floods did the damage.
# January 2024 in San Diego is here to check this code against county.py.
FLOODS = {
    4615: ("New York, Ida", "2021-09-01"), 4614: ("New Jersey, Ida", "2021-09-01"), 4607: ("Detroit area", "2021-06-25"),
    4609: ("Waverly, Tennessee", "2021-08-21"), 4663: ("Eastern Kentucky", "2022-07-26"), 4665: ("St. Louis area", "2022-07-25"),
    4709: ("Fort Lauderdale", "2023-04-12"), 4720: ("Vermont", "2023-07-07"), 4827: ("Western North Carolina, Helene", "2024-09-25"),
    4758: ("San Diego", "2024-01-21"),
}


def layer(service, number, where, fields, offset=0, size=100000):
    return get(TIGER.format(service, number), where=where, outFields=fields, returnGeometry="false", orderByFields="OID",
               resultOffset=offset, resultRecordCount=size, f="json").json()


def rows(page):
    if "features" not in page:
        raise RuntimeError(str(page)[:300])
    return pd.DataFrame([f["attributes"] for f in page["features"]])


def all_of(service, number, where, fields):
    out = []
    while True:
        part = rows(layer(service, number, where, fields, sum(map(len, out))))
        out.append(part)
        if len(part) < 100000:
            return pd.concat(out)


def claims():
    """Date and census block group of every flood insurance claim: 2.7 million rows, a state at a time, gently, as the server is busy."""
    def state(code):
        out = []
        while True:
            for wait in (30, 120, 300, None):  # the busy server sometimes answers 200 with an empty body, which get() lets through
                try:
                    page = get(FLOOD_CLAIMS, **{"$filter": f"state eq '{code}'", "$select": "censusGeoid,dateOfLoss,causeOfDamage", "$orderby": "id",
                                                "$top": 10000, "$skip": len(out)}).json()["NfipClaims"]
                    break
                except ValueError:
                    if wait is None:
                        raise
                    time.sleep(wait)
            out += page
            if len(page) < 10000:
                return out
    states = rows(layer("State_County", 0, "1=1", "STATE,STUSAB", size=100)).STUSAB
    with ThreadPoolExecutor(2) as pool:
        d = pd.DataFrame([r for part in pool.map(state, states) for r in part])
    # cause: FEMA's causeOfDamage code (1 tidal, 2 river, 4 rain). Rain and river alone rated no better in the tests, so it is kept but unused
    return pd.DataFrame({"geoid": d.censusGeoid, "lost": d.dateOfLoss.str[:10], "cause": d.causeOfDamage}).dropna(subset=["geoid", "lost"])


def logged():
    """Floods the National Weather Service logged anywhere in the US since 2018, a month at a time."""
    months = pd.date_range(f"{LOGGED_SINCE}-01-01", pd.Timestamp.today() + pd.offsets.MonthBegin(), freq="MS")

    def month(start):
        text = get(LSR, sts=f"{start:%Y-%m-%dT00:00Z}", ets=f"{start + pd.offsets.MonthBegin():%Y-%m-%dT00:00Z}", fmt="csv").text
        d = pd.read_csv(io.StringIO(text), usecols=["VALID", "LAT", "LON", "TYPETEXT", "WFO", "STATE"], dtype=str)
        return d[d.TYPETEXT.isin(["FLOOD", "FLASH FLOOD"])]
    with ThreadPoolExecutor(3) as pool:
        d = pd.concat(pool.map(month, months[:-1]))
    v = d.VALID.str
    return pd.DataFrame({"valid": v[:4] + "-" + v[4:6] + "-" + v[6:8] + "T" + v[8:10] + ":" + v[10:12], "type": d.TYPETEXT, "wfo": d.WFO,
                         "state": d.STATE, "lat": d.LAT.astype(float), "lon": d.LON.astype(float)}).drop_duplicates()


def groups():
    """Every census block group: where its middle is and how many homes it has."""
    d = all_of("Tracts_Blocks", 11, "1=1", "GEOID,CENTLAT,CENTLON,HU100")
    return pd.DataFrame({"geoid": d.GEOID, "lat": pd.to_numeric(d.CENTLAT), "lon": pd.to_numeric(d.CENTLON), "homes": d.HU100})


def cells():
    """Homes in each 1 km square, from census blocks: where they are on average, and the block group most of them are in."""
    states = rows(layer("State_County", 0, "1=1", "STATE,STUSAB", size=100)).STATE

    def state(code):
        d = all_of("Tracts_Blocks", 12, f"STATE='{code}' AND HU100>0", "GEOID,CENTLAT,CENTLON,HU100")
        d = pd.DataFrame({"bg": d.GEOID.str[:12], "lat": pd.to_numeric(d.CENTLAT), "lon": pd.to_numeric(d.CENTLON), "homes": d.HU100})
        d["r"], d["c"] = np.floor(d.lat / CELL).astype(int), np.floor(d.lon / CELL).astype(int)
        d["lat"], d["lon"] = d.lat * d.homes, d.lon * d.homes
        return d.groupby(["r", "c", "bg"], as_index=False)[["homes", "lat", "lon"]].sum()
    with ThreadPoolExecutor(4) as pool:
        d = pd.concat(pool.map(state, states))
    top = d.sort_values("homes").groupby(["r", "c"]).bg.last()
    out = d.groupby(["r", "c"])[["homes", "lat", "lon"]].sum()
    return out.assign(lat=out.lat / out.homes, lon=out.lon / out.homes, bg=top).reset_index()


def places():
    """County and state names."""
    s = rows(layer("State_County", 0, "1=1", "STATE,STUSAB", size=100))
    c = all_of("State_County", 1, "1=1", "GEOID,STATE,NAME")
    return pd.DataFrame({"county": c.GEOID, "name": c.NAME + ", " + c.STATE.map(dict(zip(s.STATE, s.STUSAB)))})


def homes(number):
    """Homes that applied for aid after one disaster, and how deep the water got, by block group. No personal details."""
    out = []
    while True:
        page = get(FEMA_HOMES, **{"$filter": f"disasterNumber eq {number}", "$select": "censusGeoid,waterLevel,floodDamage", "$top": 10000,
                                  "$skip": len(out)}).json()["IndividualsAndHouseholdsProgramValidRegistrations"]
        out += page
        if len(page) < 10000:
            return pd.DataFrame(out, columns=["censusGeoid", "waterLevel", "floodDamage"]).rename(
                columns={"censusGeoid": "geoid", "waterLevel": "water_in", "floodDamage": "flooded"})


def download():
    US.mkdir(parents=True, exist_ok=True)
    jobs = {"claims": claims, "logged": logged, "groups": groups, "cells": cells, "places": places,
            **{f"homes_{n}": (lambda n=n: homes(n)) for n in FLOODS}}
    for name, job in jobs.items():
        path = US / f"{name}.csv.gz"
        if path.exists():
            continue
        try:
            d = job()
        except Exception as e:  # one broken source should not stop the others
            print(f"{name}: FAILED, {e}", flush=True)
            continue
        d.to_csv(path.with_suffix(".tmp"), index=False, compression="gzip")
        path.with_suffix(".tmp").rename(path)
        print(f"{name}: {len(d):,} rows", flush=True)


def xyz(lat, lon):
    """Points in km in 3D, so straight-line distances work anywhere on Earth."""
    la, lo = np.radians(np.asarray(lat, float)), np.radians(np.asarray(lon, float))
    return EARTH_KM * np.c_[np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)]


def near(to, tree, weight, within=None, km=KM):
    """Sum of weights around each place, fading with distance (spread `km`): county.near, cut off at 5 spreads so it fits in memory.
    With `within` (km), the plain sum of weights that close."""
    out = np.zeros(len(to))
    for start in range(0, len(to), 5000):
        pair = cKDTree(to[start:start + 5000]).sparse_distance_matrix(tree, within or 5 * km, output_type="ndarray")
        fade = 1 if within else np.exp(-pair["v"] ** 2 / 2 / km ** 2)
        out[start:start + 5000] = np.bincount(pair["i"], fade * weight[pair["j"]], min(5000, len(to) - start))
    return out


def rate(points, g, logs):
    """0 to 1: the share of US homes whose neighborhoods have had less flooding than each place. As county.rate."""
    homes, logged_at = cKDTree(xyz(g.lat, g.lon)), cKDTree(xyz(logs.lat, logs.lon))

    def measures(to):
        return near(to, homes, g.records.values) / (near(to, homes, g.homes.values) + 50), near(to, logged_at, np.ones(len(logs)))

    reference = (g.homes > 50).values
    weight = g.homes.values[reference]

    def standing(values, against):
        order = np.argsort(against)
        return np.r_[0, np.cumsum(weight[order])][np.searchsorted(against[order], values)] / weight.sum()

    against = measures(xyz(g.lat, g.lon)[reference])
    both = lambda m: sum(standing(v, r) for v, r in zip(m, against))
    return standing(both(measures(points)), both(against))


def load():
    g = pd.read_csv(US / "groups.csv.gz", dtype={"geoid": str})
    claims = pd.read_csv(US / "claims.csv.gz", dtype={"geoid": str})
    return g, claims[claims.lost >= str(SINCE)], pd.read_csv(US / "logged.csv.gz")


def with_records(g, claims, before="9999"):
    c = claims[claims.lost < before]
    return g.assign(records=c.geoid.value_counts().reindex(g.geoid).fillna(0).values, latest=c.groupby("geoid").lost.max().str[:4].reindex(g.geoid).values)


def cached(name, make):
    path = US / f"{name}.csv.gz"
    if not path.exists():
        make().to_csv(path, index=False, compression="gzip")
    return pd.read_csv(path, dtype={"geoid": str})


def zone_share(n, a):
    """Share of each block group in a FEMA high-risk flood zone."""
    import shapely
    from download import BLOCK_GROUPS, map_layer, sd_flood_zones
    where = " OR ".join(f"(STATE='{k[:2]}' AND COUNTY='{k[2:]}')" for k in sorted(set(a.geoid.str[:5])))
    shapes = cached(f"shapes_{n}", lambda: map_layer(BLOCK_GROUPS, where, True, "GEOID", 200).rename(columns={"GEOID": "geoid"}))
    shape = shapely.from_geojson(shapes.set_index("geoid").geometry.reindex(a.geoid).fillna("null").values)
    west, south, east, north = shapely.total_bounds(shape)
    zones = cached(f"zones_{n}", lambda: sd_flood_zones(f"{west},{south},{east},{north}"))
    zone = shapely.union_all([x.buffer(0) for x in shapely.from_geojson(zones.geometry.values)])
    return np.nan_to_num(shapely.area(shapely.intersection(shape, zone)) / shapely.area(shape))


def test():
    """Each flood in FLOODS, rated from claims and logs made before it, as county.main does for San Diego."""
    from sklearn.metrics import roc_auc_score
    from validate import AUC, check
    g, claims, logs = load()
    out = []
    for n, (name, date) in FLOODS.items():
        h = pd.read_csv(US / f"homes_{n}.csv.gz", dtype={"geoid": str}).dropna(subset=["geoid"])
        h = h[h.flooded.fillna(False).astype(bool) & (h.water_in > 0)]
        counties = h.geoid.str[:5].value_counts()
        before = with_records(g, claims, date)
        a = before[before.geoid.str[:5].isin(counties[counties >= 10].index) & (before.homes > 50)].reset_index(drop=True)
        print(f"\n{name}: {len(h):,} homes with water, {h.geoid.isin(set(g.geoid)).mean():.0%} in today's block groups; {len(a):,} block groups in {len(set(a.geoid.str[:5]))} counties")
        y = (h.geoid.value_counts().reindex(a.geoid).fillna(0) >= 3).to_numpy()
        deep = (h[h.water_in >= 12].geoid.value_counts().reindex(a.geoid).fillna(0).to_numpy() / a.homes.to_numpy() >= 0.01)
        scores = {"Floodless": rate(xyz(a.lat, a.lon), before, logs[logs.valid < date]), "Flood insurance claims alone": (a.records / a.homes).to_numpy()}
        try:
            scores["FEMA flood zone"] = zone_share(n, a)
        except Exception as e:  # a test without the flood zone comparison is still a test
            print("  no flood zones:", e)
        square = pd.factorize(pd.Series(list(zip(a.lat // 0.03, a.lon // 0.03))))[0]
        for test, target in ((f"{name}: neighborhoods where 3 or more homes flooded", y), (f"{name}: neighborhoods where 1 in 100 homes got a foot of water or more", deep)):
            out += check(test, f"Ranking accuracy ({AUC})", target.sum(), square, scores,
                         lambda s, i: roc_auc_score(target[i], s[i]) if 0 < target[i].sum() < len(target[i]) else np.nan)
        third = np.minimum((pd.Series(scores["Floodless"]).rank(pct=True) * 3).astype(int), 2)
        print("  flooded, by third of block groups (least to most flood history):", pd.Series(y).groupby(third).sum().to_dict())
    (RAW / "us_checks.json").write_text(json.dumps(out, indent=1))


NATIONAL_REASON = "This is for the neighborhood, from past floods: we have no flood reports for this street"
CITY_REASON = "This is for the neighborhood, from residents' flood and storm-drain reports to the city"


def city_note(name, accuracy, floods):
    return (f"In {name}, ratings come from residents' flood and storm-drain reports to 311. Tested on the city's {' and '.join(floods) if len(floods) < 3 else ', '.join(floods[:-1]) + ' and ' + floods[-1]} "
            f"{'flood' if len(floods) == 1 else 'floods'}, they ranked a neighborhood where 3 or more homes flooded above one where fewer did about {accuracy * 10:.0f} times in 10.")
WARNING = ("Use with care. Tested on nine floods elsewhere in the US, these ratings were right only a little more often than guessing, "
           "and they missed river and mountain floods such as Helene. They did well where the same streets flood again and again, "
           "as in Fort Lauderdale. Check FEMA's flood map too: msc.fema.gov.")


def export():
    """site-data/us/<lat>_<lon>.json: the 1 km squares where people live in each 1-degree square of the map."""
    import shapely
    from export import HIGH, MEDIUM, SITE, STORM_MM, COUNTY_REASON, plural
    g, claims, logs = load()
    g = with_records(g, claims)
    c = pd.read_csv(US / "cells.csv.gz", dtype={"bg": str})
    areas = json.loads((SITE / "areas.json").read_text())
    covered = shapely.STRtree([shapely.box(*a["bbox"]) for a in areas]).query(shapely.points(c.lon, c.lat), predicate="within")[0]
    c = c.drop(index=c.index[covered]).reset_index(drop=True)
    at = xyz(c.lat, c.lon)
    c["rating"] = rate(at, g, logs)
    # cities that publish their 311 flood reports: rated from those instead, as tested in cities.py
    from cities import SPREAD, ratings, tested
    town, reports, since = np.full(len(c), None, object), np.zeros(len(c)), {}
    for name, k, share, n, first in ratings(c, at, g):
        c.loc[k, "rating"], town[k], reports[k], since[name] = share, name, n, first
    city_warning = {name: city_note(name, *tested(name)) for name in since}

    # the score the City of San Diego's own areas have at the same standing, as for the rest of the county
    city = [a for a in areas if COUNTY_REASON not in a["by_storm"]["heavy"]["reasons"] and not a["id"].startswith("area-wide")]
    score = {s: np.quantile([a["by_storm"][s]["score"] for a in city], c.rating).round().astype(int) for s in STORM_MM}
    # no "low" here: the tests below found it too often wrong, so a place without enough history is not rated
    level = lambda v: "h" if v >= HIGH else "m" if v >= MEDIUM else "n"

    own = g.set_index("geoid").records.reindex(c.bg).fillna(0).to_numpy()
    nearby = near(at, cKDTree(xyz(g.lat, g.lon)), g.records.values, within=3).round()
    logged = cKDTree(xyz(logs.lat, logs.lon)).query_ball_point(at, 2, return_length=True)
    # the year of the latest claim: in the square's own neighborhood, or else among those within 3 km
    latest = g.set_index("geoid").latest.reindex(c.bg).to_numpy()
    has = g.records.values > 0
    years, need = g.latest.values[has], np.flatnonzero((own == 0) & (nearby > 0))
    for i, js in zip(need, cKDTree(xyz(g.lat[has], g.lon[has])).query_ball_point(at[need], 3, workers=-1)):
        latest[i] = max(years[js]) if js else None
    last = lambda i: f", the latest in {latest[i]}" if isinstance(latest[i], str) else ""
    names = pd.read_csv(US / "places.csv.gz", dtype={"county": str}).set_index("county").name.reindex(c.bg.str[:5]).fillna("United States").to_numpy()
    number = pd.Series(names).groupby(names).cumcount().to_numpy() + 1

    for old in (SITE / "us").glob("*.json"):
        old.unlink()
    (SITE / "us").mkdir(exist_ok=True)
    tiles = pd.Series(list(zip(np.floor(c.lat).astype(int), np.floor(c.lon).astype(int))))
    for (la, lo), k in tiles.groupby(tiles).groups.items():
        texts, hoods, cells = {}, {}, []
        for i in k:
            why = []
            if town[i]:
                n = reports[i]
                why = [f"{plural(n, 'flood or drain report', 'flood or drain reports')} to {town[i]}'s 311 within {SPREAD * 1000:.0f} m since {since[town[i]]}" if n
                       else f"No flood or drain reports to {town[i]}'s 311 within {SPREAD * 1000:.0f} m since {since[town[i]]}, which doesn't mean it's safe", CITY_REASON]
            elif own[i]:
                why.append(f"{plural(own[i], 'flood insurance claim', 'flood insurance claims')} in this census neighborhood{last(i)}")
            elif nearby[i]:
                why.append(f"{plural(nearby[i], 'flood insurance claim', 'flood insurance claims')} in census neighborhoods within 3 km{last(i)}")
            if logged[i] and not town[i]:
                why.append(f"The National Weather Service logged flooding within 2 km {'once' if logged[i] == 1 else f'{logged[i]} times'} since {LOGGED_SINCE}")
            why = why if town[i] else (why or ["No floods on record nearby, which doesn't mean it's safe"]) + [NATIONAL_REASON]
            hood = hoods.setdefault(names[i], len(hoods))
            cells.append([int(c.r[i]), int(c.c[i]), hood, int(number[i]), [int(score[s][i]) for s in STORM_MM], "".join(level(score[s][i]) for s in STORM_MM),
                          [texts.setdefault(t, len(texts)) for t in why]])
        here = sorted({town[i] for i in k} - {None})
        tile = {"cell": CELL, "storms": list(STORM_MM), "warning": " ".join([city_warning[x] for x in here] + [f"Outside {' and '.join(here)}: {WARNING[0].lower()}{WARNING[1:]}" if here else WARNING]), "places": list(hoods), "reasons": list(texts), "cells": cells}
        (SITE / "us" / f"{la}_{lo}.json").write_text(json.dumps(tile, separators=(",", ":")) + "\n")
    print(f"{len(c):,} squares in {tiles.nunique()} files;", {s: pd.Series([level(v) for v in score[s]]).value_counts().to_dict() for s in STORM_MM})


if __name__ == "__main__":
    {"download": download, "test": test, "export": export}[sys.argv[1]]()
