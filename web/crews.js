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
  const map = DW.makeMap("map", D.meta), layer = L.layerGroup().addTo(map);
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
    list.replaceChildren(); layer.clearLayers();
    shown.forEach((d, i) => {
      const r = d.by_storm[storm], href = `drain.html?id=${encodeURIComponent(d.id)}&storm=${encodeURIComponent(storm)}`;
      list.append(el("li", {}, el("a", {href}, d.name), " ", DW.badge(r.priority), el("br"),
        el("span", {class: "muted"}, `${hoodOf(D, d)} · score ${r.score} · `), DW.conf(d.confidence), el("br"),
        el("span", {style: "font-size:.9rem"}, r.reasons[0])));
      L.circleMarker([d.lat, d.lon], {radius: {high: 9, medium: 6, low: 4}[r.priority], color: "#fff", weight: 1.5,
        fillColor: DW.COLOR[r.priority], fillOpacity: .95})
        .bindTooltip(`#${i + 1} ${d.name}: ${DW.WORD[r.priority]} flood risk`)
        .on("click", () => { location.href = href; }).addTo(layer);
    });
    if (fit && shown.length) map.fitBounds(shown.map(d => [d.lat, d.lon]), {maxZoom: 16, padding: [20, 20]});
  }
  draw(true);
}).catch(DW.failed);
