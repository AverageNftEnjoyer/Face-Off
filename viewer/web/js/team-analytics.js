/* ================= FE-C: team page helpers and the matchup Analytics tab ================= */
/* All counts come from DATA.stats (viewer/stats_build.py); nothing here estimates. */
const scT = n => ((DATA.stats || {}).teams || {})[n] || null;
const tcPct = (k, n, d = 0) => n ? (k / n * 100).toFixed(d) + "%" : "-";
const tcSign = v => v > 0 ? `+${v}` : `${v}`;
const tcRange = (f, t) => f === t ? fmtDate(f) : `${fmtDate(f)} to ${fmtDate(t)}`;
const tcHandle = k => (DATA.players[k] || {}).id || k;
function tcEloRank(n) {
  const r = ((DATA.stats || {}).elo_rank || []).find(x => x[0] === n);
  return r ? { elo: r[1], now: r[2], ago: r[3] } : null;
}
// a team name with its logo, linked to its page when it has one
const tcTeam = (n, short = false) => T[n] ? `<a class="tc-tm" href="#t-${T[n].slug}" title="${esc(n)}">${logo(n, "sm")}<span>${esc(short ? shortName(n) : n)}</span></a>`
  : `<span class="tc-tm">${logo(n, "sm")}<span>${esc(n)}</span></span>`;
const tcHead = (title, sub = "", icon = HI.bars) => `<header class="ho-h">${icon}<div><h2>${title}${sub ? ` <small>${sub}</small>` : ""}</h2></div></header>`;

const TC_SL = [["20", "2-0", "w2"], ["21", "2-1", "w1"], ["12", "1-2", "l1"], ["02", "0-2", "l2"]];
function tcRecent(rows, own) {
  if (!rows || !rows.length) return `<p class="empty">No series in the last 180 days.</p>`;
  return `<div class="tc-scroll"><table class="tc-tbl tc-rec"><thead><tr><th>Date</th><th></th><th>Opponent</th><th class="n">Score</th><th class="n" title="The opponent's Elo before that day">Opp. Elo</th><th>Event</th></tr></thead><tbody>
    ${rows.map(([d, opp, a, b, oe, ev, bo]) => {
      const won = a > b, cls = a === b ? "" : won ? "W" : "L";
      return `<tr><td class="tc-dt">${fmtDate(d)}</td><td>${cls ? `<span class="wl ${cls}">${cls}</span>` : ""}</td><td>${tcTeam(opp)}</td>
        <td class="n"><b class="${won ? "win" : a < b ? "loss" : ""}">${a}-${b}</b></td>
        <td class="n${oe != null && own != null && oe > own ? " tc-hi" : ""}"${oe != null && own != null && oe > own ? ` title="Rated above this team's Elo today"` : ""}>${oe ?? `<span class="dim" title="No Elo for this opponent in the data">N/A</span>`}</td>
        <td class="tc-ev"><span>${esc(shortEv(ev))}</span>${bo && bo !== 3 ? ` <small>Bo${bo}</small>` : ""}</td></tr>`;
    }).join("")}</tbody></table></div>`;
}

/* ---------- matchup Analytics tab ---------- */
// series meetings with map scores, from this season's tournament pages
function anMeetings(a, b) {
  return Object.values(MATCH).filter(m => m.finished && ((m.t1 === a && m.t2 === b) || (m.t1 === b && m.t2 === a)));
}
function anReasons(x, y, sx, sy, px, bo, rfY, pool) {
  const out = [], X = shortName(x), Y = shortName(y);
  const rx = tcEloRank(x), ry = tcEloRank(y);
  if (px != null) out.push([px >= .5 ? 9 : 6, px >= .5 ? `The model makes ${X} the favourite: ${displayPercent([px, 1 - px], 0)[0]}% to win this Bo${bo}.`
    : `The model still gives ${X} ${displayPercent([px, 1 - px], 0)[0]}%, roughly one series in ${Math.max(2, Math.round(1 / Math.max(px, .01)))}.`]);
  if (rx && ry && rx.now < ry.now) { const g = ry.now - rx.now; out.push([4 + Math.min(g, 10) / 2, `Ranked #${rx.now} by Elo (${rx.elo}), ${g} place${g > 1 ? "s" : ""} above ${Y} (#${ry.now}).`]); }
  if (rx && rx.ago != null && rx.ago - rx.now >= 2) out.push([3, `Climbed ${rx.ago - rx.now} places in the Elo ranking over the last 30 days.`]);
  const [w, l] = sx.rec.d90, [wy, ly] = sy.rec.d90, sh = w + l ? w / (w + l) : 0, shy = wy + ly ? wy / (wy + ly) : 0;
  if (w + l >= 4 && (sh >= .6 || sh - shy >= .1)) out.push([3 + (sh - shy) * 10, `Won ${w} of ${w + l} series in the last 90 days (${tcPct(w, w + l)}); ${Y} won ${wy} of ${wy + ly}.`]);
  if (sx.streak && sx.streak[0] === "W" && sx.streak[1] >= 3) out.push([2 + Math.min(sx.streak[1], 8) / 2, `On a ${sx.streak[1]}-series winning streak.`]);
  if (sy.streak && sy.streak[0] === "L" && sy.streak[1] >= 2) out.push([3, `${Y} has lost its last ${sy.streak[1]} series.`]);
  const ey = (T[y] || {}).elo;
  if (ey) {
    const tough = (sx.recent || []).filter(r => r[4] != null && r[4] >= ey), tw = tough.filter(r => r[2] > r[3]).length;
    if (tw && tough.length >= 2) out.push([2 + tw, `Beat ${tw} of ${tough.length} recent opponents rated at least as high as ${Y} (Elo ${ey}).`]);
  }
  const edges = pool.map(m => {
    const vx = (sx.maps || {})[m], vy = (sy.maps || {})[m];
    if (!vx || vx.n < 3) return null;
    if (!vy || vy.n < 3) return vx.n >= 5 && vx.w / vx.n >= .6 ? [2.2, `${Y} has barely played ${m} (${vy ? vy.n : 0} map${vy && vy.n === 1 ? "" : "s"} in 180 days); ${X} won ${tcPct(vx.w, vx.n)} of ${vx.n}.`] : null;
    const d = vx.w / vx.n - vy.w / vy.n;
    return d >= .15 ? [2 + d * 6, `Stronger on ${m}: won ${tcPct(vx.w, vx.n)} of ${vx.n} maps, against ${tcPct(vy.w, vy.n)} of ${vy.n} for ${Y}.`] : null;
  }).filter(Boolean).sort((p, q) => q[0] - p[0]).slice(0, 2);
  out.push(...edges);
  const h = h2hOf(x, y) || [], hx = h.filter(r => r.winner === x).length;
  if (h.length && hx > h.length - hx) out.push([3 + (2 * hx - h.length) / 2, `Leads the head-to-head ${hx}-${h.length - hx} over their meetings in the data.`]);
  else if (h.length && h[0].winner === x) out.push([3, `Won the last meeting (${h[0].event}, ${fmtDate(h[0].date)}).`]);
  const tot = TC_SL.reduce((a2, [k]) => a2 + (sx.sl[k] || 0), 0);
  if (tot >= 6 && (sx.sl["20"] || 0) / tot >= .4) out.push([2, `Wins best-of-threes cleanly: ${sx.sl["20"]} of ${tot} in 180 days ended 2-0.`]);
  const ot = sx.ot[1] ? sx.ot[0] / sx.ot[1] : 0, oty = sy.ot[1] ? sy.ot[0] / sy.ot[1] : 0;
  if (sx.ot[1] >= 10 && ot >= .12 && ot > oty) out.push([1.5, `Used to tight maps: ${tcPct(sx.ot[0], sx.ot[1])} of its maps went to overtime (${Y}: ${tcPct(sy.ot[0], sy.ot[1])}).`]);
  for (const f of rfY || []) out.push([f.k === "standin" ? 5 : 4, `${Y} ${f.k === "standin" ? "may field a stand-in" : "has a new lineup"}: ${f.r}.`]);
  out.sort((p, q) => q[0] - p[0]);
  const top = out.slice(0, 5);
  if (top.length < 3) top.push([0, `Won ${sx.rec.maps90[0]} of ${sx.rec.maps90[0] + sx.rec.maps90[1]} maps in the last 90 days.`]);
  if (top.length < 3) top.push([0, `Record since 2023: ${sx.rec.all[0]}-${sx.rec.all[1]} in series.`]);
  return top.map(r => r[1]);
}
function anWhy(pred, a, b, sa, sb, o, bo, pool) {
  const pa = pred ? pFor(pred, bo).p : null, rf = o.rf || {};
  const card = (x, y, sx, sy, px, rfY, cls) => `<section class="ho-p an-why ${cls}"><header class="ho-h">${logo(x, "sm")}<div><h2>Why ${esc(shortName(x))} could win</h2></div></header>
    <ul>${anReasons(x, y, sx, sy, px, bo, rfY, pool).map(t => `<li>${esc(t)}</li>`).join("")}</ul></section>`;
  return `<div class="grid2 an-2">${card(a, b, sa, sb, pa, rf.b, "an-a")}${card(b, a, sb, sa, pa == null ? null : 1 - pa, rf.a, "an-b")}</div>`;
}
function anScores(pred, a, b, sa, sb) {
  const A = shortName(a), B = shortName(b);
  const ta = TC_SL.reduce((x, [k]) => x + (sa.sl[k] || 0), 0), tb = TC_SL.reduce((x, [k]) => x + (sb.sl[k] || 0), 0);
  const rows = [[`${A} 2-0`, "20", "02", pred && pred.score.p_2_0, "ct"], [`${A} 2-1`, "21", "12", pred && pred.score.p_2_1, "ct"],
    [`${B} 2-1`, "12", "21", pred && pred.score.p_1_2, "t"], [`${B} 2-0`, "02", "20", pred && pred.score.p_0_2, "t"]];
  const cell = (v, cls) => v == null ? `<td class="n dim">-</td>` : `<td class="an-sc"><span class="tc-bar"><b class="${cls}" style="width:${(v * 100).toFixed(1)}%"></b></span><span>${(v * 100).toFixed(0)}%</span></td>`;
  return `<section class="ho-p an-sl">${tcHead("Scorelines", "best of three: history next to the model")}
    <div class="tc-scroll"><table class="tc-tbl"><thead><tr><th>Result</th><th>Model</th><th title="Share of ${esc(a)}'s Bo3 series in 180 days">${esc(A)} <small>${ta}</small></th><th title="Share of ${esc(b)}'s Bo3 series in 180 days">${esc(B)} <small>${tb}</small></th></tr></thead><tbody>
    ${rows.map(([lbl, ka, kb, pm, cls]) => `<tr><td><b class="${cls}">${esc(lbl)}</b></td>${cell(pm, "m")}${cell(ta ? (sa.sl[ka] || 0) / ta : null, "ct")}${cell(tb ? (sb.sl[kb] || 0) / tb : null, "t")}</tr>`).join("")}
    <tr><td>Maps to overtime</td><td class="n dim">-</td><td class="n" title="${sa.ot[0]} of ${sa.ot[1]} maps">${tcPct(sa.ot[0], sa.ot[1], 1)}</td><td class="n" title="${sb.ot[0]} of ${sb.ot[1]} maps">${tcPct(sb.ot[0], sb.ot[1], 1)}</td></tr>
    </tbody></table></div></section>`;
}
function anPast(n, s, cls) {
  const from = daysBefore(DATA.as_of, 90), all = s.recent || [], rows = all.filter(r => r[0] >= from);
  const list = (rows.length ? rows : all).slice(0, 10), w = list.filter(r => r[2] > r[3]).length, es = list.map(r => r[4]).filter(v => v != null);
  const avg = es.length ? Math.round(es.reduce((x, v) => x + v, 0) / es.length) : null;
  return `<section class="ho-p an-past ${cls}"><header class="ho-h">${logo(n, "sm")}<div><h2>${esc(shortName(n))} <small>${rows.length ? "last 3 months" : "latest series"}</small></h2>
    <p>Won ${w} of ${list.length}${avg ? `, average opponent Elo ${avg}` : ""}${T[n] && T[n].elo ? ` (own Elo ${T[n].elo})` : ""}</p></div></header>${tcRecent(list, T[n] ? T[n].elo : null)}</section>`;
}
const AN_SUBS = [["why", "Matchup"], ["past", "Recent form"]];
document.addEventListener("click", e => { const b = e.target.closest("[data-ansub]"); if (b) { desk.anSub = b.dataset.ansub; rerender(); } });
function anBody(pred, a, b, o, bo, pool) {
  const sa = scT(a), sb = scT(b);
  if (!sa || !sb) return `<p class="empty">No counted stats for one of these teams yet.</p>`;
  const V = pred ? vetoFor(pred, bo) : null;
  const mm = desk.key.startsWith("m:") ? MATCH[desk.key.slice(2)] : desk.feat && MATCH[desk.feat] && MATCH[desk.feat].t1 === a ? MATCH[desk.feat] : null;
  const note = mm && mm.finished ? `<p class="an-note">This series is finished. The model's numbers are from before it; the counted stats below are as of ${fmtDate((DATA.stats || {}).as_of || DATA.as_of)}, so they include it and everything since.</p>` : "";
  // one section per sub-tab, each sized to fit the tab panel (no scrolling, no paging)
  const k = AN_SUBS.some(([x]) => x === desk.anSub) ? desk.anSub : "why";
  const nav = `<nav class="an-tabs" aria-label="Analytics sections">${AN_SUBS.map(([x, l]) => `<button type="button" data-ansub="${x}" class="${k === x ? "on" : ""}"${k === x ? ' aria-current="true"' : ""}>${l}</button>`).join("")}</nav>`;
  const body = k === "past" ? `<div class="grid2 an-2">${anPast(a, sa, "an-a")}${anPast(b, sb, "an-b")}</div>`
    : h2hOf(a, b) === undefined ? linesSk("Loading the matchup…")   // the reasons read the head-to-head file
    : `${note}${anWhy(pred, a, b, sa, sb, o, bo, pool)}<div class="grid2 an-2">${anScores(pred, a, b, sa, sb)}${pred ? hoFactors(pred, a, b) : ""}</div>`;
  return `${nav}<div class="an-sec an-${k}">${body}</div>`;
}
/* ================= end FE-C ================= */


