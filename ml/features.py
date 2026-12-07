"""Features that mean the same thing in any U.S. city: terrain, land cover, rain and nearby points.

Every function takes arrays of latitude and longitude and caches what it downloads in ml/raw/.
"""
import heapq
import io
import math
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor

import numpy as np
import pandas as pd
from PIL import Image
from scipy.ndimage import find_objects, label, maximum_filter, uniform_filter
from sklearn.neighbors import BallTree

from download import RAW, get

ZOOM, TILE = 14, 256
TILE_URL = "https://s3.amazonaws.com/elevation-tiles-prod/terrarium/{}/{}/{}.png"
WMS = "https://www.mrlc.gov/geoserver/mrlc_display/wms"
LAND_LAYERS = {"impervious": "NLCD_2021_Impervious_L48", "canopy": "nlcd_tcc_conus_2021_v2021-4"}
RAIN_URL = "https://mesonet.agron.iastate.edu/iemre/multiday/{}/{}/{}/{}/json"
EARTH_M = 6371000
TERRAIN = ["rel_150m", "rel_500m", "slope", "sink_depth", "log_upstream"]


def cached(path, url, **params):
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(f".{np.random.randint(1e9)}.tmp")
        tmp.write_bytes(get(url, **params).content)
        tmp.rename(path)
    return path.read_bytes()


# ---- terrain ----

def tile_xy(lat, lon):
    """Position in web-map tile units at ZOOM."""
    n = 2 ** ZOOM
    y = (1 - np.arcsinh(np.tan(np.radians(lat))) / math.pi) / 2 * n
    return (np.asarray(lon) + 180) / 360 * n, y


def tile_elevation(x, y):
    png = cached(RAW / "terrain" / f"{ZOOM}_{x}_{y}.png", TILE_URL.format(ZOOM, x, y))
    r, g, b = np.moveaxis(np.array(Image.open(io.BytesIO(png)).convert("RGB"), float), -1, 0)
    return r * 256 + g + b / 256 - 32768


def priority_flood(z):
    """Return the depth of standing water in each hollow, and the number of cells draining through each cell."""
    rows, cols = z.shape
    flat = z.ravel().tolist()
    edge = np.zeros_like(z, bool)
    edge[[0, -1], :] = edge[:, [0, -1]] = True
    seeds = np.flatnonzero((edge | (z <= 0)).ravel()).tolist()  # water leaves at the map edge or the sea
    seen = bytearray(rows * cols)
    filled, parent, order = flat[:], [-1] * len(flat), []
    for i in seeds:
        seen[i] = 1
    heap = [(flat[i], i) for i in seeds]
    heapq.heapify(heap)
    steps = [(dr, dc) for dr in (-1, 0, 1) for dc in (-1, 0, 1) if dr or dc]
    while heap:
        h, i = heapq.heappop(heap)
        order.append(i)
        r, c = divmod(i, cols)
        for dr, dc in steps:
            rr, cc = r + dr, c + dc
            if 0 <= rr < rows and 0 <= cc < cols:
                j = rr * cols + cc
                if not seen[j]:
                    seen[j] = 1
                    filled[j] = max(flat[j], h)
                    parent[j] = i
                    heapq.heappush(heap, (filled[j], j))
    upstream = [1] * len(flat)
    for i in reversed(order):
        if parent[i] >= 0:
            upstream[parent[i]] += upstream[i]
    return np.array(filled).reshape(z.shape) - z, np.array(upstream, float).reshape(z.shape)


def tile_ground(x, y):
    """Ground elevation for a tile and its eight neighbors, and the size of a pixel in metres."""
    z = np.block([[tile_elevation(x + dx, y + dy) for dx in (-1, 0, 1)] for dy in (-1, 0, 1)])
    lat = math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * (y + 0.5) / 2 ** ZOOM))))
    return np.maximum(z, 0), 156543.034 * math.cos(math.radians(lat)) / 2 ** ZOOM  # the tiles include the sea floor


def tile_terrain(xy):
    """Terrain features for one tile, using its eight neighbors for context."""
    x, y = xy
    path = RAW / "terrain" / f"features_{ZOOM}_{x}_{y}.npy"
    if path.exists():
        return np.load(path)
    z, metres = tile_ground(x, y)
    gy, gx = np.gradient(z, metres)
    sink, upstream = priority_flood(z)
    layers = [z] + [z - uniform_filter(z, 2 * round(r / metres) + 1) for r in (150, 500)] + [
        np.hypot(gx, gy), maximum_filter(sink, 5), np.log10(maximum_filter(upstream, 5) * metres ** 2)]
    out = np.stack([a[TILE:2 * TILE, TILE:2 * TILE] for a in layers]).astype("float32")
    np.save(path, out)
    return out


def terrain(lat, lon):
    x, y = tile_xy(lat, lon)
    tx, ty = np.floor(x).astype(int), np.floor(y).astype(int)
    tiles = sorted(set(zip(tx.tolist(), ty.tolist())))
    around = {(a + dx, b + dy) for a, b in tiles for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda t: tile_elevation(*t), around))
    with ProcessPoolExecutor(8) as pool:
        data = dict(zip(tiles, pool.map(tile_terrain, tiles)))
    px, py = ((x - tx) * TILE).astype(int), ((y - ty) * TILE).astype(int)
    values = np.array([data[a, b][:, r, c] for a, b, r, c in zip(tx.tolist(), ty.tolist(), py, px)])
    return pd.DataFrame(values, columns=["elevation_m"] + TERRAIN)


# ---- simulated ponding ----

RUNOFF, PIPES_MM = 0.7, 15  # share of rain that runs off, and rain the pipes carry away; set before any testing


def ponded(sink, upstream, rain_mm):
    """Depth of water in metres once a storm's runoff has drained into each hollow."""
    runoff = max(0, RUNOFF * rain_mm - PIPES_MM) / 1000
    hollows, _ = label(sink > 0.03, np.ones((3, 3)))
    out = np.zeros_like(sink)
    for i, box in enumerate(find_objects(hollows), 1):
        inside = hollows[box] == i
        deep = np.sort(sink[box][inside])[::-1]
        inflow = upstream[box][inside].max() * runoff  # water volume, in units of one cell's area
        if inflow < deep.sum():  # lower the water level until the hollow holds just the inflow
            held, cells = np.cumsum(deep), np.arange(1, len(deep) + 1)
            k = min(np.searchsorted(held - cells * np.r_[deep[1:], 0], inflow), len(deep) - 1)
            drop = (held[k] - inflow) / cells[k]
        else:
            drop = 0
        out[box][inside] = np.maximum(sink[box][inside] - drop, 0)
    return out


def tile_ponding(args):
    x, y, rains = args
    path = RAW / "terrain" / f"ponding_{ZOOM}_{x}_{y}_{'_'.join(map(str, rains))}.npy"
    if path.exists():
        return np.load(path)
    z, _ = tile_ground(x, y)
    sink, upstream = priority_flood(z)
    out = np.stack([maximum_filter(ponded(sink, upstream, r), 3)[TILE:2 * TILE, TILE:2 * TILE] for r in rains]).astype("float32")
    np.save(path, out)
    return out


def ponding(lat, lon, rains):
    """Simulated water depth in inches at each place, one column per storm size. Good for ranking, not for exact depths."""
    x, y = tile_xy(lat, lon)
    tx, ty = np.floor(x).astype(int), np.floor(y).astype(int)
    tiles = sorted(set(zip(tx.tolist(), ty.tolist())))
    around = {(a + dx, b + dy) for a, b in tiles for dx in (-1, 0, 1) for dy in (-1, 0, 1)}
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda t: tile_elevation(*t), around))
    with ProcessPoolExecutor(8) as pool:
        data = dict(zip(tiles, pool.map(tile_ponding, [(a, b, tuple(rains)) for a, b in tiles])))
    px, py = ((x - tx) * TILE).astype(int), ((y - ty) * TILE).astype(int)
    return np.array([data[a, b][:, r, c] for a, b, r, c in zip(tx.tolist(), ty.tolist(), py, px)]) / 0.0254


# ---- land cover ----

def landcover(lat, lon, box=0.05, pixels=200):
    """Percent paved and percent tree canopy, averaged over roughly 100 m."""
    lat, lon = np.asarray(lat), np.asarray(lon)
    bi, bj = np.floor(lat / box).astype(int), np.floor(lon / box).astype(int)
    out = pd.DataFrame(index=range(len(lat)), columns=list(LAND_LAYERS), dtype=float)
    for i, j in sorted(set(zip(bi.tolist(), bj.tolist()))):
        here = (bi == i) & (bj == j)
        south, west = i * box, j * box
        row = np.clip(((south + box - lat[here]) / box * pixels).astype(int), 0, pixels - 1)
        col = np.clip(((lon[here] - west) / box * pixels).astype(int), 0, pixels - 1)
        for name, layer in LAND_LAYERS.items():
            tif = cached(RAW / "landcover" / f"{name}_{i}_{j}.tif", WMS, service="WMS", version="1.1.1", request="GetMap",
                         layers=layer, styles="", srs="EPSG:4326", format="image/geotiff", width=pixels, height=pixels,
                         bbox=f"{west:.5f},{south:.5f},{west + box:.5f},{south + box:.5f}")
            image = Image.open(io.BytesIO(tif))
            if image.mode != "P":
                raise RuntimeError(f"{layer}: expected palette values, got {image.mode}")
            grid = np.array(image, float)
            known = grid <= 100
            total = uniform_filter(np.where(known, grid, 0.0), 5)
            share = uniform_filter(known.astype(float), 5)
            out.loc[here, name] = np.where(share > 0, total / np.maximum(share, 1e-9), np.nan)[row, col]
    return out


# ---- rain ----

def daily_rain(lat, lon, start, end):
    """Radar-measured daily rain in mm at one place, as a Series by date."""
    lat, lon = round(lat * 8) / 8, round(lon * 8) / 8  # the source grid is 1/8 degree
    path = RAW / "rain" / f"{lat}_{lon}_{start}_{end}.csv"
    if not path.exists():
        parts = []
        for a in pd.date_range(start, end, freq="YS").union([pd.Timestamp(start)]):
            b = min(a + pd.offsets.YearEnd(0), pd.Timestamp(end))
            parts += get(RAIN_URL.format(f"{a:%Y-%m-%d}", f"{b:%Y-%m-%d}", lat, lon)).json()["data"]
        path.parent.mkdir(parents=True, exist_ok=True)
        pd.DataFrame(parts)[["date", "mrms_precip_in"]].to_csv(path, index=False)
    rain = pd.read_csv(path, parse_dates=["date"]).drop_duplicates("date").set_index("date").mrms_precip_in * 25.4
    return rain.sort_index()


# ---- nearby points ----

def tree(lat, lon):
    return BallTree(np.radians(np.c_[lat, lon]), metric="haversine")


def within(tree_, lat, lon, metres):
    """For each place, the indexes of the tree's points within this many metres."""
    return tree_.query_radius(np.radians(np.c_[lat, lon]), metres / EARTH_M)


if __name__ == "__main__":  # self-check: a 1 m deep bowl on a slope must fill, and drain downhill
    z = np.fromfunction(lambda r, c: 50 + c * 0.1, (40, 40))
    z[18:22, 18:22] -= 1.0
    sink, upstream = priority_flood(z)
    assert sink[0, 0] == 0 and 0.5 < sink[20, 19] <= 1.0, sink[20, 19]
    assert upstream[:, 0].sum() > upstream[:, 39].sum()
    few, many = ponded(sink, upstream, 30), ponded(sink, upstream, 5000)
    assert ponded(sink, upstream, 10).max() == 0 and 0 < few.max() < many.max() and np.allclose(many, np.where(sink > 0.03, sink, 0))
    filled = upstream[sink > 0.03].max() * (RUNOFF * 30 - PIPES_MM) / 1000
    assert np.isclose(few.sum(), filled), (few.sum(), filled)  # water is conserved
    assert len(within(tree([32.7], [-117.1]), [32.7009], [-117.1], 120)[0]) == 1
    assert len(within(tree([32.7], [-117.1]), [32.7009], [-117.1], 80)[0]) == 0
    print("features ok")
