DW.chrome("route.html");
DW.load().then(D => {
  const {el} = DW;
  const areaSel = document.getElementById("area"), topSel = document.getElementById("top");
  fillAreas(D, areaSel);
  if (D.areaById[DW.qs("area")]) areaSel.value = DW.qs("area");
  if ([...topSel.options].some(o => o.value === DW.qs("top"))) topSel.value = DW.qs("top");
  document.getElementById("controls").prepend(DW.stormSelect(D.meta, build));
  const stormSel = document.getElementById("storm");
  if (D.meta.storms.some(s => s.id === DW.qs("storm"))) stormSel.value = DW.qs("storm");

  const km = (a, b) => {
    const t = Math.PI / 180, dl = (b.lat - a.lat) * t, dn = (b.lon - a.lon) * t;
    const h = Math.sin(dl / 2) ** 2 + Math.cos(a.lat * t) * Math.cos(b.lat * t) * Math.sin(dn / 2) ** 2;
    return 2 * 6371 * Math.asin(Math.sqrt(h));
  };
  let route = [];
  function build() {
    const storm = stormSel.value, left = rankDrains(D, storm, areaSel.value).slice(0, +topSel.value);
    route = left.length ? [{d: left.shift(), km: 0}] : [];
    while (left.length) {   // nearest-neighbour driving order from the top-priority drain
      const last = route[route.length - 1].d;
      let bi = 0;
      left.forEach((d, i) => { if (km(last, d) < km(last, left[bi])) bi = i; });
      route.push({km: km(last, left[bi]), d: left.splice(bi, 1)[0]});
    }
    const tb = document.getElementById("rows");
    tb.replaceChildren();
    route.forEach(({d, km: k}, i) => {
      const r = d.by_storm[storm];
      tb.append(el("tr", {}, el("td", {}, i + 1),
        el("td", {}, el("a", {href: `drain.html?id=${encodeURIComponent(d.id)}&storm=${encodeURIComponent(storm)}`}, d.name)),
        el("td", {}, D.areaById[d.area_id]?.name || ""), el("td", {}, DW.badge(r.priority)), el("td", {}, r.score),
        el("td", {}, `${d.lat.toFixed(5)}, ${d.lon.toFixed(5)}`), el("td", {}, i ? `${k.toFixed(2)} km` : "start")));
    });
    if (!route.length) tb.append(el("tr", {}, el("td", {colspan: 7}, "No drains match.")));
  }
  [areaSel, topSel].forEach(s => s.addEventListener("change", build));
  document.getElementById("print").addEventListener("click", () => window.print());
  document.getElementById("csv").addEventListener("click", () => {
    const storm = stormSel.value;
    const q = v => { let s = String(v ?? ""); if (/^[=+\-@]/.test(s)) s = "'" + s; return `"${s.replace(/"/g, '""')}"`; };
    const lines = [["stop", "drain_id", "name", "area", "priority", "score", "lat", "lon", "km_from_last", "top_reason"].join(",")];
    route.forEach(({d, km: k}, i) => {
      const r = d.by_storm[storm];
      lines.push([i + 1, d.id, d.name, D.areaById[d.area_id]?.name, r.priority, r.score, d.lat, d.lon, k.toFixed(2), r.reasons[0]].map(q).join(","));
    });
    const a = el("a", {href: URL.createObjectURL(new Blob([lines.join("\r\n")], {type: "text/csv"})), download: `drainwatch-route-${storm}.csv`});
    document.body.append(a); a.click(); a.remove();
  });
  build();
}).catch(DW.failed);
