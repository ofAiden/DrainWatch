// Shared helpers. All JSON text is inserted with textContent, never as HTML.
const DW = (() => {
  const PAGES = [["index.html","Flood risk map"],["crews.html","For city crews"],["route.html","Route export"],["how.html","How it works"],["about.html","About"]];
  const ICON = {high:"▲", medium:"■", low:"●", none:"○"};
  const WORD = {high:"High", medium:"Medium", low:"Low", none:"Not enough history to rate"};
  const COLOR = {high:"#b3261e", medium:"#b06000", low:"#2e7d32", none:"#6b6b6b"};

  function el(tag, attrs = {}, ...kids) {
    const n = document.createElement(tag);
    for (const [k, v] of Object.entries(attrs)) {
      if (v == null) continue;
      if (k === "class") n.className = v; else if (k.startsWith("on")) n.addEventListener(k.slice(2), v); else n.setAttribute(k, v);
    }
    for (const k of kids.flat()) if (k != null) n.append(k instanceof Node ? k : document.createTextNode(String(k)));
    return n;
  }

  async function getJSON(path, fallback) {
    try { const r = await fetch(path); if (!r.ok) throw 0; return await r.json(); }
    catch { if (fallback !== undefined) return fallback; throw new Error("Could not load " + path); }
  }

  async function load() {
    const base = "../site-data/";
    const [meta, areas, streets, drains, results, vision] = await Promise.all([
      getJSON(base + "meta.json"), getJSON(base + "areas.json", []), getJSON(base + "streets.json", []),
      getJSON(base + "drains.json", []), getJSON(base + "results.json", []), getJSON("../vision/results.json", [])]);
    const data = {meta, areas, streets, drains, results: results || [], vision: Array.isArray(vision) ? vision : []};
    data.areaById = Object.fromEntries(areas.map(a => [a.id, a]));
    if (meta.status === "demo") document.getElementById("demo-slot")?.append(el("span", {class:"demo"}, "DEMO DATA: not real"));
    return data;
  }

  function chrome(active) {
    const nav = el("nav", {"aria-label":"Main"}, PAGES.map(([href, label]) =>
      el("a", {href, "aria-current": href === active ? "page" : null}, label)));
    document.body.prepend(
      el("a", {class:"skip", href:"#main"}, "Skip to content"),
      el("header", {class:"site"}, el("a", {class:"brand", href:"index.html"}, "Floodless"), nav, el("span", {id:"demo-slot"})),
      el("div", {class:"notice", role:"note"}, "Floodless shows estimated flood risk for planning. It does not issue flood warnings. For warnings, check ",
        el("a", {href:"https://www.weather.gov/sgx/"}, "the National Weather Service (weather.gov)"), "."));
    const box = el("div", {class:"alerts", role:"status"});
    document.querySelector(".notice").after(box);
    floodAlerts(32.76, -117.13).then(list => box.append(...list.map(alertNote))).catch(() => {});
    document.body.append(el("footer", {}, "Floodless · estimated risk only, not a warning service · ", el("a", {href:"https://www.weather.gov/"}, "weather.gov")));
  }

  // Official flood alerts from the National Weather Service. They are the Weather Service's warnings, not ours.
  async function floodAlerts(lat, lon) {
    const r = await fetch(`https://api.weather.gov/alerts/active?point=${lat.toFixed(2)},${lon.toFixed(2)}`);
    if (!r.ok) throw new Error("alerts");
    return ((await r.json()).features || []).map(f => f.properties || {}).filter(p => /flood/i.test(p.event || ""));
  }
  const alertNote = p => el("p", {class:"alert"},
    el("a", {href:"https://www.weather.gov/sgx/"}, `National Weather Service: ${p.event}. ${p.headline || ""}`));

  const badge = (level, prefix = "") => el("span", {class:"badge " + level}, `${ICON[level] || ""} ${prefix}${WORD[level] || level}`);
  const PAST = {high:"many", medium:"some", low:"few"};
  // Confidence is about how many past reports a place has, not how often its rating proved right.
  const conf = (c, label = "Confidence: ") => el("span", {class:"conf"}, `${label}${c} (${PAST[c] || "unknown number of"} past reports)`);
  const severity = (meta, id) => meta.severity_levels.find(s => s.id === id) || {label:id, description:""};

  function stormSelect(meta, onChange) {
    const sel = el("select", {id:"storm"}, meta.storms.map(s => el("option", {value:s.id}, `${s.label} (${s.rain_mm_24h} mm in 24 h)`)));
    const saved = localStorage.getItem("dw-storm");
    sel.value = meta.storms.some(s => s.id === saved) ? saved : meta.storms[Math.min(1, meta.storms.length - 1)].id;
    sel.addEventListener("change", () => { localStorage.setItem("dw-storm", sel.value); onChange(sel.value); });
    return el("div", {}, el("label", {for:"storm"}, "Storm"), sel);
  }

  // MapLibre with OpenFreeMap's light gray vector basemap, so the risk colors stand out.
  function makeMap(id, meta) {
    const map = new maplibregl.Map({container: id, style: "https://tiles.openfreemap.org/styles/positron",
      center: [meta.center[1], meta.center[0]], zoom: 12, maxZoom: 18});
    map.getCanvas().setAttribute("aria-label", document.getElementById(id).getAttribute("aria-label") || "Map");
    return map;
  }
  // Our layers go under the basemap's labels, so street names stay readable.
  const firstLabel = map => map.getStyle().layers.find(l => l.type === "symbol")?.id;
  const colorBy = ["match", ["get", "p"], "high", COLOR.high, "medium", COLOR.medium, "low", COLOR.low, COLOR.none];

  // A tooltip that follows the pointer over the given layers; Escape hides it (WCAG 1.4.13).
  function hoverTip(map, layers, text) {
    const tip = new maplibregl.Popup({closeButton: false, closeOnClick: false, className: "tip", offset: 14, maxWidth: "280px"});
    map.on("mousemove", e => {
      const f = map.queryRenderedFeatures(e.point, {layers: layers.filter(l => map.getLayer(l))})[0];
      map.getCanvas().style.cursor = f ? "pointer" : "";
      if (f) tip.setLngLat(e.lngLat).setText(text(f)).addTo(map); else tip.remove();
    });
    map.getCanvas().addEventListener("mouseleave", () => tip.remove());
    document.addEventListener("keydown", e => { if (e.key === "Escape") tip.remove(); });
  }

  function legend(prefix) {
    return el("div", {class:"legend", "aria-hidden":"true"}, ["high","medium","low"].map(l => badge(l, prefix)));
  }

  function factsTable(facts) {
    const rows = [["times_cleaned","Cleaned out by City crews"],["reports_12mo","Flooding reports, past 12 months"],["reports_total","Flooding reports, all years"],
      ["tree_count","Street trees nearby"],["elevation_m","Elevation (m)"],["debris_score","Photo debris score"]];
    const shown = rows.filter(([k]) => facts && facts[k] != null);
    if (!shown.length) return el("p", {class:"muted"}, "No facts recorded.");
    return el("table", {}, el("tbody", {}, shown.map(([k, label]) => el("tr", {}, el("th", {scope:"row"}, label), el("td", {}, k === "times_cleaned" ? `${facts[k]} of 2 years (2021-23)` : facts[k])))));
  }

  function qs(name) { return new URLSearchParams(location.search).get(name); }
  function failed(err) { document.getElementById("main").append(el("p", {class:"panel"}, "Sorry, the data could not be loaded. " + err.message)); }

  return {el, load, getJSON, chrome, floodAlerts, alertNote, badge, conf, severity, stormSelect, makeMap, firstLabel, colorBy, hoverTip, legend, factsTable, qs, failed, COLOR, WORD, ICON};
})();
