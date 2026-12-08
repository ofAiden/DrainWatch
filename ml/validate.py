"""Check Floodless against public records it never learned from.

Run: .venv/bin/python ml/validate.py
"""
import json

import numpy as np
import pandas as pd
import shapely
from scipy.spatial import cKDTree
from scipy.stats import spearmanr
from sklearn.metrics import roc_auc_score

import depth
import sandiego as sd
from download import BLOCK, RAW

BOOTSTRAPS = 500
NWS_SEASONS = (2021, 2022, 2023, 2024, 2025, 2026)
NWS_KM = 1  # the Weather Service gives places to 0.01 degrees, about 1 km
AUC = "AUC: 0.5 is guessing, 1 is perfect"


def spread(value, square):
    """95% range for value(rows), from resampling whole 3 km squares."""
    rng, rows = np.random.default_rng(0), [np.flatnonzero(square == s) for s in np.unique(square)]
    draws = [value(np.concatenate([rows[i] for i in rng.integers(0, len(rows), len(rows))])) for _ in range(BOOTSTRAPS)]
    return np.nanpercentile(draws, [2.5, 97.5])


def within(y, score, group):
    """AUC comparing only rows in the same group."""
    won = floods = 0
    for g in np.unique(group):
        k = group == g
        if 0 < y[k].sum() < k.sum():
            won, floods = won + roc_auc_score(y[k], score[k]) * y[k].sum(), floods + y[k].sum()
    return won / floods if floods else np.nan


def check(test, metric, n, square, scores, value):
    out = []
    print(f"\n{test} ({n})")
    for model, s in scores.items():
        s = np.asarray(s, float)
        v, (low, high) = value(s, slice(None)), spread(lambda i: value(s, i), square)
        print(f"  {model:38s} {v:.3f} [{low:.3f}, {high:.3f}]", flush=True)
        out.append({"test": test, "model": model, "metric": metric, "value": round(float(v), 4), "ci_low": round(float(low), 4), "ci_high": round(float(high), 4), "n": int(n)})
    return out


def roads(rows):
    """Roads the City lists as flooding in rain. The list has no dates."""
    b = rows[(rows.season == 2026) & (rows.storm == "heavy")]
    r = pd.read_csv(RAW / "sd_flood_roads.csv")
    roads = shapely.union_all(shapely.from_geojson(r[r["type"] == "Precipitation"].geometry.values)).buffer(0.0003)
    south, west = b.index.get_level_values(0) * BLOCK, b.index.get_level_values(1) * BLOCK
    y = shapely.intersects(roads, shapely.box(west, south, west + BLOCK, south + BLOCK))
    scores = {"Floodless": b.model, "Counting past flood reports nearby": b.flood_near_1, "Reporting habits alone": b.habits}
    return check("Roads the City lists as flooding in rain", f"Ranking accuracy ({AUC})", y.sum(), sd.squares(b), scores, lambda s, i: roc_auc_score(y[i], s[i]))


def nws(rows):
    """Blocks within 1 km of a flood the National Weather Service logged that season, each season predicted from earlier ones only."""
    r = pd.read_csv(RAW / "nws_reports.csv")
    t = pd.to_datetime(r.valid)
    r = r.assign(season=t.dt.year - (t.dt.month < 7))  # named for the year it starts, as in sandiego.py
    b = rows[(rows.storm == "heavy") & rows.season.isin(NWS_SEASONS)]
    flat = lambda lat, lon: np.c_[lat, lon * np.cos(np.radians(32.8))] * 111.2  # km
    y = np.zeros(len(b), bool)
    for s, g in r[r.season.isin(NWS_SEASONS)].groupby("season"):
        k = (b.season == s).to_numpy()
        y[k] = cKDTree(flat(g.lat, g.lon)).query(flat(b.lat[k], b.lon[k]))[0] <= NWS_KM
    scores = {"Floodless": b.model, "Counting past flood reports nearby": b.flood_near_1, "Reporting habits alone": b.habits}
    season = b.season.to_numpy()
    return check("Places the National Weather Service logged flooding, July 2021 on (blocks within 1 km)", f"Ranking accuracy within a season ({AUC})",
                 y.sum(), sd.squares(b), scores, lambda s, i: within(y[i], s[i], season[i]))


def homes(rows):
    """Homes flooded in January 2024, by census block group, predicted with only what was known by July 2023."""
    b = rows[(rows.season == 2023) & (rows.storm == "heavy")]
    g = pd.read_csv(RAW / "sd_block_groups.csv", dtype={"geoid": str})
    point, shape = shapely.STRtree(shapely.from_geojson(g.geometry.values)).query(shapely.points(b.lon, b.lat), predicate="within")
    b = b.iloc[point].assign(geoid=g.geoid.values[shape])
    a = b.groupby("geoid").agg(model=("model", "mean"), near=("flood_near_1", "mean"), pond=("pond_in", "mean"), zone=("flood_zone", "mean"),
                               habits=("habits", "mean"), lat=("lat", "mean"), lon=("lon", "mean"), blocks=("lat", "size"))
    a = a[(a.blocks >= 2) & (g.set_index("geoid").hu100.reindex(a.index) > 50)]
    f = pd.read_csv(RAW / "fema_homes.csv", dtype={"geoid": str})
    f = f[f.flooded.fillna(False).astype(bool) & (f.water_in > 0)].groupby("geoid").water_in.agg(["size", "median"]).reindex(a.index)
    names = {"Floodless": a.model, "Counting past flood reports nearby": a.near, "Simulated ponding alone": a.pond, "FEMA flood zone": a.zone, "Reporting habits alone": a.habits}
    square = pd.factorize(pd.Series(list(zip(a.lat // 0.03, a.lon // 0.03))))[0]
    y = (f["size"] >= 3).to_numpy()
    out = check("Neighborhoods where 3 or more homes flooded, January 2024", f"Ranking accuracy ({AUC})", y.sum(), square, names,
                lambda s, i: roc_auc_score(y[i], s[i]) if 0 < y[i].sum() else np.nan)
    k = (f["size"] >= 5).to_numpy()
    deep = f["median"].to_numpy()[k]
    return out + check("How deep the water was in homes, January 2024", "Rank correlation with depth (0 is none, 1 is perfect)", k.sum(), square[k],
                       {m: s[k] for m, s in names.items()}, lambda s, i: spearmanr(s[i], deep[i])[0])


def depths(rows):
    """Water depth in homes in January 2024, learned from other neighborhoods in the same storm, with ratings from before July 2023."""
    b = rows[(rows.season == 2023) & (rows.storm == "heavy")]
    a = depth.block_groups(b.assign(rating=b.model.rank(pct=True)))
    a.to_csv(depth.GROUPS)
    out = []
    for inches, words in zip(depth.DEPTHS, ("4 inches", "a foot")):
        y = (a[f"wet_{inches}"] >= 3).to_numpy()
        names = {"Floodless depth model": depth.held_out(a, inches), "Simulated ponding alone": a.pond75, "FEMA flood zone": a.flood_zone}
        out += check(f"Neighborhoods where 3 or more homes got {words} of water or more, January 2024 (learned from other neighborhoods)",
                     f"Ranking accuracy ({AUC})", y.sum(), a.square.to_numpy(), names, lambda s, i: roc_auc_score(y[i], s[i]) if 0 < y[i].sum() < y[i].size else np.nan)
    return out


def drains(rows):
    """Drains the City cleaned, rather than only inspected, from July 2022 to June 2023, predicted with what was known before."""
    d = pd.read_csv(RAW / "sd_inspections.csv")
    d = d[(d.structure_type == "Inlet") & d.cleaned_status.isin(["Cleaned", "Inspected Only"])].dropna(subset=["lat", "lon"])
    d = d.assign(cleaned=d.cleaned_status == "Cleaned").groupby(["fiscal_year", "iamfloc"]).agg(cleaned=("cleaned", "max"), lat=("lat", "first"), lon=("lon", "first"), wma=("wma", "first"))
    x, before = d.loc["FY23"], d.loc["FY22"].cleaned
    b = rows[(rows.season == 2022) & (rows.storm == "moderate")]
    x = x.assign(model=b.model.reindex(sd.blocks_of(x.lat, x.lon)).to_numpy(), before=before.reindex(x.index).to_numpy()).dropna()
    y, watershed = x.cleaned.to_numpy(bool), x.wma.to_numpy()
    square = pd.factorize(pd.Series(list(zip(x.lat // 0.03, x.lon // 0.03))))[0]
    return check("Drains that needed cleaning, July 2022 to June 2023", f"Ranking accuracy within a watershed ({AUC})", y.sum(), square,
                 {"Floodless": x.model, "Cleaned the year before": x.before,
                  "Floodless, ties broken by cleaning history": x.model.rank(method="dense") + 0.5 * x.before,
                  "Cleaned the year before, then Floodless": x.before + 0.5 * x.model.rank(pct=True)}, lambda s, i: within(y[i], s[i], watershed[i]))


def main():
    _, places, reports, rain, end = sd.load()
    rows = sd.season_rows(places, reports, rain, end)
    rows["model"] = sd.unseen(rows, sorted({2022, 2023, *NWS_SEASONS}), sd.MODEL_FEATURES)
    (RAW / "sd_checks.json").write_text(json.dumps(roads(rows) + nws(rows) + homes(rows) + depths(rows) + drains(rows), indent=1))


if __name__ == "__main__":
    assert within(np.array([0, 1, 0, 1]), np.array([1, 1, 2, 2]) + 0.5 * np.array([0, 1, 0, 1]), np.zeros(4)) == 0.75  # ties broken: 0.5 without
    assert within(np.array([0, 1, 0, 1]), np.array([1, 2, 9, 8]), np.array([0, 0, 1, 1])) == 0.5
    main()
