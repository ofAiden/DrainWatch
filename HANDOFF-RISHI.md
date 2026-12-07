# Handoff for Rishi

December 7, 2026. The demo is due December 21.

The site now runs on real San Diego ratings, and the model passed its final test. But **some wording on the site is now false or misleading, so don't share it until tasks 1 to 4 are done.** They are all text changes.

Start with `git pull --rebase origin main`. Edit only `web/` and `vision/`; [HANDOFF.md](HANDOFF.md) has the other rules and the data format. If you use a coding assistant, have it read both files first.

## Your tasks, in order

### 1. Correct the How it works page

`web/how.html` says the model never learns from resident reports. It does. Replace the data sources list with:

```html
<ul>
 <li>Get It Done reports of flooded streets and blocked drains. The model learns from the flood reports, so it predicts where flooding is likely to be <strong>reported</strong>.</li>
 <li>Radar-measured rain, from the Iowa Environmental Mesonet</li>
 <li>Ground elevation, paving and tree cover</li>
 <li>City storm drains and storm pipes</li>
 <li>FEMA flood zones</li>
</ul>
```

In the first paragraph, change "how deep the water could get, and why" to "and why". Above the accuracy table, add:

```html
<p>We tested DrainWatch on rainy seasons held back from its design, in parts of the city it had not trained on. Comparing a block that had a flood report with one that didn't, among blocks that report problems about equally often, it ranked the flooded block higher 80% of the time. Counting past flood reports nearby got 76%, and guessing gets 50%.</p>
```

### 2. Say what the drain ranking means

We compared the ranking with City cleaning records. **It can't tell which drains are clogged.** It shows which drains are in places likely to flood, which is still a reasonable place to start inspecting.

- `web/crews.html`: under the heading, add `<p>These drains are in the places most likely to flood. The ranking can't tell you which drains are clogged.</p>`
- Change "inspection priority" and "priority" to "flood risk" wherever people can see it: `crews.html`, `crews.js`, `drain.js`, `route.html`, and the CSV header in `route.js`. Keep the JSON field name `priority`.

### 3. Label depth as simulated

- `web/home.js`: change "How deep it could get:" to "Simulated depth:".
- `web/drain.js`: change "Possible flooding:" to "Simulated depth:". The next part joins two sentences with a comma and adds an extra period, so use `${sev.label}. ${sev.description} Score ${r.score} of 100`.

### 4. Rename the confidence label

It counts past reports. It doesn't measure accuracy. In `conf` in `web/app.js`, show "Past reports: many", "some" or "few" for `high`, `medium` and `low`.

### 5. Fix the area menus

The crews and route menus list about 2,400 areas. List neighborhoods instead: a drain's neighborhood is `areaById[drain.area_id].neighborhood`. Change `fillAreas` and `rankDrains` in `ranking.js`, and the code in `crews.js` and `route.js` that reads `area` from the URL.

### 6. Let people pick their block

Search shows the first match, so anyone on a long street may see a block that isn't theirs. When several streets match, list them and let the person choose.

### 7. Fix phone layout

Route and How it works are wider than a phone screen. Put each table inside `<div style="overflow-x:auto">`.

**You're done when** every page loads without errors at 390 and 1280 pixels wide, nothing runs off the screen, and these searches find nothing in `web/`: "never as the answer", "Open-Meteo", "FloodNet", "How deep it could get", "nspection priority".

## What we can and can't say

This applies to the site, the PDF and the video.

| Say | Don't say |
|---|---|
| It predicts where flooding is likely to be reported | It predicts floods, or it warns people |
| It ranked the flooded block higher 80% of the time, against 76% for counting past reports nearby | It is 80% accurate |
| It ranks drains by flood risk where they are | It finds clogged drains |
| Depth is simulated | It predicts how deep the water will get |
| The photo model was tested on culvert photos | The photo model works on San Diego drains |

## What we found

### The main test

Reports since July 2025, in parts of the city the model had not trained on. The last column says whether the lead is larger than chance.

| Storm | DrainWatch | Counting past reports nearby | Clearly better? |
|---|---|---|---|
| **All** | **80%** | **76%** | **Yes** |
| Light | 73% | 70% | No |
| Moderate | 84% | 81% | Yes |
| Heavy | 82% | 76% | Yes |

### Checks against records the model never learned from

| Check | DrainWatch | Compared with | Meaning |
|---|---|---|---|
| Roads the City lists as flooding in rain | 0.90 | 0.89, counting past reports nearby | Very good, but no better than simple counting |
| Neighborhoods where homes flooded in January 2024 | 0.66 | 0.67, FEMA flood zones | Fair, about the same as FEMA's map |
| Deeper water in homes, January 2024 (correlation) | 0.70 | 0.70, counting past reports nearby; 0.39, our depth simulation | In this one storm, our ratings tracked depth better than our simulation did |
| Drains that needed cleaning, July 2022 to June 2023 | 0.52 | 0.56, whether it was cleaned the year before | Close to guessing |

For all but the correlation, 0.5 is guessing and 1 is perfect. For the correlation, 0 is no link. The road list has no dates. The FEMA checks cover one storm and only people who applied for aid.

### What helped the model, and what didn't

- **Helped:** training on every rainy season since 2019, and counting flood reports on nearby blocks.
- **Didn't help:** tracing the storm pipe network, and changing model settings.
- **Model designs:** on the 2022 to 2024 seasons, XGBoost scored 0.73, about the same as logistic regression. A transformer scored 0.68 and a terrain-image neural net 0.67. There are too few floods for large neural nets.
- **Not settled:** 37% of areas changed heavy-storm risk level in the last retraining, so don't present one block's rating as certain.

### Your photo model

Leave `debris_score` empty for San Diego. Trained on one photo set and tested on the other, it scored 0.53 one way and 0.74 the other, and neither set shows curb inlets.

## Public measurements we found

| Source | What it has | Status |
|---|---|---|
| [FEMA aid applications](https://www.fema.gov/openfema-data-page/individuals-and-households-program-valid-registrations-v2), January 2024 | Inches of water in homes, by census block group. 1,354 homes in our area had water recorded. | Used as a check |
| [City drain inspections](https://webmaps.sandiego.gov/arcgis/rest/services/Hosted/Storm_Drain_Structure_FY23/FeatureServer) | 55,469 inspections, July 2021 to June 2023: which drains were cleaned and, for some, how much debris came out | Used as a check |
| [City list of flooding roads](https://webmaps.sandiego.gov/arcgis/rest/services/Hosted/sdclimate_historical_road_flooding/FeatureServer) | 56 road segments that flood in rain and 8 that flood at high tide | Used as a check |
| FEMA flood insurance claims (`NfipClaims` version 3) | 213 San Diego County claims from 2024, some with depths | Not used yet |
| [National Weather Service storm reports](https://mesonet.agron.iastate.edu/lsr/) | 247 flood reports in and near the city since 2018, some with depths | Not used yet |
| [County stream and rain gauges](https://sandiego.onerain.com/) | Water levels in creeks and rivers, not streets | Not used |
| Street flood-depth sensors | | None found |

To reproduce the numbers: `ml/download.py` gets the data, `ml/sandiego.py` runs the main test, `ml/validate.py` runs the checks, and `ml/compare.py` compares designs.

## What the model side does next

1. Replace the depth simulation with something checked against FEMA's depths.
2. Ask the City for newer cleaning records and flood-response records.

Both would arrive through `site-data/`, so the site should need no changes.
