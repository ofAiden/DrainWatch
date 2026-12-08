"""How deep water gets: learned from the depths FEMA recorded in homes after the 22 January 2024 flood.

For a census block group, it predicts the share of homes that would get water at least 4 or 12 inches
deep in a storm like that one, from two things: the heavy-storm rating and how much of it is in a
FEMA high-risk flood zone. Rain is left out on purpose: in January 2024 the heaviest rain fell where
the worst flooding was, so a rain input took the credit that belongs to the place, and the site's
storms assume the same rain everywhere. Terrain inputs did worse than the flood zone on its own.
"""
import numpy as np
import pandas as pd
import shapely
from sklearn.linear_model import PoissonRegressor
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from download import RAW

FEATURES = ["rating", "flood_zone"]
DEPTHS = (4, 12)  # inches
SHARE = 0.01  # fixed before testing: severe if 1% of homes get 12 in, moderate if 1% get 4 in
PER = 1000  # learn homes per 1,000: on raw shares the penalty swamps the fit and the ranking flips
GROUPS = RAW / "sd_depth_groups.csv"  # written by validate.py, read by export.py


def block_group_of(lat, lon):
    """Census block group id for each point, or NaN outside them."""
    g = pd.read_csv(RAW / "sd_block_groups.csv", dtype={"geoid": str})
    point, shape = shapely.STRtree(shapely.from_geojson(g.geometry.values)).query(shapely.points(lon, lat), predicate="within")
    return pd.Series(g.geoid.values[shape], point).groupby(level=0).first().reindex(range(len(lat))).to_numpy()


def features(blocks):
    """Block group features from blocks with lat, lon, rating (0 to 1), flood_zone and pond_in."""
    blocks = blocks.assign(geoid=block_group_of(blocks.lat, blocks.lon)).dropna(subset=["geoid"])
    g = blocks.groupby("geoid")
    return g[["rating", "flood_zone", "lat", "lon"]].mean().assign(pond75=g.pond_in.quantile(0.75), blocks=g.size())


def block_groups(blocks):
    """Block groups with enough blocks and homes, and how many homes got 4 and 12 inches of water."""
    a = features(blocks)
    a["homes"] = pd.read_csv(RAW / "sd_block_groups.csv", dtype={"geoid": str}).set_index("geoid").hu100.reindex(a.index)
    a = a[(a.blocks >= 2) & (a.homes > 50)].dropna()
    f = pd.read_csv(RAW / "fema_homes.csv", dtype={"geoid": str})
    f = f[f.flooded.fillna(False).astype(bool)]
    for d in DEPTHS:
        a[f"wet_{d}"] = f[f.water_in >= d].groupby("geoid").size().reindex(a.index).fillna(0)
    a["square"] = pd.factorize(pd.Series(list(zip(a.lat // 0.03, a.lon // 0.03))))[0]
    return a


def fit(a, inches):
    model = make_pipeline(StandardScaler(), PoissonRegressor(alpha=0.01, max_iter=3000))
    return model.fit(a[FEATURES], PER * a[f"wet_{inches}"] / a.homes, poissonregressor__sample_weight=a.homes / a.homes.mean())


def share(model, x):
    """Expected share of homes with water this deep."""
    return model.predict(x[FEATURES]) / PER


def held_out(a, inches, repeats=5):
    """Each block group's share, predicted by models that never saw its 3 km square."""
    out = 0
    for r in range(repeats):
        part = pd.Series(0.0, a.index)
        for train, test in GroupKFold(5, shuffle=True, random_state=r).split(a, groups=a.square):
            part.iloc[test] = share(fit(a.iloc[train], inches), a.iloc[test])
        out = out + part / repeats
    return out


def severity(deep, shallow):
    return "severe" if deep >= SHARE else "moderate" if shallow >= SHARE else "minor"


def severities(a, x, seen=None):
    """Severity for each block group in x: what FEMA measured there in January 2024 or what the model predicts, whichever is worse.

    Learns from block groups `a`. `seen` holds the measurements for x, if they are not in `a`."""
    seen = a if seen is None else seen
    measured = {d: (seen[f"wet_{d}"] / seen.homes).reindex(x.index).fillna(0) for d in DEPTHS}
    return pd.Series([severity(*v) for v in zip(*(np.maximum(measured[d], share(fit(a, d), x)) for d in (12, 4)))], x.index)
