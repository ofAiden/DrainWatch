DW.chrome("index.html");
DW.load().then(D => {
  const {el} = DW;
  const {meta, areas, streets, areaById} = D;
  let storm, selected = null, you = null;
  const map = DW.makeMap("map", meta, {zoomControl: false});
  const areaLayer = L.layerGroup().addTo(map), streetLayer = L.layerGroup().addTo(map);
  const sheet = document.getElementById("sheet"), answer = document.getElementById("answer");
  answer.tabIndex = -1;

  // Storm: a hidden <select> keeps the saved choice; the segmented control is what people see.
  const stormBox = DW.stormSelect(meta, s => { sessionStorage.setItem("dw-chose", "1"); setStorm(s); });
  stormBox.hidden = true; sheet.append(stormBox);
  const sel = document.getElementById("storm"), seg = document.getElementById("seg");
  storm = sel.value;
  const segBtns = meta.storms.map(s => el("button", {type: "button", "data-id": s.id, title: `${s.rain_mm_24h} mm in 24 h`,
    onclick: () => { sessionStorage.setItem("dw-chose", "1"); localStorage.setItem("dw-storm", s.id); setStorm(s.id); }},
    s.label.replace(/ (storm|rain)$/i, "")));
  seg.append(...segBtns);
  function setStorm(id, quiet) {
    storm = id; sel.value = id;
    segBtns.forEach(b => b.setAttribute("aria-pressed", String(b.dataset.id === id)));
    draw(); if (selected && !quiet) show(selected);
  }

  document.getElementById("legend").append(DW.legend(""));
  const list = document.getElementById("names");
  const areaIndex = areas.map(a => ({kind: "area", name: a.name, item: a}));
  [...new Set([...streets, ...areas].map(x => x.name))].forEach(n => list.append(el("option", {value: n})));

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
    if (map.getZoom() < 10) return;
    const v = map.getBounds();
    for (let la = Math.floor(v.getSouth()); la <= Math.floor(v.getNorth()); la++)
      for (let lo = Math.floor(v.getWest()); lo <= Math.floor(v.getEast()); lo++) usTile(la, lo);
  });

  function draw() {
    areaLayer.clearLayers(); streetLayer.clearLayers();
    for (const a of [...areas, ...usAreas]) {
      const p = a.by_storm[storm].priority, [w, s, e, n] = a.bbox;
      L.rectangle([[s, w], [n, e]], {color: DW.COLOR[p], weight: 0, fillOpacity: {none: .05, low: .08, medium: .16, high: .3}[p]})
        .bindTooltip(p === "none" ? `${a.name}: not enough history to rate` : `${a.name}: ${DW.WORD[p]} risk`, {sticky: true}).on("click", () => show({kind: "area", item: a})).addTo(areaLayer);
    }
    for (const st of streets) {
      const p = st.by_storm[storm].priority;
      L.polyline(st.line, {color: DW.COLOR[p], weight: p === "high" ? 6 : 4, opacity: .9, lineCap: "round", dashArray: p === "low" ? "2 7" : null})
        .bindTooltip(`${st.name}: ${DW.WORD[p]} risk`, {sticky: true})
        .on("click", e => { L.DomEvent.stop(e); show({kind: "street", item: st}); }).addTo(streetLayer);
    }
  }

  function show(sel, note) {
    selected = sel;
    const it = sel.item, r = it.by_storm[storm], sev = DW.severity(meta, r.severity);
    const stormLabel = meta.storms.find(s => s.id === storm).label;
    answer.replaceChildren();
    if (note) answer.append(el("p", {class: "muted"}, note));
    answer.append(
      el("h2", {}, it.name),
      el("p", {class: "muted"}, sel.kind === "street" ? `Street in ${areaById[it.area_id]?.name || "unknown area"}` : "Area", ` · ${stormLabel}`),
      it.warning ? el("p", {}, el("strong", {}, it.warning)) : "",
      el("p", {class: "big"}, "Flood risk: ", DW.badge(r.priority), " ", DW.conf(it.confidence)),
      el("p", {class: "big"}, "Deep water in a heavy storm: ", el("strong", {}, sev.label), el("br"), el("span", {class: "muted"}, sev.description)),
      el("h3", {}, "Why"), el("ul", {}, r.reasons.map(t => el("li", {}, t))),
      r.priority === "none" ? "" : el("p", {class: "muted"}, `Ranking score ${r.score} of 100. This compares places with each other; it is not a chance of flooding.`));
    if (sel.kind === "area" && !it.id.startsWith("us-")) answer.append(el("p", {class: "muted"}, "Streets not drawn on the map have ratings too. Search for yours."));
    expand(true); answer.focus({preventScroll: true});
    const pad = phone.matches ? {paddingBottomRight: [0, sheet.offsetHeight]} : {paddingTopLeft: [sheet.offsetWidth + 20, 0]};
    if (sel.kind === "area") { const [w, s, e, n] = it.bbox; map.fitBounds([[s, w], [n, e]], pad); }
    else map.fitBounds(it.line, {maxZoom: 16, ...pad});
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
  document.getElementById("q").addEventListener("focus", everyStreet, {once: true});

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
  document.getElementById("q").addEventListener("keydown", e => { if (e.key === "Enter") search(); });
  document.getElementById("q").addEventListener("change", search);

  async function locate(lat, lon) {
    const c = Math.cos(lat * Math.PI / 180);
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
    you = L.marker([lat, lon], {icon: L.divIcon({className: "", html: '<div class="youare"></div>', iconSize: [16, 16]}),
      interactive: false, keyboard: false}).addTo(map);
  }
  function whereAmI(done) {
    if (!navigator.geolocation) { expand(true); return answer.replaceChildren(el("p", {}, "Your browser cannot share location. Please search instead.")); }
    navigator.geolocation.getCurrentPosition(p => { youAreHere(p.coords.latitude, p.coords.longitude); done(p.coords.latitude, p.coords.longitude); },
      () => { expand(true); answer.replaceChildren(el("p", {}, "Could not get your location. Please search instead.")); });
  }
  document.getElementById("loc").addEventListener("click", () => whereAmI(locate));
  map.on("click", e => locate(e.latlng.lat, e.latlng.lng));
  // Keyboard: the arrow keys move the map (Leaflet), Enter rates the spot in the middle
  map.getContainer().addEventListener("keydown", e => { if (e.key === "Enter" && e.target === map.getContainer()) { const c = map.getCenter(); locate(c.lat, c.lng); } });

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
        map.setView([lat, lon], 15);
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
    document.getElementById("seg").after(el("p", {class: "forecast"},
      `Forecast for San Diego: ${mm.toFixed(0)} mm of rain in the next 24 hours, closest to a ${s.label.toLowerCase()}. The map shows that storm.`, credit()));
  }).catch(() => {});
}).catch(DW.failed);
