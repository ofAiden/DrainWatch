DW.chrome("crews.html");
DW.load().then(D => {
  const {el} = DW;
  let storm, top = false, shown = [];
  const areaSel = document.getElementById("area");
  fillAreas(D, areaSel);
  if (neighborhoods(D).includes(DW.qs("area"))) areaSel.value = DW.qs("area");
  document.getElementById("controls").prepend(DW.stormSelect(D.meta, s => { storm = s; draw(); }));
  storm = document.getElementById("storm").value;
  document.getElementById("legend").append(DW.legend("Flood risk: "));
  const map = DW.makeMap("map", D.meta);
  map.addControl(new maplibregl.NavigationControl({showCompass: false}), "top-left");
  let features = [];
  const loaded = new Promise(ok => map.on("load", ok)).then(() => {
    const before = DW.firstLabel(map);
    map.addSource("drains", {type: "geojson", data: {type: "FeatureCollection", features: []}});
    map.addLayer({id: "drains", type: "circle", source: "drains", paint: {"circle-radius": ["match", ["get", "p"], "high", 9, "medium", 6, 4],
      "circle-color": DW.colorBy, "circle-opacity": .95, "circle-stroke-color": "#fff", "circle-stroke-width": 1.5}}, before);
    // a ring around the drain chosen in the list
    map.addLayer({id: "chosen", type: "circle", source: "drains", filter: ["==", ["get", "k"], -1],
      paint: {"circle-radius": 14, "circle-color": "rgba(0,0,0,0)", "circle-stroke-color": "#16202a", "circle-stroke-width": 3}}, before);
    DW.hoverTip(map, ["drains"], f => f.properties.tip);
    map.on("click", "drains", e => { location.href = e.features[0].properties.href; });
  });
  function choose(k) {
    loaded.then(() => {
      map.setFilter("chosen", ["==", ["get", "k"], k ?? -1]);
      const d = shown[k];
      if (d && !map.getBounds().contains([d.lon, d.lat])) map.easeTo({center: [d.lon, d.lat]});
    });
  }

  areaSel.addEventListener("change", () => { top = false; draw(true); });
  const orderSel = document.getElementById("order");
  orderSel.addEventListener("change", () => draw(true));
  const btn = document.getElementById("top20");
  btn.addEventListener("click", () => { top = !top; draw(true); });

  function draw(fit) {
    const all = rankDrains(D, storm, areaSel.value, orderSel.value);
    shown = top ? all.slice(0, 20) : all;
    btn.textContent = top ? "Show all drains" : "Top 20 to inspect";
    btn.setAttribute("aria-pressed", String(top));
    document.getElementById("listhead").textContent = `${top ? "Top 20" : "Ranked"} drains (${shown.length})`;
    const count = l => shown.filter(d => d.by_storm[storm].priority === l).length;
    const label = D.meta.storms.find(s => s.id === storm).label.toLowerCase();
    document.getElementById("summary").replaceChildren(`${shown.length} drains in ${areaSel.value || "all neighborhoods"}, ${label}: `,
      ...["high", "medium", "low"].flatMap((l, i) => [i ? ", " : "", DW.badge(l), ` ${count(l)}`]));
    document.getElementById("routelink").href =
      `route.html?storm=${encodeURIComponent(storm)}&area=${encodeURIComponent(areaSel.value)}&top=${top ? 20 : 9999}`;
    const list = document.getElementById("list");
    list.replaceChildren(); features = [];
    shown.forEach((d, k) => {
      const r = d.by_storm[storm], href = `drain.html?id=${encodeURIComponent(d.id)}&storm=${encodeURIComponent(storm)}`;
      list.append(el("li", {onmouseenter: () => choose(k), onmouseleave: () => choose(null), onfocusin: () => choose(k), onfocusout: () => choose(null)},
        el("div", {class: "rowhead"}, el("a", {href}, d.name), DW.badge(r.priority)),
        el("p", {class: "rowmeta"}, el("span", {}, hoodOf(D, d) || "San Diego"), el("span", {}, `Score ${r.score} of 100`), DW.conf(d.confidence)),
        el("p", {class: "rowwhy"}, r.reasons[0])));
      features.push({type: "Feature", properties: {k, p: r.priority, href, tip: `#${k + 1} ${d.name}: ${DW.WORD[r.priority]} flood risk`},
        geometry: {type: "Point", coordinates: [d.lon, d.lat]}});
    });
    // the highest-risk drains are drawn last, on top
    const drawn = features.slice().reverse();
    loaded.then(() => map.getSource("drains").setData({type: "FeatureCollection", features: drawn}));
    if (fit && shown.length) map.fitBounds(shown.reduce((b, d) => b.extend([d.lon, d.lat]), new maplibregl.LngLatBounds()), {maxZoom: 15, padding: 30});
  }
  draw(true);
}).catch(DW.failed);
