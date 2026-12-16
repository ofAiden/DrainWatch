DW.chrome("crews.html");
DW.load().then(D => {
  const {el} = DW;
  let storm, top = false;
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
    map.addSource("drains", {type: "geojson", data: {type: "FeatureCollection", features: []}});
    map.addLayer({id: "drains", type: "circle", source: "drains", paint: {"circle-radius": ["match", ["get", "p"], "high", 9, "medium", 6, 4],
      "circle-color": DW.colorBy, "circle-opacity": .95, "circle-stroke-color": "#fff", "circle-stroke-width": 1.5}}, DW.firstLabel(map));
    DW.hoverTip(map, ["drains"], f => f.properties.tip);
    map.on("click", "drains", e => { location.href = e.features[0].properties.href; });
  });
  areaSel.addEventListener("change", () => { top = false; draw(true); });
  const orderSel = document.getElementById("order");
  orderSel.addEventListener("change", () => draw(true));
  const btn = document.getElementById("top20");
  btn.addEventListener("click", () => { top = !top; draw(true); });

  function draw(fit) {
    const all = rankDrains(D, storm, areaSel.value, orderSel.value), shown = top ? all.slice(0, 20) : all;
    btn.textContent = top ? "Show all drains" : "Top 20 to inspect";
    btn.setAttribute("aria-pressed", String(top));
    document.getElementById("listhead").textContent = `${top ? "Top 20" : "Ranked"} drains (${shown.length})`;
    document.getElementById("routelink").href =
      `route.html?storm=${encodeURIComponent(storm)}&area=${encodeURIComponent(areaSel.value)}&top=${top ? 20 : 9999}`;
    const list = document.getElementById("list");
    list.replaceChildren(); features = [];
    shown.forEach((d, i) => {
      const r = d.by_storm[storm], href = `drain.html?id=${encodeURIComponent(d.id)}&storm=${encodeURIComponent(storm)}`;
      list.append(el("li", {}, el("a", {href}, d.name), " ", DW.badge(r.priority), el("br"),
        el("span", {class: "muted"}, `${hoodOf(D, d)} · score ${r.score} · `), DW.conf(d.confidence), el("br"),
        el("span", {style: "font-size:.9rem"}, r.reasons[0])));
      features.push({type: "Feature", properties: {p: r.priority, href, tip: `#${i + 1} ${d.name}: ${DW.WORD[r.priority]} flood risk`},
        geometry: {type: "Point", coordinates: [d.lon, d.lat]}});
    });
    // the highest-risk drains are drawn last, on top
    const drawn = features.slice().reverse();
    loaded.then(() => map.getSource("drains").setData({type: "FeatureCollection", features: drawn}));
    if (fit && shown.length) map.fitBounds(shown.reduce((b, d) => b.extend([d.lon, d.lat]), new maplibregl.LngLatBounds()), {maxZoom: 15, padding: 30});
  }
  draw(true);
}).catch(DW.failed);
