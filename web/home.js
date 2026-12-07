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
  const segBtns = meta.storms.map(s => el("button", {type: "button", role: "radio", "data-id": s.id, title: `${s.rain_mm_24h} mm in 24 h`,
    onclick: () => { sessionStorage.setItem("dw-chose", "1"); localStorage.setItem("dw-storm", s.id); setStorm(s.id); }},
    s.label.replace(/ (storm|rain)$/i, "")));
  seg.append(...segBtns);
  function setStorm(id, quiet) {
    storm = id; sel.value = id;
    segBtns.forEach(b => b.setAttribute("aria-checked", String(b.dataset.id === id)));
    draw(); if (selected && !quiet) show(selected);
  }

  document.getElementById("legend").append(DW.legend(""));
  const list = document.getElementById("names");
  const index = [...streets.map(s => ({kind: "street", item: s})), ...areas.map(a => ({kind: "area", item: a}))];
  [...new Set(index.map(x => x.item.name))].forEach(n => list.append(el("option", {value: n})));

  // Phone layout: the panel is a bottom sheet that opens and closes from its grabber.
  const phone = matchMedia("(max-width:700px)");
  const expand = open => sheet.classList.toggle("collapsed", phone.matches && !open);
  document.getElementById("grabber").addEventListener("click", () => expand(sheet.classList.contains("collapsed")));
  expand(false);

  document.getElementById("zin").addEventListener("click", () => map.zoomIn());
  document.getElementById("zout").addEventListener("click", () => map.zoomOut());

  function draw() {
    areaLayer.clearLayers(); streetLayer.clearLayers();
    for (const a of areas) {
      const p = a.by_storm[storm].priority, [w, s, e, n] = a.bbox;
      L.rectangle([[s, w], [n, e]], {color: DW.COLOR[p], weight: 0, fillOpacity: p === "low" ? .08 : .16})
        .bindTooltip(`${a.name}: ${DW.WORD[p]} risk`, {sticky: true}).on("click", () => show({kind: "area", item: a})).addTo(areaLayer);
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
      el("p", {class: "big"}, "Flood risk: ", DW.badge(r.priority), " ", DW.conf(it.confidence)),
      el("p", {class: "big"}, "Deep water in a heavy storm: ", el("strong", {}, sev.label), el("br"), el("span", {class: "muted"}, sev.description)),
      el("h3", {}, "Why"), el("ul", {}, r.reasons.map(t => el("li", {}, t))),
      el("p", {class: "muted"}, `Ranking score ${r.score} of 100. This compares places with each other; it is not a chance of flooding.`));
    if (sel.kind === "area") answer.append(el("p", {class: "muted"}, "Streets not drawn on the map are not proven safe. They share their area's risk."));
    expand(true); answer.focus({preventScroll: true});
    const pad = phone.matches ? {paddingBottomRight: [0, sheet.offsetHeight]} : {paddingTopLeft: [sheet.offsetWidth + 20, 0]};
    if (sel.kind === "area") { const [w, s, e, n] = it.bbox; map.fitBounds([[s, w], [n, e]], pad); }
    else map.fitBounds(it.line, {maxZoom: 16, ...pad});
  }

  function search() {
    const raw = document.getElementById("q").value.trim(), q = raw.toLowerCase();
    if (!q) return;
    const exact = index.filter(x => x.item.name.toLowerCase() === q);
    const hits = exact.length ? exact : index.filter(x => x.item.name.toLowerCase().includes(q));
    if (hits.length === 1) return show(hits[0]);
    expand(true);
    if (!hits.length) return answer.replaceChildren(el("p", {}, `Nothing named "${raw}" was found. Try another spelling, use your location, or tap the map.`));
    // Several blocks or areas match: let the person choose theirs.
    const MAX = 50, where = x => x.kind === "street"
      ? `Street block in ${x.item.neighborhood || areaById[x.item.area_id]?.neighborhood || areaById[x.item.area_id]?.name || "San Diego"}`
      : `Area in ${x.item.neighborhood || "San Diego"}`;
    hits.sort((a, b) => a.kind.localeCompare(b.kind) * -1 || a.item.name.localeCompare(b.item.name, undefined, {numeric: true}));
    answer.replaceChildren(
      el("h2", {}, `${hits.length} places match "${raw}"`),
      el("p", {class: "muted"}, "Choose yours:"),
      el("ul", {class: "choices"}, hits.slice(0, MAX).map(x => el("li", {},
        el("button", {type: "button", onclick: () => show(x)}, x.item.name), el("br"),
        el("span", {class: "muted"}, where(x))))),
      hits.length > MAX ? el("p", {class: "muted"}, `Showing the first ${MAX}. Type more of the name to narrow it down.`) : null);
    answer.focus({preventScroll: true});
  }
  document.getElementById("go").addEventListener("click", search);
  document.getElementById("q").addEventListener("keydown", e => { if (e.key === "Enter") search(); });
  document.getElementById("q").addEventListener("change", search);

  function locate(lat, lon) {
    const c = Math.cos(lat * Math.PI / 180);
    const d2 = p => (p[0] - lat) ** 2 + ((p[1] - lon) * c) ** 2;
    let best = null, bd = Infinity;
    for (const st of streets) for (const p of st.line) { const d = d2(p); if (d < bd) { bd = d; best = st; } }
    if (best && Math.sqrt(bd) * 111000 < 150) return show({kind: "street", item: best}, "Nearest listed street to this spot:");
    const area = areas.find(a => lon >= a.bbox[0] && lon <= a.bbox[2] && lat >= a.bbox[1] && lat <= a.bbox[3]);
    if (area) return show({kind: "area", item: area}, "No higher-risk street is listed right here, so this is the area's risk:");
    expand(true);
    answer.replaceChildren(el("p", {}, "This spot is outside the areas DrainWatch covers."));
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
        locate(lat, lon);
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
