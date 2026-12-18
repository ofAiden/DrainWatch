"""Map pictures of the US ratings, so the whole country shows its colors at once instead of loading squares as people zoom in.

Reads site-data/us/*.json (written by national.py export) and writes site-data/us-map/<storm>/<z>/<x>/<y>.png, standard web map
tiles for zoom 3 to 8. A pixel larger than a square takes the highest level among the squares in it, so a high-risk square never
disappears when zoomed out. Closer than zoom 8 the site draws the squares themselves.

Run after national.py export: .venv/bin/python ml/overview.py
"""
import json
import shutil

import numpy as np
from PIL import Image

from export import SITE

ZOOMS = range(3, 9)
# transparent, then none, medium, high: the site's colors (web/app.js), a little stronger than its squares so small places show
PALETTE = [0, 0, 0, 0x6b, 0x6b, 0x6b, 0xb0, 0x60, 0x00, 0xb3, 0x26, 0x1e]
ALPHA = bytes([0, 18, 110, 150])
LEVEL = {"n": 1, "m": 2, "h": 3}


def load():
    """Every square's row, column and level per storm."""
    rows, cols, levels, storms = [], [], [], None
    for path in sorted((SITE / "us").glob("*.json")):
        t = json.loads(path.read_text())
        storms = storms or t["storms"]
        rows += [x[0] for x in t["cells"]]
        cols += [x[1] for x in t["cells"]]
        levels += [[LEVEL[v] for v in x[5]] for x in t["cells"]]
    return storms, np.array(rows), np.array(cols), np.array(levels, np.uint8), t["cell"]


def pixels(lat, lon, z):
    """Web Mercator pixel coordinates at zoom z."""
    size = 256 * 2 ** z
    la = np.radians(lat)
    return (lon + 180) / 360 * size, (1 - np.log(np.tan(la) + 1 / np.cos(la)) / np.pi) / 2 * size


def spans(a, b):
    """First pixel and pixel count between edges a < b: pixels whose middles fall inside, or the one holding the middle."""
    first, last = np.round(a).astype(np.int64), np.round(b).astype(np.int64)
    small = last <= first
    first[small] = np.floor((a[small] + b[small]) / 2)
    return first, np.maximum(last - first, 1)


def tiles(r, c, level, cell, z):
    """{(x, y): 256x256 array of levels} at zoom z."""
    x0, y0 = pixels((r + 1) * cell, c * cell, z)  # north-west corner
    x1, y1 = pixels(r * cell, (c + 1) * cell, z)
    x, w = spans(x0, x1)
    y, h = spans(y0, y1)
    X, Y, L = [], [], []
    for dx in range(w.max()):
        for dy in range(h.max()):
            k = (dx < w) & (dy < h)
            X.append(x[k] + dx), Y.append(y[k] + dy), L.append(level[k])
    X, Y, L = np.concatenate(X), np.concatenate(Y), np.concatenate(L)
    key = (X // 256) * 2 ** 32 + Y // 256
    order = np.argsort(key, kind="stable")
    X, Y, L, key = X[order], Y[order], L[order], key[order]
    out = {}
    for part in np.split(np.arange(len(key)), np.flatnonzero(np.diff(key)) + 1):
        a = np.zeros((256, 256), np.uint8)
        np.maximum.at(a, (Y[part] % 256, X[part] % 256), L[part])
        out[int(X[part[0]] // 256), int(Y[part[0]] // 256)] = a
    return out


def main():
    storms, r, c, levels, cell = load()
    shutil.rmtree(SITE / "us-map", ignore_errors=True)
    files = 0
    for z in ZOOMS:
        for i, storm in enumerate(storms):
            for (x, y), a in tiles(r, c, levels[:, i], cell, z).items():
                path = SITE / "us-map" / storm / str(z) / str(x) / f"{y}.png"
                path.parent.mkdir(parents=True, exist_ok=True)
                img = Image.fromarray(a, "P")
                img.putpalette(PALETTE)
                img.save(path, optimize=True, transparency=ALPHA)
                files += 1
    print(f"{files:,} map pictures for {len(r):,} squares, zoom {ZOOMS.start} to {ZOOMS.stop - 1}")


if __name__ == "__main__":
    # check: a square at the equator and prime meridian lands in the middle of the world at zoom 0
    assert np.allclose(pixels(np.array([0.0]), np.array([0.0]), 0), 128)
    main()
