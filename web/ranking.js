// Shared drain ranking for the crews and route pages.
function rankDrains(D, storm, area) {
  const order = {high: 0, medium: 1, low: 2};
  return D.drains.filter(d => !area || d.area_id === area)
    .sort((a, b) => order[a.by_storm[storm].priority] - order[b.by_storm[storm].priority]
      || b.by_storm[storm].score - a.by_storm[storm].score);
}
function fillAreas(D, sel) {
  [...D.areas].sort((a, b) => a.name.localeCompare(b.name, undefined, {numeric: true}))
    .forEach(a => sel.append(DW.el("option", {value: a.id}, a.name)));
}
