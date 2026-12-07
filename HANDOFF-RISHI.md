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

We compared the ranking with City cleaning records. **It can't tell which drains are clogged.** It shows which drains are in places likely to flood, which is still a reasonable place to start inspecting. A drain's own cleaning history does better, so drains now carry `facts.times_cleaned`: in how many of the City's last two inspection years (July 2021 to June 2023) crews had to clean it out, 0, 1 or 2. Drains cleaned before also get that as their first reason.

- `web/crews.html`: under the heading, add `<p>These drains are in the places most likely to flood. The ranking can't tell you which drains are clogged.</p>`
- Change "inspection priority" and "priority" to "flood risk" wherever people can see it: `crews.html`, `crews.js`, `drain.js`, `route.html`, and the CSV header in `route.js`. Keep the JSON field name `priority`.
- In `web/drain.js`, show `facts.times_cleaned` as "Cleaned out by City crews: N of 2 years (2021-23)". `facts` rows are hidden when null, and this one is 0, not null, for drains never cleaned.
- On the crews page, add a second order, "Cleaned before first": sort by `facts.times_cleaned`, then by score. In our check it found drains that needed cleaning better than flood risk alone (0.57 against 0.52).

### 3. Label depth as a heavy-storm estimate

Severity no longer comes from our simulation. It is learned from the depths FEMA recorded in homes after the January 2024 flood, for census neighborhoods, and only for heavy storms. Read the labels and descriptions from `meta.severity_levels` as before.

- `web/home.js` and `web/drain.js`: change "Simulated depth:" to "Deep water in a heavy storm:".

### 4. Rename the confidence label

It counts past reports. It doesn't measure accuracy. In `conf` in `web/app.js`, show "Past reports: many", "some" or "few" for `high`, `medium` and `low`.

### 5. Fix the area menus

The crews and route menus list about 2,400 areas. List neighborhoods instead: a drain's neighborhood is `areaById[drain.area_id].neighborhood`. Change `fillAreas` and `rankDrains` in `ranking.js`, and the code in `crews.js` and `route.js` that reads `area` from the URL.

### 6. Let people pick their block

Search shows the first match, so anyone on a long street may see a block that isn't theirs. When several streets match, list them and let the person choose.

### 7. Fix phone layout

Route and How it works are wider than a phone screen. Put each table inside `<div style="overflow-x:auto">`.

### 8. Use today's weather

The "Right now" button already gets rain from Open-Meteo. Keep it and add the three parts below. Both services answer browser requests from any site and need no key; I checked both on December 7. If a request fails, show nothing extra: the site must still work.

**a. Show official flood alerts.** In `chrome()` in `web/app.js`, after the notice, fetch `https://api.weather.gov/alerts/active?point=32.76,-117.13`. Keep the features whose `properties.event` contains "Flood", such as Flood Watch, Flood Warning, Flash Flood Warning and Flood Advisory. For each, show a red note that starts with the Weather Service's name, because the warning is theirs, not ours: `National Weather Service: ${event}. ${headline}`, linked to `https://www.weather.gov/sgx/`. In "Right now", make the same request with the person's own `point=lat,lon`, rounded to 2 decimals, and put any flood alert above the answer.

**b. Choose the storm from the forecast.** When the map page loads, fetch `https://api.open-meteo.com/v1/forecast?latitude=32.76&longitude=-117.13&hourly=precipitation&forecast_hours=24&timezone=auto` and add up `hourly.precipitation`. If `stormFor(mm)` returns a storm, select it and show above the map: "Forecast for San Diego: X mm of rain in the next 24 hours, closest to a moderate storm. The map shows that storm." If it returns `null`, keep the saved or default storm and show nothing. If the person then chooses a storm, their choice stays for the rest of the visit.

**c. Fix three things in "Right now".**
- Change the heading "Low flood risk right now" to "No storm near you right now". Our ratings say where flooding gets reported in a storm. They don't measure risk on a dry day.
- The comment above `stormFor` says "at or below", but the code picks the nearest storm. Fix the comment.
- Where the rain amount is shown, add `Rain data: <a href="https://open-meteo.com/">Open-Meteo.com</a>`. Open-Meteo's free service asks for this credit.

In `web/index.html`, add to the privacy line: "When the page opens, it asks Open-Meteo and the National Weather Service for San Diego's forecast and alerts. This doesn't send your location."

**To test:** flood alerts are rare, so change the alerts URL for a moment to `https://api.weather.gov/alerts/active?event=Flood%20Warning`, which covers the whole country, then change it back. In the browser's developer tools, block `api.weather.gov` and `api.open-meteo.com` and check that every page still loads.

**You're done when** every page loads without errors at 390 and 1280 pixels wide, nothing runs off the screen, and these searches find nothing in `web/`: "never as the answer", "FloodNet", "How deep it could get", "Simulated depth", "nspection priority".

## What we can and can't say

This applies to the site, the PDF and the video.

| Say | Don't say |
|---|---|
| It predicts where flooding is likely to be reported | It predicts floods, or it warns people |
| It ranked the flooded block higher 80% of the time, against 76% for counting past reports nearby | It is 80% accurate |
| The National Weather Service has issued a Flood Warning | DrainWatch warns of flooding |
| 20 mm of rain is forecast, close to our moderate storm | Your street will flood today |
| It ranks drains by flood risk where they are | It finds clogged drains |
| Severity is an estimate for the neighborhood, learned from one storm | It predicts how deep the water will get on your street |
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
| Places the National Weather Service logged flooding, 2021 to 2026 | 0.67 | 0.65, counting past reports nearby | Fair; NWS places are only given to about 1 km |
| Neighborhoods where homes flooded in January 2024 | 0.66 | 0.67, FEMA flood zones | Fair, about the same as FEMA's map |
| Deeper water in homes, January 2024 (correlation) | 0.70 | 0.70, counting past reports nearby; 0.39, our old depth simulation | In this one storm, our ratings tracked depth better than our simulation did |
| Severity: neighborhoods where 3 or more homes got 4 inches or more | 0.72 | 0.73, FEMA flood zones; 0.65, our old simulation | About as good as FEMA's map |
| Severity: neighborhoods where 3 or more homes got a foot or more | 0.79 | 0.77, FEMA flood zones; 0.70, our old simulation | About as good as FEMA's map |
| Drains that needed cleaning, July 2022 to June 2023 | 0.52 | 0.56, cleaned the year before; 0.57, cleaned before and then flood risk | Our ranking alone is close to guessing |

For all but the correlation, 0.5 is guessing and 1 is perfect. For the correlation, 0 is no link. The road list has no dates. The FEMA checks cover one storm and only people who applied for aid. The severity model learned from some neighborhoods in that storm and was tested on others, so it has never been tested on a different storm.

Severe or moderate now covers 35 of 2,439 areas, mostly Southeastern San Diego, Encanto, Barrio Logan, Mission Valley, Mission Beach and Otay Mesa-Nestor. These are places where homes flooded in January 2024.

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
| [FEMA aid applications](https://www.fema.gov/openfema-data-page/individuals-and-households-program-valid-registrations-v2), January 2024 | Inches of water in homes, by census block group. 1,354 homes in our area had water recorded. | Used to learn severity, and as a check |
| [City drain inspections](https://webmaps.sandiego.gov/arcgis/rest/services/Hosted/Storm_Drain_Structure_FY23/FeatureServer) | 55,469 inspections, July 2021 to June 2023: which drains were cleaned and, for some, how much debris came out | Shown on drains, and used as a check |
| [City list of flooding roads](https://webmaps.sandiego.gov/arcgis/rest/services/Hosted/sdclimate_historical_road_flooding/FeatureServer) | 56 road segments that flood in rain and 8 that flood at high tide | Used as a check |
| FEMA flood insurance claims (`NfipClaims` version 3) | 213 San Diego County claims from 2024, some with depths | Not used yet |
| [National Weather Service storm reports](https://mesonet.agron.iastate.edu/lsr/) | 388 flood reports in San Diego County since 2018, 233 in and near the city | Used as a check |
| [County stream and rain gauges](https://sandiego.onerain.com/) | Water levels in creeks and rivers, not streets | Not used |
| Street flood-depth sensors | | None found |

To reproduce the numbers: `ml/download.py` gets the data, `ml/sandiego.py` runs the main test, `ml/validate.py` runs the checks, and `ml/compare.py` compares designs.

## What the model side does next

1. Test severity on a second storm, using FEMA flood insurance claims.
2. Ask the City for newer cleaning records and flood-response records.

Both would arrive through `site-data/`, so the site should need no changes.
