/* ---------------- event helpers ---------------- */
const isLive = m => !m.finished && m.maps.length > 0;
const winnerOf = m => m.finished ? (m.w1 > m.w2 ? m.t1 : m.t2) : null;
const groupKey = st => st.replace(/,?\s*round \d+$/i, "").replace(/\s*Round \d+.*$/, "").trim() || "Group stage";

function groupTables(e) {
  const groups = {};
  for (const m of e.matches) {
    if (m.kind !== "groups" || !m.t1 || !m.t2) continue;
    const g = groups[groupKey(m.stage)] = groups[groupKey(m.stage)] || {};
    for (const t of [m.t1, m.t2]) g[t] = g[t] || { team: t, w: 0, l: 0, mw: 0, ml: 0 };
    if (!m.finished) continue;
    const w = winnerOf(m), l = w === m.t1 ? m.t2 : m.t1;
    g[w].w++; g[l].l++;
    g[m.t1].mw += m.w1; g[m.t1].ml += m.w2; g[m.t2].mw += m.w2; g[m.t2].ml += m.w1;
  }
  return Object.entries(groups).map(([name, g]) => [name, Object.values(g).sort((a, b) => b.w - a.w || a.l - b.l || (b.mw - b.ml) - (a.mw - a.ml) || (T[b.team]?.elo || 0) - (T[a.team]?.elo || 0))]);
}

function lineupOf(team, e) {
  const part = e && e.participants.find(p => p.team === team);
  const current = new Set((T[team]?.roster || []).map(p => p.id.toLowerCase()));
  const person = (id, extra) => {
    const p = DATA.players[id.toLowerCase()] || { id, name: "", flag: "", igl: false };
    return { ...p, id: p.id || id, ...extra };
  };
  if (part && (part.players.length || part.coach.length)) {
    const fresh = e.status !== "finished";
    return {
      source: "event",
      players: part.players.map(id => person(id, { standin: fresh && current.size > 0 && !current.has(id.toLowerCase()) })),
      coach: part.coach.map(id => person(id, {})),
      subs: part.subs.map(id => person(id, {})),
    };
  }
  const r = T[team]?.roster || [];
  return { source: "current", players: r.filter(p => !p.coach).map(p => person(p.id, {})), coach: r.filter(p => p.coach).map(p => person(p.id, {})), subs: [] };
}

