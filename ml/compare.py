"""Compare model designs from the flood literature on the seasons used to choose Floodless's design.

Run: .venv/bin/python ml/compare.py   (about an hour; the terrain net alone takes 35 minutes)
"""
import json
import os

os.environ["TABPFN_DISABLE_TELEMETRY"] = "1"

import numpy as np
import torch
from sklearn.ensemble import HistGradientBoostingRegressor, RandomForestRegressor
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import QuantileTransformer
from torch import nn

import sandiego as sd
from features import RAW, TILE, tile_ground, tile_xy

SEASONS = (2022, 2023, 2024)
DEVICE = "mps" if torch.backends.mps.is_available() else "cpu"


class Trees:
    def __init__(self, model):
        self.model = make_pipeline(SimpleImputer(), model)

    def fit(self, rows, features):
        self.model.fit(rows[features], rows.floods / rows.days, **{f"{self.model.steps[-1][0]}__sample_weight": rows.days})
        return self

    def score(self, rows, features):
        return self.model.predict(rows[features])


class Logistic:
    def fit(self, rows, features):
        self.model = make_pipeline(SimpleImputer(), QuantileTransformer(output_distribution="normal", n_quantiles=200, random_state=0),
                                   LogisticRegression(C=0.1, max_iter=2000)).fit(rows[features], rows.floods > 0)
        return self

    def score(self, rows, features):
        return self.model.predict_proba(rows[features])[:, 1]


class TabPFN:
    """Pretrained table model shown every flood and a sample of dry rows, after doi.org/10.1016/j.cacaie.2026.100268."""

    def fit(self, rows, features):
        from tabpfn import TabPFNClassifier
        from tabpfn.constants import ModelVersion
        wet, dry = np.flatnonzero(rows.floods > 0), np.flatnonzero(rows.floods == 0)
        keep = np.r_[wet, np.random.default_rng(0).choice(dry, max(1500, 3000 - len(wet)), replace=False)]
        self.model = TabPFNClassifier.create_default_for_version(ModelVersion.V2, device=DEVICE, n_estimators=2, random_state=0)
        self.model.fit(rows[features].to_numpy()[keep], (rows.floods.to_numpy()[keep] > 0).astype(int))
        return self

    def score(self, rows, features):
        x = rows[features].to_numpy()
        return np.concatenate([self.model.predict_proba(x[i:i + 2000])[:, 1] for i in range(0, len(x), 2000)])


class MLP(nn.Module):
    def __init__(self, n):
        super().__init__()
        self.net = nn.Sequential(nn.Linear(n, 64), nn.GELU(), nn.Dropout(0.2), nn.Linear(64, 64), nn.GELU(), nn.Dropout(0.2), nn.Linear(64, 1))

    def forward(self, x, terrain):
        return self.net(x)[:, 0]


class Transformer(nn.Module):
    """FT-Transformer: each input becomes a token."""

    def __init__(self, n, width=32):
        super().__init__()
        self.scale, self.shift = nn.Parameter(torch.randn(n, width) * 0.1), nn.Parameter(torch.randn(n, width) * 0.1)
        self.start = nn.Parameter(torch.zeros(1, 1, width))
        layer = nn.TransformerEncoderLayer(width, 4, 64, 0.1, "gelu", batch_first=True, norm_first=True)
        self.encoder, self.out = nn.TransformerEncoder(layer, 2, enable_nested_tensor=False), nn.Linear(width, 1)

    def forward(self, x, terrain):
        tokens = torch.cat([self.start.expand(len(x), 1, -1), x[:, :, None] * self.scale + self.shift], 1)
        return self.out(self.encoder(tokens)[:, 0])[:, 0]


def picture_encoder():
    layers, width = [], 1
    for w in (16, 32, 32):
        layers += [nn.Conv2d(width, w, 3, padding=1), nn.GroupNorm(4, w), nn.GELU(), nn.MaxPool2d(2)]
        width = w
    return nn.Sequential(*layers)


class TerrainFusion(nn.Module):
    """Close and wide elevation pictures joined to the numbers by cross-attention, after arXiv 2611.05220 and HESS 28, 5443."""

    def __init__(self, n, width=32):
        super().__init__()
        self.near, self.wide = picture_encoder(), picture_encoder()
        self.numbers = nn.Sequential(nn.Linear(n, 64), nn.GELU(), nn.Dropout(0.2), nn.Linear(64, width), nn.GELU())
        self.attend = nn.MultiheadAttention(width, 4, batch_first=True)
        self.out = nn.Sequential(nn.Dropout(0.3), nn.Linear(2 * width, 32), nn.GELU(), nn.Linear(32, 1))

    def forward(self, x, terrain):
        tokens = torch.cat([self.near(terrain[:, :1]).flatten(2), self.wide(terrain[:, 1:]).flatten(2)], 2).transpose(1, 2)
        q = self.numbers(x)
        seen, _ = self.attend(q[:, None], tokens, tokens)
        return self.out(torch.cat([q, seen[:, 0]], 1))[:, 0]


class Net:
    def __init__(self, design, pictures, steps=600):
        self.design, self.pictures, self.steps = design, pictures, steps

    def tensors(self, rows, features):
        x = torch.tensor(self.prepare.transform(rows[features]), dtype=torch.float32, device=DEVICE).clamp(-3, 3)
        return x, torch.tensor(rows.place.to_numpy(), device=DEVICE)

    def fit(self, rows, features):
        self.prepare = make_pipeline(SimpleImputer(), QuantileTransformer(output_distribution="normal", n_quantiles=200, random_state=0)).fit(rows[features])
        x, place = self.tensors(rows, features)
        wet = (rows.floods > 0).to_numpy()
        target = torch.tensor(wet, dtype=torch.float32, device=DEVICE)
        torch.manual_seed(0)
        rng = np.random.default_rng(0)
        self.net = self.design(len(features)).to(DEVICE).train()
        optimizer = torch.optim.AdamW(self.net.parameters(), weight_decay=0.05)
        schedule = torch.optim.lr_scheduler.OneCycleLR(optimizer, 3e-3, total_steps=self.steps)
        for _ in range(self.steps):
            i = torch.tensor(np.r_[rng.choice(np.flatnonzero(wet), 64), rng.integers(0, len(wet), 320)], device=DEVICE)  # floods are rare
            pictures = torch.rot90(self.pictures[place[i]], int(rng.integers(4)), (2, 3))
            loss = nn.functional.binary_cross_entropy_with_logits(self.net(x[i], pictures), target[i])
            optimizer.zero_grad()
            loss.backward()
            optimizer.step()
            schedule.step()
        self.net.eval()
        return self

    @torch.no_grad()
    def score(self, rows, features):
        x, place = self.tensors(rows, features)
        return torch.cat([self.net(x[i:i + 2048], self.pictures[place[i:i + 2048]]) for i in range(0, len(x), 2048)]).cpu().numpy()


def terrain_pictures(places):
    """Two 32 x 32 elevation pictures around each place, a close one and a wide one, relative to the place itself."""
    path = RAW / f"sd_pictures_{len(places)}.npy"
    if not path.exists():
        out = np.zeros((len(places), 2, 32, 32), "float32")
        x, y = tile_xy(places.lat.to_numpy(), places.lon.to_numpy())
        tiles = np.floor(x).astype(int), np.floor(y).astype(int)
        for tx, ty in sorted(set(zip(*[t.tolist() for t in tiles]))):
            z, _ = tile_ground(tx, ty)
            for k in np.flatnonzero((tiles[0] == tx) & (tiles[1] == ty)):
                r, c = int((y[k] - ty) * TILE) + TILE, int((x[k] - tx) * TILE) + TILE
                wide = z[r - 64:r + 64, c - 64:c + 64].reshape(32, 4, 32, 4).mean((1, 3))
                out[k] = np.clip(z[r - 16:r + 16, c - 16:c + 16] - z[r, c], -5, 5) / 5, np.clip(wide - z[r, c], -20, 20) / 20
        np.save(path, out)
    return torch.tensor(np.load(path), device=DEVICE)


def main(steps=600, slow=True):
    _, places, reports, rain, end = sd.load()
    rows = sd.season_rows(places, reports, rain, end)
    rows = rows[rows.season <= max(SEASONS)]  # the final test seasons stay out of every choice
    rows["place"] = places.index.get_indexer(rows.index)
    pictures = terrain_pictures(places)
    boosted = lambda: HistGradientBoostingRegressor(
        loss="poisson", max_iter=200, learning_rate=0.05, max_leaf_nodes=8, min_samples_leaf=100, l2_regularization=1, random_state=0,
        early_stopping=False, monotonic_cst=[int(f in sd.UP) for f in sd.MODEL_FEATURES])
    designs = {
        "Gradient boosting (scikit-learn)": lambda: Trees(boosted()),
        "Random forest": lambda: Trees(RandomForestRegressor(300, min_samples_leaf=20, max_features="sqrt", max_samples=0.3, n_jobs=-1, random_state=0)),
        "Logistic regression": Logistic,
        "Neural net": lambda: Net(MLP, pictures, steps),
        "Transformer": lambda: Net(Transformer, pictures, steps),
        **({"Terrain picture net": lambda: Net(TerrainFusion, pictures, steps), "TabPFN v2": TabPFN} if slow else {}),
    }
    scores = {"Floodless": sd.unseen(rows, SEASONS, sd.MODEL_FEATURES, repeats=1), "Counting past flood reports nearby": rows.flood_near_1}
    for name, make in designs.items():
        scores[name] = sd.unseen(rows, SEASONS, sd.MODEL_FEATURES, lambda r, f: make().fit(r, f),
                                 lambda m, r, f: m.score(r.assign(**r[sd.HABITS].median()), f), repeats=1)
        print("done:", name, flush=True)
    (RAW / "compare.json").write_text(json.dumps(sd.compare(rows, scores, SEASONS, "Design seasons"), indent=1))


if __name__ == "__main__":
    main()
