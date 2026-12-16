# Handoff for Rishi

December 8, 2026. The demo is due December 21.

Your eight earlier tasks are on the site. One new task is left. Start with `git pull --rebase origin main`, and edit only `web/` and `vision/`; [HANDOFF.md](HANDOFF.md) has the other rules and the data format.

## Your task: let people find any street, use the site anywhere in the US, and meet WCAG

The map now covers all of San Diego County, with no changes needed from you. The rest of the United States is rated too, but the page can't show it until you apply the patch below. Also, search can only find the 3,000 City streets drawn on the map. We now rate about 98,000 street blocks: 30,081 in the City (`site-data/lookup.json`) and 67,757 in the rest of the county (`site-data/lookup-county.json`). I wrote and tested the page change as a patch. From the repo root, run:

```
git apply --3way contract/street-search.patch
```

It changes seven files:

- `web/home.js`: search covers every rated street and understands full addresses, such as "3950 Ocean View Boulevard, San Diego, CA". Tapping the map or using your location finds the nearest of all those streets. It also fixes short result lists ending with the word "null".
  Tapping a spot with no road shows the nearest area.
  Outside San Diego County, tapping or using your location loads that part of the US (see below) and shows a strong warning with the rating.
- `web/app.js`: exports `getJSON`, which the search needs, draws the map faster, and adds the "Not enough history to rate" level.
- `web/how.html`: updates the accuracy numbers, which are out of date, and explains the rest of the county and the US.
- `web/style.css`, `web/index.html`, `web/how.js`, `web/crews.js`, and parts of `app.js` and `home.js`: make the site meet WCAG 2.2 AA, the accessibility standard.
  - Gray small print and the blue buttons now have enough contrast. The chosen storm is a dark pill, and search boxes and menus have a visible edge.
  - Focus rings are no longer turned off or cut off. The phone panel's grabber is a 48 by 24 pixel target, and it says whether the panel is open.
  - On the map, the arrow keys move it, and Enter rates the spot in the middle, marked by a ring. Escape hides a map tooltip.
  - High areas are shaded darker than medium ones, and on the crews map low-risk drains are smaller, so color isn't the only cue.
  - The storm buttons are plain toggle buttons. The tables on How it works can be scrolled with the keyboard.

The two files are about 2.3 MB to download, so the page loads them only when someone first searches, taps the map or uses their location. If they fail to load, search falls back to the streets on the map.

The rest of the US is in `site-data/us/`, one file for each 1-degree square of the map (1,234 files, at most 418 KB, about 75 KB compressed). The page loads a file only when someone taps or locates there, or zooms in to city level. Search doesn't cover the rest of the US: there are no national street names in the data.

**You're done when** these searches work at 390 and 1280 pixels wide, with no errors in the console:

| Search | You should see |
|---|---|
| `1234 University Ave` | One block, Vermont St to Richmond St |
| `3950 Ocean View Boulevard, San Diego, CA 92113` | One block, S 39th St to S 40th St |
| `276 Fourth Ave, Chula Vista, CA` | Two blocks to choose from, and no "null" |
| `200 Civic Center Way, El Cajon` | One block, in El Cajon |
| `zzzz` | Nothing was found |

And these taps on the map, or locations (with the keyboard: Tab to the map, move it with the arrow keys, press Enter):

| Tap | You should see |
|---|---|
| Brooklyn, New York | Kings County, NY, with the "Use with care" warning in bold |
| Waverly, Tennessee | Humphreys County, TN |
| The middle of the Atlantic | No rating for this spot |
| Chula Vista | A Chula Vista street, with no warning |

For accessibility, I ran axe-core 4.13 (WCAG 2.2 A and AA) on every page at 320, 390 and 1280 pixels, with no violations. If you change the styles, keep text at 4.5:1 contrast or more and borders and focus rings at 3:1.

After it works, delete `contract/street-search.patch`; that one file is yours to remove. The About page also still needs the team names and contact details.

## What we can and can't say

This applies to the site, the PDF and the video.

| Say | Don't say |
|---|---|
| It predicts where flooding is likely to be reported | It predicts floods, or it warns people |
| It ranked the flooded block higher 78% of the time, against 74% for counting past reports nearby | It is 78% accurate |
| The National Weather Service has issued a Flood Warning | Floodless warns of flooding |
| 20 mm of rain is forecast, close to our moderate storm | Your street will flood today |
| Our heavy storm is about a 2 to 5 year storm in the draft readiness guide's rain table | Floodless uses the City's hydraulic model |
| The guide's rain table is the same for every neighborhood; Floodless rates neighborhoods | The guide's table is a hydraulic model (it is rain amounts, not water flow) |
| Outside the City, it rates neighborhoods by their past floods | It rates every street in the county |
| Elsewhere in the US it has ratings, tested on nine floods and weak in most of them | It works across the US |
| It ranks drains by flood risk where they are | It finds clogged drains |
| Severity is an estimate for the neighborhood, learned from one storm | It predicts how deep the water will get on your street |
| The photo model was tested on culvert photos | The photo model works on San Diego drains |

## What we found

### The main test

Reports since July 2025, in parts of the city the model had not trained on. The last column says whether the lead is larger than chance.

| Storm | Floodless | Counting past reports nearby | Clearly better? |
|---|---|---|---|
| **All** | **78%** | **74%** | **Yes** |
| Light | 72% | 70% | No |
| Moderate | 81% | 77% | Yes |
| Heavy | 83% | 77% | Yes |

These are lower than the last version's 80% and 76% because the test is harder: it now covers every street block, with 783 flooded cases instead of 290. On the cases both versions can be tested on, the new model scored 0.805 and the old one 0.794, a gain that could be chance. In heavy storms it scored 0.845 against 0.822, a gain that is probably real.

We fixed the new design before testing it, but this was our second look at these seasons, so the test is a little less strict than the first.

### Checks against records the model never learned from

| Check | Floodless | Compared with | Meaning |
|---|---|---|---|
| Roads the City lists as flooding in rain | 0.88 | 0.87, counting past reports nearby | Very good, but no better than simple counting |
| Places the National Weather Service logged flooding, July 2021 on | 0.74 | 0.69, counting past reports nearby | Good; NWS places are only given to about 1 km |
| Neighborhoods where homes flooded in January 2024 | 0.64 | 0.66, FEMA flood zones | Fair, about the same as FEMA's map |
| Deeper water in homes, January 2024 (correlation) | 0.66 | 0.65, counting past reports nearby; 0.40, our old depth simulation | About the same as simple counting |
| Severity: neighborhoods where 3 or more homes got 4 inches or more | 0.64 | 0.70, FEMA flood zones; 0.57, our old simulation | No better than FEMA's map |
| Severity: neighborhoods where 3 or more homes got a foot or more | 0.69 | 0.72, FEMA flood zones; 0.64, our old simulation | No better than FEMA's map |
| Drains that needed cleaning, July 2022 to June 2023 | 0.52 | 0.56, cleaned the year before; 0.57, cleaned before and then flood risk | Our ranking alone is close to guessing |

For all but the correlation, 0.5 is guessing and 1 is perfect. For the correlation, 0 is no link. The road list has no dates. The FEMA checks cover one storm and only people who applied for aid. We used the NWS and FEMA checks to choose the new rain data, so they are no longer fully independent.

**Two corrections to the last version:**

- The NWS result (0.67) was wrong. I matched floods to the wrong season, so the ratings already knew about some of them. The table has the right number.
- I said the severe and moderate areas were places where homes flooded in January 2024. That was true of only some of them.

In a heavy storm, 82 of the City's 2,718 areas are now severe or moderate, most of them in Southeastern San Diego, Mission Bay Park, Skyline-Paradise Hills and Encanto. Where FEMA measured deep water in January 2024, we use that. Elsewhere it is an estimate. In Mission Bay Park it comes from 6 homes in one census block group that covers the whole park.

### The rest of the county

City flood reports stop at the city limits, so the rest of the county is rated another way: by past floods nearby. We count flood insurance claims since 1998, homes FEMA found flooded in January 2024, and floods the National Weather Service logged since 2018. These are ratings for neighborhoods, not streets.

| Check outside the City, using only records from before July 2023 | Our rating | FEMA flood zones |
|---|---|---|
| Neighborhoods where 3 or more homes flooded in January 2024 | 0.82 | 0.46 |
| Neighborhoods near floods the Weather Service logged after that | 0.77 | 0.52 |

Two warnings. We chose this method after seeing how it did on these checks, so it will probably do somewhat worse on the next storm. And it is better at telling which towns flood than which parts of a town do.

We first tried the City model's knowledge of terrain outside the City. It was no better than guessing (0.51, where 0.5 is guessing), so we didn't use it.

Drains and the crews page still cover only the City, because the drain map we use covers only the City.

### The rest of the United States

Elsewhere in the US we use the same method with national data: flood insurance claims since 1998 and floods the Weather Service logged since 2018. Unlike in the county, FEMA flood-aid records are not part of the rating; we used them only to test. We tested it on nine floods, chosen before we ran anything, each rated only from records made before it:

| Flood | Our rating | Flood insurance claims alone | FEMA flood zones |
|---|---|---|---|
| Fort Lauderdale, 2023 | 0.82 | 0.64 | 0.56 |
| New Jersey, Ida, 2021 | 0.61 | 0.56 | not tested |
| Detroit area, 2021 | 0.58 | 0.50 | 0.34 |
| New York, Ida, 2021 | 0.58 | 0.52 | not tested |
| Vermont, 2023 | 0.56 | 0.66 | not tested |
| St. Louis area, 2022 | 0.53 | 0.54 | 0.49 |
| Eastern Kentucky, 2022 | 0.51 | 0.54 | not tested |
| Western North Carolina, Helene, 2024 | 0.48 | 0.58 | 0.46 |
| Waverly, Tennessee, 2021 | 0.45 | 0.55 | 0.70 |

The test is the same as in the county: neighborhoods where 3 or more homes flooded, against those where they didn't. FEMA's flood zone server failed for four of them. Run on San Diego, the same code scored 0.80, so the low scores come from the method, not the code.

It works where the same streets flood again and again, as in Fort Lauderdale. It fails for river and mountain floods, which hit places with little flood history. So outside San Diego County the site shows only high and medium, and everywhere else says "Not enough history to rate". Every rating there comes with a warning that says the same, and severity is "Not estimated here".

### What helped the model, and what didn't

- **Helped:** training on every rainy season since 2019, counting flood reports on nearby blocks, NOAA rain for each square kilometer, and reports that describe flooding but were filed as something else, such as potholes. We keep only whether a report mentions flooding, never its text.
- **Didn't help:** tracing the storm pipe network, changing model settings, averaging several models, rain intensity, and distance to the coast or floodplains.
- **Model designs:** on the 2022 to 2024 seasons, XGBoost scored 0.73, about the same as logistic regression. A transformer scored 0.68 and a terrain-image neural net 0.67. There are too few floods for large neural nets.
- **Not settled:** 17% of areas changed heavy-storm risk level in this update, so don't present one block's rating as certain.

### Your photo model

Leave `debris_score` empty for San Diego. Trained on one photo set and tested on the other, it scored 0.53 one way and 0.74 the other, and neither set shows curb inlets.

## Public measurements we found

| Source | What it has | Status |
|---|---|---|
| [FEMA aid applications](https://www.fema.gov/openfema-data-page/individuals-and-households-program-valid-registrations-v2), January 2024 | Inches of water in homes, by census block group. 1,354 homes in our area had water recorded. | Used to learn severity, and as a check |
| [City drain inspections](https://webmaps.sandiego.gov/arcgis/rest/services/Hosted/Storm_Drain_Structure_FY23/FeatureServer) | 55,469 inspections, July 2021 to June 2023: which drains were cleaned and, for some, how much debris came out | Shown on drains, and used as a check |
| [City list of flooding roads](https://webmaps.sandiego.gov/arcgis/rest/services/Hosted/sdclimate_historical_road_flooding/FeatureServer) | 56 road segments that flood in rain and 8 that flood at high tide | Used as a check |
| FEMA flood insurance claims (`NfipClaims` version 3) | 2,384 San Diego County claims since 1978, by census block group | Used for ratings outside the City |
| [National Weather Service storm reports](https://mesonet.agron.iastate.edu/lsr/) | 388 flood reports in San Diego County since 2018, 233 in and near the city | Used as a check in the City, and for ratings outside it |
| SANDAG roads and city boundaries | About 150,000 road segments in the county | Used for street names outside the City |
| [County stream and rain gauges](https://sandiego.onerain.com/) | Water levels in creeks and rivers, not streets | Not used |
| [NOAA hourly rain, 1 km](https://registry.opendata.aws/noaa-nws-aorc/) | Rain for each square kilometer, 2018 to 2025 | Used to train the model |
| Street flood-depth sensors | | None found |

To reproduce the numbers: `ml/download.py` gets the data, `ml/sandiego.py` runs the main test, `ml/validate.py` runs the checks, `ml/county.py` checks the rest of the county, `ml/national.py` downloads, tests and builds the rest of the US, and `ml/compare.py` compares designs.

## What the model side does next

1. Try past insurance claims in the City's severity ratings. In a first look, claims plus FEMA flood zones matched the homes flooded in January 2024 better than our rating did (0.79 against 0.65). That needs a proper test.
2. Ask the City for newer cleaning records and flood-response records.
3. Take up the offer to meet emergency services about the draft flood readiness guide. Its rain table (page 3) is not tailored to neighborhoods yet, and Floodless could fill that gap. Ask whether they have a hydraulic model of the storm drains, and whether the guide could link to neighborhood ratings.

The first two would arrive through `site-data/`, so the site should need no changes.
