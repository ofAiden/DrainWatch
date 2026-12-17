"""Rate San Diego with the trained model and write site-data/ for the website.

Run: .venv/bin/python ml/export.py && python3 contract/check.py
"""
import json
import re

import numpy as np
import pandas as pd
from shapely import STRtree, from_geojson, points

import county
import depth
from download import BLOCK, HOUSE_NUMBERS, RAW
from sandiego import GROUPS, MODEL_FEATURES, STORM_MM, add_history, blocks_of, count, fit, levels, load, predict, season_rows

SITE = RAW.parent.parent / "site-data"
AREA = 4  # blocks across, so an area is about 500 m
WIDE = 8  # outside the City
COUNTY_REASON = "This is for the neighborhood, from past floods: we have no City flood reports for this street"
MAX_STREETS, MAX_DRAINS = 3000, 2000
HIGH, MEDIUM = 90, 70  # of 100, across every block in every storm size
LABELS = {"light": "Light rain", "moderate": "Moderate storm", "heavy": "Heavy storm"}
SEVERITY = [
    {"id": "minor", "label": "Deep water unlikely", "description": "In places like this, few homes got 4 inches of water or more in the January 2024 flood. Streets can still flood. Don't treat this as safe."},
    {"id": "moderate", "label": "Moderate", "description": "In a heavy storm, at least 1 in 100 homes here could get 4 inches of water or more. Learned from depths FEMA recorded in homes after the January 2024 flood."},
    {"id": "severe", "label": "Severe", "description": "In a heavy storm, at least 1 in 100 homes here could get a foot of water or more. Learned from depths FEMA recorded in homes after the January 2024 flood."},
    {"id": "unknown", "label": "Not estimated here", "description": "Outside San Diego County we have no water depths from past floods to learn from. Streets can still flood."},
]
CLEANED = {1: "City crews had to clean debris out of this drain in 2021-23", 2: "City crews had to clean debris out of this drain in both 2021-22 and 2022-23"}
CONFIDENCE = ["low", "medium", "high"]
CAVEATS = [
    "Ratings predict where flooding is likely to be reported, not measured flooding. We correct for blocks that report more of everything, but not perfectly.",
    "The model is often wrong about a single block. A low rating does not mean a street is safe.",
    "Severity is learned from one storm, January 2024, using water depths FEMA recorded in homes, and is given for census neighborhoods (block groups), not single streets. Where FEMA measured deep water we use that; elsewhere we estimate it from our rating and FEMA flood zones. Tested on other neighborhoods, the estimates did no better than FEMA flood zones alone, and they have not been tested on a second storm. It is for heavy storms only; for lighter storms we show deep water as unlikely. We found no public measurements of street flood depth.",
    "Confidence reflects how many past reports a place has, not how often its rating has proved right.",
    "Drain rankings show where flooding is likely, not which drains are clogged. Against the City's 2022-23 cleaning records, they did little better than guessing; a drain's own cleaning history did better. The drains listed are all on the City's most flood-prone blocks, so their high, medium and low compare them with each other, not with the whole city. Among drains on equally risky blocks, those the City cleaned in more years come first. The City's published cleaning records end in June 2023.",
    "Outside the City of San Diego, and on some private and military roads inside it, ratings are for the neighborhood, not the street. They come from flood insurance claims, homes FEMA found flooded in January 2024, and floods the National Weather Service logged. A neighborhood with no records may still flood, and their high, medium and low assume these places flood about as often as the City does.",
    "Elsewhere in the United States, ratings are for the neighborhood, from flood insurance claims and floods the National Weather Service logged, and deep water is not estimated. Their high, medium and low assume these places flood about as often as the City of San Diego does, which places with wetter weather don't.",
    "Storm choices are rain in 24 hours, the same everywhere; real storms are uneven. Our heavy storm, 50 mm (2 inches), is about a 2 to 5 year storm, one with a 20 to 50% chance in any year, in the rain table of a local flood readiness guide that is still in draft. Light rain and the moderate storm are smaller and come more often. That table gives one set of numbers for the whole area: it says how much rain to expect, not which neighborhoods flood. Floodless rates the neighborhoods.",
    "Floodless is not a flood warning. Check weather.gov for warnings.",
]


def rate(now, model):
    """Expected reports per storm day for each block, and how much of that each group of inputs adds."""
    rates, added = {}, {}
    typical = now[MODEL_FEATURES[1:]].median()
    for storm, mm in STORM_MM.items():
        rows = now.assign(storm_mm=mm)
        rates[storm] = pd.Series(predict(model, rows, MODEL_FEATURES), now.index)
        added[storm] = pd.DataFrame({g: rates[storm] - predict(model, rows.assign(**typical[fs]), MODEL_FEATURES) for g, fs in GROUPS.items()}, now.index)
    return pd.DataFrame(rates), added


def scores(rates):
    """0 to 100: the share of all ratings, across places and storms, that this one is at or above."""
    ranks = rates.stack().rank(pct=True).unstack()[list(STORM_MM)]
    return (ranks * 100).round().astype(int)


def among_drains(rates, cleaned):
    """0 to 100 for each storm, like scores() but among the listed drains only. Ties go to drains cleaned in more years."""
    key = rates.rank(method="dense") * 3 + cleaned[:, None]  # cleaned is 0 to 2, so it only breaks ties
    return (key.rank(pct=True) * 100).round().astype(int)


def level(score):
    return "high" if score >= HIGH else "medium" if score >= MEDIUM else "low"


def plural(n, one, many):
    return f"{int(n)} {one if n == 1 else many}"


def reasons(place, rate_, added, storm):
    """Up to three reasons, for the input groups that raise this rating by at least 5%."""
    out = []
    for group in added.sort_values(ascending=False).index:
        if added[group] < 0.05 * rate_:
            break
        text = None
        if group == "history" and place.flood_reports:
            text = f"{plural(place.flood_reports, 'rainy-day flood report', 'rainy-day flood reports')} here in the past five years"
        elif group == "history" and place.flood_near_1 >= 0.2:  # about one report in five years, right next door
            text = "Rainy-day flooding has been reported on nearby blocks"
        elif group == "history" and place.drain_reports:
            text = f"{plural(place.drain_reports, 'drain problem', 'drain problems')} reported here in the past five years"
        elif group == "low_ground" and place.pond_in >= 4 and storm == "heavy":
            text = "Has a low spot where a heavy storm's water could collect"
        elif group == "low_ground" and place.rel_500m < -1:
            text = "Lower than the land around it"
        elif group == "flood_zone" and place.flood_zone > 0:
            text = "In a FEMA high-risk flood zone"
        elif group == "paving" and place.impervious >= 60:
            text = "Mostly paved, so rain runs off quickly"
        elif group == "pipes" and place.drains == 0:
            text = "No City storm drain is mapped here"
        elif group == "pipes":
            text = "Its storm pipes and drains resemble those in places with more flood reports"
        if text:
            out.append(text)
    return out[:3] or ["No strong warning signs in the records we checked"]


def confidence(place):
    if place.flood_reports >= 3:
        return "high"
    return "medium" if place.flood_reports or place.drain_reports >= 2 else "low"


def entry(place, score, rate_, added, deep, first_reason=None):
    by_storm = {}
    for storm in STORM_MM:
        priority = level(score[storm])
        why = reasons(place, rate_[storm], added[storm].loc[place.name], storm)
        by_storm[storm] = {"score": int(score[storm]), "priority": priority, "severity": deep if storm == "heavy" else "minor",
                           "reasons": [first_reason, *why][:3] if first_reason else why}
    facts = {"reports_12mo": int(place.reports_12mo), "reports_total": int(place.reports_total), "tree_count": None,
             "elevation_m": round(float(place.elevation_m)), "debris_score": None, "photo_url": None}
    return {"confidence": confidence(place), "by_storm": by_storm, "facts": facts}


def tidy(text):
    text = re.sub(r"\s+", " ", str(text)).strip().title()
    text = re.sub(r"\b0+(?=\d)", "", text)
    return re.sub(r"(\d)(St|Nd|Rd|Th)\b", lambda m: m[1] + m[2].lower(), text).replace("'S", "'s")


# the City's abbreviations, as people write them; the second set only as a name's last word
WORDS = {"Av": "Ave", "Bl": "Blvd", "Wy": "Way", "Py": "Pkwy", "Hy": "Hwy", "Cam": "Camino", "Avnda": "Avenida", "Cte": "Corte"}
LAST_WORDS = {"Tr": "Ter", "Cr": "Cir", "Pt": "Point", "Cv": "Cove", "Wk": "Walk", "Tl": "Trail", "Ra": "Ramp"}


def road(text):
    words = [WORDS.get(w, w) for w in tidy(text).split()]
    return " ".join(words[:-1] + [LAST_WORDS.get(w, w) for w in words[-1:]])


def house_numbers(d):
    """Lowest and highest house number on each street segment, 0 and 0 where none listed makes sense."""
    n = d.apply(pd.to_numeric, errors="coerce")
    n = n.where((n >= 1) & (n <= 99000))
    low, high = n.min(axis=1), n.max(axis=1)
    known = (high - low).between(0, 1000)
    return low.where(known, 0).astype(int), high.where(known, 0).astype(int)


def load_streets():
    d = pd.read_csv(RAW / "sd_streets.csv").fillna("")
    line = [max(getattr(g, "geoms", [g]), key=lambda part: part.length) for g in from_geojson(d.geometry.values)]
    low, high = house_numbers(d[HOUSE_NUMBERS])
    return pd.DataFrame({"id": "street-" + d.objectid.astype(str), "street": d.rd20full.map(road), "start": d.xstrt1.map(road), "to": d.xstrt2.map(road), "low": low, "high": high,
                         "neighborhood": d.cpname.map(tidy), "line": line, "mid": [g.interpolate(0.5, normalized=True) for g in line]})


def name(t):
    return f"{t.street} ({t.start} to {t.to})" if t.start and t.to else t.street


def times_cleaned(inlets):
    """Fiscal years (2022, 2023) in which City crews cleaned debris out of each drain, matched by place to within about 5 m."""
    d = pd.read_csv(RAW / "sd_inspections.csv")
    d = d[(d.structure_type == "Inlet") & (d.cleaned_status == "Cleaned")].dropna(subset=["lat", "lon"]).drop_duplicates(["fiscal_year", "iamfloc"])
    record, drain = STRtree(points(inlets.lon, inlets.lat)).query_nearest(points(d.lon, d.lat), max_distance=0.00005)
    years = pd.DataFrame({"year": d.fiscal_year.to_numpy()[record], "drain": drain}).drop_duplicates()
    return years.drain.value_counts().reindex(range(len(inlets)), fill_value=0).to_numpy()


def lookup(streets, blocks, area_id):
    """A rating for every named street in a small file: repeated text is stored once and referred to by position."""
    texts, numbers = {}, {}
    number = lambda text: texts.setdefault(text, len(texts))
    out_blocks = []
    for block in dict.fromkeys(streets.block):
        e, numbers[block] = blocks(block), len(numbers)
        out_blocks.append([area_id(block), CONFIDENCE.index(e["confidence"]), [s["id"] for s in SEVERITY].index(e["by_storm"]["heavy"]["severity"]),
                           [e["by_storm"][s]["score"] for s in STORM_MM], [[number(t) for t in e["by_storm"][s]["reasons"]] for s in STORM_MM]])
    hoods = sorted(set(streets.neighborhood))
    out_streets = [[name(t), hoods.index(t.neighborhood), round(t.mid.y, 5), round(t.mid.x, 5), numbers[t.block], t.low, t.high] for t in streets.itertuples()]
    return {"storms": list(STORM_MM), "levels": {"high": HIGH, "medium": MEDIUM}, "confidences": CONFIDENCE, "severities": [s["id"] for s in SEVERITY],
            "neighborhoods": hoods, "reasons": list(texts), "blocks": out_blocks, "streets": out_streets}


def rest_of_county(city_areas, city_score, learned):
    """Areas and searchable streets for every road the City's ratings don't cover."""
    roads = county.load_roads()
    b = county.load_blocks(roads)
    b = b[[(r // AREA, c // AREA) not in city_areas for r, c in b.index]]

    # give a block the score that the City's areas have at the same standing
    score = pd.DataFrame({s: np.quantile(city_score[s], b.rating).round().astype(int) for s in STORM_MM}, b.index)
    score.loc[b.flood_zone, "heavy"] = score.heavy.clip(lower=MEDIUM)  # never call a FEMA high-risk zone low in a heavy storm
    zoned = b.assign(flood_zone=b.flood_zone.astype(float), pond_in=0)
    b["deep"] = b.geoid.map(depth.severities(learned, depth.features(zoned), depth.block_groups(zoned))).fillna("minor")

    def item(place, score):
        why = []
        if place.records:
            why.append(f"{plural(place.records, 'flood insurance claim or FEMA flood record', 'flood insurance claims and FEMA flood records')} in this census neighborhood, the latest in {place.latest}")
        if place.logged:
            why.append(f"The National Weather Service logged flooding within 2 km {'once' if place.logged == 1 else f'{int(place.logged)} times'} since 2018")
        if place.flood_zone:
            why.insert(0, "In a FEMA high-risk flood zone")
        why = why or ["No floods on record nearby, which doesn't mean it's safe"]
        return {"confidence": "low", "by_storm": {s: {"score": int(score[s]), "priority": level(score[s]), "severity": place.deep if s == "heavy" else "minor",
                                                      "reasons": why[:2] + [COUNTY_REASON]} for s in STORM_MM},
                "facts": dict.fromkeys(("reports_12mo", "reports_total", "tree_count", "elevation_m", "debris_score", "photo_url"))}

    # 1 km squares, or 500 m beside the City's own squares so that none overlap
    beside = {(r * AREA // WIDE, c * AREA // WIDE) for r, c in city_areas}
    box = {}

    def area_id(block):
        size = AREA if (block[0] // WIDE, block[1] // WIDE) in beside else WIDE
        r, c = block[0] // size, block[1] // size
        key = f"area-{r}-{c}" if size == AREA else f"area-wide-{r}-{c}"
        box[key] = [round(x * size * BLOCK, 5) for x in (c, r, c + 1, r + 1)]
        return key

    most = lambda v: v.mode()[0]
    key = [area_id(block) for block in b.index]
    g = b.groupby(key)
    areas = g.agg(place=("place", most), deep=("deep", most), flood_zone=("flood_zone", most), records=("records", "max"), latest=("latest", lambda v: v.dropna().max() if v.notna().any() else None), logged=("logged", "max"))
    area_score = score.groupby(key).mean().round()
    number, out_areas = {}, []
    for k, place in areas.iterrows():
        hood = "Elsewhere in San Diego" if place.place == county.CITY else place.place
        number[hood] = number.get(hood, 0) + 1
        out_areas.append({"id": k, "name": f"{hood} {number[hood]}", "neighborhood": hood, "bbox": box[k], **item(place, area_score.loc[k])})

    roads["street"] = roads.rd30full.fillna("").map(road)
    roads["block"] = list(blocks_of([m.y for m in roads.mid], [m.x for m in roads.mid]))
    roads["low"], roads["high"] = house_numbers(roads[["abloaddr", "abhiaddr"]])
    d = roads[roads.block.isin(set(b.index)) & ~roads.street.str.match(r"(?:Private|Unnamed|Alley)\b|$")]
    d = d.groupby(["street", "place", "block"], as_index=False, sort=False).agg(mid=("mid", "first"), low=("low", lambda n: min([v for v in n if v], default=0)), high=("high", "max"))
    d = d.rename(columns={"place": "neighborhood"}).assign(start="", to="")
    return out_areas, lookup(d, lambda block: item(b.loc[block], score.loc[block]), area_id)


def main():
    inlets, places, reports, rain, end = load()
    model = fit(season_rows(places, reports, rain, end), MODEL_FEATURES)
    now = add_history(places, reports, end + pd.Timedelta(days=1))
    floods = reports[reports.flood]
    now["reports_total"] = count(now, floods)
    now["reports_12mo"] = count(now, floods[floods.date_requested >= end - pd.DateOffset(years=1)])
    rates, added = rate(now, model)
    score = scores(rates)

    streets = load_streets()
    streets["block"] = blocks_of([m.y for m in streets.mid], [m.x for m in streets.mid])
    area_key = lambda index: [(k // AREA).rename(None) for k in levels(index)]
    area_id = lambda block: f"area-{block[0] // AREA}-{block[1] // AREA}"

    # areas
    key = area_key(now.index)
    total = ["flood_reports", "drain_reports", "reports_total", "reports_12mo"]
    areas = now.groupby(key).mean(numeric_only=True)
    areas[total] = now[total].groupby(key).sum()
    areas["elevation_m"] = now.elevation_m.groupby(key).min()
    # severity is learned and tested on census block groups, so each block takes its block group's
    here = depth.features(now.assign(rating=rates["heavy"].rank(pct=True)))
    learned = pd.read_csv(depth.GROUPS, dtype={"geoid": str}).set_index("geoid")
    deep = pd.Series(depth.block_group_of(now.lat, now.lon), now.index).map(depth.severities(learned, here)).fillna("minor")
    area_deep = deep.groupby(key).agg(lambda s: s.mode()[0])
    area_rates = rates.groupby(key).mean()
    area_added = {s: a.groupby(key).mean() for s, a in added.items()}
    area_score = scores(area_rates)
    named = streets[(streets.street != "") & (streets.street != "Alley") & ~streets.neighborhood.isin(["", "Outside Boundary", "Reserve"])].reset_index(drop=True)
    tree = STRtree(named.line.values)
    neighborhood = pd.Series(named.neighborhood.values[tree.nearest(points(areas.lon, areas.lat))], areas.index)
    number = neighborhood.groupby(neighborhood).cumcount() + 1
    out_areas = []
    for k, place in areas.iterrows():
        s, w = k[0] * AREA * BLOCK, k[1] * AREA * BLOCK
        out_areas.append({"id": f"area-{k[0]}-{k[1]}", "name": f"{neighborhood[k]} {number[k]}", "neighborhood": neighborhood[k],
                          "bbox": [round(w, 5), round(s, 5), round(w + AREA * BLOCK, 5), round(s + AREA * BLOCK, 5)],
                          **entry(place, area_score.loc[k], area_rates.loc[k], area_added, area_deep[k])})

    more_areas, county_lookup = rest_of_county(set(neighborhood.index), area_score, learned)
    out_areas += more_areas

    # streets and drains, the riskiest blocks first
    overall = (rates / rates.mean()).mean(axis=1)
    streets = streets[streets.block.isin(now.index) & ~streets.street.isin(["", "Alley"])]
    out_lookup = lookup(streets, lambda b: entry(now.loc[b], score.loc[b], rates.loc[b], added, deep[b]), area_id)
    streets = streets.assign(order=overall.reindex(streets.block).values).nlargest(MAX_STREETS, "order")
    out_streets = [{"id": t.id, "name": name(t), "neighborhood": t.neighborhood,
                    "area_id": area_id(t.block), "line": [[round(y, 5), round(x, 5)] for x, y in t.line.simplify(0.00003).coords],
                    **entry(now.loc[t.block], score.loc[t.block], rates.loc[t.block], added, deep[t.block])}
                   for t in streets.itertuples()]
    inlets = inlets.assign(block=blocks_of(inlets.lat, inlets.lon), cleaned=times_cleaned(inlets))
    inlets = inlets.assign(order=overall.reindex(inlets.block).values).sort_values(["order", "cleaned", "pond_in"], ascending=False).head(MAX_DRAINS)
    inlets = inlets.assign(street=named.street.values[tree.nearest(points(inlets.lon, inlets.lat))])
    # the listed drains are all on the riskiest blocks, so the citywide score would call every one high
    drain_score = among_drains(rates.reindex(list(inlets.block)).reset_index(drop=True), inlets.cleaned.to_numpy())
    out_drains = [{"id": f"drain-{d.objectid}", "name": f"Drain {d.objectid} near {d.street}", "area_id": area_id(d.block),
                   "lat": round(d.lat, 6), "lon": round(d.lon, 6),
                   **entry(now.loc[d.block], drain_score.loc[i], rates.loc[d.block], added, deep[d.block],
                           CLEANED.get(d.cleaned))}
                  for i, d in enumerate(inlets.itertuples())]
    for item, d in zip(out_drains, inlets.itertuples()):
        item["facts"]["times_cleaned"] = int(d.cleaned)

    results = [r for r in json.loads((RAW / "sd_results.json").read_text())
               if r["test"].endswith("all storms") or r["model"] in ("Floodless", "Counting past flood reports nearby")]
    results += [r for r in json.loads((RAW / "sd_checks.json").read_text()) if r["model"] not in ("Reporting habits alone", "Floodless, ties broken by cleaning history")]
    results += json.loads((RAW / "county_checks.json").read_text())
    # elsewhere in the US: the main test from each flood but San Diego's, which county_checks.json covers
    results += [r for r in json.loads((RAW / "us_checks.json").read_text()) if "3 or more" in r["test"] and not r["test"].startswith("San Diego")]
    # cities rated from their 311 flood reports (cities.py), against national data alone in the same neighborhoods
    results += [r for r in json.loads((RAW / "city_checks.json").read_text())
                if "3 or more" in r["test"] and r["model"] in ("Floodless, national data only", "311 flood reports per home (0.5 km)")]
    meta = {"status": "model", "generated": f"{pd.Timestamp.today():%Y-%m-%d}", "city": "San Diego", "center": [32.76, -117.13],
            "storms": [{"id": s, "label": LABELS[s], "rain_mm_24h": mm} for s, mm in STORM_MM.items()],
            "severity_levels": SEVERITY, "caveats": CAVEATS}
    for file, value in (("meta", meta), ("areas", out_areas), ("streets", out_streets), ("drains", out_drains), ("results", results), ("lookup", out_lookup), ("lookup-county", county_lookup)):
        (SITE / f"{file}.json").write_text(json.dumps(value, separators=(",", ":"), allow_nan=False) + "\n")
    for k in (out_lookup, county_lookup):
        print("lookup", len(k["streets"]), "streets in", len(k["blocks"]), "blocks")
    for file, items in (("areas", out_areas), ("streets", out_streets), ("drains", out_drains)):
        print(file, len(items), {s: {k: int(v) for k, v in pd.Series([i["by_storm"][s]["priority"] for i in items]).value_counts().items()} for s in STORM_MM},
              "heavy severity", pd.Series([i["by_storm"]["heavy"]["severity"] for i in items]).value_counts().to_dict())


if __name__ == "__main__":
    s = among_drains(pd.DataFrame({"light": [1., 1, 2, 3], "moderate": [5., 5, 5, 9], "heavy": [1., 2, 3, 4]}), np.array([0, 2, 0, 0]))
    assert s.moderate.tolist() == [38, 75, 38, 100] and s.light.tolist() == [25, 50, 75, 100]  # cleaning breaks the tie, not the order
    main()
