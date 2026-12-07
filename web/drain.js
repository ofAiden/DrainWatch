DW.chrome("drain.html");
DW.load().then(D => {
  const {el} = DW;
  const box = document.getElementById("detail"), d = D.drains.find(x => x.id === DW.qs("id"));
  if (!d) return box.append(el("p", {class: "panel"}, "Drain not found. ", el("a", {href: "crews.html"}, "See the ranked list.")));
  const storms = D.meta.storms, sid = storms.some(s => s.id === DW.qs("storm")) ? DW.qs("storm") : storms[0].id;
  document.title = d.name + " · DrainWatch";
  box.append(el("h1", {}, d.name),
    el("p", {class: "muted"}, `${D.areaById[d.area_id]?.name || ""} · ${d.lat.toFixed(5)}, ${d.lon.toFixed(5)} · `, DW.conf(d.confidence)));
  const url = d.facts?.photo_url;
  if (url && /^(https?:\/\/|\.\.?\/)/.test(url)) {
    box.append(el("img", {src: url, alt: `Photo of ${d.name}`, loading: "lazy", style: "max-width:100%;max-height:360px;border-radius:6px"}));
  } else box.append(el("p", {class: "muted"}, "No photo of this drain yet."));
  box.append(el("h2", {}, "Flood risk by storm"));
  for (const s of storms) {
    const r = d.by_storm[s.id], sev = DW.severity(D.meta, r.severity);
    box.append(el("section", {class: "panel", style: "margin-bottom:10px" + (s.id === sid ? ";border:2px solid #0b57d0" : "")},
      el("h3", {style: "margin-top:0"}, s.label, " ", DW.badge(r.priority, "Flood risk: ")),
      el("p", {}, `Deep water in a heavy storm: ${sev.label}. ${sev.description} Score ${r.score} of 100 (a ranking, not a chance of flooding).`),
      el("p", {style: "margin-bottom:0"}, "Why:"), el("ul", {}, r.reasons.map(t => el("li", {}, t)))));
  }
  box.append(el("h2", {}, "Facts"), DW.factsTable(d.facts));
}).catch(DW.failed);
