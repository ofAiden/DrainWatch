DW.chrome("drain.html");
DW.load().then(D => {
  const {el} = DW;
  const box = document.getElementById("detail"), d = D.drains.find(x => x.id === DW.qs("id"));
  if (!d) return box.append(el("p", {class: "panel"}, "Drain not found. ", el("a", {href: "crews.html"}, "See the ranked list.")));
  const storms = D.meta.storms, sid = storms.some(s => s.id === DW.qs("storm")) ? DW.qs("storm") : storms[0].id;
  const s = storms.find(x => x.id === sid), r = d.by_storm[sid], sev = DW.severity(D.meta, r.severity);
  const hood = D.areaById[d.area_id]?.name || "";
  document.title = d.name + " · Floodless";
  document.getElementById("crumb").textContent = d.name;

  const url = d.facts?.photo_url;
  const photo = url && /^(https?:\/\/|\.\.?\/)/.test(url)
    ? el("figure", {class: "photo"}, el("img", {src: url, alt: `Photo of ${d.name}`, loading: "lazy"}))
    : el("p", {class: "photo none"}, "No photo of this drain yet.");

  box.append(
    el("h1", {}, d.name),
    el("p", {class: "where"}, `${hood ? hood + ", " : ""}${d.lat.toFixed(5)}, ${d.lon.toFixed(5)}`),
    el("div", {class: "drain-top"}, photo,
      el("section", {class: "card", "aria-labelledby": "now"},
        el("h2", {id: "now"}, s.label, el("span", {class: "muted"}, ` (${s.rain_mm_24h} mm of rain in 24 hours)`)),
        el("p", {class: "verdict"}, el("span", {class: "verdict-label"}, "Flood risk"), DW.badge(r.priority)),
        el("dl", {class: "facts"},
          el("dt", {}, "Deep water in a heavy storm"), el("dd", {}, el("strong", {}, sev.label), el("span", {class: "muted"}, sev.description)),
          el("dt", {}, "Confidence"), el("dd", {}, DW.conf(d.confidence, "")),
          el("dt", {}, "Ranking"), el("dd", {}, `${r.score} of 100`, el("span", {class: "muted"}, "Compares drains with each other. It is not a chance of flooding."))),
        el("h3", {}, "Why"), el("ul", {class: "reasons"}, r.reasons.map(t => el("li", {}, t))))),
    el("h2", {}, "Every storm"),
    el("div", {class: "scroll", tabindex: "0", role: "region", "aria-label": "Flood risk for every storm"}, el("table", {},
      el("thead", {}, el("tr", {}, ["Storm", "Flood risk", "Deep water in a heavy storm", "Ranking"].map(h => el("th", {scope: "col"}, h)))),
      el("tbody", {}, storms.map(x => {
        const rx = d.by_storm[x.id];
        return el("tr", {class: x.id === sid ? "selected" : null},
          el("th", {scope: "row"}, x.id === sid ? [x.label, " (shown above)"]
            : el("a", {href: `drain.html?id=${encodeURIComponent(d.id)}&storm=${encodeURIComponent(x.id)}`}, x.label)),
          el("td", {}, DW.badge(rx.priority)), el("td", {}, DW.severity(D.meta, rx.severity).label), el("td", {}, `${rx.score} of 100`));
      })))),
    el("h2", {}, "Facts"), DW.factsTable(d.facts),
    el("p", {}, el("a", {href: `route.html?storm=${encodeURIComponent(sid)}&area=${encodeURIComponent(D.areaById[d.area_id]?.neighborhood || "")}`}, "Plan a route through this neighborhood")));
}).catch(DW.failed);
