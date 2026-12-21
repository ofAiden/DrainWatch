# Floodless: two-track handoff

Website tasks and the latest findings are in [HANDOFF-RISHI.md](HANDOFF-RISHI.md).

Two sessions build Floodless at the same time. Track A builds the model and Track B builds the website. They share only the JSON files in `site-data/`, whose format is fixed below.

## The project

Floodless shows which San Diego areas and streets are likely to flood in a storm, how badly, and why. It has two audiences, in this order:

1. **Residents**: "Is my street at risk, how bad could it get, and why?"
2. **City crews**: "Which drains should we inspect first before it rains?"

It shows estimated risk for planning. It does not issue live flood warnings, and we never claim it prevents floods. Point people to the National Weather Service for warnings.

It is an entry for the 2027 Presidential SI Challenge. The working demo is due **December 21, 2026**; the submission closes December 23 at 2:00 pm Pacific.

## Who owns what

| | Track A: model | Track B: website |
|---|---|---|
| Folder on this Mac | `/Users/aidenlee/DrainWatch` | `/Users/aidenlee/DrainWatch-web` (its own clone) |
| Writes only to | `ml/`, `site-data/`, `contract/`, and root files (`README.md`, `HANDOFF.md`, `.gitignore`) | `web/`, `vision/` |
| Reads | anything | anything |
| Hardware | CPU | GPU (PyTorch `mps`) |
| First job | Flood-risk model | Website |
| Second job | Held-out neighborhood tests, results | Drain-photo debris model |

Rules for both tracks:

1. Never edit a file the other track owns. If you need a change there, ask the user to relay it.
2. Push small commits straight to `main`: `git pull --rebase origin main && git push origin main`. A rebase conflict means someone broke rule 1, so stop and tell the user. Never force-push.
3. Keep Python packages in your own clone: `python3 -m venv --system-site-packages .venv`. scikit-learn, pandas and PyTorch are already installed system-wide. Track A's clone also needs `zstandard`, to read NOAA's rain files.
4. Keep raw downloads in `ml/raw/` or `vision/raw/`. Both are gitignored.
5. Commit messages follow Conventional Commits 1.0.0, with no attribution trailers. Use the scope `ml`, `data`, `web` or `vision`.

## The shared format: `site-data/`

Track A writes these files and Track B reads them. They now hold real model output. `python3 contract/check.py` checks the format and must pass before Track A pushes new data.

**`meta.json`**: one object.

| Field | Meaning |
|---|---|
| `status` | `"demo"` or `"model"`. While it is `"demo"`, the site must show a visible demo-data label. |
| `generated` | Date, `YYYY-MM-DD` |
| `city`, `center` | City name and `[lat, lon]` for the opening map view |
| `severity_levels` | List of `{id, label, description}` from least to most severe, with depths in plain words. Read this list; do not hard-code it. |
| `storms` | List of `{id, label, rain_mm_24h}`, the choices in the storm selector. Read this list; do not hard-code it. |
| `caveats` | List of sentences to show on the How it works page |

**`areas.json`** (map squares: 500 m in the City, mostly 1 km in the rest of the county), **`streets.json`** (at most 3,000 street segments) and **`drains.json`** (at most 2,000 drains): lists of objects. `streets.json` holds only the streets most at risk, so a street that is missing from it is not proven safe. Look it up in `lookup.json`, or show the risk of the area it is in.

| Field | Areas | Streets | Drains | Meaning |
|---|---|---|---|---|
| `id` | yes | yes | yes | Unique string |
| `name` | yes | yes | yes | Text to display |
| `neighborhood` | yes | yes | | Neighborhood name. Use it for menus: there are about 9,000 areas. A drain's neighborhood is its area's. |
| `bbox` | yes | | | `[west, south, east, north]` |
| `area_id` | | yes | yes | The area it belongs to |
| `line` | | yes | | Path as `[[lat, lon], ...]` |
| `lat`, `lon` | | | yes | Position |
| `confidence` | yes | yes | yes | `"high"`, `"medium"` or `"low"` |
| `by_storm` | yes | yes | yes | One entry per storm id: `{score, priority, severity, reasons}` |
| `facts` | yes | yes | yes | `{reports_12mo, reports_total, tree_count, elevation_m, debris_score, photo_url}`. Any value may be `null`; hide the row when it is. |
| `facts.times_cleaned` | | | yes | 0, 1 or 2: in how many of the City's inspection years July 2021 to June 2023 crews cleaned the drain out |

In `by_storm`, `score` is 0 to 100 and is a ranking, **not a probability of flooding**. `priority` is `"high"`, `"medium"` or `"low"` (and `"none"` for some places in `us/`, below); call it "flood risk" everywhere. For drains it means flood risk at that spot, not how likely the drain is to be clogged. `severity` is an id from `meta.severity_levels`. `reasons` holds one to three plain sentences (up to six for squares in `us/`, which add the share of homes built before 1960 (part of the rating since Dec 20) and context such as flash flood warnings, news-reported floods, FEMA flood zones, paved share, combined sewer overflow outfalls and, in the territories, buildings, wave flooding and FEMA aid records).

**`lookup.json`** (the City) and **`lookup-county.json`** (the rest of San Diego County): a rating for every named street, about 98,000 blocks in all, for search. Outside the City, streets have no cross streets in their names. To keep it small, repeated text is stored once and referred to by its position in a list.

| Field | Meaning |
|---|---|
| `storms`, `confidences`, `severities`, `neighborhoods`, `reasons` | Lists of the values the other fields point into |
| `levels` | The lowest score for `high` and for `medium` priority |
| `blocks` | `[area_id, confidence, severity, scores, reasons]`. `scores` and `reasons` have one entry per storm. `severity` is for a heavy storm; for other storms it is `minor`. |
| `streets` | `[name, neighborhood, lat, lon, block, low, high]`. `low` and `high` are the house numbers, both 0 if unknown. |

**`us/<lat>_<lon>.json`**: the rest of the United States, one file for each 1-degree square of the map, named by the whole degrees of its south-west corner (`40_-74.json` covers 40 to 41° N and 74 to 73° W). Each is a list of 1 km squares where people live. These ratings are for the neighborhood, are weak in tests, and must be shown with `warning`.

| Field | Meaning |
|---|---|
| `cell` | Size of a square in degrees (0.01) |
| `storms` | Storm ids, in the order of `scores` |
| `warning` | Text to show, prominently, with every rating from this file |
| `places`, `reasons` | Lists of the values the cells point into |
| `cells` | `[row, column, place, number, scores, levels, reasons]`. The square runs from `row × cell` to `(row + 1) × cell` degrees north, and likewise east for `column`. Its name is the place and the number, such as "Kings County, NY 146". `levels` is one letter per storm: `h` high, `m` medium, `n` none, shown as "Not enough history to rate". Severity is always `unknown`. |

A spot with no file, or no square within 5 km, has no rating.

**`us-map/<storm>/<z>/<x>/<y>.png`**: the same squares drawn as standard web map tiles for zoom 3 to 8, so the whole country shows its colors without loading `us/`. Made from `us/` by `ml/overview.py` after `national.py export`. A pixel larger than a square takes the highest level in it. Tiles with no squares are missing (404).

**`results.json`**: accuracy rows, `{test, model, metric, value, ci_low, ci_high, n}`. The confidence limits may be `null`. The list is empty until the model has been tested.

Changes to this format may only add fields.

## Track A: model

1. **Data** (`ml/`): download scripts for drains, reports, rainfall, terrain and trees.
2. **Model**: predict flood risk and severity (depth) by area and street from rainfall, terrain, trees, drains and report history. Rank drains within areas.
3. **Tests**: hold out whole neighborhoods. Compare with a rule based on past complaints, and report it plainly if the model does not win.
4. **Export**: write `site-data/` with `status: "model"`.

San Diego's model learns from Get It Done flood reports, with a correction for how much people in each block report anything at all. The site must therefore say it predicts *reported* flooding. New York's measured floods (FloodNet) test how much rain and local data help, but New York put its sensors only in suspected low spots, so they can't teach which streets flood.

Checked on December 6:

| Source | Finding |
|---|---|
| NYC FloodNet flood events, `aq7i-eu5q` on `data.cityofnewyork.us` | Listed, updated December 1, 2026. Includes `max_depth_inches`, start and end times. Sensor locations are in `kb2e-tjy3`. Rows not downloaded yet. |
| NYC catch basins `2w2g-fk3i`, trees `hn5i-inap`, 311 reports `erm2-nwe9` | The first two are listed. The one 311 query tried returned a 503. |
| San Diego drains, `webmaps.sandiego.gov/arcgis/rest/services/StormWater/SWD_Public/MapServer/2` | Listed without a login. Not queried yet. |
| San Diego Get It Done, `seshat.datasd.org/get_it_done_reports/` | 2023 and 2024 downloaded. Useful types: Street Flooded (3,072 rows), Stormwater / DRAIN INLET (4,033), ROW Maintenance / FLOODED (832). About 95% of rows whose type mentions storm, drain or flood have coordinates. January 22, 2024 is the peak day. |
| Rainfall, `archive-api.open-meteo.com` | Works without a key |

## Track B: website, then photo model

### Website (`web/`)

A static site: plain HTML, CSS and JavaScript with MapLibre GL (basemap from OpenFreeMap; fonts Open Sans and Lato), no build step and no sign-in. Fetch data from `../site-data/`. To run it, start `python3 -m http.server 8000` in the repo root and open `http://localhost:8000/web/`.

| Page | What it needs |
|---|---|
| Flood risk map (home, for residents) | Map of areas and streets by risk, a storm selector, and a way to find your own street: search by street or area name, or "use my location". The answer leads with risk, how deep it could get, and why, in everyday words |
| For city crews | Map of drains by inspection priority, a ranked list beside it, an area selector, and a "Top 20 to inspect" button |
| Drain detail | Photo if there is one, the facts, and the reasons for its rank |
| Route export | Printable and downloadable (CSV) list in a sensible driving order |
| How it works | Data sources, what the model can and can't tell you, and the accuracy table from `site-data/results.json` plus `vision/results.json` if it exists |
| About | The problem and the competition. Leave team names and contact details as placeholders. |

It is done when:

- a resident finds the risk and severity for their own street in two steps or fewer, and a crew member reaches a ranked drain list in two clicks or fewer;
- a resident's location or search text never leaves their device;
- every rank shows its reasons in plain words and a confidence label;
- risk, severity and priority are shown with text or an icon as well as color;
- it works at phone width and by keyboard, and loads quickly on a slow connection;
- every page says Floodless shows estimated risk, does not issue flood warnings, and links to weather.gov;
- the demo-data label shows while `meta.status` is `"demo"`;
- empty `results.json` and `null` facts do not break a page;
- text from the JSON files is inserted as text, not as HTML.

### Photo model (`vision/`), after the website works

Train a small pretrained image classifier to tell blocked from clear drain openings, using public culvert and litter photos (ICOB, the Zenodo culvert sets, TACO). **Nobody has checked yet that these can be downloaded**, so check first and tell the user if they can't.

Report accuracy on held-out images in `vision/results.json`, using the same row format as `site-data/results.json`. Keep culvert and curb-inlet results separate, and do not claim that culvert photos represent San Diego curb inlets.

## When the tracks meet

1. **Now**: the format and demo data are on `main`, so both tracks can start.
2. **Model ready**: Track A pushes real `site-data/`. Track B pulls and checks every page.
3. **Both done**: Track B turns on GitHub Pages if the user agrees. Both check the live demo together.
