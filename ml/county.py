"""Ratings for the rest of San Diego County, where people don't send flood reports to the City.

Counts past floods nearby: insurance claims, homes FEMA found flooded in January 2024, and floods the National Weather
Service logged. So a rating is for a neighborhood, not a street. A model that learned from the City which land floods
was no better than guessing outside it, so it is not used.

Run: .venv/bin/python ml/county.py  (tests the ratings)
"""
import json

import numpy as np
import pandas as pd
import shapely
from scipy.spatial import cKDTree
from sklearn.metrics import roc_auc_score

import depth
from download import RAW
from sandiego import blocks_of, levels, load_inlets, load_places
from validate import AUC, check

KM = 1.5  # how far a past flood's influence spreads
SINCE = 1998
CITY = "San Diego"


def flat(lat, lon):
    return np.c_[lat, np.asarray(lon) * np.cos(np.radians(32.9))] * 111.2  # km


def near(to, at, weight):
    """Sum of weights around each place, fading with distance."""
    return np.concatenate([np.exp(-((part[:, None] - at[None]) ** 2).sum(-1) / 2 / KM ** 2) @ weight for part in np.array_split(to, len(to) // 2000 + 1)])


def groups(before=None):
    """Census block groups: homes, flood records, and whether the City's own ratings cover them."""
    g = pd.read_csv(RAW / "sd_block_groups.csv", dtype={"geoid": str}).set_index("geoid")
    claims = pd.read_csv(RAW / "flood_claims.csv", dtype={"geoid": str}).query(f"lost >= '{SINCE}'")
    homes = pd.read_csv(RAW / "fema_homes.csv", dtype={"geoid": str})
    homes = homes[homes.flooded.fillna(False).astype(bool) & (homes.water_in > 0)]
    if before:
        claims, homes = claims[claims.lost < before], homes[:0]  # FEMA's records are all from January 2024
    # claims are dropped if the Census has since redrawn their block group: about 3 in 10
    both = pd.concat([claims[["geoid", "lost"]], homes[["geoid"]].assign(lost="2024")])
    g["records"] = both.geoid.value_counts().reindex(g.index).fillna(0)
    g["latest"] = both.groupby("geoid").lost.max().str[:4].reindex(g.index)  # the year of the most recent record, shown to people
    places = load_places(load_inlets())
    return g[["hu100", "centlat", "centlon", "records", "latest"]].assign(city=g.index.isin(set(depth.block_group_of(places.lat, places.lon))))


def weather_service(before=None):
    r = pd.read_csv(RAW / "nws_reports.csv")
    return r[r.valid < before] if before else r


def rate(lat, lon, g, nws):
    """0 to 1: the share of homes outside the City whose neighborhoods have had less flooding than each place."""
    homes_at = flat(g.centlat, g.centlon)

    def measures(to):
        return near(to, homes_at, g.records.values) / (near(to, homes_at, g.hu100.values) + 50), near(to, flat(nws.lat, nws.lon), np.ones(len(nws)))

    outside = (~g.city & (g.hu100 > 50)).values
    weight = g.hu100.values[outside]

    def standing(values, reference):
        order = np.argsort(reference)
        return np.r_[0, np.cumsum(weight[order])][np.searchsorted(reference[order], values)] / weight.sum()

    reference = measures(homes_at[outside])
    both = lambda m: sum(standing(v, r) for v, r in zip(m, reference))
    return standing(both(measures(flat(lat, lon))), both(reference))


def load_roads():
    """Roads, with the block at each one's middle and the city or community it is in."""
    d = pd.read_csv(RAW / "county_roads.csv")
    d["line"] = [max(getattr(x, "geoms", [x]), key=lambda part: part.length) for x in shapely.from_geojson(d.geometry.values)]
    d["mid"] = [x.interpolate(0.5, normalized=True) for x in d.line]
    p = pd.read_csv(RAW / "county_places.csv").dropna(subset=["name"])
    d["place"] = p.name.str.title().values[shapely.STRtree(shapely.from_geojson(p.geometry.values)).nearest(d.mid.values)]
    return d


def load_blocks(roads):
    """Every block with a road, where its road points are on average, and what is on record there."""
    n = np.ceil(roads.line.map(lambda x: x.length) / 0.0005).clip(lower=1).astype(int)
    at = np.array([x.interpolate((i + 0.5) / k, normalized=True).coords[0] for x, k in zip(roads.line, n) for i in range(k)])
    p = pd.DataFrame({"lat": at[:, 1], "lon": at[:, 0], "place": roads.place.repeat(n).values})
    b = p.groupby(levels(blocks_of(p.lat, p.lon))).agg(lat=("lat", "mean"), lon=("lon", "mean"), place=("place", "first"))
    zone = shapely.union_all([shapely.from_geojson(x).buffer(0) for x in pd.read_csv(RAW / "sd_flood_zones.csv").geometry])
    shapely.prepare(zone)
    g, nws = groups(), weather_service()
    geoid = depth.block_group_of(b.lat, b.lon)
    close = cKDTree(flat(nws.lat, nws.lon)).query_ball_point(flat(b.lat, b.lon), 2, return_length=True)
    return b.assign(flood_zone=shapely.contains_xy(zone, b.lon.values, b.lat.values), geoid=geoid, records=g.records.reindex(geoid).fillna(0).values,
                    latest=g.latest.reindex(geoid).values, logged=close, rating=rate(b.lat, b.lon, g, nws))


def main():
    """Where homes flooded in January 2024, and where floods were logged after, from what was on record by July 2023."""
    g, nws = groups("2023-07"), weather_service("2023-07")
    a = g[~g.city & (g.hu100 > 50)]
    zone = shapely.union_all([shapely.from_geojson(x).buffer(0) for x in pd.read_csv(RAW / "sd_flood_zones.csv").geometry])
    shape = shapely.from_geojson(pd.read_csv(RAW / "sd_block_groups.csv", dtype={"geoid": str}).set_index("geoid").geometry.reindex(a.index).values)
    scores = {"Floodless, outside the City": rate(a.centlat, a.centlon, g, nws), "FEMA flood zone": shapely.area(shapely.intersection(shape, zone)) / shapely.area(shape)}
    square = pd.factorize(pd.Series(list(zip(a.centlat // 0.03, a.centlon // 0.03))))[0]
    homes = pd.read_csv(RAW / "fema_homes.csv", dtype={"geoid": str})
    y1 = (homes[homes.flooded.fillna(False).astype(bool) & (homes.water_in > 0)].geoid.value_counts().reindex(a.index).fillna(0) >= 3).to_numpy()
    later = weather_service()
    later = later[later.valid >= "2023-07"]
    y2 = cKDTree(flat(later.lat, later.lon)).query(flat(a.centlat, a.centlon))[0] <= 1
    out = []
    for test, y in (("neighborhoods where 3 or more homes flooded, January 2024", y1), ("neighborhoods within 1 km of a flood the National Weather Service logged, July 2023 on", y2)):
        out += check(f"Outside the City: {test}", f"Ranking accuracy ({AUC})", y.sum(), square, scores, lambda s, i: roc_auc_score(y[i], s[i]) if 0 < y[i].sum() < len(y[i]) else np.nan)
        print("  flooded, by third of homes (least to most flood history):", pd.Series(y).groupby(np.minimum((scores["Floodless, outside the City"] * 3).astype(int), 2)).sum().to_dict())
    (RAW / "county_checks.json").write_text(json.dumps(out, indent=1))


if __name__ == "__main__":
    main()
