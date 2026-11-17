/* ================= FE-B: #rankings and #p-<player> ================= */
// a player's page link; the key is the lowercase handle (DATA.players / DATA.stats.players)
function pkey(id) { return String(id || "").toLowerCase(); }
// a player's name links to their HLTV profile (DATA.players[k].hltv = "<id>/<slug>", from
// data/hltv_players.json); a player without a known profile gets an HLTV search for the handle
function phref(id) {
  const p = own(DATA.players, pkey(id)) || {}, h = p.hltv;
  return h ? `https://www.hltv.org/player/${h}` : `https://www.hltv.org/search?query=${encodeURIComponent(p.id || id)}`;
}
// the attributes of a link to that profile (a new tab; HLTV is another site)
const pext = id => { const u = extHref(phref(id), "hltv"); return u ? `href="${esc(u)}" target="_blank" rel="noopener"` : ""; };
function plink(id, cls = "") {
  const k = pkey(id);
  if (!k) return `<span class="${cls}">${esc(id)}</span>`;
  return `<a class="plink ${cls}" ${pext(id)} title="${esc(id)} on HLTV">${esc(id)}</a>`;
}
// the ranking pages through its teams; page = rows that fit above the footer (rkFit, desktop) or 15 cards (phones)
const rkUi = { off: 0, page: 15 };
const rkEloRank = () => Object.fromEntries(((DATA.stats || {}).elo_rank || []).map(r => [r[0], r[2]]));
const rkMove = (now, then) => then == null ? `<span class="rk-mv new" title="Not ranked 30 days ago">NEW</span>`
  : then > now ? `<span class="rk-mv up" title="Up from #${then} 30 days ago">▲${then - now}</span>`
  : then < now ? `<span class="rk-mv dn" title="Down from #${then} 30 days ago">▼${now - then}</span>`
  : `<span class="rk-mv eq" title="Same rank as 30 days ago">–</span>`;
function rkSpark(pts) {
  if (!pts || pts.length < 2) return `<span class="dim">-</span>`;
  const W = 96, H = 26, ys = pts.map(p => p[1]), lo = Math.min(...ys), hi = Math.max(...ys), r = hi - lo || 1;
  const xy = pts.map((p, i) => [1 + i * (W - 4) / (pts.length - 1), 3 + (hi - p[1]) * (H - 6) / r]);
  const up = ys[ys.length - 1] >= ys[0], [lx, ly] = xy[xy.length - 1];
  return `<svg class="rk-sp ${up ? "up" : "dn"}" viewBox="0 0 ${W} ${H}" role="img" aria-label="Elo from ${ys[0]} to ${ys[ys.length - 1]} over the last year"><polyline points="${xy.map(([a, b]) => `${a.toFixed(1)},${b.toFixed(1)}`).join(" ")}" fill="none" stroke-width="1.6" stroke-linejoin="round"/><circle cx="${lx.toFixed(1)}" cy="${ly.toFixed(1)}" r="2.2"/></svg>`;
}
function rkHead() {
  return pageHead("Rankings");
}
function rkElo() {
  const S = DATA.stats || {}, rows = S.elo_rank || [];
  if (!rows.length) return `<section class="ho-p"><p class="empty">No Elo ranking in this build.</p></section>`;
  const pg = rkUi.page, off = rkUi.off = Math.min(rkUi.off, Math.max(0, Math.floor((rows.length - 1) / pg) * pg));
  const shown = rows.slice(off, off + pg);
  const body = shown.map(([t, elo, now, then]) => {
    const st = (S.teams || {})[t] || {}, tm = T[t] || {};
    let f = `<span class="dim">-</span>`;
    if (tm.form30 != null && tm.n30) { const w = Math.round(tm.form30 * tm.n30); f = `<span class="${tm.form30 >= .6 ? "win" : tm.form30 < .4 ? "loss" : ""}">${w}-${tm.n30 - w}</span> <span class="dim">${pct(tm.form30)}</span>`; }
    const sk = st.streak && st.streak[1] ? `<span class="${st.streak[0] === "W" ? "win" : "loss"}">${st.streak[0]}${st.streak[1]}</span>` : `<span class="dim">-</span>`;
    const pk = st.peak ? `<span title="Best weekly rank, ${fmtDate(st.peak[1])}">#${st.peak[0]}</span> <span class="dim">${MONTHS[dObj(st.peak[1]).getUTCMonth()]} ${String(dObj(st.peak[1]).getUTCFullYear()).slice(2)}</span>` : `<span class="dim">-</span>`;
    const pl = (tm.roster || []).filter(p => !p.coach).slice(0, 5).map(p => plink((DATA.players[pkey(p.id)] || {}).id || p.id)).join("");
    return `<tr><td class="n rk-r">${now}</td><td class="rk-m">${rkMove(now, then)}</td><td class="rk-t">${tlink(t)}</td><td class="n rk-e">${elo}</td>
      <td class="n">${f}</td><td class="rk-spc">${rkSpark(st.elo)}</td><td class="n">${sk}</td><td class="n">${pk}</td><td class="rk-pl">${pl || `<span class="dim">-</span>`}</td></tr>`;
  }).join("");
  // phone: one card per team (rank and move, team, Elo and form); the whole card opens the team page
  const list = shown.map(([t, elo, now, then]) => {
    const tm = T[t] || {}, w = tm.form30 != null && tm.n30 ? Math.round(tm.form30 * tm.n30) : null;
    const fm = w == null ? `<span class="dim" title="No series in the last 30 days">0-0 30d</span>` : `<span title="Series won and lost, last 30 days"><span class="${tm.form30 >= .6 ? "win" : tm.form30 < .4 ? "loss" : ""}">${w}-${tm.n30 - w}</span> <span class="dim">30d</span></span>`;
    const inner = `<span class="rk-c-r${now <= 3 ? " top" : ""}"><b>${now}</b>${rkMove(now, then)}</span>${logo(t, "sm")}
      <span class="rk-c-n">${esc(t)}</span>
      <span class="rk-c-e"><b>${elo}</b>${fm}</span>`;
    return `<li>${T[t] ? `<a class="rk-c" href="#t-${T[t].slug}">${inner}</a>` : `<span class="rk-c">${inner}</span>`}</li>`;
  }).join("");
  const pager = rows.length > pg ? `<span class="ho-pg" role="group" aria-label="Page through the teams"><span class="rk-cnt">${off + 1}–${Math.min(off + pg, rows.length)} of ${rows.length}</span><button type="button" data-rkpg="-1" aria-label="Higher-ranked teams"${off <= 0 ? " disabled" : ""}>${HI.prev}</button><button type="button" data-rkpg="1" aria-label="Lower-ranked teams"${off + pg >= rows.length ? " disabled" : ""}>${HI.next}</button></span>` : "";
  return `<section class="ho-p rk-p"><div class="ho-h">${HI.bars}<div><h2>Faceoff Elo</h2><p>Movement is against the ranking 30 days ago. Form is the last 30 days; the line is the last year of Elo.</p></div>${pager}</div>
    <div class="tablewrap"><table class="rk-tb"><thead><tr><th class="n">#</th><th></th><th>Team</th><th class="n">Elo</th><th class="n">30-day form</th><th>Last year</th><th class="n">Streak</th><th class="n">Peak</th><th>Lineup</th></tr></thead><tbody>${body}</tbody></table></div>
    <ol class="rk-ls">${list}</ol></section>`;
}
function viewRankings() {
  return `<div class="rk">${rkHead()}${rkElo()}</div>`;
}

/* player page */
function plCurrentTeam(key) {
  for (const n of NAMES) if ((T[n].roster || []).some(p => !p.coach && pkey(p.id) === key)) return n;
  return null;
}
function viewPlayer(raw) {
  const key = pkey(raw), S = DATA.stats || {}, d = own(DATA.players, key), st = own(S.players, key);
  const cur = key ? plCurrentTeam(key) : null;
  if (!key || (!d && !st && !cur)) return `<div class="rk"><nav class="crumb"><a href="#rankings">Rankings</a><span>/</span><span>Player</span></nav>
    <section class="ho-p"><p class="empty">We have no player called “${esc(raw)}” in the data. Try the search box, or open a team's page to see its lineup.</p><p><a class="btn" href="#rankings">Rankings</a></p></section></div>`;
  const handle = d?.id || (cur && (T[cur].roster.find(p => pkey(p.id) === key) || {}).id) || raw;
  const teams = st?.teams || [];
  const n = st?.n || 0, w = st?.w || 0, mw = teams.reduce((s, x) => s + (x.mw || 0), 0), ml = teams.reduce((s, x) => s + (x.ml || 0), 0);
  const from = teams.length ? teams.map(x => x.from).sort()[0] : null, to = teams.length ? teams.map(x => x.to).sort().slice(-1)[0] : null;
  const yrs = from ? (from.slice(0, 4) === to.slice(0, 4) ? from.slice(0, 4) : `${from.slice(0, 4)}–${to.slice(0, 4)}`) : "-";
  const tile = (v, l, c = "") => `<div><dd class="${c}">${v}</dd><dt>${l}</dt></div>`;
  const wr = n ? w / n : null;
  const head = `<section class="ho-p pl-hd">
    <div class="pl-id">${d?.flag ? flag(d.flag) : ""}<div><h1 class="cond">${esc(handle)}${d?.igl ? ` <span class="pl-igl">IGL</span>` : ""}</h1><p>${esc(d?.name || "Real name not in the data")}</p></div></div>
    ${cur ? `<a class="pl-team" href="#t-${T[cur].slug}">${logo(cur, "md")}<span><small>Current team</small><b>${esc(cur)}</b></span></a>` : `<span class="pl-team"><span><small>Current team</small><b class="dim">None listed</b></span></span>`}
    <dl class="tz-st pl-st">${tile(n || "-", "Series")}${tile(wr == null ? "-" : pct(wr, 1), "Series won", wr == null ? "" : wr >= .55 ? "win" : wr < .45 ? "loss" : "")}${tile(mw + ml ? `${mw}-${ml}` : "-", "Maps won-lost")}${tile(st?.ev ?? "-", "Events")}${tile(yrs, "Years active")}</dl></section>`;
  // team history on a date axis
  let hist = "";
  if (teams.length) {
    const end = S.as_of || DATA.as_of, t0 = dObj(from).getTime(), t1 = Math.max(dObj(end).getTime(), dObj(to).getTime()), span = t1 - t0 || 1;
    const x = s => (dObj(s).getTime() - t0) / span * 100;
    const years = []; for (let y = +from.slice(0, 4) + 1; y <= +end.slice(0, 4); y++) years.push(y);
    const ticks = years.map(y => `<span class="pl-tick" style="left:${x(`${y}-01-01`).toFixed(2)}%">${y}</span>`).join("");
    const grid = years.map(y => `<i style="left:${x(`${y}-01-01`).toFixed(2)}%"></i>`).join("");
    hist = `<section class="ho-p"><div class="ho-h">${HI.clock}<div><h2>Team history <small>${teams.length} ${teams.length === 1 ? "team" : "teams"}</small></h2><p>Each bar runs from the first to the last series with that team in the data (since 2024). The figure is the series record.</p></div></div>
      <div class="pl-tl"><div class="pl-row pl-ax"><span></span><div class="pl-axt"><span class="pl-tick s">${fmtDay(from)} ${from.slice(0, 4)}</span>${ticks}</div></div>
      ${teams.map(s => { const a = x(s.from), b = x(s.to), wd = Math.max(b - a, .6); return `<div class="pl-row"><span class="pl-rt">${T[s.team] ? `<a class="tlink" href="#t-${T[s.team].slug}">${logo(s.team, "sm")}<span>${esc(s.team)}</span></a>` : `<span class="tlink">${logo(s.team, "sm")}<span>${esc(s.team)}</span></span>`}</span>
        <div class="pl-trk">${grid}<b style="left:${a.toFixed(2)}%;width:${wd.toFixed(2)}%" title="${esc(`${s.team}: ${fmtDate(s.from)} to ${fmtDate(s.to)}, ${s.w}-${s.n - s.w} in series`)}"></b>
        <span class="pl-lab${wd > 12 ? " in" : ""}" style="${wd > 12 ? `right:${(100 - a - wd + .6).toFixed(2)}%` : a + wd > 88 ? `right:${(100 - a + .8).toFixed(2)}%` : `left:${(a + wd + .8).toFixed(2)}%`}">${s.w}-${s.n - s.w}</span></div></div>`; }).join("")}</div></section>`;
  }
  const stints = teams.length ? `<section class="ho-p"><div class="ho-h">${ICON.roster}<div><h2>Stints <small>newest first</small></h2></div></div>
    <div class="tablewrap"><table class="rk-tb"><thead><tr><th>Team</th><th>From</th><th>To</th><th class="n">Series</th><th class="n">W-L</th><th class="n">Win %</th><th class="n">Maps</th></tr></thead><tbody>
    ${teams.map((s, i) => `<tr><td class="rk-t">${tlink(s.team)}</td><td>${fmtDate(s.from)}</td><td>${i === 0 && s.team === cur ? `<span class="win">NOW</span>` : fmtDate(s.to)}</td><td class="n">${s.n}</td><td class="n">${s.w}-${s.n - s.w}</td><td class="n">${s.n ? pct(s.w / s.n, 1) : "-"}</td><td class="n">${s.mw}-${s.ml}</td></tr>`).join("")}</tbody></table></div></section>` : "";
  const person = k => { const p = DATA.players[k] || {}; return `<li>${flag(p.flag)}${plink(p.id || k)}<span class="dim">${esc(p.name || "")}</span>`; };
  const mates = (st?.mates || []).length ? `<section class="ho-p"><div class="ho-h">${ICON.lineups}<div><h2>Top teammates <small>series together</small></h2></div></div>
    <ul class="pl-ml">${st.mates.map(([k, c]) => `${person(k)}<b>${c}</b></li>`).join("")}</ul></section>` : "";
  const now = cur ? (T[cur].roster || []).filter(p => !p.coach && pkey(p.id) !== key) : [];
  const lu = cur ? `<section class="ho-p"><div class="ho-h">${ICON.roster}<div><h2>Current lineup <small>${esc(cur)}</small></h2></div></div>
    <ul class="pl-ml">${now.map(p => `${person(pkey(p.id))}${(DATA.players[pkey(p.id)] || {}).igl ? `<span class="pl-igl">IGL</span>` : "<b></b>"}</li>`).join("") || `<li class="empty">No teammates listed.</li>`}</ul></section>` : "";
  return `<div class="rk pl">
    <nav class="crumb"><a href="#rankings">Rankings</a><span>/</span>${cur ? `<a href="#t-${T[cur].slug}">${esc(cur)}</a><span>/</span>` : ""}<span>${esc(handle)}</span></nav>
    ${head}
    ${st ? "" : `<section class="ho-p"><p class="empty">No series with a known lineup for ${esc(handle)} in the data yet.</p></section>`}
    ${hist}
    ${stints}
    ${lu || mates ? `<div class="pl-grid">${lu}${mates}</div>` : ""}
  </div>`;
}
/* ================= end FE-B ================= */


// the Rankings pager
on("click", "[data-rkpg]", (e, rkp) => { if (rkp.disabled) return; rkUi.off = Math.max(0, rkUi.off + +rkp.dataset.rkpg * rkUi.page); rerender(); return true; });
