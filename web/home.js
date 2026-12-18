DW.chrome("index.html");
DW.load().then(D => {
  const {el} = DW;
  const {meta, areas, streets, areaById} = D;
  let storm, selected = null, you = null;
  const map = DW.makeMap("map", meta);
  const sheet = document.getElementById("sheet"), answer = document.getElementById("answer");
  answer.tabIndex = -1;

  // Storm: a hidden <select> keeps the saved choice; the segmented control is what people see.
  const stormBox = DW.stormSelect(meta, s => { sessionStorage.setItem("dw-chose", "1"); setStorm(s); });
  stormBox.hidden = true; sheet.append(stormBox);
  const sel = document.getElementById("storm"), seg = document.getElementById("seg");
  storm = sel.value;
  const legendTitle = el("span", {class: "legend-title", "aria-hidden": "true"});
  document.getElementById("legend").append(el("div", {class: "legendbox"}, legendTitle, DW.legend("")));
  const segBtns = meta.storms.map(s => el("button", {type: "button", "data-id": s.id, title: `${s.rain_mm_24h} mm in 24 h`,
    onclick: () => { sessionStorage.setItem("dw-chose", "1"); localStorage.setItem("dw-storm", s.id); setStorm(s.id); }},
    s.label.replace(/ (storm|rain)$/i, "")));
  seg.append(...segBtns);
  function setStorm(id, quiet) {
    storm = id; sel.value = id;
    segBtns.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.id === id)));
    const s = meta.storms.find(x => x.id === id);
    document.getElementById("stormnote").textContent = `${s.label}: ${s.rain_mm_24h} mm of rain in 24 hours, the same everywhere on the map.`;
    legendTitle.textContent = `Flood risk, ${s.label.toLowerCase()}`;
    map.getSource("us-map")?.setTiles(usMap(id));
    draw(); if (selected && !quiet) show(selected);
  }

  const areaIndex = areas.map(a => ({kind: "area", name: a.name, item: a}));

  // Phone layout: the panel is a bottom sheet that opens and closes from its grabber.
  const phone = matchMedia("(max-width:700px)");
  const grabber = document.getElementById("grabber");
  const expand = open => grabber.setAttribute("aria-expanded", String(!sheet.classList.toggle("collapsed", phone.matches && !open)));
  grabber.addEventListener("click", () => expand(sheet.classList.contains("collapsed")));
  expand(false);

  document.getElementById("zin").addEventListener("click", () => map.zoomIn());
  document.getElementById("zout").addEventListener("click", () => map.zoomOut());

  // The rest of the United States: 1 km squares in a file for each 1-degree square of the map, loaded when someone looks there.
  const usAreas = [], tiles = {};
  // ...and, farther out than that, as map pictures of every square (ml/overview.py), so the colors show at once
  const usMap = id => [new URL("../site-data/us-map/", location.href).href + id + "/{z}/{x}/{y}.png"];
  const US_LEVEL = {h: "high", m: "medium", n: "none"};
  function usTile(lat, lon) {
    const key = `${Math.floor(lat)}_${Math.floor(lon)}`;
    return tiles[key] ||= DW.getJSON(`../site-data/us/${key}.json`, null).then(t => {
      if (!t) return [];
      const items = t.cells.map(([r, c, place, n, scores, levels, why]) => ({id: `us-${r}-${c}`, name: `${t.places[place]} ${n}`, neighborhood: t.places[place],
        confidence: "low", facts: {}, warning: t.warning, bbox: [c * t.cell, r * t.cell, (c + 1) * t.cell, (r + 1) * t.cell],
        by_storm: Object.fromEntries(t.storms.map((s, i) => [s, {score: scores[i], priority: US_LEVEL[levels[i]], severity: "unknown", reasons: why.map(k => t.reasons[k])}]))}));
      usAreas.push(...items); draw();
      return items;
    });
  }

  // zoomed in to a city or closer: load every 1-degree file in view, so the squares don't stop at a file's edge
  map.on("moveend", () => {
    if (map.getZoom() < 9) return;
    const v = map.getBounds();
    for (let la = Math.floor(v.getSouth()); la <= Math.floor(v.getNorth()); la++)
      for (let lo = Math.floor(v.getWest()); lo <= Math.floor(v.getEast()); lo++) usTile(la, lo);
  });

  // Areas and streets are GeoJSON layers; a storm change only swaps their data.
  const STREETS = ["streets", "streets-low"];
  map.on("load", () => {
    const empty = {type: "FeatureCollection", features: []}, before = DW.firstLabel(map), round = {"line-cap": "round", "line-join": "round"};
    map.addSource("areas", {type: "geojson", data: empty});
    map.addSource("streets", {type: "geojson", data: empty});
    map.addSource("us-map", {type: "raster", tiles: usMap(storm), tileSize: 256, minzoom: 3, maxzoom: 8});
    map.addLayer({id: "us-map", type: "raster", source: "us-map", maxzoom: 9, paint: {"raster-resampling": "nearest"}}, before);
    map.addLayer({id: "areas", type: "fill", source: "areas",
      paint: {"fill-color": DW.colorBy, "fill-opacity": ["match", ["get", "p"], "none", .05, "low", .08, "medium", .16, .3]}}, before);
    map.addLayer({id: "streets", type: "line", source: "streets", filter: ["!=", ["get", "p"], "low"], layout: round,
      paint: {"line-color": DW.colorBy, "line-opacity": .9, "line-width": ["match", ["get", "p"], "high", 6, 4]}}, before);
    map.addLayer({id: "streets-low", type: "line", source: "streets", filter: ["==", ["get", "p"], "low"], layout: round,
      paint: {"line-color": DW.colorBy, "line-opacity": .9, "line-width": 4, "line-dasharray": [.5, 1.75]}}, before);
    DW.hoverTip(map, [...STREETS, "areas"], f => f.properties.tip);
    draw();
  });
  function draw() {
    if (!map.getSource("areas")) return;   // before the map loads; the load handler draws
    const fc = features => ({type: "FeatureCollection", features});
    map.getSource("areas").setData(fc([...areas, ...usAreas].map(a => {
      const p = a.by_storm[storm].priority, [w, s, e, n] = a.bbox;
      return {type: "Feature", properties: {p, tip: p === "none" ? `${a.name}: not enough history to rate` : `${a.name}: ${DW.WORD[p]} risk`},
        geometry: {type: "Polygon", coordinates: [[[w, s], [e, s], [e, n], [w, n], [w, s]]]}};
    })));
    map.getSource("streets").setData(fc(streets.map((st, i) => {
      const p = st.by_storm[storm].priority;
      return {type: "Feature", properties: {i, p, tip: `${st.name}: ${DW.WORD[p]} risk`}, geometry: {type: "LineString", coordinates: st.line.map(([la, lo]) => [lo, la])}};
    })));
  }

  function show(sel, note) {
    selected = sel;
    const it = sel.item, r = it.by_storm[storm], sev = DW.severity(meta, r.severity);
    const stormLabel = meta.storms.find(s => s.id === storm).label;
    answer.replaceChildren();
    if (note) answer.append(el("p", {class: "muted"}, note));
    const mm = meta.storms.find(s => s.id === storm).rain_mm_24h;
    answer.append(
      el("h2", {}, it.name),
      el("p", {class: "where"}, sel.kind === "street" ? `Street in ${it.neighborhood || areaById[it.area_id]?.name || "San Diego County"}` : `Area${it.neighborhood ? ` in ${it.neighborhood}` : ""}`),
      it.warning ? el("p", {class: "caution"}, it.warning) : "",
      el("p", {class: "verdict"}, el("span", {class: "verdict-label"}, "Flood risk"), DW.badge(r.priority),
        el("span", {class: "verdict-storm"}, `in a ${stormLabel.toLowerCase()} (${mm} mm of rain in 24 hours)`)),
      el("dl", {class: "facts"},
        el("dt", {}, "Deep water in a heavy storm"), el("dd", {}, el("strong", {}, sev.label), el("span", {class: "muted"}, sev.description)),
        el("dt", {}, "Confidence"), el("dd", {}, DW.conf(it.confidence, "")),
        r.priority === "none" ? "" : [el("dt", {}, "Ranking"), el("dd", {}, `${r.score} of 100`, el("span", {class: "muted"}, "Compares places with each other. It is not a chance of flooding."))]),
      el("h3", {}, "Why"), el("ul", {class: "reasons"}, r.reasons.map(t => el("li", {}, t))));
    if (sel.kind === "area" && !it.id.startsWith("us-")) answer.append(el("p", {class: "muted"}, "Streets not drawn on the map have ratings too. Search for yours."));
    expand(true); answer.focus({preventScroll: true});
    // keep the place clear of the panel and the top bar
    const padding = phone.matches ? {top: 70, right: 20, bottom: sheet.offsetHeight + 20, left: 20} : {top: 70, right: 70, bottom: 30, left: sheet.offsetWidth + 30};
    const bounds = sel.kind === "area" ? [it.bbox.slice(0, 2), it.bbox.slice(2)]
      : it.line.reduce((b, [la, lo]) => b.extend([lo, la]), new maplibregl.LngLatBounds());
    map.fitBounds(bounds, {padding, maxZoom: 15});
  }

  // Every named street, City first and then the rest of the county, loaded once, the first time someone needs it.
  let loading;
  const everyStreet = () => loading ||= Promise.all(["lookup", "lookup-county"].map(f => DW.getJSON(`../site-data/${f}.json`))).then(files => files.flatMap((d, i) => {
    const level = n => n >= d.levels.high ? "high" : n >= d.levels.medium ? "medium" : "low";
    return d.streets.map(([name, hood, lat, lon, block, low, high]) => ({kind: "street", city: i === 0, name, hood: d.neighborhoods[hood], lat, lon, low, high,
      get item() {  // built only for the streets someone looks at
        const [area_id, conf, sev, scores, reasons] = d.blocks[block];
        return {name, neighborhood: d.neighborhoods[hood], area_id, confidence: d.confidences[conf], line: [[lat, lon], [lat, lon]],
          by_storm: Object.fromEntries(d.storms.map((s, n) => [s, {score: scores[n], priority: level(scores[n]),
            severity: s === "heavy" ? d.severities[sev] : "minor", reasons: reasons[n].map(r => d.reasons[r])}]))};
      }}));
  })).catch(() => { loading = null; return streets.map(s => ({kind: "street", name: s.name, hood: s.neighborhood, item: s})); });

  // "1234 University Avenue, San Diego, CA" becomes the house number 1234, the street "university ave" and the town "san diego ca".
  const SHORT = {street: "st", avenue: "ave", av: "ave", boulevard: "blvd", bl: "blvd", drive: "dr", road: "rd", court: "ct", place: "pl", lane: "ln",
    wy: "way", parkway: "pkwy", circle: "cir", terrace: "ter", highway: "hwy", mount: "mt", first: "1st", second: "2nd", third: "3rd", fourth: "4th", fifth: "5th", sixth: "6th", seventh: "7th", eighth: "8th", ninth: "9th", tenth: "10th", north: "n", south: "s", east: "e", west: "w"};
  const plain = t => t.toLowerCase().replace(/\./g, "").split(/\s+/).map(w => SHORT[w] || w).join(" ");
  function address(raw) {
    const [first, ...town] = raw.split(",");
    const street = first.replace(/\s+(#|apt\b|unit\b|san diego ca).*$/i, "").trim();
    const m = /^(\d+)\s+(.+)$/.exec(street);
    return [m ? Number(m[1]) : null, plain(m ? m[2] : street), town.join(" ").toLowerCase()];
  }

  async function search() {
    const raw = document.getElementById("q").value.trim();
    if (!raw) return;
    const [number, q, town] = address(raw);
    const all = [...await everyStreet(), ...areaIndex];
    for (const x of all) x.key ||= " " + plain(x.name);
    // the exact name, then the street itself, then its cross streets
    let hits = all.filter(x => (x.kind === "area" || raw.includes("(")) && x.key === " " + plain(raw));
    if (!hits.length) hits = all.filter(x => x.key.split(" (")[0].includes(" " + q));
    if (!hits.length) hits = all.filter(x => x.key.includes(q));
    const there = town ? hits.filter(x => x.hood && town.includes(x.hood.toLowerCase()) || x.city && town.includes("san diego")) : [];
    if (there.length) hits = there;
    const home = number ? hits.filter(x => x.low <= number && number <= x.high) : [];
    if (home.length) hits = home;
    if (hits.length === 1) return show(hits[0]);
    expand(true);
    if (!hits.length) return answer.replaceChildren(el("p", {}, `Nothing named "${raw}" was found. Try another spelling, use your location, or tap the map.`));
    // Several blocks or areas match: let the person choose theirs.
    const MAX = 50, where = x => x.kind === "street"
      ? `${x.high ? `House numbers ${x.low} to ${x.high}` : "Street block"} in ${x.item.neighborhood || areaById[x.item.area_id]?.neighborhood || areaById[x.item.area_id]?.name || "San Diego"}`
      : `Area in ${x.item.neighborhood || "San Diego"}`;
    hits.sort((a, b) => a.kind.localeCompare(b.kind) * -1 || (a.low || 0) - (b.low || 0) || a.item.name.localeCompare(b.item.name, undefined, {numeric: true}));
    answer.replaceChildren(
      el("h2", {}, `${hits.length} places match "${raw}"`),
      el("p", {class: "muted"}, "Choose yours:"),
      el("ul", {class: "choices"}, hits.slice(0, MAX).map(x => el("li", {},
        el("button", {type: "button", onclick: () => show(x)}, x.item.name), el("br"),
        el("span", {class: "muted"}, where(x))))),
      hits.length > MAX ? el("p", {class: "muted"}, `Showing the first ${MAX}. Type more of the name to narrow it down.`) : "");
    answer.focus({preventScroll: true});
  }
  document.getElementById("go").addEventListener("click", search);

  // Suggestions as you type, matched on this device: street names with their town, and areas.
  const q = document.getElementById("q"), box = document.getElementById("suggest");
  let ready = null, options = [], active = -1;
  q.addEventListener("focus", () => everyStreet().then(list => { ready = list; }), {once: true});
  const close = () => { box.hidden = true; box.replaceChildren(); options = []; active = -1; q.setAttribute("aria-expanded", "false"); q.removeAttribute("aria-activedescendant"); };
  function suggest() {
    const [number, k] = address(q.value.trim());
    if (k.length < 2) return close();
    const pool = [...(ready || streets.map(s => ({kind: "street", name: s.name, hood: s.neighborhood, item: s}))), ...areaIndex];
    const seen = new Set(), starts = [], inside = [];
    for (const x of pool) {
      x.key ||= " " + plain(x.name);
      const base = x.key.split(" (")[0];
      if (!base.includes(" " + k)) continue;
      const label = x.name.split(" (")[0], id = x.kind + label + (x.hood || "");
      if (seen.has(id)) continue;
      seen.add(id);
      (base.startsWith(" " + k) ? starts : inside).push({x, label, number});
      if (starts.length >= 8) break;
    }
    options = [...starts, ...inside].slice(0, 8);
    if (!options.length) return close();
    box.replaceChildren(...options.map((o, i) => el("li", {role: "option", id: `opt-${i}`, "aria-selected": "false",
      onmousedown: e => { e.preventDefault(); pick(i); }},
      el("span", {class: "opt-name"}, o.label), el("span", {class: "opt-where"}, o.x.kind === "area" ? "Area" : o.x.hood || "San Diego"))));
    box.hidden = false; active = -1; q.setAttribute("aria-expanded", "true"); q.removeAttribute("aria-activedescendant");
  }
  function pick(i) {
    const o = options[i];
    close();
    if (o.x.kind === "area") { q.value = o.label; return show(o.x); }
    q.value = `${o.number ? o.number + " " : ""}${o.label}${o.x.hood ? ", " + o.x.hood : ""}`;
    search();
  }
  function move(by) {
    if (!options.length) return;
    active = (active + by + options.length) % options.length;
    [...box.children].forEach((li, i) => li.setAttribute("aria-selected", String(i === active)));
    q.setAttribute("aria-activedescendant", `opt-${active}`);
  }
  q.addEventListener("focus", () => expand(true));  // on phones, open the panel so suggestions have room
  q.addEventListener("input", suggest);
  q.addEventListener("blur", close);
  q.addEventListener("keydown", e => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (box.hidden) suggest(); move(e.key === "ArrowDown" ? 1 : -1); }
    else if (e.key === "Escape" && !box.hidden) { e.preventDefault(); close(); }
    else if (e.key === "Enter") { e.preventDefault(); active >= 0 ? pick(active) : (close(), search()); }
  });

  async function locate(lat, lon) {
    document.getElementById("q").value = ""; // the result is for this spot, not for earlier typed text
    const c =Math.cos(lat * Math.PI / 180);
    const d2 = p => (p[0] - lat) ** 2 + ((p[1] - lon) * c) ** 2;
    let best = null, bd = Infinity;
    for (const x of await everyStreet()) if (x.lat) { const d = d2([x.lat, x.lon]); if (d < bd) { bd = d; best = x; } }
    for (const st of streets) for (const p of st.line) { const d = d2(p); if (d < bd) { bd = d; best = {kind: "street", item: st}; } }
    if (best && Math.sqrt(bd) * 111000 < 150) return show(best, "Nearest street to this spot:");
    // the square this spot is in, or the nearest one within about 5 km
    const away = ({bbox: [w, s, e, n]}) => d2([Math.max(s, Math.min(lat, n)), Math.max(w, Math.min(lon, e))]);
    const nearestOf = list => list.reduce((a, b) => away(b) < away(a) ? b : a, list[0]);
    let area = nearestOf(areas);
    if (Math.sqrt(away(area)) * 111 < 5) return show({kind: "area", item: area}, "No street is close to this spot, so this is the area's risk:");
    // shortcut: only the 1-degree file this spot is in, so a square just across its edge is missed; load the neighbors if that matters
    area = nearestOf(await usTile(lat, lon));
    if (area && Math.sqrt(away(area)) * 111 < 5) return show({kind: "area", item: area}, "Outside San Diego County, ratings are for the neighborhood, from past floods:");
    expand(true);
    answer.replaceChildren(el("p", {}, "Floodless has no rating for this spot. It covers places in the United States where people live."));
  }
  function youAreHere(lat, lon) {
    if (you) you.remove();
    you = new maplibregl.Marker({element: el("div", {class: "youare", "aria-hidden": "true"})}).setLngLat([lon, lat]).addTo(map);
  }
  function whereAmI(done) {
    if (!navigator.geolocation) { expand(true); return answer.replaceChildren(el("p", {}, "Your browser cannot share location. Please search instead.")); }
    navigator.geolocation.getCurrentPosition(p => { youAreHere(p.coords.latitude, p.coords.longitude); done(p.coords.latitude, p.coords.longitude); },
      () => { expand(true); answer.replaceChildren(el("p", {}, "Could not get your location. Please search instead.")); });
  }
  document.getElementById("loc").addEventListener("click", () => whereAmI(locate));
  // A street under the finger or pointer shows that street; anywhere else rates the spot.
  map.on("click", e => {
    const {x, y} = e.point, near = [[x - 6, y - 6], [x + 6, y + 6]];
    const f = map.getLayer("streets") && map.queryRenderedFeatures(near, {layers: STREETS})[0];
    if (f) show({kind: "street", item: streets[f.properties.i]}); else locate(e.lngLat.lat, e.lngLat.lng);
  });
  // Keyboard: the arrow keys move the map (MapLibre), Enter rates the spot in the middle
  map.getCanvas().addEventListener("keydown", e => { if (e.key === "Enter") { const c = map.getCenter(); locate(c.lat, c.lng); } });

  // Rain from Open-Meteo, summed over the hours asked for.
  async function rain(lat, lon, hours) {
    const url = `https://api.open-meteo.com/v1/forecast?latitude=${lat.toFixed(2)}&longitude=${lon.toFixed(2)}` +
      `&hourly=precipitation${hours.past ? `&past_hours=${hours.past}` : ""}&forecast_hours=${hours.next}&timezone=auto`;
    const r = await fetch(url); if (!r.ok) throw new Error("forecast");
    return (await r.json()).hourly.precipitation.reduce((a, b) => a + (b || 0), 0);
  }
  function stormFor(mm) {
    // The storm whose rain amount is nearest to mm; less than half the lightest storm counts as no storm.
    const sorted = [...meta.storms].sort((a, b) => a.rain_mm_24h - b.rain_mm_24h);
    if (mm < sorted[0].rain_mm_24h / 2) return null;
    let pick = sorted[0];
    for (const s of sorted) if (mm >= (pick.rain_mm_24h + s.rain_mm_24h) / 2) pick = s;
    return pick;
  }
  const credit = () => el("span", {class: "muted", style: "font-size:.8rem"}, " Rain data: ", el("a", {href: "https://open-meteo.com/"}, "Open-Meteo.com"));

  // "Right now": the person's location, their flood alerts and rain, then the risk for the nearest street or area.
  document.getElementById("now").addEventListener("click", () => {
    expand(true);
    answer.replaceChildren(el("p", {class: "hint"}, "Finding your location…"));
    whereAmI(async (lat, lon) => {
      answer.replaceChildren(el("p", {class: "hint"}, "Checking the rain forecast…"));
      const alerts = DW.floodAlerts(lat, lon).catch(() => []);
      let mm;
      try { mm = await rain(lat, lon, {past: 12, next: 12}); }
      catch { return answer.replaceChildren(el("p", {}, "Could not get the rain forecast right now. Choose a storm above to see your risk.")); }
      const said = `${mm.toFixed(1)} mm of rain in the last 12 hours plus the next 12`;
      const s = stormFor(mm);
      if (!s) {
        answer.replaceChildren(el("h2", {}, "No storm near you right now"),
          el("p", {class: "big"}, `Little or no rain near you: ${said}.`, credit()),
          el("p", {class: "muted"}, "Our ratings say where flooding gets reported in a storm. Check again when a storm is forecast, or choose a storm above to see your street's risk."));
        map.jumpTo({center: [lon, lat], zoom: 14});
      } else {
        if (storm !== s.id) setStorm(s.id, true);
        await locate(lat, lon);
        answer.prepend(el("p", {class: "big"}, `Right now: ${said}, closest to a `, el("strong", {}, s.label.toLowerCase()), ".", credit()));
      }
      (await alerts).reverse().forEach(a => answer.prepend(DW.alertNote(a)));
    });
  });

  setStorm(storm, true);

  // On load: pick the storm that matches San Diego's forecast, unless the person already chose one this visit.
  rain(32.76, -117.13, {next: 24}).then(mm => {
    const s = stormFor(mm);
    if (!s || sessionStorage.getItem("dw-chose")) return;
    setStorm(s.id);
    document.getElementById("stormnote").after(el("p", {class: "forecast"},
      `Forecast for San Diego: ${mm.toFixed(0)} mm of rain in the next 24 hours, closest to a ${s.label.toLowerCase()}. The map shows that storm.`, credit()));
  }).catch(() => {});
}).catch(DW.failed);
