"""San Diego model: how likely each block is to have a flood report on a day with a given amount of rain.

Each rainy season (July to June) is one lesson: what was known on July 1, then the flood reports that followed.
Reporting habits are an input while training; every block is then given the same habits, so only physical risk
and flood history count.

Run: .venv/bin/python ml/sandiego.py
"""
import json

import numpy as np
import pandas as pd
import shapely
from scipy.ndimage import gaussian_filter
from sklearn.ensemble import HistGradientBoostingRegressor
from sklearn.model_selection import GroupKFold
from xgboost import XGBRegressor

from download import BLOCK, RAW
from features import GRID_STEP, daily_rain, landcover, local_cells, local_rain, ponding, terrain

FIRST_SEASON = 2019  # a season is named for the year it starts; flood reports begin in 2018
FINAL_SEASONS = (2025, 2026)  # every design choice was made on 2022 to 2024, so these are the test
RAIN_START = "2018-01-01"
STORMS = {"light": (2.5, 12.7), "moderate": (12.7, 35), "heavy": (35, 1000)}  # mm of rain in a day
STORM_MM = {"light": 8, "moderate": 20, "heavy": 50}
POND_RAIN_MM = 50
GROUPS = {
    "history": ["flood_reports", "drain_reports",
                "flood_near_1", "flood_near_2", "flood_near_5", "drain_near_1", "drain_near_2", "drain_near_5"],
    "low_ground": ["pond_in", "sink_depth", "log_upstream", "rel_150m", "rel_500m", "slope"],
    "flood_zone": ["flood_zone"],
    "paving": ["impervious", "canopy"],
    "pipes": ["pipe_size", "pipe_year", "pipes", "drains"],
}
PHYSICAL = [f for g, fs in GROUPS.items() if g != "history" for f in fs]
HABITS = ["habits", "other_near_2", "other_near_5"]
MODEL_FEATURES = ["storm_mm"] + HABITS + GROUPS["history"] + PHYSICAL
UP = {"storm_mm", "habits", "pond_in", "flood_zone", *GROUPS["history"]}
HISTORY_YEARS = 5
BOOTSTRAPS, REPEATS = 500, 3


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


def street_points():
    """Points about every 50 m along every City street and alley, with the lay of the land at each."""
    cache = RAW / "sd_street_points.csv"
    if not cache.exists():
        lines = [part for g in shapely.from_geojson(pd.read_csv(RAW / "sd_streets.csv").geometry.values) for part in getattr(g, "geoms", [g])]
        at = np.array([line.interpolate((i + 0.5) / n, normalized=True).coords[0] for line in lines for n in [max(1, int(np.ceil(line.length / 0.0005)))] for i in range(n)])
        at = at[(at[:, 1] > 32.5) & (at[:, 1] < 33.15) & (at[:, 0] > -117.35) & (at[:, 0] < -116.9)]
        lat, lon = at[:, 1], at[:, 0]
        pd.concat([pd.DataFrame({"lat": lat, "lon": lon}), terrain(lat, lon), landcover(lat, lon)], axis=1).assign(
            pond_in=ponding(lat, lon, [POND_RAIN_MM])[:, 0]).to_csv(cache, index=False)
    return pd.read_csv(cache)


def load_places(inlets):
    """One row per block with a street or a storm drain, with everything that does not change over time."""
    points = pd.concat([street_points(), inlets.assign(drain=1)])
    b = points.groupby(levels(blocks_of(points.lat, points.lon))).agg(
        lat=("lat", "mean"), lon=("lon", "mean"), drains=("drain", "sum"), elevation_m=("elevation_m", "min"), pond_in=("pond_in", "max"),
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


def load_rain(end):
    """Daily rain in mm, one column per 1 km square. Where NOAA's 1 km record is blank, uses radar rain for the 14 km square around it."""
    local = local_rain()
    index = pd.date_range(RAIN_START, end)
    lat, lon = 20 + (1498 + local.columns // 58) * GRID_STEP, -130 + (1516 + local.columns % 58) * GRID_STEP
    wide = pd.DataFrame({c: daily_rain(*c, RAIN_START, f"{end:%Y-%m-%d}").reindex(index) for c in set(zip(np.round(lat * 8) / 8, np.round(lon * 8) / 8))})
    wide = wide[list(zip(np.round(lat * 8) / 8, np.round(lon * 8) / 8))].set_axis(local.columns, axis=1)
    return local.reindex(index).fillna(wide)


def load_reports(end):
    """Reports with the rain that fell that day or the day before. Duplicates of another report are dropped."""
    r = pd.read_csv(RAW / "sd_reports.csv", parse_dates=["date_requested"]).dropna(subset=["lat", "lng"])
    r = r[r.service_request_parent_id.isna() & r.lat.between(32.5, 33.15) & r.lng.between(-117.35, -116.9)].reset_index(drop=True)
    r["day"] = r.date_requested.dt.normalize()
    r["flood"] = (r.service_name == "Street Flooded") | ((r.service_name == "ROW Maintenance") & (r.service_name_detail == "FLOODED")) | r.says_flood
    rain = load_rain(end)
    wettest = np.fmax(rain.values, rain.shift().values)
    row = rain.index.get_indexer(r.day)
    r["rain_mm"] = np.where(row >= 0, np.nan_to_num(wettest[row, local_cells(r.lat, r.lng)], nan=-1), -1)
    return r, rain


def count(places, r):
    n = pd.Series(1, index=blocks_of(r.lat, r.lng)).groupby(level=[0, 1]).sum()
    return n.reindex(places.index).fillna(0)


def nearby(places, counts, spread):
    """Counts in the surrounding blocks, fading with distance. `spread` is in blocks, about 125 m each."""
    rows, cols = [np.r_[places.index.get_level_values(i), counts.index.get_level_values(i)] for i in (0, 1)]
    grid = np.zeros((np.ptp(rows) + 1, np.ptp(cols) + 1))
    assert grid.size < 1e6, "a report is far outside the city"
    at = lambda index: (index.get_level_values(0) - rows.min(), index.get_level_values(1) - cols.min())
    grid[at(counts.index)] = counts.values
    return gaussian_filter(grid, spread, mode="constant")[at(places.index)] * 2 * np.pi * spread ** 2


def add_history(places, reports, as_of):
    """Add what was known on a date: five years of reports, here and nearby, and how much people report anything else."""
    past = reports[(reports.date_requested < as_of) & (reports.date_requested >= as_of - pd.DateOffset(years=HISTORY_YEARS))]
    years = min(HISTORY_YEARS, (as_of - pd.Timestamp(RAIN_START)).days / 365.25)
    groups = {"flood": past[past.flood & (past.rain_mm >= STORMS["light"][0])], "drain": past[~past.flood]}
    c = pd.read_csv(RAW / "sd_report_counts.csv")
    c = c[c.row.between(32.5 / BLOCK, 33.15 / BLOCK) & c.col.between(-117.35 / BLOCK, -116.9 / BLOCK)]
    other = c[c.year.isin([as_of.year - 2, as_of.year - 1])].groupby(["row", "col"]).reports.sum()
    out = places.assign(flood_reports=count(places, groups["flood"]), drain_reports=count(places, groups["drain"]),
                        habits=other.reindex(places.index).fillna(0).rank(pct=True))
    for name, r in groups.items():
        n = pd.Series(1, blocks_of(r.lat, r.lng)).groupby(level=[0, 1]).sum()
        for spread in (1, 2, 5):
            out[f"{name}_near_{spread}"] = nearby(places, n, spread) / years
    for spread in (2, 5):
        out[f"other_near_{spread}"] = nearby(places, other, spread)
    return out


def season_rows(places, reports, rain, end):
    """One row per block, season and storm size: how many such days there were, and on how many flooding was reported."""
    cells, out = local_cells(places.lat, places.lon), []
    for season in range(FIRST_SEASON, end.year - (end.month < 7) + 1):
        start = pd.Timestamp(f"{season}-07-01")
        stop = min(pd.Timestamp(f"{season + 1}-07-01"), end)
        known = add_history(places, reports, start)
        after = reports[reports.flood & (reports.date_requested >= start) & (reports.date_requested < stop)]
        for storm, (low, high) in STORMS.items():
            days = (rain[start:stop - pd.Timedelta(days=1)].values >= low).sum(0) - (rain[start:stop - pd.Timedelta(days=1)].values >= high).sum(0)
            hit = after[(after.rain_mm >= low) & (after.rain_mm < high)]
            hit = hit.assign(block=blocks_of(hit.lat, hit.lng)).drop_duplicates(["block", "day"])
            out.append(known.assign(season=season, storm=storm, storm_mm=STORM_MM[storm], days=days[cells], floods=count(places, hit)))
    rows = pd.concat(out)
    return rows[rows.days > 0]


def fit(rows, features):
    model = XGBRegressor(
        objective="count:poisson", n_estimators=300, learning_rate=0.03, max_depth=4, min_child_weight=5, subsample=0.8, colsample_bytree=0.8,
        random_state=0, monotone_constraints=tuple(int(f in UP) for f in features))
    return model.fit(rows[features], rows.floods / rows.days, sample_weight=rows.days)


def predict(model, rows, features):
    """Expected flood reports per storm day if every block reported as much as the typical block."""
    return model.predict(rows.assign(**rows[HABITS].median())[features])


def squares(rows):
    """3 km squares, which are held out whole."""
    return pd.factorize(pd.Series(list(zip(rows.index.get_level_values(0) // 24, rows.index.get_level_values(1) // 24))))[0]


def unseen(rows, seasons, features, fit=fit, predict=predict, repeats=REPEATS):
    """Predict each season in squares the model never saw, learning only from earlier seasons."""
    season, score = rows.season.to_numpy(), np.zeros(len(rows))
    for seed in range(repeats):
        for train, held in GroupKFold(5, shuffle=True, random_state=seed).split(rows, groups=squares(rows)):
            for s in seasons:
                test = held[season[held] == s]
                score[test] += predict(fit(rows.iloc[train[season[train] < s]], features), rows.iloc[test], features) / repeats
    return score


def equal_reporters(rows):
    """Groups of rows from the same season and storm size whose reporting habits alone predict about the same."""
    x, y, p = rows[HABITS + ["storm_mm"]], rows.floods / rows.days, np.zeros(len(rows))
    for train, held in GroupKFold(5, shuffle=True, random_state=9).split(rows, groups=squares(rows)):
        model = HistGradientBoostingRegressor(loss="poisson", max_iter=100, learning_rate=0.05, max_leaf_nodes=6, min_samples_leaf=300,
                                              monotonic_cst={f: 1 for f in HABITS}, early_stopping=False)
        p[held] = model.fit(x.iloc[train], y.iloc[train], sample_weight=rows.days.iloc[train]).predict(x.iloc[held])
    keys = [rows.season.to_numpy(), rows.storm.to_numpy()]
    twentieth = (pd.Series(p).groupby(keys).rank(pct=True) * 20).clip(upper=19.99).astype(int)
    return pd.factorize(pd.Series(list(zip(*keys, twentieth))))[0], p


def fair_auc(y, score, group, weights):
    """How often a flooded block outranks a dry one in its group; ties count half. One value per row of `weights`."""
    won, floods = np.zeros(len(weights)), np.zeros(len(weights))
    for g in np.unique(group):
        i = np.flatnonzero(group == g)
        if not y[i].any():
            continue
        i = i[np.argsort(score[i], kind="stable")]
        wet, dry = weights[:, i] * y[i], weights[:, i] * ~y[i]
        tied = np.r_[0, np.flatnonzero(np.diff(score[i])) + 1]
        wet, dry = np.add.reduceat(wet, tied, 1), np.add.reduceat(dry, tied, 1)
        won += (wet * (dry.cumsum(1) - dry / 2)).sum(1) / np.maximum(dry.sum(1), 1)
        floods += wet.sum(1)
    return won / floods


def compare(rows, scores, seasons, test, ours="Floodless"):
    """Score every model on the same rows, with ranges from resampling whole squares."""
    groups, _ = equal_reporters(rows)
    square, n = squares(rows), squares(rows).max() + 1
    draws = np.vstack([np.ones(n, int), np.random.default_rng(0).multinomial(n, np.full(n, 1 / n), BOOTSTRAPS)])
    results = []
    for storm in ("all", *STORMS):
        k = np.flatnonzero(rows.season.isin(seasons) & ((rows.storm == storm) | (storm == "all")))
        y = rows.floods.to_numpy()[k] > 0
        auc = {m: fair_auc(y, np.asarray(s, float)[k], groups[k], draws[:, square[k]].astype(float)) for m, s in scores.items()}
        print(f"\n{test}, {storm} storms: {len(k):,} rows, {y.sum()} with flood reports")
        for m, a in auc.items():
            low, high = np.nanpercentile(a[1:], [2.5, 97.5])
            gain = np.nanpercentile(auc[ours][1:] - a[1:], [2.5, 97.5])
            print(f"  {m:40s} {a[0]:.3f} [{low:.3f}, {high:.3f}]   {ours} minus this [{gain[0]:+.3f}, {gain[1]:+.3f}]", flush=True)
            results.append({"test": f"{test}, {storm} storms", "model": m,
                            "metric": "Ranking accuracy among blocks that report equally often (AUC: 0.5 is guessing, 1 is perfect)",
                            "value": round(a[0], 4), "ci_low": round(low, 4), "ci_high": round(high, 4), "n": int(y.sum())})
    return results


def load():
    end = pd.Timestamp(pd.read_csv(RAW / "sd_reports.csv", usecols=["date_requested"]).date_requested.max()).normalize()
    inlets = load_inlets()
    places = load_places(inlets)
    reports, rain = load_reports(end)
    return inlets, places, reports, rain, end


def main():
    _, places, reports, rain, end = load()
    rows = season_rows(places, reports, rain, end)
    print(f"{len(places):,} blocks; {int(rows.floods.sum()):,} block-days with a rainy-day flood report since {FIRST_SEASON}")
    scores = {
        "Floodless": unseen(rows, FINAL_SEASONS, MODEL_FEATURES),
        "Floodless without past reports": unseen(rows, FINAL_SEASONS, ["storm_mm"] + HABITS + PHYSICAL),
        "Floodless without terrain or records": unseen(rows, FINAL_SEASONS, ["storm_mm"] + HABITS + GROUPS["history"]),
        "Counting past flood reports nearby": rows.flood_near_1,
        "Counting past flood reports on the block": rows.flood_reports,
        "Simulated ponding alone": rows.pond_in,
        "Reporting habits alone": equal_reporters(rows)[1],
    }
    results = compare(rows, scores, FINAL_SEASONS, "San Diego, July 2025 on, unseen areas")
    (RAW / "sd_results.json").write_text(json.dumps(results, indent=1))


if __name__ == "__main__":
    y, g = np.array([0, 0, 1, 1]) > 0, np.zeros(4, int)
    assert fair_auc(y, np.array([1., 2, 3, 4]), g, np.ones((1, 4)))[0] == 1
    assert fair_auc(y, np.ones(4), g, np.ones((1, 4)))[0] == 0.5
    assert fair_auc(y, np.array([1., 3, 2, 4]), g, np.array([[1., 1, 1, 1], [1, 0, 1, 1]])).tolist() == [0.75, 1]
    main()
