DW.chrome("how.html");
DW.load().then(D => {
  const {el} = DW;
  D.meta.severity_levels.forEach(s => document.getElementById("levels").append(el("li", {}, el("strong", {}, s.label), ": ", s.description)));
  D.meta.storms.forEach(s => document.getElementById("storms").append(el("li", {}, `${s.label}: ${s.rain_mm_24h} mm of rain in 24 hours`)));
  (D.meta.caveats || []).forEach(c => document.getElementById("caveats").append(el("li", {}, c)));
  const box = document.getElementById("results");
  const fmt = v => v == null ? "—" : typeof v === "number" ? +v.toFixed(3) : v;
  function table(title, rows) {
    box.append(el("h3", {}, title));
    if (!rows.length) return box.append(el("p", {class: "muted"}, "Not tested yet. Results will appear here once testing is done."));
    box.append(el("div", {style: "overflow-x:auto", tabindex: "0", role: "region", "aria-label": title}, el("table", {},
      el("thead", {}, el("tr", {}, ["Test", "Model", "Measure", "Value", "Range (95%)", "Count"].map(h => el("th", {scope: "col"}, h)))),
      el("tbody", {}, rows.map(r => el("tr", {}, el("td", {}, r.test), el("td", {}, r.model), el("td", {}, r.metric), el("td", {}, fmt(r.value)),
        el("td", {}, r.ci_low == null || r.ci_high == null ? "—" : `${fmt(r.ci_low)} to ${fmt(r.ci_high)}`), el("td", {}, fmt(r.n))))))));
  }
  table("Flood-risk model (tested on neighborhoods it never saw)", D.results);
  if (D.vision.length) table("Photo model (tested on culvert photos, not San Diego drains)", D.vision);
}).catch(DW.failed);
