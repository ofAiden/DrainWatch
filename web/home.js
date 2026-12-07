DW.chrome("index.html");
DW.load().then(D => {
  const {el} = DW;
  const {meta, areas, streets, areaById} = D;
  let storm, selected = null;
  const map = DW.makeMap("map", meta);
  const areaLayer = L.layerGroup().addTo(map), streetLayer = L.layerGroup().addTo(map);
  document.getElementById("controls").prepend(DW.stormSelect(meta, s => { storm = s; draw(); if (selected) show(selected); }));
  storm = document.getElementById("storm").value;
  document.getElementById("legend").append(DW.legend("Risk: "));
  const answer = document.getElementById("answer");
  answer.tabIndex = -1;

  const list = document.getElementById("names");
  const index = [...streets.map(s => ({kind: "street", item: s})), ...areas.map(a => ({kind: "area", item: a}))];
  [...new Set(index.map(x => x.item.name))].forEach(n => list.append(el("option", {value: n})));

  function draw() {
    areaLayer.clearLayers(); streetLayer.clearLayers();
    for (const a of areas) {
      const p = a.by_storm[storm].priority, [w, s, e, n] = a.bbox;
      L.rectangle([[s, w], [n, e]], {color: DW.COLOR[p], weight: 1, fillOpacity: .18})
        .bindTooltip(`${a.name}: ${DW.WORD[p]} risk`).on("click", () => show({kind: "area", item: a})).addTo(areaLayer);
    }
    for (const st of streets) {
      const p = st.by_storm[storm].priority;
      L.polyline(st.line, {color: DW.COLOR[p], weight: p === "high" ? 7 : 5, dashArray: p === "low" ? "4 6" : null})
        .bindTooltip(`${st.name}: ${DW.WORD[p]} risk`)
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
      el("p", {class: "big"}, "Flood risk: ", DW.badge(r.priority), " ", DW.conf(it.confidence)),
      el("p", {class: "big"}, "Simulated depth: ", el("strong", {}, sev.label), el("br"), sev.description),
      el("h3", {}, "Why"), el("ul", {}, r.reasons.map(t => el("li", {}, t))),
      el("p", {class: "muted"}, `Ranking score ${r.score} of 100. This compares places with each other; it is not a chance of flooding.`));
    if (sel.kind === "area") answer.append(el("p", {class: "muted"}, "Streets not drawn on the map are not proven safe. They share their area's risk."));
    answer.focus();
    if (sel.kind === "area") { const [w, s, e, n] = it.bbox; map.fitBounds([[s, w], [n, e]]); }
    else map.fitBounds(it.line, {maxZoom: 16});
  }

  function search() {
    const raw = document.getElementById("q").value.trim(), q = raw.toLowerCase();
    if (!q) return;
    const exact = index.filter(x => x.item.name.toLowerCase() === q);
    const hits = exact.length ? exact : index.filter(x => x.item.name.toLowerCase().includes(q));
    if (hits.length === 1) return show(hits[0]);
    if (!hits.length) return answer.replaceChildren(el("p", {}, `Nothing named "${raw}" was found. Try another spelling, use your location, or click the map.`));
    // Several blocks or areas match: let the person choose theirs.
    const MAX = 50, where = x => x.kind === "street"
      ? `Street block in ${x.item.neighborhood || areaById[x.item.area_id]?.neighborhood || areaById[x.item.area_id]?.name || "San Diego"}`
      : `Area in ${x.item.neighborhood || "San Diego"}`;
    hits.sort((a, b) => a.kind.localeCompare(b.kind) * -1 || a.item.name.localeCompare(b.item.name, undefined, {numeric: true}));
    answer.replaceChildren(
      el("h2", {}, `${hits.length} places match "${raw}"`),
      el("p", {}, "Choose yours:"),
      el("ul", {class: "choices"}, hits.slice(0, MAX).map(x => el("li", {},
        el("button", {type: "button", class: "secondary", onclick: () => show(x)}, x.item.name), " ",
        el("span", {class: "muted"}, where(x))))),
      hits.length > MAX ? el("p", {class: "muted"}, `Showing the first ${MAX}. Type more of the name to narrow it down.`) : null);
    answer.focus();
  }
  document.getElementById("go").addEventListener("click", search);
  document.getElementById("q").addEventListener("keydown", e => { if (e.key === "Enter") search(); });

  function locate(lat, lon) {
    const c = Math.cos(lat * Math.PI / 180);
    const d2 = p => (p[0] - lat) ** 2 + ((p[1] - lon) * c) ** 2;
    let best = null, bd = Infinity;
    for (const st of streets) for (const p of st.line) { const d = d2(p); if (d < bd) { bd = d; best = st; } }
    if (best && Math.sqrt(bd) * 111000 < 150) return show({kind: "street", item: best}, "Nearest listed street to this spot:");
    const area = areas.find(a => lon >= a.bbox[0] && lon <= a.bbox[2] && lat >= a.bbox[1] && lat <= a.bbox[3]);
    if (area) return show({kind: "area", item: area}, "No higher-risk street is listed right here, so this is the area's risk:");
    answer.replaceChildren(el("p", {}, "This spot is outside the areas DrainWatch covers."));
  }
  document.getElementById("loc").addEventListener("click", () => {
    if (!navigator.geolocation) return answer.replaceChildren(el("p", {}, "Your browser cannot share location. Please search instead."));
    navigator.geolocation.getCurrentPosition(p => locate(p.coords.latitude, p.coords.longitude),
      () => answer.replaceChildren(el("p", {}, "Could not get your location. Please search instead.")));
  });
  map.on("click", e => locate(e.latlng.lat, e.latlng.lng));

  // "Right now": read the person's location, get today's rain from Open-Meteo,
  // pick the matching storm, then show the risk for the nearest street or area.
  async function rainNow(lat, lon) {
    const url = `https://api.open-meteo.com/v1/forecast?latitude=${lat.toFixed(2)}&longitude=${lon.toFixed(2)}` +
      "&hourly=precipitation&past_hours=12&forecast_hours=12&timezone=auto";
    const r = await fetch(url); if (!r.ok) throw new Error("forecast");
    return (await r.json()).hourly.precipitation.reduce((a, b) => a + (b || 0), 0);
  }
  function stormFor(mm) {
    // Nearest storm at or below the rain amount; below half the lightest storm counts as dry.
    const sorted = [...meta.storms].sort((a, b) => a.rain_mm_24h - b.rain_mm_24h);
    if (mm < sorted[0].rain_mm_24h / 2) return null;
    let pick = sorted[0];
    for (const s of sorted) if (mm >= (pick.rain_mm_24h + s.rain_mm_24h) / 2) pick = s;
    return pick;
  }
  document.getElementById("now").addEventListener("click", () => {
    if (!navigator.geolocation) return answer.replaceChildren(el("p", {}, "Your browser cannot share location. Please search instead."));
    answer.replaceChildren(el("p", {}, "Finding your location…"));
    navigator.geolocation.getCurrentPosition(async p => {
      const {latitude: lat, longitude: lon} = p.coords;
      answer.replaceChildren(el("p", {}, "Checking the rain forecast…"));
      let mm;
      try { mm = await rainNow(lat, lon); }
      catch { return answer.replaceChildren(el("p", {}, "Could not get the rain forecast right now. Choose a storm above to see your risk.")); }
      const rain = `${mm.toFixed(1)} mm of rain in the last 12 hours plus the next 12`;
      const s = stormFor(mm);
      if (!s) {
        answer.replaceChildren(el("h2", {}, "Low flood risk right now"),
          el("p", {class: "big"}, `Little or no rain near you: ${rain}.`),
          el("p", {class: "muted"}, "Flooding here comes from heavy rain. Check again when a storm is forecast, or choose a storm above to see your street's risk."));
        map.setView([lat, lon], 15); answer.focus(); return;
      }
      const sel = document.getElementById("storm");
      if (sel.value !== s.id) { sel.value = s.id; storm = s.id; draw(); }
      locate(lat, lon);
      answer.prepend(el("p", {class: "big"}, `Right now: ${rain}, closest to a `, el("strong", {}, s.label.toLowerCase()), "."));
    }, () => answer.replaceChildren(el("p", {}, "Could not get your location. Please search instead.")));
  });
  draw();
}).catch(DW.failed);
