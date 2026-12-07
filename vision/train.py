"""Blocked vs clear culvert-opening classifier.

Uses a frozen ImageNet-pretrained MobileNetV3 as a feature extractor and a
logistic-regression head. Data: Zenodo record 7623641 (SIC synthetic images
and VHD hydraulics-lab images), unzipped under vision/raw/culvert/.

"partially blocked" is counted as blocked: it still needs an inspection.

Tests:
  * within each dataset, holding out whole capture sessions (images from one
    session are near-duplicate video frames, so a random split would leak);
  * across datasets: train on one, test on the other.
Neither dataset shows real field culverts or San Diego curb inlets.

Run: python vision/train.py   (writes vision/results.json)
"""
import json
import re
from pathlib import Path

import numpy as np
import torch
from PIL import Image
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from torchvision import models

HERE = Path(__file__).resolve().parent
ROOT = HERE / "raw" / "culvert" / "Culvert_Visual_Blockage_Assessment_Datasets"
SETS = {"SIC": "Synthetic_Images_of_Culverts (SIC)", "VHD": "Visual_Hydraulics_Lab_Blockage_Dataset (VHBD)"}
CLASSES = {"clear": 0, "partially blocked": 1, "blocked": 1}
CACHE = HERE / "raw" / "features.npz"
rng = np.random.default_rng(0)


def session(name, dataset):
    """Group id: images taken close together in time share a group."""
    if dataset == "SIC":
        return name[:8]                          # .NET ticks; first 8 digits ~ 17-minute windows
    m = re.search(r"(\d{4})-?(\d{2})-?(\d{2})[-_ ](\d{2})", name)
    if m:
        return "".join(m.groups())               # date + hour
    m = re.search(r"on (\d+-\d+-\d+) at (\d+)", name)
    return "-".join(m.groups()) if m else name.split("_box")[0]


def listing():
    rows = []
    for ds, folder in SETS.items():
        for cls, label in CLASSES.items():
            for p in sorted((ROOT / folder / "Culvert_Opening_Blockage_Classification" / cls).glob("*.png")):
                rows.append((ds, str(p), label, ds + ":" + session(p.name, ds)))
    return rows


def features(rows):
    paths = [r[1] for r in rows]
    if CACHE.exists():
        c = np.load(CACHE, allow_pickle=False)
        if list(c["paths"]) == paths:
            return c["x"]
    weights = models.MobileNet_V3_Large_Weights.IMAGENET1K_V2
    net = models.mobilenet_v3_large(weights=weights)
    net.classifier = torch.nn.Identity()
    net.eval()
    prep = weights.transforms()
    out = []
    with torch.inference_mode():
        for i in range(0, len(paths), 64):
            batch = torch.stack([prep(Image.open(p).convert("RGB")) for p in paths[i:i + 64]])
            out.append(net(batch).numpy())
            print(f"features {i + len(batch)}/{len(paths)}", flush=True)
    x = np.concatenate(out).astype(np.float32)
    np.savez(CACHE, x=x, paths=np.array(paths))
    return x


def clf():
    return make_pipeline(StandardScaler(), LogisticRegression(max_iter=3000, C=0.1, class_weight="balanced"))


def balanced_acc(y, p):
    return float(np.mean([np.mean(p[y == k] == k) for k in (0, 1)]))


def boot_ci(y, p, groups, n=1000):
    """95% interval by resampling whole sessions."""
    ug = np.unique(groups)
    idx = {g: np.flatnonzero(groups == g) for g in ug}
    vals = []
    for _ in range(n):
        take = np.concatenate([idx[g] for g in rng.choice(ug, len(ug))])
        if len(np.unique(y[take])) == 2:
            vals.append(balanced_acc(y[take], p[take]))
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


def row(test, model, y, p, groups):
    lo, hi = boot_ci(y, p, groups)
    return {"test": test, "model": model, "metric": "balanced accuracy",
            "value": round(balanced_acc(y, p), 3), "ci_low": round(lo, 3), "ci_high": round(hi, 3), "n": int(len(y))}


def main():
    rows = listing()
    x = features(rows)
    ds = np.array([r[0] for r in rows]); y = np.array([r[2] for r in rows]); g = np.array([r[3] for r in rows])
    results = []

    for name in SETS:
        m = ds == name
        sessions = np.unique(g[m])
        test_s = set(rng.choice(sessions, max(1, round(len(sessions) * 0.25)), replace=False))
        te = m & np.isin(g, list(test_s)); tr = m & ~te
        print(f"{name}: {len(sessions)} sessions, train {tr.sum()}, test {te.sum()}")
        p = clf().fit(x[tr], y[tr]).predict(x[te])
        label = f"{name} culvert openings, held-out capture sessions (blocked vs clear)"
        results.append(row(label, "MobileNetV3 features + logistic regression", y[te], p, g[te]))
        majority = np.full(te.sum(), np.bincount(y[tr]).argmax())
        results.append(row(label, "Baseline: always guess the most common class", y[te], majority, g[te]))

    for a, b in (("SIC", "VHD"), ("VHD", "SIC")):
        tr, te = ds == a, ds == b
        p = clf().fit(x[tr], y[tr]).predict(x[te])
        results.append(row(f"Trained on {a}, tested on {b} (blocked vs clear)",
                           "MobileNetV3 features + logistic regression", y[te], p, g[te]))

    (HERE / "results.json").write_text(json.dumps(results, indent=1) + "\n")
    for r in results:
        print(r)


if __name__ == "__main__":
    main()
