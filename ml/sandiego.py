"""San Diego model: how likely each block is to have a flood report on a day with a given amount of rain.

Learns from what was known by mid-2023 and the flood reports that came after. Reporting habits are an input
while training; every block is then given the same habits, so only physical risk and flood history count.

Run: .venv/bin/python ml/sandiego.py
"""
import json

import numpy as np
import pandas as pd
import shapely
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.metrics import roc_auc_score
from sklearn.model_selection import GroupKFold

from download import BLOCK, RAW
from features import daily_rain, landcover, ponding, terrain
from train import capture

KNOWN_BY = pd.Timestamp("2023-07-01")  # inputs come from before this date, flood reports to predict from after it
RAIN_START = "2018-01-01"
STORMS = {"light": (2.5, 12.7), "moderate": (12.7, 35), "heavy": (35, 1000)}  # mm of rain in a day
STORM_MM = {"light": 8, "moderate": 20, "heavy": 50}
POND_RAIN_MM = 50
GROUPS = {
    "history": ["flood_reports", "drain_reports"],
    "low_ground": ["pond_in", "sink_depth", "log_upstream", "rel_150m", "rel_500m", "slope"],
    "flood_zone": ["flood_zone"],
    "paving": ["impervious", "canopy"],
    "pipes": ["pipe_size", "pipe_year", "pipes", "drains"],
}
PHYSICAL = [f for g, fs in GROUPS.items() if g != "history" for f in fs]
MODEL_FEATURES = ["storm_mm", "habits"] + GROUPS["history"] + PHYSICAL
UP = {"storm_mm", "flood_reports", "drain_reports", "pond_in", "flood_zone", "habits"}
HISTORY_YEARS = 5
BOOTSTRAPS = 200


def blocks_of(lat, lon):
    return pd.MultiIndex.from_arrays([np.floor(np.asarray(lat) / BLOCK).astype(int), np.floor(np.asarray(lon) / BLOCK).astype(int)], names=["row", "col"])


def levels(index):
    """Group keys. Passing a MultiIndex to groupby directly would flatten it to plain tuples."""
    return [index.get_level_values(0), index.get_level_values(1)]


def load_inlets():
    d = pd.read_csv(RAW / "sd_drains.csv", low_memory=False)
    d = d[(d.code == "I") & d.lat.between(32.5, 33.15) & d.lon.between(-117.35, -116.9)].reset_index(drop=True)
    cache = RAW / "sd_inlets.csv"
    if not cache.exists():
        lat, lon = d.lat.values, d.lon.values
        pd.concat([terrain(lat, lon), landcover(lat, lon)], axis=1).assign(pond_in=ponding(lat, lon, [POND_RAIN_MM])[:, 0]).to_csv(cache, index=False)
    return pd.concat([d[["objectid", "loc_desc", "cpcode", "lat", "lon"]], pd.read_csv(cache)], axis=1)


def load_places(inlets):
    """One row per block with at least one inlet, with everything that does not change over time."""
    b = inlets.groupby(levels(blocks_of(inlets.lat, inlets.lon))).agg(
        lat=("lat", "mean"), lon=("lon", "mean"), drains=("lat", "size"), elevation_m=("elevation_m", "min"), pond_in=("pond_in", "max"),
        sink_depth=("sink_depth", "max"), log_upstream=("log_upstream", "max"), rel_150m=("rel_150m", "min"),
        rel_500m=("rel_500m", "min"), slope=("slope", "mean"), impervious=("impervious", "mean"), canopy=("canopy", "mean"))
    zone = shapely.union_all([shapely.from_geojson(g).buffer(0) for g in pd.read_csv(RAW / "sd_flood_zones.csv").geometry])
    shapely.prepare(zone)
    b["flood_zone"] = shapely.contains_xy(zone, b.lon.values, b.lat.values).astype(float)

    p = pd.read_csv(RAW / "sd_pipes.csv").dropna(subset=["from_latitude", "to_latitude"])
    p["size"] = p[["diameter", "width"]].max(axis=1).replace(0, np.nan)
    p["year"] = pd.to_datetime(p.inst_yr, unit="ms", errors="coerce").dt.year.where(lambda y: y.between(1900, 2026))
    where = blocks_of((p.from_latitude + p.to_latitude) / 2, (p.from_longitude + p.to_longitude) / 2)
    b = b.join(p.groupby(levels(where)).agg(pipe_size=("size", "max"), pipe_year=("year", "median"), pipes=("size", "size")))
    return b.assign(pipes=b.pipes.fillna(0))


def rain_cells(lat, lon):
    return list(zip((np.round(np.asarray(lat) * 8) / 8).tolist(), (np.round(np.asarray(lon) * 8) / 8).tolist()))


def load_reports(end):
    """Reports with the rain that fell that day or the day before. Duplicates of another report are dropped."""
    r = pd.read_csv(RAW / "sd_reports.csv", parse_dates=["date_requested"]).dropna(subset=["lat", "lng"])
    r = r[r.service_request_parent_id.isna() & r.lat.between(32.5, 33.15) & r.lng.between(-117.35, -116.9)].reset_index(drop=True)
    r["day"] = r.date_requested.dt.normalize()
    r["flood"] = (r.service_name == "Street Flooded") | ((r.service_name == "ROW Maintenance") & (r.service_name_detail == "FLOODED"))
    r["cell"] = rain_cells(r.lat, r.lng)
    rain = {c: daily_rain(*c, RAIN_START, end) for c in r.cell.unique()}
    r["rain_mm"] = [np.nanmax([rain[c].get(d, np.nan), rain[c].get(d - pd.Timedelta(days=1), np.nan), -1]) for c, d in zip(r.cell, r.day)]
    return r, rain


def count(places, r):
    n = pd.Series(1, index=blocks_of(r.lat, r.lng)).groupby(level=[0, 1]).sum()
    return n.reindex(places.index).fillna(0)


def add_history(places, reports, as_of):
    """Add what was known on a date: five years of reports, and each block's rank for reporting anything else."""
    past = reports[(reports.date_requested < as_of) & (reports.date_requested >= as_of - pd.DateOffset(years=HISTORY_YEARS))]
    c = pd.read_csv(RAW / "sd_report_counts.csv")
    c = c[c.year.isin([as_of.year - 2, as_of.year - 1])].groupby(["row", "col"]).reports.sum()
    return places.assign(
        flood_reports=count(places, past[past.flood & (past.rain_mm >= STORMS["light"][0])]),
        drain_reports=count(places, past[~past.flood]),
        habits=c.reindex(places.index).fillna(0).rank(pct=True))


def storm_rows(places, reports, rain, end):
    """One row per block per storm size: how many such days there were, and on how many flooding was reported."""
    after = reports[reports.flood & (reports.date_requested >= KNOWN_BY) & (reports.date_requested < end)]
    cells, out = rain_cells(places.lat, places.lon), []
    for storm, (low, high) in STORMS.items():
        days = {c: int(((s >= low) & (s < high) & (s.index >= KNOWN_BY) & (s.index < end)).sum()) for c, s in rain.items()}
        hit = after[(after.rain_mm >= low) & (after.rain_mm < high)]
        hit = hit.assign(block=blocks_of(hit.lat, hit.lng)).drop_duplicates(["block", "day"])
        out.append(places.assign(storm=storm, storm_mm=STORM_MM[storm], days=[days.get(c, 0) for c in cells], floods=count(places, hit)))
    rows = pd.concat(out)
    return rows[rows.days > 0]


def fit(rows, features):
    model = HistGradientBoostingRegressor(
        loss="poisson", max_iter=200, learning_rate=0.05, max_leaf_nodes=8, min_samples_leaf=100, l2_regularization=1, random_state=0,
        early_stopping=False, monotonic_cst={f: 1 for f in features if f in UP})
    return model.fit(rows[features], rows.floods / rows.days, sample_weight=rows.days)


def predict(model, rows, features):
    """Expected flood reports per storm day if every block reported as much as the typical block."""
    return model.predict(rows.assign(habits=0.5)[features])


def equal_reporters(y, score, decile, w):
    """Ranking accuracy comparing only blocks with similar reporting habits."""
    out = []
    for i in range(10):
        k = decile == i
        if 0 < (w[k] * y[k]).sum() < w[k].sum():
            out.append(roc_auc_score(y[k], score[k], sample_weight=w[k]))
    return np.mean(out)


def test(rows):
    group = pd.factorize(pd.Series(list(zip(rows.index.get_level_values(0) // 24, rows.index.get_level_values(1) // 24))))[0]  # 3 km squares
    sets = {
        "DrainWatch": MODEL_FEATURES,
        "Without past reports": ["storm_mm", "habits"] + PHYSICAL,
        "Without terrain or public records": ["storm_mm", "habits"] + GROUPS["history"],
    }
    scores = {n: np.zeros(len(rows)) for n in sets}
    for seed in range(3):
        for train, held in GroupKFold(8, shuffle=True, random_state=seed).split(rows, groups=group):
            for name, features in sets.items():
                scores[name][held] += predict(fit(rows.iloc[train], features), rows.iloc[held], features) / 3
    scores["Past flood reports rule"] = rows.flood_reports.to_numpy(float)
    scores["Simulated ponding alone"] = rows.pond_in.to_numpy(float)
    scores["Reporting habits alone"] = rows.habits.to_numpy(float)

    rng, results = np.random.default_rng(0), []
    draws = [rng.multinomial(group.max() + 1, np.full(group.max() + 1, 1 / (group.max() + 1))) for _ in range(BOOTSTRAPS)]
    for storm in STORMS:
        k = (rows.storm == storm).to_numpy()
        y, decile = (rows.floods[k] > 0).to_numpy(float), np.minimum((rows.habits[k] * 10).astype(int), 9).to_numpy()
        print(f"\n{storm}: {k.sum():,} blocks, {rows.days[k].median():.0f} storm days, {int(y.sum())} blocks with flood reports")
        boot = {n: np.array([equal_reporters(y, s[k], decile, d[group[k]].astype(float)) for d in draws]) for n, s in scores.items()}
        for name, s in scores.items():
            auc, found = equal_reporters(y, s[k], decile, np.ones(k.sum())), capture(y, s[k], np.ones(k.sum()))
            low, high = np.percentile(boot[name], [2.5, 97.5])
            gain = np.percentile(boot["DrainWatch"] - boot[name], [2.5, 97.5])
            print(f"  {name:34s} {auc:.3f} [{low:.3f}, {high:.3f}]   top 20% finds {found:.1%}   DrainWatch minus this [{gain[0]:+.3f}, {gain[1]:+.3f}]")
            results.append({"test": f"San Diego, {storm} storms, unseen areas", "model": name,
                            "metric": "Ranking accuracy among blocks that report equally often (AUC: 0.5 is guessing, 1 is perfect)",
                            "value": round(auc, 4), "ci_low": round(low, 4), "ci_high": round(high, 4), "n": int(k.sum())})
    return results


def load():
    end = pd.Timestamp(pd.read_csv(RAW / "sd_reports.csv", usecols=["date_requested"]).date_requested.max()).normalize()
    inlets = load_inlets()
    places = load_places(inlets)
    reports, rain = load_reports(f"{end:%Y-%m-%d}")
    return inlets, places, reports, rain, end


def main():
    inlets, places, reports, rain, end = load()
    f = reports[reports.flood & (reports.date_requested >= RAIN_START)]
    missing = np.mean([s.isna().mean() for s in rain.values()])
    print(f"{len(places):,} blocks; {len(f):,} flood reports since 2018, {(f.rain_mm >= 2.5).mean():.0%} with rain; {missing:.1%} of rain days missing")
    rows = storm_rows(add_history(places, reports, KNOWN_BY), reports, rain, end)
    (RAW / "sd_results.json").write_text(json.dumps(test(rows), indent=1))


if __name__ == "__main__":
    main()
