"""Download the public data into ml/raw/. Safe to rerun: finished files are skipped.

Run: python3 ml/download.py
"""
import io
import json
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests

RAW = Path(__file__).resolve().parent / "raw"
NYC = "https://data.cityofnewyork.us"
FLOODNET_CLEAN = "https://zenodo.org/api/records/23964158/files/floodnet_cleaned_nyc_v1.2.zip/content"
GET_IT_DONE = "https://seshat.datasd.org/get_it_done_reports/get_it_done_requests_{}_datasd.csv"
SD_STORMWATER = "https://webmaps.sandiego.gov/arcgis/rest/services/StormWater/SWD_Public/MapServer/{}/query"
SD_STREETS = "https://seshat.datasd.org/gis_streets_repair_segs/sd_paving_segs_datasd.geojson"
FEMA_ZONES = "https://hazards.fema.gov/arcgis/rest/services/public/NFHL/MapServer/28/query"
SD_HOSTED = "https://webmaps.sandiego.gov/arcgis/rest/services/Hosted/{}/FeatureServer/0/query"
BLOCK_GROUPS = "https://tigerweb.geo.census.gov/arcgis/rest/services/TIGERweb/Tracts_Blocks/MapServer/11/query"
FEMA_HOMES = "https://www.fema.gov/api/open/v2/IndividualsAndHouseholdsProgramValidRegistrations"
FLOOD_CLAIMS = "https://www.fema.gov/api/open/v3/NfipClaims"
NWS_REPORTS = "https://mesonet.agron.iastate.edu/geojson/lsr.php"
COUNTY_LAYER = "https://geo.sandag.org/server/rest/services/Hosted/{}/FeatureServer/0/query"
COUNTY_BOX = "-117.65,32.5,-116.05,33.52"
BLOCK = 0.00125  # degrees; about 125 m


def get(url, **params):
    """GET with retries; NYC Open Data often answers 500 or 503 for a minute or two."""
    for wait in (5, 15, 30, 60, 120, None):
        try:
            r = requests.get(url, params=params or None, timeout=300)
            if r.ok:
                return r
            error = f"HTTP {r.status_code}"
            if r.status_code < 500 and r.status_code != 429:
                break
        except requests.RequestException as e:
            error = type(e).__name__
        if wait:
            time.sleep(wait)
    raise RuntimeError(f"{error} from {url}")


def snake(df):
    df.columns = [c.strip().lower().replace(" ", "_") for c in df.columns]
    return df


def nyc_table(dataset):
    return snake(pd.read_csv(io.BytesIO(get(f"{NYC}/api/views/{dataset}/rows.csv", accessType="DOWNLOAD").content), low_memory=False))


def floodnet_clean(name):
    """Bian (2026), CC BY 4.0, doi.org/10.5281/zenodo.23964157: FloodNet checked against radar rain."""
    return pd.read_csv(zipfile.ZipFile(io.BytesIO(get(FLOODNET_CLEAN).content)).open(f"floodnet_cleaned/{name}.csv"), low_memory=False)


def floodnet_flagged():
    return floodnet_clean("events_flagged")


def floodnet_days():
    return floodnet_clean("sensor_days_rain")


def floodnet_sensors():
    return nyc_table("kb2e-tjy3")


def nyc_basins():
    return nyc_table("2w2g-fk3i")[["unitid", "latitude", "longitude"]]


def nyc_311_quarter(start):
    """One quarter of complaints, saved on its own because the server is too unreliable for one long run."""
    path = RAW / "nyc_311" / f"{start:%Y-%m}.csv"
    end = start + pd.offsets.QuarterBegin(startingMonth=1)
    if not path.exists():
        part = pd.read_csv(io.StringIO(get(
            f"{NYC}/resource/erm2-nwe9.csv",
            **{"$select": "unique_key,created_date,descriptor,latitude,longitude",
               "$where": "descriptor in('Street Flooding (SJ)', 'Catch Basin Clogged/Flooding (Use Comments) (SC)', 'Highway Flooding (SH)') "
                         f"AND created_date >= '{start:%Y-%m-%d}' AND created_date < '{end:%Y-%m-%d}'",
               "$limit": 100000}).text))
        if len(part) == 100000:
            raise RuntimeError(f"311 quarter {start:%Y-%m-%d} hit the row limit")
        if end <= pd.Timestamp.today():  # the current quarter is still growing
            path.parent.mkdir(exist_ok=True)
            part.to_csv(path.with_suffix(".tmp"), index=False)
            path.with_suffix(".tmp").rename(path)
        print(f"  311 {start:%Y-%m}: {len(part):,}", flush=True)
        return part
    return pd.read_csv(path)


def nyc_311():
    """Clogged-basin and flooded-street complaints."""
    with ThreadPoolExecutor(3) as pool:
        parts = list(pool.map(nyc_311_quarter, pd.date_range("2020-01-01", pd.Timestamp.today(), freq="QS")))
    return pd.concat(parts).dropna(subset=["latitude", "longitude"])


def sd_drains():
    parts, offset = [], 0
    while True:
        page = get(SD_STORMWATER.format(2), where="1=1", outFields="OBJECTID,CODE,STATUS,LOC_DESC,CPCODE,LATITUDE,LONGITUDE",
                   returnGeometry="true", outSR=4326, orderByFields="OBJECTID",
                   resultOffset=offset, resultRecordCount=2000, f="json").json()
        if "error" in page:
            raise RuntimeError(page["error"])
        rows = page["features"]
        if not rows:
            break
        parts += [{**f["attributes"], "lon": f.get("geometry", {}).get("x"), "lat": f.get("geometry", {}).get("y")} for f in rows]
        offset += len(rows)
    return snake(pd.DataFrame(parts))


def sd_pipes():
    parts, offset = [], 0
    while True:
        page = get(SD_STORMWATER.format(6), where="1=1", outFields="OBJECTID,DIAMETER,WIDTH,INST_YR,FROM_LATITUDE,FROM_LONGITUDE,"
                   "TO_LATITUDE,TO_LONGITUDE", returnGeometry="false", orderByFields="OBJECTID",
                   resultOffset=offset, resultRecordCount=2000, f="json").json()
        if "error" in page:
            raise RuntimeError(page["error"])
        if not page["features"]:
            return snake(pd.DataFrame(parts))
        parts += [f["attributes"] for f in page["features"]]
        offset += len(page["features"])


def sd_flood_zones(box=COUNTY_BOX):
    """FEMA high-risk flood zones, one GeoJSON shape per row."""
    parts, offset = [], 0
    while True:
        page = get(FEMA_ZONES, geometry=box, geometryType="esriGeometryEnvelope", inSR=4326, outSR=4326,
                   spatialRel="esriSpatialRelIntersects", where="SFHA_TF='T'", outFields="FLD_ZONE", maxAllowableOffset=0.00005,
                   resultOffset=offset, resultRecordCount=200, f="geojson").json()["features"]
        parts += [json.dumps(f["geometry"]) for f in page if f.get("geometry")]
        offset += len(page)
        if len(page) < 200:
            return pd.DataFrame({"geometry": parts})


HOUSE_NUMBERS = ["pv_llowadd", "pv_lhighad", "pv_rlowadd", "pv_rhighad"]  # lowest and highest, left and right side


def sd_streets():
    features = [f for f in get(SD_STREETS).json()["features"] if f["geometry"]]
    return pd.DataFrame([{**{k: f["properties"][k] for k in ("objectid", "rd20full", "xstrt1", "xstrt2", "cpname", *HOUSE_NUMBERS)},
                          "geometry": json.dumps(f["geometry"])} for f in features])


def map_layer(url, where="1=1", geometry=False, fields="*", page_size=500):
    """Every record in a public map layer."""
    out = []
    while True:
        page = get(url, where=where, outFields=fields, outSR=4326, returnGeometry=str(geometry).lower(), resultOffset=len(out),
                   resultRecordCount=page_size, f="geojson").json()
        if "features" not in page:
            raise RuntimeError(page)
        if not page["features"]:
            return pd.DataFrame([{**f["properties"], "geometry": json.dumps(f.get("geometry"))} for f in out])
        out += page["features"]


def county_roads():
    """Every road in San Diego County that people live on or drive to, without freeways, ramps, alleys, paths and unbuilt streets."""
    d = map_layer(COUNTY_LAYER.format("Roads_All"), "funclass NOT IN ('1','F','R','A','B','P','T','W')", True, "objectid,rd30full,ljurisdic,abloaddr,abhiaddr", 2000)
    return d[d.geometry != "null"]


def county_places():
    """Cities and, outside them, community planning areas, one GeoJSON shape per row."""
    city = map_layer(COUNTY_LAYER.format("Municipal_Boundaries"), "code <> 'CN'", True, "name", 50)
    other = map_layer(COUNTY_LAYER.format("Community_Plan_CN"), geometry=True, fields="cpaname,subregplan", page_size=50)
    return pd.concat([city, other.assign(name=other.cpaname)])


def sd_inspections():
    """The City's drain inspections from July 2021 to June 2023: which drains were cleaned. The layer is named FY23 but holds both years."""
    d = snake(map_layer(SD_HOSTED.format("Storm_Drain_Structure_FY23")))
    places = []
    while True:  # many inspections have no position, so take it from the drain itself
        page = get(SD_STORMWATER.format(2), where="1=1", outFields="IAMFLOC,LATITUDE,LONGITUDE", returnGeometry="false", orderByFields="OBJECTID",
                   resultOffset=len(places), resultRecordCount=2000, f="json").json()["features"]
        if not page:
            break
        places += [f["attributes"] for f in page]
    places = snake(pd.DataFrame(places)).dropna().drop_duplicates("iamfloc").set_index("iamfloc")
    return d.assign(lat=d.y_coord.fillna(d.iamfloc.map(places.latitude)), lon=d.x_coord.fillna(d.iamfloc.map(places.longitude)))


def sd_flood_roads():
    return snake(map_layer(SD_HOSTED.format("sdclimate_historical_road_flooding"), geometry=True))


def sd_block_groups():
    return snake(map_layer(BLOCK_GROUPS, "STATE='06' AND COUNTY='073'", geometry=True))


def fema_homes():
    """Water depth in homes, in inches, from applications for aid after the January 2024 flood. Keeps no personal details."""
    out = []
    while True:
        page = get(FEMA_HOMES, **{"$filter": "disasterNumber eq 4758", "$select": "censusGeoid,waterLevel,floodDamage,inspnReturned", "$top": 1000,
                                  "$skip": len(out)}).json()["IndividualsAndHouseholdsProgramValidRegistrations"]
        out += page
        if len(page) < 1000:
            return pd.DataFrame(out).rename(columns={"censusGeoid": "geoid", "waterLevel": "water_in", "floodDamage": "flooded", "inspnReturned": "inspected"})


def flood_claims():
    """When and in which census block group flood insurance claims were made in San Diego County, since 1978."""
    out = []
    while True:
        page = get(FLOOD_CLAIMS, **{"$filter": "countyCode eq '06073'", "$select": "censusGeoid,dateOfLoss", "$top": 1000, "$skip": len(out)}).json()["NfipClaims"]
        out += page
        if len(page) < 1000:
            d = pd.DataFrame(out)
            return pd.DataFrame({"geoid": d.censusGeoid, "lost": d.dateOfLoss.str[:10]}).dropna()


def nws_reports():
    """Floods the National Weather Service logged in San Diego County, 2018 to now. Places are given to about 1 km."""
    out = []
    for year in range(2018, pd.Timestamp.today().year + 1):
        out += [f["properties"] for f in get(NWS_REPORTS, sts=f"{year}01010000", ets=f"{year + 1}01010000", wfos="SGX").json()["features"]]
    d = pd.DataFrame(out)
    return d[(d.county.str.upper() == "SAN DIEGO") & d.typetext.isin(["FLOOD", "FLASH FLOOD"])][["valid", "typetext", "city", "source", "lat", "lon", "remark"]]


FLOOD_TEXT = r"(?i)\b(?:flood(?:s|ed|ing)?\b(?! ?(?:light|zone|channel|control))|standing water|ponding|under ?water)"
TEXT_SERVICES = ["Stormwater", "Pavement Maintenance", "Pothole", "Street Sweeping"]  # read by hand: elsewhere, "flooding" is mostly sprinklers and leaks


def get_it_done(name):
    """One Get It Done file, cut down to reports about water and a count of everything else. Keeps a flood flag, never the text."""
    folder = RAW / "get_it_done"
    paths = folder / f"{name}_water.csv", folder / f"{name}_other.csv"
    if not all(p.exists() for p in paths):
        columns = ["service_request_id", "service_request_parent_id", "date_requested", "service_name", "service_name_detail", "status", "lat", "lng", "comm_plan_name"]
        df = pd.read_csv(io.BytesIO(get(GET_IT_DONE.format(name)).content), usecols=columns + ["public_description"], low_memory=False)
        detail = df.service_name_detail.fillna("")
        df["says_flood"] = df.service_name.isin(TEXT_SERVICES) & df.public_description.fillna("").str.contains(FLOOD_TEXT)
        keep = (df.service_name == "Street Flooded") | ((df.service_name == "ROW Maintenance") & (detail == "FLOODED")) \
            | ((df.service_name == "Stormwater") & detail.str.contains("DRAIN|CULVERT|CHANNEL")) | df.says_flood
        other = df[~df.service_name.isin(["Street Flooded", "Stormwater", "ROW Maintenance", "Stormwater Code Enforcement"])][["date_requested", "lat", "lng"]].dropna()
        keys = [other.date_requested.str[:4].rename("year"), (other.lat // BLOCK).astype(int).rename("row"), (other.lng // BLOCK).astype(int).rename("col")]
        folder.mkdir(exist_ok=True)
        for part, path in zip((df[keep][columns + ["says_flood"]], other.groupby(keys).size().rename("reports").reset_index()), paths):
            part.to_csv(path.with_suffix(".tmp"), index=False)
            path.with_suffix(".tmp").rename(path)
    return [pd.read_csv(p) for p in paths]


def sd_report_counts():
    """How many reports about anything except water each block files per year: a measure of reporting habits."""
    parts = [get_it_done(f"closed_{y}")[1] for y in range(2018, pd.Timestamp.today().year + 1)]
    return pd.concat(parts).groupby(["year", "row", "col"], as_index=False).reports.sum()


def sd_reports():
    """Get It Done reports about drains or flooded streets, 2016 to now."""
    return pd.concat([get_it_done(name)[0] for name in [f"closed_{y}" for y in range(2016, pd.Timestamp.today().year + 1)] + ["open"]])


def main():
    RAW.mkdir(exist_ok=True)
    failed = []
    for job in (floodnet_flagged, floodnet_days, floodnet_sensors, nyc_basins, sd_drains, sd_pipes, sd_flood_zones, sd_streets, county_roads, county_places, sd_inspections, sd_flood_roads,
                sd_block_groups, fema_homes, flood_claims, nws_reports, sd_reports,
                sd_report_counts, nyc_311):
        path = RAW / f"{job.__name__}.csv"
        if path.exists():
            print(f"{path.name}: already here", flush=True)
            continue
        try:
            df = job()
        except Exception as e:  # one broken source should not stop the others
            failed.append(path.name)
            print(f"{path.name}: FAILED, {e}", flush=True)
            continue
        df.to_csv(path.with_suffix(".tmp"), index=False)
        path.with_suffix(".tmp").rename(path)
        print(f"{path.name}: {len(df):,} rows", flush=True)
    if failed:
        raise SystemExit(f"rerun to retry: {', '.join(failed)}")


if __name__ == "__main__":
    main()
