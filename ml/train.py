"""Train the flood model and test it on neighborhoods it never saw.

Run: python3 ml/train.py
"""
import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import HistGradientBoostingClassifier
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import GroupKFold
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from features import RAW, TERRAIN
from nyc import TABLE

RAIN = ["rain_1h_mm", "rain_mm", "rain_prior_7d_mm"]
PLACE = TERRAIN + ["impervious", "canopy", "drains_100m"]
COMPLAINTS = ["reports_250m"]
FEATURES = RAIN + PLACE + COMPLAINTS
DEPTHS_IN = (0.01, 4, 12)  # any flooding, 4 inches, 12 inches
# More rain, complaints, ponding or paving may raise the risk but never lower it.
DIRECTION = {"rain_1h_mm": 1, "rain_mm": 1, "reports_250m": 1, "sink_depth": 1, "log_upstream": 1, "impervious": 1, "rel_150m": -1, "rel_500m": -1}
MODEL = RAW / "model.joblib"
INSPECT_SHARE = 0.2
BOOTSTRAPS = 300


def boosted(features):
    return HistGradientBoostingClassifier(
        max_iter=150, learning_rate=0.05, max_leaf_nodes=8, min_samples_leaf=50, l2_regularization=1, random_state=0,
        early_stopping=False, monotonic_cst={f: d for f, d in DIRECTION.items() if f in features})


def logistic(features):
    return make_pipeline(SimpleImputer(), StandardScaler(), LogisticRegression(max_iter=2000))


def out_of_sample(make, features, table, y, future_from=None, wanted=None):
    """Predict each community board with a model that never saw it (nor, with future_from, any later storm).

    `wanted` limits the rows predicted, for slow models.
    """
    p = np.full(len(table), np.nan)
    is_late = (table.date >= future_from).to_numpy() if future_from else None
    for train, test in GroupKFold(5, shuffle=True, random_state=0).split(table, groups=table.communityboard):
        if future_from:
            train, test = train[~is_late[train]], test[is_late[test]]
        if wanted is not None:
            test = test[wanted[test]]
        if not len(test):
            continue
        p[test] = make(features).fit(table[features].iloc[train], y[train]).predict_proba(table[features].iloc[test])[:, 1]
    return p


def capture(y, score, weight, share=INSPECT_SHARE):
    """Share of the floods found by checking the top `share` of places. Tied places get average credit."""
    levels, group = np.unique(-score, return_inverse=True)
    total = np.bincount(group, weight, len(levels))
    floods = np.bincount(group, weight * y, len(levels))
    before = np.cumsum(total) - total
    taken = np.clip((share * total.sum() - before) / np.where(total > 0, total, 1), 0, 1)
    return (floods * taken).sum() / floods.sum()


def by_storm(storms, score, weight):
    """Average ranking quality within each storm: (AUC, share of floods captured)."""
    out = []
    for rows, y in storms:
        w = weight[rows]
        if 0 < (w * y).sum() < w.sum():
            out.append((roc_auc_score(y, score[rows], sample_weight=w), capture(y, score[rows], w)))
    return np.mean(out, axis=0)


def storm_groups(table, y, usable):
    """Storm days with at least 20 working sensors, 3 or more of them flooded."""
    groups = []
    for rows in table[usable].groupby("date").indices.values():
        rows = np.flatnonzero(usable)[rows]
        if len(rows) >= 20 and y[rows].sum() >= 3:
            groups.append((rows, y[rows]))
    return groups


def compare(table, y, scores, title, reference="Combined model"):
    usable = np.all([~np.isnan(s) for s in scores.values()], axis=0)
    storms = storm_groups(table, y, usable)
    n = sum(len(r) for r, _ in storms)
    print(f"\n{title}: {len(storms)} storms, {n:,} sensor-days, {int(sum(v.sum() for _, v in storms))} floods")
    boards, code = np.unique(table.communityboard, return_inverse=True)
    rng = np.random.default_rng(0)
    draws = [rng.multinomial(len(boards), np.ones(len(boards)) / len(boards))[code].astype(float) for _ in range(BOOTSTRAPS)]
    boot = {m: np.array([by_storm(storms, s, w) for w in draws]) for m, s in scores.items()}
    rows = []
    for name, s in scores.items():
        point = by_storm(storms, s, np.ones(len(table)))
        low, high = np.percentile(boot[name], [2.5, 97.5], axis=0)
        gain = np.percentile(boot[reference] - boot[name], [2.5, 97.5], axis=0)
        print(f"  {name:34s} AUC {point[0]:.3f} [{low[0]:.3f}, {high[0]:.3f}]   "
              f"top {INSPECT_SHARE:.0%} finds {point[1]:.1%} [{low[1]:.1%}, {high[1]:.1%}]   "
              f"{reference} minus this: AUC [{gain[0, 0]:+.3f}, {gain[1, 0]:+.3f}], found [{gain[0, 1]:+.3f}, {gain[1, 1]:+.3f}]")
        for i, metric in enumerate(("Ranking accuracy within a storm (AUC)", f"Floods found by checking the top {INSPECT_SHARE:.0%} of places")):
            rows.append({"test": title, "model": name, "metric": metric, "value": round(point[i], 4),
                         "ci_low": round(low[i], 4), "ci_high": round(high[i], 4), "n": n})
    return rows


def all_scores(table, y, future_from=None):
    run = lambda make, features: out_of_sample(make, features, table, y, future_from)
    return {
        "Combined model": run(boosted, FEATURES),
        "Combined, simple (logistic)": run(logistic, FEATURES),
        "Without complaints": run(boosted, RAIN + PLACE),
        "Rain and complaints only": run(boosted, RAIN + COMPLAINTS),
        **{f"Complaints rule ({r} m)": table[f"reports_{r}m"].to_numpy(float) for r in (100, 250, 500)},
    }


def main():
    table = pd.read_csv(TABLE, parse_dates=["date"])
    results = []
    for depth, label in ((0.01, "any flooding"), (4, "4 inches or more")):
        y = (table.depth_in >= depth).to_numpy(float)
        scores = all_scores(table, y)
        results += compare(table, y, scores, f"Unseen neighborhoods, {label}")
        p = scores["Combined model"]
        print(f"  all days together: AUC {roc_auc_score(y, p):.3f}, average precision {average_precision_score(y, p):.3f} "
              f"(chance {y.mean():.3f}), Brier {brier_score_loss(y, p):.4f} (always guessing the average {y.mean() * (1 - y.mean()):.4f})")
        results += compare(table, y, all_scores(table, y, "2026-01-01"), f"Unseen neighborhoods and 2026 storms, {label}")

    models = {d: boosted(FEATURES).fit(table[FEATURES], table.depth_in >= d) for d in DEPTHS_IN}
    joblib.dump({"models": models, "features": FEATURES}, MODEL)
    pd.DataFrame(results).to_json(RAW / "results.json", orient="records", indent=1)


if __name__ == "__main__":
    y, w = np.array([1, 0, 0, 0, 1.0]), np.ones(5)
    assert capture(y, np.array([5, 4, 3, 2, 1.0]), w) == 0.5
    assert np.isclose(capture(y, np.zeros(5), w), 0.2)  # all tied: no better than chance
    main()
