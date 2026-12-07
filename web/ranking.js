// Shared drain ranking for the crews and route pages.
// The menus list neighborhoods: a drain's neighborhood is areaById[drain.area_id].neighborhood.
function hoodOf(D, d) { return D.areaById[d.area_id]?.neighborhood || ""; }
// order "cleaned": drains City crews cleaned out most often first, then by flood risk score.
function rankDrains(D, storm, hood, order = "risk") {
  const level = {high: 0, medium: 1, low: 2}, cleaned = d => d.facts?.times_cleaned ?? 0;
  return D.drains.filter(d => !hood || hoodOf(D, d) === hood)
    .sort((a, b) => (order === "cleaned" ? cleaned(b) - cleaned(a) : 0)
      || (order === "cleaned" ? 0 : level[a.by_storm[storm].priority] - level[b.by_storm[storm].priority])
      || b.by_storm[storm].score - a.by_storm[storm].score);
}
function neighborhoods(D) {
  return [...new Set(D.drains.map(d => hoodOf(D, d)).filter(Boolean))].sort((a, b) => a.localeCompare(b));
}
function fillAreas(D, sel) {
  neighborhoods(D).forEach(n => sel.append(DW.el("option", {value: n}, n)));
}
