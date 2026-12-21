"""Floodless for the rest of the United States: ratings from past floods nearby, the method used outside the City of San Diego.

Only national data: flood insurance claims, floods the National Weather Service logged, the share of homes built before 1960
(Census ACS, the one added layer that passed the held-out tests), and census counts of homes.
There are no national flood reports, drain maps or street depths, so ratings are for the neighborhood, not the street,
and deep water is not estimated.
Cities that publish their 311 flood and storm-drain reports (cities.py: New York City, Chicago, Dallas, Philadelphia and
Detroit) are rated from those instead,
as national data ranked their neighborhoods worse than guessing. Run cities.py download and test before export.
Shown as context, never rated (they did not pass the held-out tests, see context_lines): flash flood warnings (Iowa
Environmental Mesonet), news-reported floods (Google Groundsource), FEMA high-risk flood zones, paved share (USGS land cover), combined sewer overflow outfalls (EPA),
and in the territories buildings (FEMA USA Structures), USGS wave and surge flooding, and the homes FEMA found flooded after
each storm. NOAA Storm Events are downloaded for the tests only: they rated worse than the weather service reports already used.

Run, in order (downloads are skipped once they are in ml/raw/us/):
  .venv/bin/python ml/national.py download
  .venv/bin/python ml/national.py test     # floods in other states, rated from records made before each one
  .venv/bin/python ml/national.py export   # site-data/us/
"""
import io
import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

from download import FEMA_HOMES, FLOOD_CLAIMS, RAW, get

US = RAW / "us"
TIGER = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/{}/MapServer/{}/query"
LSR = "https://mesonet.agron.iastate.edu/cgi-bin/request/gis/lsr.py"
WARNINGS = "https://mesonet.agron.iastate.edu/cgi-bin/request/gis/watchwarn.py"
STORM_EVENTS = "https://www.ncei.noaa.gov/pub/data/swdi/stormevents/csvfiles/"
GROUNDSOURCE = "https://zenodo.org/api/records/24553440/files/groundsource.parquet/content"
STRUCTURES = "https://services2.arcgis.com/FiaPA4ga0iQKduv3/arcgis/rest/services/USA_Structures_View/FeatureServer/0/query"
SCIENCEBASE = "https://www.sciencebase.gov/catalog/item/"
FIRM_PANELS = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/3/query"
FINE = 40  # grid cells per square side: 25 m
IMPERVIOUS = "https://www.mrlc.gov/geoserver/mrlc_Fractional-Impervious-Surface-Native_{0}_year_data/wcs"
PAVED_YEAR = 2025
# Census ACS 5-year summary files: one file per table, every geography, no key (the API asks for one since Dec 2026)
ACS = "https://www2.census.gov/programs-surveys/acs/summary_file/{0}/table-based-SF/data/5YRData/acsdt5y{0}-{1}.dat"
ACS_YEAR = 2022  # 2018-2022: on 2020 block groups; the ones out before the 2021 test floods are on 2010 block groups
OLD = ["B25034_E009", "B25034_E010", "B25034_E011"]  # homes built 1950-59, 1940-49, 1939 or earlier
CSO = "https://echo.epa.gov/files/echodownloads/ALL_CSO_downloads.zip"
CSO_KM = 3
ALBERS, WEST, NORTH = "EPSG:5070", -2415585, 3314805  # the conterminous layer's projection and the top-left corner of its 30 m grid
PIXEL, TILE = 30, 1650  # 1650 pixels of 30 m: 49.5 km tiles, about 1 MB each as PNG
HAWAII_TILE, HAWAII_PIXEL = 0.1, 0.0002  # degrees. MRLC's Hawaii layer fails in its own projection, so it is asked in degrees
NOT_CONUS = {"02", "15", "60", "66", "69", "72", "78"}
# USGS wave and storm-surge flooding (Gibbs, Cole, Lowe, Reguero and Storlazzi 2019, ScienceBase 5bd77b33e4b0b3fc5ce825d8, CC0)
COASTAL = {"PR": "5c58ab17e4b0708288ff2a9e", "VI": "5c58ab28e4b0708288ff2aa2", "GU": "5c58aaf6e4b0708288ff2a9a",
           "MP": "5c58aacde4b0708288ff2a95", "AS": "5c548026e4b0708288fecc1f"}
WARNED_SINCE = 2008
CELL = 0.01  # degrees, the 1 km squares used outside the City of San Diego
SINCE, LOGGED_SINCE = 1998, 2018
KM = 1.5  # how far a past flood's influence spreads, as in county.py
EARTH_KM = 6371.0

# Chosen before any test was run: federal disasters since 2018 with aid to households, where floods did the damage.
# January 2024 in San Diego is here to check this code against county.py.
FLOODS = {
    4615: ("New York, Ida", "2021-09-01"), 4614: ("New Jersey, Ida", "2021-09-01"), 4607: ("Detroit area", "2021-06-25"),
    4609: ("Waverly, Tennessee", "2021-08-21"), 4663: ("Eastern Kentucky", "2022-07-26"), 4665: ("St. Louis area", "2022-07-25"),
    4709: ("Fort Lauderdale", "2023-04-12"), 4720: ("Vermont", "2023-07-07"), 4827: ("Western North Carolina, Helene", "2024-09-25"),
    4758: ("San Diego", "2024-01-21"),
}

# The territories have almost no flood insurance claims or weather-service reports, so FEMA's household aid after their big storms
# and FEMA's flood map fill in. Each storm: territory, name, date. Bounding boxes: west, south, east, north.
TERRITORIES = {"PR": "-67.95,17.85,-65.2,18.55", "VI": "-65.1,17.65,-64.55,18.45", "GU": "144.6,13.2,145.0,13.7",
               "MP": "145.1,14.0,146.1,20.6", "AS": "-171.1,-14.6,-168.1,-11.0"}
STORMS = {4339: ("PR", "Hurricane María", "2017-09-20"), 4671: ("PR", "Hurricane Fiona", "2022-09-18"),
          4571: ("PR", "the September 2020 floods", "2020-09-13"), 4649: ("PR", "the February 2022 floods", "2022-02-04"),
          4335: ("VI", "Hurricane Irma", "2017-09-06"), 4340: ("VI", "Hurricane María", "2017-09-19"),
          4715: ("GU", "Typhoon Mawar", "2023-05-24"), 4946: ("GU", "Super Typhoon Bavi", "2026-07-04"),
          4396: ("MP", "Typhoon Mangkhut", "2018-09-10"), 4404: ("MP", "Super Typhoon Yutu", "2018-10-24"),
          4910: ("MP", "Super Typhoon Sinlaku", "2026-04-11"), 4931: ("MP", "Super Typhoon Bavi", "2026-07-04"),
          4357: ("AS", "Tropical Storm Gita", "2018-02-09")}


def layer(service, number, where, fields, offset=0, size=100000):
    return get(TIGER.format(service, number), where=where, outFields=fields, returnGeometry="false", orderByFields="OID",
               resultOffset=offset, resultRecordCount=size, f="json").json()


def rows(page):
    if "features" not in page:
        raise RuntimeError(str(page)[:300])
    return pd.DataFrame([f["attributes"] for f in page["features"]])


def all_of(service, number, where, fields):
    out = []
    while True:
        part = rows(layer(service, number, where, fields, sum(map(len, out))))
        out.append(part)
        if len(part) < 100000:
            return pd.concat(out)


def claims():
    """Date and census block group of every flood insurance claim: 2.7 million rows, a state at a time, gently, as the server is busy."""
    def state(code):
        out = []
        while True:
            for wait in (30, 120, 300, None):  # the busy server sometimes answers 200 with an empty body, which get() lets through
                try:
                    page = get(FLOOD_CLAIMS, **{"$filter": f"state eq '{code}'", "$select": "censusGeoid,dateOfLoss,causeOfDamage", "$orderby": "id",
                                                "$top": 10000, "$skip": len(out)}).json()["NfipClaims"]
                    break
                except ValueError:
                    if wait is None:
                        raise
                    time.sleep(wait)
            out += page
            if len(page) < 10000:
                return out
    states = rows(layer("State_County", 0, "1=1", "STATE,STUSAB", size=100)).STUSAB
    with ThreadPoolExecutor(2) as pool:
        d = pd.DataFrame([r for part in pool.map(state, states) for r in part])
    # cause: FEMA's causeOfDamage code (1 tidal, 2 river, 4 rain). Rain and river alone rated no better in the tests, so it is kept but unused
    return pd.DataFrame({"geoid": d.censusGeoid, "lost": d.dateOfLoss.str[:10], "cause": d.causeOfDamage}).dropna(subset=["geoid", "lost"])


def logged():
    """Floods the National Weather Service logged anywhere in the US since 2018, a month at a time."""
    months = pd.date_range(f"{LOGGED_SINCE}-01-01", pd.Timestamp.today() + pd.offsets.MonthBegin(), freq="MS")

    def month(start):
        text = get(LSR, sts=f"{start:%Y-%m-%dT00:00Z}", ets=f"{start + pd.offsets.MonthBegin():%Y-%m-%dT00:00Z}", fmt="csv").text
        d = pd.read_csv(io.StringIO(text), usecols=["VALID", "LAT", "LON", "TYPETEXT", "WFO", "STATE"], dtype=str)
        return d[d.TYPETEXT.isin(["FLOOD", "FLASH FLOOD"])]
    with ThreadPoolExecutor(3) as pool:
        d = pd.concat(pool.map(month, months[:-1]))
    v = d.VALID.str
    return pd.DataFrame({"valid": v[:4] + "-" + v[4:6] + "-" + v[6:8] + "T" + v[8:10] + ":" + v[10:12], "type": d.TYPETEXT, "wfo": d.WFO,
                         "state": d.STATE, "lat": d.LAT.astype(float), "lon": d.LON.astype(float)}).drop_duplicates()


def polygons(shp):
    """Shapes in a shapefile's .shp bytes, in record order (None for an empty record). Polygon records only: outer rings run
    clockwise, holes counterclockwise."""
    import struct
    import shapely
    out, i = [], 100
    while i < len(shp):
        n = struct.unpack(">i", shp[i + 4:i + 8])[0] * 2
        c, i = shp[i + 8:i + 8 + n], i + 8 + n
        if struct.unpack("<i", c[:4])[0] != 5:
            out.append(None)
            continue
        parts, points = struct.unpack("<2i", c[36:44])
        start = np.frombuffer(c, "<i4", parts, 44)
        xy = np.frombuffer(c, "<f8", 2 * points, 44 + 4 * parts).reshape(-1, 2)
        rings = [shapely.linearrings(r) for r in np.split(xy, start[1:]) if len(r) >= 4]
        # shortcut: holes are cut from all outer rings at once, wrong only for an island inside a hole inside an island
        out.append(shapely.difference(shapely.union_all([shapely.Polygon(r).buffer(0) for r in rings if not r.is_ccw]),
                                      shapely.union_all([shapely.Polygon(r).buffer(0) for r in rings if r.is_ccw])))
    return out


def warnings():
    """Every flash flood warning polygon the National Weather Service issued since 2008, from the Iowa Environmental Mesonet (public domain)."""
    import shapely
    import zipfile

    def year(y):
        z = zipfile.ZipFile(io.BytesIO(get(WARNINGS, accept="shapefile", sts=f"{y}-01-01T00:00Z", ets=f"{y + 1}-01-01T00:00Z",
                                           limitps="yes", phenomena="FF", significance="W", timeopt="1").content))
        name = lambda ext: next(n for n in z.namelist() if n.endswith(ext))
        d = pd.read_csv(z.open(name(".csv")), usecols=["ISSUED", "GTYPE", "AREA_KM2"])
        shapes = polygons(z.read(name(".shp")))
        assert len(shapes) == len(d), f"{y}: {len(shapes)} shapes, {len(d)} rows"
        km2 = [s.area * 111.32 ** 2 * np.cos(np.radians(s.centroid.y)) if s else np.nan for s in shapes]
        assert 0.95 < np.nanmedian(km2 / d.AREA_KM2) < 1.05, f"{y}: shapes do not match their rows"  # the reader and the row order
        d["wkt"] = shapely.to_wkt(np.array(shapes, object), rounding_precision=4)
        return d[d.GTYPE == "P"].drop(columns="GTYPE")  # storm-based polygons; "C" rows repeat them by county
    with ThreadPoolExecutor(2) as pool:
        d = pd.concat(pool.map(year, range(WARNED_SINCE, pd.Timestamp.today().year + 1)))
    return pd.DataFrame({"issued": d.ISSUED.str[:10], "km2": d.AREA_KM2, "wkt": d.wkt})


def events():
    """Floods and flash floods in NOAA's Storm Events Database since 1996, where it gives a place."""
    import re
    names = re.findall(r"StormEvents_details-ftp_v1\.0_d(\d{4})_c(\d{8})\.csv\.gz", get(STORM_EVENTS).text)
    latest = pd.DataFrame(names, columns=["year", "made"]).groupby("year").made.max()

    def year(y):
        d = pd.read_csv(io.BytesIO(get(f"{STORM_EVENTS}StormEvents_details-ftp_v1.0_d{y}_c{latest[y]}.csv.gz").content), compression="gzip",
                        usecols=["BEGIN_YEARMONTH", "BEGIN_DAY", "EVENT_TYPE", "STATE", "BEGIN_LAT", "BEGIN_LON"], dtype=str)
        return d[d.EVENT_TYPE.isin(["Flood", "Flash Flood"])].dropna(subset=["BEGIN_LAT", "BEGIN_LON"])
    with ThreadPoolExecutor(3) as pool:
        d = pd.concat(pool.map(year, [y for y in latest.index if int(y) >= 1996]))
    ym = d.BEGIN_YEARMONTH
    return pd.DataFrame({"valid": ym.str[:4] + "-" + ym.str[4:] + "-" + d.BEGIN_DAY.str.zfill(2), "type": d.EVENT_TYPE, "state": d.STATE,
                         "lat": d.BEGIN_LAT.astype(float), "lon": d.BEGIN_LON.astype(float)})


def groundsource():
    """Groundsource (Google, CC BY 4.0, doi.org/10.5281/zenodo.24553440): floods found in news reports, kept in the US and its territories."""
    path = US / "groundsource.parquet"
    if not path.exists():
        path.with_suffix(".tmp").write_bytes(get(GROUNDSOURCE).content)
        path.with_suffix(".tmp").rename(path)
    import shapely
    d = pd.read_parquet(path)
    middle = shapely.centroid(shapely.from_wkb(d.geometry.values))
    d["lat"], d["lon"] = shapely.get_y(middle), shapely.get_x(middle)
    lat, lon = d.lat, d.lon
    here = (lat.between(17, 50) & lon.between(-125, -66)) | (lat.between(51, 72) & lon.between(-170, -129)) | (lat.between(18.5, 22.5) & lon.between(-161, -154)) \
        | (lat.between(17.5, 18.6) & lon.between(-68, -64.5)) | (lat.between(13, 21) & lon.between(144, 146.5)) | (lat.between(-15, -13.9) & lon.between(-171.2, -169))
    d = d[here]  # the lower 48, Alaska, Hawaii, Puerto Rico and the Virgin Islands, Guam and the Northern Marianas, American Samoa
    return pd.DataFrame({"valid": d.flood_start_date.str[:10], "km2": d.area_km2.round(3), "kind": d.location_type,
                         "lat": d.lat.round(5), "lon": d.lon.round(5)})


def territory_zones():
    """FEMA high-risk flood zones in the five territories, one GeoJSON shape per row."""
    from download import sd_flood_zones
    return pd.concat([sd_flood_zones(box).assign(territory=t) for t, box in TERRITORIES.items()])


def fema_shapes(url, box, where="1=1", size=2000):
    """Every shape in one FEMA map layer inside a box (west,south,east,north), simplified to about 10 m.
    A box whose page fails is split into quarters."""
    try:
        parts, offset = [], 0
        while True:
            page = get(url, geometry=box, geometryType="esriGeometryEnvelope", inSR=4326, outSR=4326, spatialRel="esriSpatialRelIntersects",
                       where=where, outFields="OBJECTID", orderByFields="OBJECTID", maxAllowableOffset=0.0001, geometryPrecision=5,
                       resultOffset=offset, resultRecordCount=size, f="geojson").json()
            if "features" not in page:
                raise RuntimeError(page)
            parts += [f["geometry"] for f in page["features"] if f.get("geometry")]
            offset += len(page["features"])
            if not page["features"] or not (page.get("exceededTransferLimit") or len(page["features"]) == size):
                return parts
    except RuntimeError:
        w, s, e, n = map(float, box.split(","))
        if e - w < 0.2:
            raise
        mx, my = (w + e) / 2, (s + n) / 2
        return [p for q in ((w, s, mx, my), (mx, s, e, my), (w, my, mx, n), (mx, my, e, n)) for p in fema_shapes(url, ",".join(map(str, q)), where, size)]


def cover(geoms, la, lo):
    """Share of each square of a 1-degree tile covered by shapes: drawn on a 25 m grid, so overlaps between shapes do not count twice.
    Rows run south to north (square r = la * 100 + row), columns west to east."""
    from rasterio.features import rasterize
    from rasterio.transform import from_origin
    if not geoms:
        return np.zeros((100, 100))
    n = 100 * FINE
    grid = rasterize(((g, 1) for g in geoms), out_shape=(n, n), transform=from_origin(lo, la + 1, 1 / n, 1 / n), dtype="uint8")
    return grid.reshape(100, FINE, 100, FINE).mean(axis=(1, 3))[::-1]


def zones():
    """Share of each square in a FEMA high-risk flood zone (share), and on a digital FEMA flood map at all (mapped), outside the
    territories. A square with mapped 0 has no effective digital map: say nothing there, not 0%. One file per tile in us/zones/."""
    from download import FEMA_ZONES
    c = pd.read_csv(US / "cells.csv.gz", usecols=["r", "c", "bg"], dtype={"bg": str})
    c = c[~c.bg.str[:2].isin(FIPS)]
    (US / "zones").mkdir(exist_ok=True)

    def tile(key):
        (la, lo), d = key
        path = US / "zones" / f"{la}_{lo}.csv.gz"
        if not path.exists():
            b = f"{lo},{la},{lo + 1},{la + 1}"
            i, j = d.r.to_numpy() - la * 100, d.c.to_numpy() - lo * 100
            pd.DataFrame({"r": d.r, "c": d.c, "share": cover(fema_shapes(FEMA_ZONES, b, "SFHA_TF='T'"), la, lo)[i, j].round(4),
                          "mapped": cover(fema_shapes(FIRM_PANELS, b), la, lo)[i, j].round(3)}).to_csv(path, index=False, compression="gzip")
        return pd.read_csv(path)

    with ThreadPoolExecutor(4) as pool:  # each tile fetches one page at a time, so at most 4 requests to FEMA at once
        d = pd.concat(pool.map(tile, c.groupby([c.r // 100, c.c // 100])))
    return d[d.mapped > 0]


def wcs(region, year, **params):
    """One GetCoverage from MRLC: percent impervious, 0-100, 250 where there is no data. MRLC's WCS 2.0 fails on the year (Dec 2026),
    and requests coarser than 30 m read overviews with values above 100, so: WCS 1.0 at full detail."""
    from PIL import Image
    r = get(IMPERVIOUS.format(region), service="WCS", version="1.0.0", request="GetCoverage", time=f"{year}-01-01T00:00:00.000Z",
            coverage=f"mrlc_Fractional-Impervious-Surface-Native_{region}_year_data:Fractional-Impervious-Surface-Native_{region}_year_data", **params)
    if not r.headers.get("content-type", "").startswith("image/"):  # the server answers errors with 200 and XML
        raise RuntimeError(r.text[-300:])
    return np.asarray(Image.open(io.BytesIO(r.content)))


def by_square(a, lat, lon):
    """Sum of percent impervious and count of pixels with data per square, from pixels and the degrees of their middles."""
    ok = a != 250
    key, where = np.unique(np.floor(lat[ok] / CELL).astype(np.int64) * 100000 + np.floor(lon[ok] / CELL).astype(np.int64), return_inverse=True)
    r = (key + 50000) // 100000  # longitudes are within +-50000 squares, so this undoes r * 100000 + c
    return pd.DataFrame({"r": r, "c": key - r * 100000, "total": np.bincount(where, np.minimum(a[ok], 100).astype(float)), "pixels": np.bincount(where)})


def conus_tile(year, i, j):
    """Squares in tile column i, row j of the conterminous layer, at its own 30 m pixels."""
    from pyproj import Transformer
    from scipy.ndimage import map_coordinates
    x, y = WEST + i * TILE * PIXEL, NORTH - j * TILE * PIXEL
    a = wcs("conus", year, crs=ALBERS, bbox=f"{x},{y - TILE * PIXEL},{x + TILE * PIXEL},{y}", resx=PIXEL, resy=PIXEL, format="image/png")
    assert a.shape == (TILE, TILE), a.shape
    # pixel middles in degrees: project a coarse grid exactly and interpolate (Albers bends far less than a metre over 1.5 km)
    nodes = np.arange(0, TILE + 1, 50)
    lon, lat = Transformer.from_crs(ALBERS, "EPSG:4326", always_xy=True).transform(*np.meshgrid(x + nodes * PIXEL, y - nodes[:, None] * PIXEL))
    at = (np.mgrid[:TILE, :TILE] + 0.5) / 50
    return by_square(a, map_coordinates(lat, at, order=1), map_coordinates(lon, at, order=1))


def hawaii_tile(year, i, j):
    """Squares in the 0.1-degree tile whose west edge is i tenths of a degree and south edge j tenths."""
    w, s = i * HAWAII_TILE, j * HAWAII_TILE
    a = wcs("hawaii", year, crs="EPSG:4326", bbox=f"{w},{s},{w + HAWAII_TILE},{s + HAWAII_TILE}", resx=HAWAII_PIXEL, resy=HAWAII_PIXEL, format="GeoTIFF")
    lat, lon = np.meshgrid(s + HAWAII_TILE * (1 - (np.arange(a.shape[0]) + 0.5) / a.shape[0]), w + HAWAII_TILE * (np.arange(a.shape[1]) + 0.5) / a.shape[1], indexing="ij")
    return by_square(a, lat, lon)


def tiles_for(region, lat, lon):
    """Tiles holding any corner of the squares around these points."""
    from pyproj import Transformer
    lat, lon = np.floor(np.asarray(lat) / CELL) * CELL, np.floor(np.asarray(lon) / CELL) * CELL
    to_albers = Transformer.from_crs("EPSG:4326", ALBERS, always_xy=True)
    out = set()
    for dlat in (0, CELL):
        for dlon in (0, CELL):
            if region == "hawaii":
                out |= set(zip(np.floor((lon + dlon) / HAWAII_TILE).astype(int), np.floor((lat + dlat) / HAWAII_TILE).astype(int)))
            else:
                x, y = to_albers.transform(lon + dlon, lat + dlat)
                out |= set(zip(((x - WEST) // (TILE * PIXEL)).astype(int), ((NORTH - y) // (TILE * PIXEL)).astype(int)))
    return sorted(out)


def impervious(region, year, lat, lon):
    """Mean percent impervious of every square touched by the tiles around these points. MRLC often fails a tile (HTTP 500, cut-off
    images), so failed tiles are tried again, up to three rounds."""
    todo, done = tiles_for(region, lat, lon), []
    for attempt in range(3):
        def one(t):
            try:
                return (conus_tile if region == "conus" else hawaii_tile)(year, *t)
            except Exception as e:
                print(f"  {region} tile {t}: {str(e)[:200]}", flush=True)
        with ThreadPoolExecutor(4) as pool:
            got = list(pool.map(one, todo))
        done += [d for d in got if d is not None]
        todo = [t for t, d in zip(todo, got) if d is None]
        if not todo:
            break
    if todo:
        raise RuntimeError(f"{region} {year}: {len(todo)} tiles failed")
    d = pd.concat(done).groupby(["r", "c"], as_index=False).sum()
    return d.assign(pct=(d.total / d.pixels).round(1), year=year)


def paved():
    """Share of each square paved or built over (USGS Annual NLCD fractional impervious surface, 30 m), where at least a tenth of the
    square has data. Conterminous US and Hawaii only: MRLC has no annual layer for Alaska or the territories. About 10 hours (Dec 2026)."""
    c = pd.read_csv(US / "cells.csv.gz", usecols=["r", "c", "lat", "lon", "bg"], dtype={"bg": str})
    state = c.bg.str[:2]
    d = pd.concat([impervious(region, PAVED_YEAR, x.lat, x.lon) for region, x in (("conus", c[~state.isin(NOT_CONUS)]), ("hawaii", c[state == "15"]))])
    return c[["r", "c"]].merge(d[d.pixels >= 100], on=["r", "c"])[["r", "c", "pct", "year"]]


def structures():
    """Every building in the territories from FEMA USA Structures: its middle and whether FEMA classes it as a home. Census counts
    are not used there for this: about half of Puerto Rico's housing is built informally."""
    def page(where, offset):
        f = get(STRUCTURES, where=where, outFields="LATITUDE,LONGITUDE,OCC_CLS", returnGeometry="false", orderByFields="OBJECTID",
                resultOffset=offset, resultRecordCount=8000, maxRecordCountFactor=4, f="json").json()["features"]
        return pd.DataFrame([x["attributes"] for x in f])
    out = []
    for fips, t in FIPS.items():
        where = f"STATE_FIPS='{fips}'"
        n = get(STRUCTURES, where=where, returnCountOnly="true", f="json").json()["count"]
        with ThreadPoolExecutor(4) as pool:
            d = pd.concat(pool.map(lambda o: page(where, o), range(0, n, 8000)))
        if len(d) != n:
            raise RuntimeError(f"{t}: {len(d)} of {n} buildings")
        out.append(pd.DataFrame({"territory": t, "lat": d.LATITUDE.round(5), "lon": d.LONGITUDE.round(5), "home": d.OCC_CLS.eq("Residential").astype(int)}))
    return pd.concat(out)


def coastal_cells():
    """Share of each territory square that a 100-year wave and storm-surge event floods with today's reefs (USGS `rp100_wrf` maps), and
    the buildings whose middle it floods. Only the main islands' reef coasts were modelled: a missing square means not modelled."""
    import pyproj
    import shapely
    b = pd.read_csv(US / "structures.csv.gz")
    out = []
    for t, item in COASTAL.items():
        folder = US / "coastal" / t
        facet = next(f for f in get(SCIENCEBASE + item, format="json").json()["facets"] if f["name"].endswith("floodmasks"))
        for f in facet["files"]:
            path = folder / f["name"].lower()
            if path.suffix in (".shp", ".dbf", ".prj") and not path.exists():
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(get(f["url"]).content)
        parts = []
        for shp in sorted(folder.glob("*.shp")):
            dbf = shp.with_suffix(".dbf").read_bytes()
            n, start, width = int.from_bytes(dbf[4:8], "little"), int.from_bytes(dbf[8:10], "little"), int.from_bytes(dbf[10:12], "little")
            names = [dbf[start + i * width + 1:start + (i + 1) * width].decode().strip() for i in range(n)]
            to = pyproj.Transformer.from_crs(pyproj.CRS.from_wkt(shp.with_suffix(".prj").read_text()), 4326, always_xy=True)
            parts += [shapely.transform(s, lambda xy: np.column_stack(to.transform(xy[:, 0], xy[:, 1])))
                      for name, s in zip(names, polygons(shp.read_bytes())) if "_rp100_wrf_" in name and s is not None]
        flood = shapely.union_all(parts)
        shapely.prepare(flood)
        west, south, east, north = shapely.bounds(flood)
        r, c = np.meshgrid(np.arange(np.floor(south / CELL), np.floor(north / CELL) + 1), np.arange(np.floor(west / CELL), np.floor(east / CELL) + 1))
        d = pd.DataFrame({"r": r.ravel().astype(int), "c": c.ravel().astype(int)})
        d = d[shapely.intersects(flood, shapely.box(d.c * CELL, d.r * CELL, (d.c + 1) * CELL, (d.r + 1) * CELL))]
        boxes = shapely.box(d.c * CELL, d.r * CELL, (d.c + 1) * CELL, (d.r + 1) * CELL)
        d = d.assign(flooded_share=(shapely.area(shapely.intersection(boxes, flood)) / shapely.area(boxes)).round(4))
        wet = b[shapely.contains_xy(flood, b.lon.to_numpy(), b.lat.to_numpy())]
        wet = wet.groupby([np.floor(wet.lat / CELL).astype(int).rename("r"), np.floor(wet.lon / CELL).astype(int).rename("c")]).size()
        out.append(d.merge(wet.rename("buildings_flooded").reset_index(), on=["r", "c"], how="left").fillna({"buildings_flooded": 0}))
    return pd.concat(out).astype({"buildings_flooded": int})


def groups():
    """Every census block group: where its middle is and how many homes it has."""
    d = all_of("Tracts_Blocks", 11, "1=1", "GEOID,CENTLAT,CENTLON,HU100")
    return pd.DataFrame({"geoid": d.GEOID, "lat": pd.to_numeric(d.CENTLAT), "lon": pd.to_numeric(d.CENTLON), "homes": d.HU100})


def cells():
    """Homes in each 1 km square, from census blocks: where they are on average, and the block group most of them are in."""
    states = rows(layer("State_County", 0, "1=1", "STATE,STUSAB", size=100)).STATE

    def state(code):
        d = all_of("Tracts_Blocks", 12, f"STATE='{code}' AND HU100>0", "GEOID,CENTLAT,CENTLON,HU100")
        d = pd.DataFrame({"bg": d.GEOID.str[:12], "lat": pd.to_numeric(d.CENTLAT), "lon": pd.to_numeric(d.CENTLON), "homes": d.HU100})
        d["r"], d["c"] = np.floor(d.lat / CELL).astype(int), np.floor(d.lon / CELL).astype(int)
        d["lat"], d["lon"] = d.lat * d.homes, d.lon * d.homes
        return d.groupby(["r", "c", "bg"], as_index=False)[["homes", "lat", "lon"]].sum()
    with ThreadPoolExecutor(4) as pool:
        d = pd.concat(pool.map(state, states))
    top = d.sort_values("homes").groupby(["r", "c"]).bg.last()
    out = d.groupby(["r", "c"])[["homes", "lat", "lon"]].sum()
    return out.assign(lat=out.lat / out.homes, lon=out.lon / out.homes, bg=top).reset_index()


def places():
    """County and state names."""
    s = rows(layer("State_County", 0, "1=1", "STATE,STUSAB", size=100))
    c = all_of("State_County", 1, "1=1", "GEOID,STATE,NAME")
    return pd.DataFrame({"county": c.GEOID, "name": c.NAME + ", " + c.STATE.map(dict(zip(s.STATE, s.STUSAB)))})


def homes(number):
    """Homes that applied for aid after one disaster with water inside, and how deep it got, by block group. No personal details.
    Only homes with water: everything here counts only those, and it keeps Hurricane María's 1.1 million registrations to 28,533."""
    out = []
    while True:
        for wait in (30, 120, 300, None):  # as in claims(): big disasters get empty or rate-limited answers now and then
            try:
                page = get(FEMA_HOMES, **{"$filter": f"disasterNumber eq {number} and waterLevel gt 0", "$select": "censusGeoid,waterLevel,floodDamage", "$top": 10000,
                                          "$skip": len(out)}).json()["IndividualsAndHouseholdsProgramValidRegistrations"]
                break
            except (ValueError, KeyError):
                if wait is None:
                    raise
                time.sleep(wait)
        out += page
        if len(page) < 10000:
            return pd.DataFrame(out, columns=["censusGeoid", "waterLevel", "floodDamage"]).rename(
                columns={"censusGeoid": "geoid", "waterLevel": "water_in", "floodDamage": "flooded"})


def acs_table(table, year=ACS_YEAR):
    """One ACS 5-year table for every block group (summary level 150), keyed by the 12-digit GEOID."""
    d = pd.read_csv(io.BytesIO(get(ACS.format(year, table)).content), sep="|", dtype=str)
    d = d[d.GEO_ID.str.startswith("1500000US")]
    return d.drop(columns="GEO_ID").apply(pd.to_numeric, errors="coerce").set_index(d.GEO_ID.str[9:].rename("geoid"))


def connecticut(d):
    """Back to 2020 county codes: from 2022 the ACS puts Connecticut in planning regions, with the same tract and block group numbers.
    The few numbers used in more than one old county cannot be placed this way and are dropped."""
    g = pd.read_csv(US / "groups.csv.gz", dtype={"geoid": str}, usecols=["geoid"]).geoid
    key = lambda s: s.str[:2] + s.str[5:]  # state, tract, block group
    old = g[g.str[:2] == "09"]
    old = old[~key(old).duplicated(keep=False)]
    ct = d.geoid.str[:2] == "09"
    clash = ct & key(d.geoid).duplicated(keep=False)
    d.loc[ct, "geoid"] = key(d.geoid[ct]).map(dict(zip(key(old), old)))
    return d[~clash].dropna(subset=["geoid"])


def housing():
    """Share of homes built before 1960 in each block group of the 50 states, DC and Puerto Rico (the ACS skips the other
    territories). 50 MB. Older neighborhoods have storm drains and sewers built to older standards, and more basements."""
    built = acs_table("b25034")
    d = pd.DataFrame({"units": built.B25034_E001, "pre1960": built[OLD].sum(axis=1)}).reset_index()
    return connecticut(d.assign(pre1960_share=(d.pre1960 / d.units.where(d.units > 0)).round(4)))[["geoid", "units", "pre1960_share"]]


def outfalls():
    """Every combined sewer overflow outfall in EPA's National CSO Inventory (ECHO, updated weekly; EPA puts it at about 90% of
    outfalls, Sep 2023), with its own coordinates. Closed ones (CLS) are kept, flagged. About 1,300 without coordinates,
    mostly in Ohio, are left out."""
    import zipfile
    z = zipfile.ZipFile(io.BytesIO(get(CSO).content))
    d = pd.read_csv(z.open("ALL_CSO_DOWNLOADS.csv"), dtype=str, encoding="latin-1")
    d = d.sort_values("PF_LAT", na_position="last").drop_duplicates("NPDESID_PFID").dropna(subset=["PF_LAT", "PF_LON"])  # repeated rows, some without coordinates
    lon = pd.to_numeric(d.PF_LON)
    return pd.DataFrame({"outfall": d.NPDESID_PFID, "state": d.STATE_CODE, "closed": d.PF_CHARACTER.str.contains("CLS").astype(int),
                         "permit_from": pd.to_datetime(d.EFFECTIVE_DATE, format="%m/%d/%Y", errors="coerce").dt.strftime("%Y-%m-%d"),
                         "lat": pd.to_numeric(d.PF_LAT).round(5), "lon": -lon.abs().round(5)})  # a few Ohio rows lost the minus sign; all US outfalls are west


def sewers_cells():
    """CSO outfalls within 3 km of each square's home-weighted middle, all and still open. Squares with none are left out."""
    o = pd.read_csv(US / "cso_outfalls.csv.gz")
    c = pd.read_csv(US / "cells.csv.gz", usecols=["r", "c", "lat", "lon"])
    tree, at = cKDTree(xyz(o.lat, o.lon)), xyz(c.lat, c.lon)
    c["outfalls"] = near(at, tree, np.ones(len(o)), within=CSO_KM).astype(int)
    c["open_outfalls"] = near(at, tree, 1 - o.closed.to_numpy(float), within=CSO_KM).astype(int)
    return c.loc[c.outfalls > 0, ["r", "c", "outfalls", "open_outfalls"]]


def download():
    US.mkdir(parents=True, exist_ok=True)
    jobs = {"claims": claims, "logged": logged, "groups": groups, "cells": cells, "places": places, "housing_groups": housing,
            "warnings": warnings, "events": events, "groundsource": groundsource, "territory_zones": territory_zones,
            "zones_cells": zones, "impervious_cells": paved, "structures": structures, "coastal_cells": coastal_cells,
            "cso_outfalls": outfalls, "sewers_cells": sewers_cells,
            **{f"homes_{n}": (lambda n=n: homes(n)) for n in STORMS},
            **{f"homes_{n}": (lambda n=n: homes(n)) for n in FLOODS}}
    for name, job in jobs.items():
        path = US / f"{name}.csv.gz"
        if path.exists():
            continue
        try:
            d = job()
        except Exception as e:  # one broken source should not stop the others
            print(f"{name}: FAILED, {e}", flush=True)
            continue
        d.to_csv(path.with_suffix(".tmp"), index=False, compression="gzip")
        path.with_suffix(".tmp").rename(path)
        print(f"{name}: {len(d):,} rows", flush=True)


def xyz(lat, lon):
    """Points in km in 3D, so straight-line distances work anywhere on Earth."""
    la, lo = np.radians(np.asarray(lat, float)), np.radians(np.asarray(lon, float))
    return EARTH_KM * np.c_[np.cos(la) * np.cos(lo), np.cos(la) * np.sin(lo), np.sin(la)]


def near(to, tree, weight, within=None, km=KM):
    """Sum of weights around each place, fading with distance (spread `km`): county.near, cut off at 5 spreads so it fits in memory.
    With `within` (km), the plain sum of weights that close."""
    out = np.zeros(len(to))
    for start in range(0, len(to), 5000):
        pair = cKDTree(to[start:start + 5000]).sparse_distance_matrix(tree, within or 5 * km, output_type="ndarray")
        fade = 1 if within else np.exp(-pair["v"] ** 2 / 2 / km ** 2)
        out[start:start + 5000] = np.bincount(pair["i"], fade * weight[pair["j"]], min(5000, len(to) - start))
    return out


def rate(points, g, logs, old):
    """0 to 1: the share of US homes whose neighborhoods have had less flooding than each place, from claims, weather service
    reports and `old`, the share of homes built before 1960 in each place's block group (NaN if unknown: the middle standing).
    As county.rate. Housing age passed the held-out tests (mean AUC 0.590 to 0.641, better on 8 of 10 floods; see context_lines)."""
    homes, logged_at = cKDTree(xyz(g.lat, g.lon)), cKDTree(xyz(logs.lat, logs.lon))

    def measures(to):
        return near(to, homes, g.records.values) / (near(to, homes, g.homes.values) + 50), near(to, logged_at, np.ones(len(logs)))

    reference = (g.homes > 50).values
    weight = g.homes.values[reference]

    def standing(values, against, w=weight):
        order = np.argsort(against)
        return np.r_[0, np.cumsum(w[order])][np.searchsorted(against[order], values)] / w.sum()

    ref_old = g.old.values[reference]
    known = np.isfinite(ref_old)
    built = lambda v: np.where(np.isfinite(v), standing(np.nan_to_num(v), ref_old[known], weight[known]), 0.5)
    against = measures(xyz(g.lat, g.lon)[reference])
    total = lambda m, v: sum(standing(x, r) for x, r in zip(m, against)) + built(v)
    return standing(total(measures(points), np.asarray(old, float)), total(against, ref_old))


def load():
    g = pd.read_csv(US / "groups.csv.gz", dtype={"geoid": str})
    g["old"] = pd.read_csv(US / "housing_groups.csv.gz", dtype={"geoid": str}).set_index("geoid").pre1960_share.reindex(g.geoid).values
    claims = pd.read_csv(US / "claims.csv.gz", dtype={"geoid": str})
    return g, claims[claims.lost >= str(SINCE)], pd.read_csv(US / "logged.csv.gz")


def with_records(g, claims, before="9999"):
    c = claims[claims.lost < before]
    return g.assign(records=c.geoid.value_counts().reindex(g.geoid).fillna(0).values, latest=c.groupby("geoid").lost.max().str[:4].reindex(g.geoid).values)


def cached(name, make):
    path = US / f"{name}.csv.gz"
    if not path.exists():
        make().to_csv(path, index=False, compression="gzip")
    return pd.read_csv(path, dtype={"geoid": str})


def zone_share(n, a):
    """Share of each block group in a FEMA high-risk flood zone."""
    import shapely
    from download import BLOCK_GROUPS, map_layer, sd_flood_zones
    where = " OR ".join(f"(STATE='{k[:2]}' AND COUNTY='{k[2:]}')" for k in sorted(set(a.geoid.str[:5])))
    shapes = cached(f"shapes_{n}", lambda: map_layer(BLOCK_GROUPS, where, True, "GEOID", 200).rename(columns={"GEOID": "geoid"}))
    shape = shapely.from_geojson(shapes.set_index("geoid").geometry.reindex(a.geoid).fillna("null").values)
    west, south, east, north = shapely.total_bounds(shape)
    zones = cached(f"zones_{n}", lambda: sd_flood_zones(f"{west},{south},{east},{north}"))
    zone = shapely.union_all([x.buffer(0) for x in shapely.from_geojson(zones.geometry.values)])
    return np.nan_to_num(shapely.area(shapely.intersection(shape, zone)) / shapely.area(shape))


def test():
    """Each flood in FLOODS, rated from claims and logs made before it, as county.main does for San Diego."""
    from sklearn.metrics import roc_auc_score
    from validate import AUC, check
    g, claims, logs = load()
    out = []
    for n, (name, date) in FLOODS.items():
        h = pd.read_csv(US / f"homes_{n}.csv.gz", dtype={"geoid": str}).dropna(subset=["geoid"])
        h = h[h.flooded.fillna(False).astype(bool) & (h.water_in > 0)]
        counties = h.geoid.str[:5].value_counts()
        before = with_records(g, claims, date)
        a = before[before.geoid.str[:5].isin(counties[counties >= 10].index) & (before.homes > 50)].reset_index(drop=True)
        print(f"\n{name}: {len(h):,} homes with water, {h.geoid.isin(set(g.geoid)).mean():.0%} in today's block groups; {len(a):,} block groups in {len(set(a.geoid.str[:5]))} counties")
        y = (h.geoid.value_counts().reindex(a.geoid).fillna(0) >= 3).to_numpy()
        deep = (h[h.water_in >= 12].geoid.value_counts().reindex(a.geoid).fillna(0).to_numpy() / a.homes.to_numpy() >= 0.01)
        scores = {"Floodless": rate(xyz(a.lat, a.lon), before, logs[logs.valid < date], a.old), "Flood insurance claims alone": (a.records / a.homes).to_numpy()}
        try:
            scores["FEMA flood zone"] = zone_share(n, a)
        except Exception as e:  # a test without the flood zone comparison is still a test
            print("  no flood zones:", e)
        square = pd.factorize(pd.Series(list(zip(a.lat // 0.03, a.lon // 0.03))))[0]
        for test, target in ((f"{name}: neighborhoods where 3 or more homes flooded", y), (f"{name}: neighborhoods where 1 in 100 homes got a foot of water or more", deep)):
            out += check(test, f"Ranking accuracy ({AUC})", target.sum(), square, scores,
                         lambda s, i: roc_auc_score(target[i], s[i]) if 0 < target[i].sum() < len(target[i]) else np.nan)
        third = np.minimum((pd.Series(scores["Floodless"]).rank(pct=True) * 3).astype(int), 2)
        print("  flooded, by third of block groups (least to most flood history):", pd.Series(y).groupby(third).sum().to_dict())
    (RAW / "us_checks.json").write_text(json.dumps(out, indent=1))


NATIONAL_REASON = "This is for the neighborhood, from past floods: we have no flood reports for this street"
CITY_REASON = "This is for the neighborhood, from residents' flood and storm-drain reports to the city"


def city_note(name, accuracy, floods):
    return (f"In {name}, ratings come from residents' flood and storm-drain reports to 311. Tested on the city's {' and '.join(floods) if len(floods) < 3 else ', '.join(floods[:-1]) + ' and ' + floods[-1]} "
            f"{'flood' if len(floods) == 1 else 'floods'}, they ranked a neighborhood where 3 or more homes flooded above one where fewer did about {accuracy * 10:.0f} times in 10.")
WARNING = ("Use with care. Tested on nine floods elsewhere in the US, these ratings were right only a little more often than guessing, "
           "and they missed river and mountain floods such as Helene. They did well where the same streets flood again and again, "
           "as in Fort Lauderdale. Check FEMA's flood map too: msc.fema.gov.")


FIPS = {"72": "PR", "78": "VI", "66": "GU", "69": "MP", "60": "AS"}
TERRITORY_NAMES = {"PR": "Puerto Rico", "VI": "the U.S. Virgin Islands", "GU": "Guam", "MP": "the Northern Mariana Islands", "AS": "American Samoa"}


def flooded_homes(n):
    """Registrations for one disaster where FEMA found flood damage and water in the home, as the tests count them."""
    h = pd.read_csv(US / f"homes_{n}.csv.gz", dtype={"geoid": str}).dropna(subset=["geoid"])
    return h[h.flooded.fillna(False).astype(bool) & (h.water_in.fillna(0) > 0)]


def context_lines(c, at):
    """Lines that explain, never rate. Flash flood warnings, news-reported floods, FEMA flood zones, paved share and open combined sewer outfalls everywhere; in
    the territories, buildings, wave flooding and the homes FEMA found flooded after each storm. None of these passed the held-out
    tests (Dec 2026, mean AUC on FLOODS, 3 or more homes; to change ratings a layer had to add 0.01 and help 7 of 10 floods): the
    rating scored 0.590; adding warnings 0.596, Groundsource 0.603, Storm Events 0.579, but picking the best on nine floods and
    scoring the tenth gave 0.566. Flood-zone share 0.526 (flooded neighborhoods had less of their area in zones in 9 of 10), paved
    share 0.582 (alone 0.79 in Detroit, 0.26 for Helene). Also tried and not shown: days rain topped NOAA Atlas 14's 2-year, 24-hour
    storm since 2014 (Stage IV radar) 0.561, and on 97% of squares, so it says little; 3DEP 10 m terrain in the test areas only,
    share in depressions over 0.5 m 0.499 (worse on all 10) and height below land within 5 km 0.568. HAND (CFIM 10 m, share
    under 2 m above a stream) was stopped after 5 floods because the only free copy is slow: worse on all 5, 0.634 to 0.549
    (Detroit 0.584 to 0.351, alone 0.267; Waverly only partly covered), so it could no longer pass. EPA combined sewer overflow
    outfalls within 3 km 0.590 (helped in all four sewer cities, Detroit 0.584 to 0.638, but most test floods have none). USDA soils
    in the test areas: share in slow-draining group D 0.576, hydric (former wetland) share 0.521 (Detroit alone 0.17). Short bursts: hours
    Stage IV 1-hour rain topped Atlas 14's 10-year, 1-hour depth, May to October 2019-2020, test areas only, 0.577 (better on 2,
    worse on 4; alone 0.488, Detroit 0.43, New York 0.47: flooded neighborhoods had fewer bursts). Passed
    and now rated (national.rate): share of homes built before 1960, 0.641, better on 8 of 10 (worse only in Vermont, a river
    flood); within income thirds of each test area still +0.045 on 8, within size fifths +0.051, and income alone 0.632. Warnings alone ranked 7 of 10 floods better and failed on river and mountain
    floods (Eastern Kentucky 0.17, Helene 0.28). Puerto Rico, 2020 floods to February 2022: rating 0.64, earlier aid 0.50, flood
    zone 0.57. Guam, Mawar to Bavi: earlier aid 0.70 against the rating's 0.53 (1 or more flooded homes, 40 block groups), but
    one storm is not enough to change ratings. With María (4339) as history, earlier aid also beat the rating in Puerto Rico
    on the 2020 floods (0.81 against 0.73), February 2022 (0.69 against 0.64) and Fiona (0.70 against 0.59), but counting those
    homes as flood records in national.rate made all five territory tests worse (e.g. Fiona 0.555 against 0.586): with hundreds of
    times more aid than claims, nearly every Puerto Rico neighborhood rises to the top nationally and the differences within the
    island are lost. Ranking within each territory would work but changes what the levels mean, so it stays context."""
    import shapely
    from export import plural
    out = [[] for _ in range(len(c))]
    w = pd.read_csv(US / "warnings.csv.gz")
    warned = np.bincount(shapely.STRtree(shapely.from_wkt(w.wkt.values)).query(shapely.points(c.lon, c.lat), predicate="within")[0], minlength=len(c))
    news = pd.read_csv(US / "groundsource.csv.gz").query("km2 <= 25")  # town-sized or smaller; county-wide stories say nothing about a square
    reported = cKDTree(xyz(news.lat, news.lon)).query_ball_point(at, 2, return_length=True)
    for i in np.flatnonzero(reported):
        out[i].append(f"News reports placed {plural(reported[i], 'flood', 'floods')} within 2 km since {news.valid.min()[:4]} (Google Groundsource)")

    square = pd.MultiIndex.from_arrays([c.r, c.c])
    here = lambda name, col: pd.read_csv(US / name).set_index(["r", "c"])[col].reindex(square).to_numpy()
    share = here("zones_cells.csv.gz", "share")  # NaN where there is no digital FEMA map: then nothing is said, never 0%
    territory = c.bg.str[:2].map(FIPS).to_numpy()
    k = np.flatnonzero(pd.notna(territory))
    zones = pd.read_csv(US / "territory_zones.csv.gz")
    zone = shapely.union_all([z.buffer(0) for z in shapely.from_geojson(zones.geometry.values)])
    boxes = shapely.box(c.c.to_numpy()[k] * CELL, c.r.to_numpy()[k] * CELL, (c.c.to_numpy()[k] + 1) * CELL, (c.r.to_numpy()[k] + 1) * CELL)
    share[k] = shapely.area(shapely.intersection(boxes, zone)) / shapely.area(boxes)
    # in the territories, buildings (FEMA USA Structures) rather than census homes, and USGS wave and surge flooding
    b = pd.read_csv(US / "structures.csv.gz")
    b = b.assign(r=np.floor(b.lat / CELL).astype(int), c=np.floor(b.lon / CELL).astype(int),
                 zone=shapely.contains_xy(zone, b.lon.to_numpy(), b.lat.to_numpy())).groupby(["r", "c"]).zone.agg(["size", "sum"])
    buildings, in_zone = (b[x].reindex(square).fillna(0).astype(int).to_numpy() for x in ("size", "sum"))
    coast, coast_buildings = here("coastal_cells.csv.gz", "flooded_share"), here("coastal_cells.csv.gz", "buildings_flooded")
    paved_pct = here("impervious_cells.csv.gz", "pct")
    open_outfalls = here("sewers_cells.csv.gz", "open_outfalls")  # NaN where none: then nothing is said, never "no combined sewers"
    pct = lambda v: "almost all" if v >= 0.995 else f"about {max(1, round(v * 100))}%"
    for i in range(len(c)):
        said = []
        if share[i] >= 0.01 or in_zone[i]:
            said.append(f"{pct(share[i]).capitalize()} of this square" + (f", with {in_zone[i]} of its {plural(buildings[i], 'building', 'buildings')}," if in_zone[i] else "")
                        + " is in a FEMA high-risk flood zone")
        if coast[i] >= 0.01 or coast_buildings[i] > 0:
            reach = f"{pct(coast[i])} of {'it' if said else 'this square'}" + (f" and {plural(int(coast_buildings[i]), 'building', 'buildings')}" if coast_buildings[i] > 0 else "")
            said.append(f"{'in' if said else 'In'} a 100-year storm, waves and surge would reach {reach} (USGS, with today's coral reefs)")
        if said:
            out[i].append("; ".join(said))
        if paved_pct[i] >= 5:  # under 5% says nothing and could read as reassurance
            out[i].append(f"About {round(paved_pct[i])}% of this square is paved or built over (USGS land cover, {PAVED_YEAR})")
        if open_outfalls[i] >= 1:
            out[i].append(f"EPA lists {plural(open_outfalls[i], 'combined sewer overflow outfall', 'combined sewer overflow outfalls')} within "
                          f"{CSO_KM} km: older sewers that carry rain and sewage in the same pipes, which can back up in heavy rain")
    placed, across = [[] for _ in range(len(c))], {}
    for n, (t, storm, date) in sorted(STORMS.items(), key=lambda x: x[1][2], reverse=True):
        h = flooded_homes(n)
        mine = h.geoid.value_counts().reindex(c.bg.to_numpy()[k]).fillna(0).astype(int).to_numpy()
        for i, m in zip(k[mine > 0], mine[mine > 0]):
            placed[i].append(f"{storm} ({date[:4]}, {plural(m, 'home', 'homes')})")
        unplaced = int((h.geoid == "NO_INTERSECT").sum())
        if unplaced and unplaced >= 0.9 * len(h):  # FEMA tied almost none of these to a place
            across.setdefault(t, []).append(f"{storm} ({date[:4]}, {plural(unplaced, 'home', 'homes')})")
    join = lambda xs: xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]
    for i in k:
        if placed[i]:
            out[i].append(f"FEMA verified flood damage in this census neighborhood after {join(placed[i])}")
        if territory[i] in across:
            out[i].append(f"FEMA verified flood damage across {TERRITORY_NAMES[territory[i]]} after {join(across[territory[i]])}, without saying where")
    return warned, out


def export():
    """site-data/us/<lat>_<lon>.json: the 1 km squares where people live in each 1-degree square of the map."""
    import shapely
    from export import HIGH, MEDIUM, SITE, STORM_MM, COUNTY_REASON, plural
    g, claims, logs = load()
    g = with_records(g, claims)
    c = pd.read_csv(US / "cells.csv.gz", dtype={"bg": str})
    areas = json.loads((SITE / "areas.json").read_text())
    covered = shapely.STRtree([shapely.box(*a["bbox"]) for a in areas]).query(shapely.points(c.lon, c.lat), predicate="within")[0]
    c = c.drop(index=c.index[covered]).reset_index(drop=True)
    at = xyz(c.lat, c.lon)
    pre1960 = g.set_index("geoid").old.reindex(c.bg).to_numpy()
    c["rating"] = rate(at, g, logs, pre1960)
    # cities that publish their 311 flood reports: rated from those instead, as tested in cities.py
    from cities import SPREAD, ratings, tested
    town, reports, since = np.full(len(c), None, object), np.zeros(len(c)), {}
    for name, k, share, n, first in ratings(c, at, g):
        c.loc[k, "rating"], town[k], reports[k], since[name] = share, name, n, first
    city_warning = {name: city_note(name, *tested(name)) for name in since}

    # the score the City of San Diego's own areas have at the same standing, as for the rest of the county
    city = [a for a in areas if COUNTY_REASON not in a["by_storm"]["heavy"]["reasons"] and not a["id"].startswith("area-wide")]
    score = {s: np.quantile([a["by_storm"][s]["score"] for a in city], c.rating).round().astype(int) for s in STORM_MM}
    # no "low" here: the tests below found it too often wrong, so a place without enough history is not rated
    level = lambda v: "h" if v >= HIGH else "m" if v >= MEDIUM else "n"

    own = g.set_index("geoid").records.reindex(c.bg).fillna(0).to_numpy()
    nearby = near(at, cKDTree(xyz(g.lat, g.lon)), g.records.values, within=3).round()
    logged = cKDTree(xyz(logs.lat, logs.lon)).query_ball_point(at, 2, return_length=True)
    # the year of the latest claim: in the square's own neighborhood, or else among those within 3 km
    latest = g.set_index("geoid").latest.reindex(c.bg).to_numpy()
    has = g.records.values > 0
    years, need = g.latest.values[has], np.flatnonzero((own == 0) & (nearby > 0))
    for i, js in zip(need, cKDTree(xyz(g.lat[has], g.lon[has])).query_ball_point(at[need], 3, workers=-1)):
        latest[i] = max(years[js]) if js else None
    last = lambda i: f", the latest in {latest[i]}" if isinstance(latest[i], str) else ""
    names = pd.read_csv(US / "places.csv.gz", dtype={"county": str}).set_index("county").name.reindex(c.bg.str[:5]).fillna("United States").to_numpy()
    number = pd.Series(names).groupby(names).cumcount().to_numpy() + 1
    warned, context = context_lines(c, at)

    for old in (SITE / "us").glob("*.json"):
        old.unlink()
    (SITE / "us").mkdir(exist_ok=True)
    tiles = pd.Series(list(zip(np.floor(c.lat).astype(int), np.floor(c.lon).astype(int))))
    for (la, lo), k in tiles.groupby(tiles).groups.items():
        texts, hoods, cells = {}, {}, []
        for i in k:
            why = []
            if town[i]:
                n = reports[i]
                why = [f"{plural(n, 'flood or drain report', 'flood or drain reports')} to {town[i]}'s 311 within {SPREAD * 1000:.0f} m since {since[town[i]]}" if n
                       else f"No flood or drain reports to {town[i]}'s 311 within {SPREAD * 1000:.0f} m since {since[town[i]]}, which doesn't mean it's safe"]
            elif own[i]:
                why.append(f"{plural(own[i], 'flood insurance claim', 'flood insurance claims')} in this census neighborhood{last(i)}")
            elif nearby[i]:
                why.append(f"{plural(nearby[i], 'flood insurance claim', 'flood insurance claims')} in census neighborhoods within 3 km{last(i)}")
            nws = [f"logged flooding within 2 km {'once' if logged[i] == 1 else f'{logged[i]} times'} since {LOGGED_SINCE}"] if logged[i] and not town[i] else []
            nws += [f"issued {plural(warned[i], 'flash flood warning', 'flash flood warnings')} covering this spot since {WARNED_SINCE}"] if warned[i] else []
            why += [f"The National Weather Service {' and '.join(nws)}"] if nws else []
            # 40% or more only: a low share would read as "newer, so safe"
            why += [f"About {round(pre1960[i] * 100)}% of homes in this census neighborhood were built before 1960, when storm drains and sewers "
                    f"were built to older standards (Census, {ACS_YEAR - 4}-{ACS_YEAR})"] if pre1960[i] >= 0.4 and not town[i] else []
            why += context[i][:max(0, 5 - len(why))]  # the contract allows 6 reasons; the last is the closing note below
            why = why + [CITY_REASON] if town[i] else (why or ["No floods on record nearby, which doesn't mean it's safe"]) + [NATIONAL_REASON]
            hood = hoods.setdefault(names[i], len(hoods))
            cells.append([int(c.r[i]), int(c.c[i]), hood, int(number[i]), [int(score[s][i]) for s in STORM_MM], "".join(level(score[s][i]) for s in STORM_MM),
                          [texts.setdefault(t, len(texts)) for t in why]])
        here = sorted({town[i] for i in k} - {None})
        tile = {"cell": CELL, "storms": list(STORM_MM), "warning": " ".join([city_warning[x] for x in here] + [f"Outside {' and '.join(here)}: {WARNING[0].lower()}{WARNING[1:]}" if here else WARNING]), "places": list(hoods), "reasons": list(texts), "cells": cells}
        (SITE / "us" / f"{la}_{lo}.json").write_text(json.dumps(tile, separators=(",", ":")) + "\n")
    print(f"{len(c):,} squares in {tiles.nunique()} files;", {s: pd.Series([level(v) for v in score[s]]).value_counts().to_dict() for s in STORM_MM})


if __name__ == "__main__":
    {"download": download, "test": test, "export": export}[sys.argv[1]]()
