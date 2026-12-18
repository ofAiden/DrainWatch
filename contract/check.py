"""Check that site-data/ matches the format in HANDOFF.md. Run: python3 contract/check.py"""
import json
import math
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "site-data"
LEVELS = {"high", "medium", "low"}
FACTS = {"reports_12mo", "reports_total", "tree_count", "elevation_m", "debris_score", "photo_url"}
RESULT = {"test", "model", "metric", "value", "ci_low", "ci_high", "n"}


def load(name):
    return json.loads((DATA / name).read_text())


def need(ok, message):
    if not ok:
        raise SystemExit(f"site-data check failed: {message}")


def in_san_diego(lat, lon):
    return 32.4 < lat < 33.6 and -117.7 < lon < -116.0


def check_item(item, storm_ids, severity_ids):
    where = item["id"]
    need(item["name"], f"{where}: empty name")
    need(item["confidence"] in LEVELS, f"{where}: confidence")
    need(FACTS <= item["facts"].keys(), f"{where}: missing facts {FACTS - item['facts'].keys()}")
    need(item["by_storm"].keys() == storm_ids, f"{where}: by_storm must have exactly {storm_ids}")
    for storm in item["by_storm"].values():
        need(0 <= storm["score"] <= 100, f"{where}: score outside 0-100")
        need(storm["priority"] in LEVELS, f"{where}: priority")
        need(storm["severity"] in severity_ids, f"{where}: severity")
        need(1 <= len(storm["reasons"]) <= 3 and all(storm["reasons"]), f"{where}: needs 1-3 reasons")


def check_lookup(k, meta, area_ids, storm_ids, severity_ids):
    need(k["storms"] == [s["id"] for s in meta["storms"]] and set(k["severities"]) == severity_ids and set(k["confidences"]) == LEVELS, "lookup: storms, severities or confidences")
    for area_id, confidence, severity, score, reasons in k["blocks"]:
        need(area_id in area_ids, f"lookup: unknown area {area_id}")
        need(k["confidences"][confidence] and k["severities"][severity], "lookup: confidence or severity")
        need(len(score) == len(reasons) == len(storm_ids) and all(0 <= s <= 100 for s in score), "lookup: scores")
        need(all(1 <= len(r) <= 3 and all(k["reasons"][i] for i in r) for r in reasons), "lookup: reasons")
    for name, neighborhood, lat, lon, block, low, high in k["streets"]:
        need(name and k["neighborhoods"][neighborhood] is not None and k["blocks"][block] and in_san_diego(lat, lon) and 0 <= low <= high, f"lookup: {name}")


def check_tiles():
    """site-data/us/<lat>_<lon>.json: 1 km squares for the rest of the United States."""
    count = 0
    for path in sorted((DATA / "us").glob("*.json")):
        t = json.loads(path.read_text())
        la, lo = map(int, path.stem.split("_"))
        need(t["storms"] == ["light", "moderate", "heavy"] and t["cell"] > 0 and t["places"] and t["reasons"] and t["warning"], f"{path.name}: header")
        for r, c, place, n, scores, levels, why in t["cells"]:
            need(math.floor(r * t["cell"] + 1e-9) == la and math.floor(c * t["cell"] + 1e-9) == lo, f"{path.name}: square {r},{c} is outside the file's degree")
            need(0 <= place < len(t["places"]) and n >= 1 and len(scores) == len(levels) == 3 and all(0 <= s <= 100 for s in scores), f"{path.name}: square {r},{c}")
            need(set(levels) <= set("hmn") and 1 <= len(why) <= 6 and  # more context outside San Diego, where nothing is street-level
                  all(0 <= k < len(t["reasons"]) for k in why), f"{path.name}: square {r},{c}")
        count += len(t["cells"])
    return count


def main():
    meta, areas, streets, drains, results = map(
        load, ("meta.json", "areas.json", "streets.json", "drains.json", "results.json"))

    need(meta["status"] in {"demo", "model"}, "meta.status")
    need(meta.keys() >= {"generated", "city", "center", "caveats"}, "meta is missing a field")
    storm_ids = {s["id"] for s in meta["storms"]}
    need(storm_ids and all(s["label"] and s["rain_mm_24h"] >= 0 for s in meta["storms"]), "meta.storms")

    severity_ids = {s["id"] for s in meta["severity_levels"]}
    need(severity_ids and all(s["label"] and s["description"] for s in meta["severity_levels"]), "meta.severity_levels")

    for name, items in (("areas", areas), ("streets", streets), ("drains", drains)):
        need(items, f"{name} is empty")
        need(len({i["id"] for i in items}) == len(items), f"{name}: duplicate ids")
        for item in items:
            check_item(item, storm_ids, severity_ids)

    for a in areas:
        west, south, east, north = a["bbox"]
        need(west < east and south < north, f"{a['id']}: bbox order")
        need(in_san_diego(south, west) and in_san_diego(north, east), f"{a['id']}: outside San Diego")

    area_ids = {a["id"] for a in areas}
    need(len(streets) <= 3000, "more than 3,000 streets")
    for s in streets:
        need(s["area_id"] in area_ids, f"{s['id']}: unknown area_id")
        need(len(s["line"]) >= 2 and all(in_san_diego(*p) for p in s["line"]), f"{s['id']}: line")

    need(len(drains) <= 2000, "more than 2,000 drains")
    for d in drains:
        need(d["area_id"] in area_ids, f"{d['id']}: unknown area_id")
        need(in_san_diego(d["lat"], d["lon"]), f"{d['id']}: outside San Diego")

    for k in map(load, ("lookup.json", "lookup-county.json")):
        check_lookup(k, meta, area_ids, storm_ids, severity_ids)

    for row in results:
        need(RESULT <= row.keys(), f"results row is missing {RESULT - row.keys()}")

    print(f"site-data ok: {meta['status']}, {len(areas)} areas, {len(streets)} streets, {len(drains)} drains, {len(results)} results, {check_tiles():,} US squares")


if __name__ == "__main__":
    main()
