/* ---------------- teams ---------------- */
function viewTeams() {
  return `<section class="panel"><h2>Teams <span class="dim">ordered by our Elo ranking (teams with a series in the last 90 days); the rest follow by Elo</span></h2>
    <div class="tgrid">${NAMES.map(n => `<a class="tcard" href="#t-${T[n].slug}">${logo(n, "lg")}<span class="cond">${esc(n)}</span><span class="small dim">${esc(eloLine(n))}</span></a>`).join("")}</div></section>`;
}

/* ---------- team page (#t-<slug>): one screen, no tabs, built from the home page's panels ----------
   Two planes, kept apart. The rated plane (the bundle: DATA.teams, DATA.stats, the event matches) gives
   everything the model makes: Elo, rank, the model's picks and the veto simulation. The context plane
   (ctx/index.json and ctx/teams/<slug>.json, S/A + B-tier, rebuilt on every deploy by
   context/context_export.py) gives the match history, the maps and the all-tier records: shown here,
   never read by the model. Every team in either plane has a page; an unrated team shows Elo as N/A. */
// The matchup simulator's odds (viewer/sim_build.py): every tier, B-tier included, and never a pick.
// sim/index.json lists its teams (sim Elo, last five series of any tier); sim/teams/<slug>.json holds one
// team's pairs as team 1. A local file:// preview has neither: the home court then falls back to the
// S/A-only grid (DATA.pairs, via pairCode) and says so.
// Both are lazyStores (lazy-data.js) of fixed-name files, stored as they came; SIM.by and CTX.bySlug index the index.
const SIM = lazyStore({ get: plainGet, keep: j => j, done: (key, j, asked) => {
  if (key === "idx") SIM.by = null;
  if (asked && /^#?(home|compare)?$/.test(location.hash)) rerender();
} });
SIM.by = null;
// quiet: a prefetch (warm) that never redraws the page when it lands, unless a view asks for the same file meanwhile
function simLoad(key, url, quiet) { SIM.read(key, url, quiet); }
function simIdx() {
  const ix = SIM.got.idx;
  if (!ix || !ix.teams) return null;
  return SIM.by || (SIM.by = Object.fromEntries(ix.teams.map(t => [t.n, t])));
}
const simTeam = n => (simIdx() || {})[n] || null;
// teams the simulator adds to the picker: B-tier regulars with no place on the site, by sim Elo
const simOnly = () => Object.values(simIdx() || {}).filter(t => !t.site && !T[t.n]).sort((x, y) => y.elo - x.elo).map(t => t.n);
// an upcoming match between two teams: the simulator shows its official call instead
function fixtureOf(a, b) {
  return Object.values(MATCH).find(m => !m.finished && m.pred && m.day && m.day >= daysBefore(DATA.as_of, 1)
    && ((m.t1 === a && m.t2 === b) || (m.t1 === b && m.t2 === a))) || null;
}
const CTX = lazyStore({ get: plainGet, keep: j => j, done: (key, j, asked) => {
  if (key === "idx") { CTX.bySlug = null; QIDX = null; }
  if (asked && /^#(t-|e-|events)/.test(location.hash)) rerender();
} });
function ctxLoad(key, url, quiet) { CTX.read(key, url, quiet); }   // quiet: as simLoad
/* Warm on intent: when the pointer rests on, a finger touches or the keyboard focuses a team link, an
   Events or tournament link, a tournament's Matchup tab or swap, or a team in the chooser (Home's or a
   Matchup tab's), fetch the file that page or pair will need (ctx, sim or the matchup grid, pairWarm), so
   it opens without the placeholder. Each file fetched once per visit; nothing before the visitor acts
   (first paint makes no fetch), nothing with Data Saver on. The files are the same ones, only sooner. */
(() => {
  const thrifty = () => !!(navigator.connection && navigator.connection.saveData);
  const warm = e => {
    if (thrifty() || !e.target.closest) return;
    const a = e.target.closest('a[href^="#t-"]');
    if (a) {
      const slug = a.getAttribute("href").slice(3).split(".")[0];
      if (!/^[a-z0-9-]+$/.test(slug)) return;   // a slug is [a-z0-9-] (page_smoke); anything else is not a team page
      ctxLoad("idx", "ctx/index.json", true);
      ctxLoad(`t:${slug}`, `ctx/teams/${slug}.json`, true);
      return;
    }
    // the Events page and a tournament page read the context index (B-tier events, team links)
    const ea = e.target.closest('a[href="#events"], a[href^="#e-"]');
    if (ea) {
      ctxLoad("idx", "ctx/index.json", true);
      // a tournament's Matchup tab: the grid file for the pair it will open on (evPair, peeked, stores nothing)
      const mu = ea.getAttribute("href").match(/^#e-([a-z0-9-]+)\.matchup$/), ev = mu && EV_BY[mu[1]];
      const s = ev && evPair(ev, true);
      if (s) pairWarm(ev.slug, s.a, s.b);
      return;
    }
    const sw = e.target.closest("[data-eswap]");   // the Matchup tab's swap: the other team becomes team 1
    if (sw) { const ev = EV_BY[sw.dataset.eswap], s = ev && evPair(ev, true); if (s) pairWarm(ev.slug, s.b, s.a); return; }
    const pk = e.target.closest("#tDlg .pick[data-dpick]");
    if (pk) {   // the pair this pick would make, as the click handler makes it (picking the other side's team swaps)
      const t = pk.dataset.dpick, P = choosePair(), ev = chooseEv();
      if (!P || t === P[dlgSide]) return;
      const [one, two] = dlgSide === "a" ? [t, t !== P.b ? P.b : P.a] : t !== P.a ? [P.a, t] : [P.b, P.a];
      if (!one || !two || one === two) return;
      if (ev) { pairWarm(ev, one, two); return; }   // a tournament's Matchup tab: its grid, as evMatchup reads it
      if (fixtureOf(one, two)) return;
      // Home's simulation: team 1's file, as viewHome reads it; the S/A grid when the simulator's files failed
      simLoad("idx", "sim/index.json", true);
      const st = simTeam(one);
      if (st) simLoad(st.s, `sim/teams/${st.s}.json`, true);
      if (SIM.got.idx === null || (simIdx() && !st) || (st && SIM.got[st.s] === null)) pairWarm(null, one, two);
    }
  };
  for (const ev of ["pointerover", "focusin", "touchstart"]) document.addEventListener(ev, warm, { passive: true, capture: true });
})();
// the context index by slug and by name (null until ctx/index.json has loaded)
function ctxIdx() {
  const ix = CTX.got.idx;
  if (!ix || !ix.teams) return null;
  if (!CTX.bySlug) { CTX.bySlug = Object.create(null); CTX.byName = Object.create(null); for (const t of ix.teams) { CTX.bySlug[t.s] = t; CTX.byName[t.n] = t; } }
  return { bySlug: CTX.bySlug, byName: CTX.byName };
}
const ctxEntry = n => (ctxIdx() || { byName: {} }).byName[n] || null;
// a team's page link, for any team in either plane
const teamSlug = n => T[n] ? T[n].slug : (ctxEntry(n) || {}).s || null;
// the search line of a team known only from the context index
const ctxLine = n => { const c = ctxEntry(n) || {}; return c.st === "unrated" ? `Unrated, Elo N/A${c.lp ? `, last played ${fmtDate(c.lp)}` : ""}` : `Unranked, Elo ${c.elo ?? "N/A"}`; };
const teamA = (n, inner, cls = "") => teamSlug(n) ? `<a class="${cls}" href="#t-${teamSlug(n)}">${inner}</a>` : `<span class="${cls}">${inner}</span>`;
// rating state from the rated plane: unrated (no S/A series), provisional (1-4), rated (5+)
const TM_ST = { rated: "Rated", provisional: "Provisional", unrated: "Unrated" };
function tmState(n) {
  const c = ctxEntry(n);
  if (c) return c.st;
  const k = T[n] ? T[n].series : 0;
  return !k ? "unrated" : k < 5 ? "provisional" : "rated";
}
const TM = { range: "90", hist: "all", maps: "rec" };
const TM_RANGES = [["7", "7D"], ["30", "30D"], ["90", "90D"], ["season", "Season"]];

// the context results (both planes, newest first) as one shape; the bundle's S/A results when the
// context file is missing (a local file:// preview), so the page still shows a history
function tmResults(n, cx) {
  if (cx && cx.results) return cx.results.map(r => ({ d: r.d, o: r.o, w: !!r.w, sc: r.sc, ev: r.ev, t: r.t, p: r.p, env: r.env, m: r.m || [] }));
  return ((T[n] || {}).results || []).map(r => ({ d: r.date, o: r.opp, w: r.won, sc: r.score, ev: r.event, t: "", p: "rated", env: "unknown", m: [] }));
}
// series and maps won and lost over the last `days` days (results dated before the site's day)
function tmRec(rs, days) {
  const from = days ? daysBefore(DATA.as_of, days) : "";
  let w = 0, l = 0, mw = 0, ml = 0;
  for (const r of rs) if (r.d >= from) { r.w ? w++ : l++; for (const [, x] of r.m) x ? mw++ : ml++; }
  return { w, l, mw, ml };
}

/* the stat tiles */
function tmTiles(n, cx, rs) {
  const t = T[n], c = ctxEntry(n), s = scT(n), st = tmState(n);
  // rank is the site's ranking only (T[n].rank); the context index also ranks teams the site leaves off,
  // so its number can repeat a site rank
  const elo = t ? t.elo : c ? c.elo : null, rank = t ? t.rank : null;
  const r = tcEloRank(n), mv = r && r.ago != null ? r.ago - r.now : null, rr = t ? regionRank(n) : null;
  const d30 = tmRec(rs, 30), d90 = tmRec(rs, 90);
  // the current run (newest first) and the longest winning run on record
  const sk = rs.length ? [rs[0].w ? "W" : "L", rs.findIndex(x => x.w !== rs[0].w) < 0 ? rs.length : rs.findIndex(x => x.w !== rs[0].w)] : null;
  let best = 0, cur = 0;
  for (const x of rs) { cur = x.w ? cur + 1 : 0; best = Math.max(best, cur); }
  const env = k => { const e = rs.filter(x => x.env === k && x.d >= daysBefore(DATA.as_of, 365)); const w = e.filter(x => x.w).length; return e.length ? [w, e.length] : null; };
  const lan = env("lan"), onl = env("online");
  const tile = (lbl, big, sub, tip = "", cls = "") => `<div class="tm-k${cls ? ` ${cls}` : ""}"${tip ? ` title="${esc(tip)}"` : ""}><span>${lbl}</span><b>${big}</b><small>${sub}</small></div>`;
  return `<div class="tm-ks">${[
    tile("Elo", elo == null ? "N/A" : elo, st === "unrated" ? "no series yet" : st === "provisional" ? "provisional, under 5 series" : "series Elo", "The model's rating", "acc"),
    tile("World rank", rank ? `#${rank}${mv ? `<em class="${mv > 0 ? "win" : "loss"}">${mv > 0 ? "▲" : "▼"}${Math.abs(mv)}</em>` : ""}` : "-", rank ? (mv == null ? "new in 30 days" : mv ? "move in 30 days" : "same as 30 days ago") : "not ranked (no series in 90 days)", "Our Elo ranking: teams with a series in the last 90 days"),
    tile("Region rank", rr ? `#${rr}` : "-", rr ? esc(REGION[regionOf(n)]) : "not ranked"),
    tile("Peak rank", s && s.peak ? `#${s.peak[0]}` : "-", s && s.peak ? `first on ${fmtDay(s.peak[1])}, 52 weeks` : "not ranked in 52 weeks"),
    tile("Last 30 days", `${d30.w}-${d30.l}`, d30.w + d30.l ? `${tcPct(d30.w, d30.w + d30.l)} series won` : "no series"),
    tile("Last 90 days", `${d90.w}-${d90.l}`, `maps ${d90.mw}-${d90.ml}`),
    tile("Streak", sk ? `${sk[0]}${sk[1]}` : "-", `best run ${best}`, "", sk ? (sk[0] === "W" ? "win" : "loss") : ""),
    tile("LAN / online", `${lan ? tcPct(lan[0], lan[1]) : "-"}<i>/</i>${onl ? tcPct(onl[0], onl[1]) : "-"}`, `series won, 365 days${lan || onl ? `, ${(lan || [0, 0])[1]} / ${(onl || [0, 0])[1]}` : ""}`),
    tile("Overtime", s && s.ot[1] ? tcPct(s.ot[0], s.ot[1]) : "-", s && s.ot[1] ? `${s.ot[0]} of ${s.ot[1]} maps, 180 days` : "no maps with rounds"),
    tile("On record", rs.length, cx && cx.profile && cx.profile.first_seen ? `series since ${fmtDay(cx.profile.first_seen)} ${cx.profile.first_seen.slice(0, 4)}` : "series in the data"),
  ].join("")}</div>`;
}

function tmHero(n, cx, rs) {
  const t = T[n], st = tmState(n), fol = tpFollowed(n);
  const loc = [t && t.location, t && REGION[regionOf(n)]].filter(Boolean);
  const c = ctxEntry(n);
  const why = st === "unrated" ? "No series yet" : st === "provisional" ? `${t ? t.series : c ? c.rs : 0} of 5 series` : `${t ? t.series : c ? c.rs : 0} series`;
  return `<section class="ho-p tm-hero" style="${tcVars(n)}">
    <div class="tm-id"><span class="tm-logo">${logo(n, "xl")}</span>
      <div class="tm-meta">${loc.length ? `<p class="tm-loc">${loc.map(esc).join("<i>•</i>")}</p>` : ""}
      <p class="tm-st"><span class="tm-chip ${st}">${TM_ST[st]}</span><span>${esc(why)}</span></p></div>
      <div class="tm-acts"><button type="button" class="tm-btn${fol ? " on" : ""}" data-tpfol="${esc(n)}" aria-pressed="${!!fol}">${MC_I.star}${fol ? "Following" : "Follow team"}</button>
        ${CMP_NAMES.includes(n) ? `<a class="tm-btn" href="#home" data-cmp="${esc(n)}">${MC_I.pad}Put in a matchup</a>` : ""}</div>
    </div>
    ${tmTiles(n, cx, rs)}
  </section>`;
}

/* Elo chart: the series Elo after each S/A series (T[n].trace), over 7 / 30 / 90 days or the season.
   The SVG is drawn at the panel's own pixel size after layout (tmDrawElo), so it fills the panel. */
function tmEloPanel(n) {
  const t = T[n], tr = t && t.trace || [];
  const seg = `<div class="seg" role="group" aria-label="Elo chart range">${TM_RANGES.map(([k, l]) => `<button type="button" data-tmr="${k}" aria-pressed="${TM.range === k}">${l}</button>`).join("")}</div>`;
  return `<section class="ho-p tm-elo"><header class="ho-h">${TMI.chart}<div><h2>Elo rating</h2></div>${tr.length > 1 ? seg : ""}</header>
    ${tr.length > 1 ? `<div class="tm-chart" id="tmChart" data-team="${esc(n)}"></div>`
      : `<p class="empty">${tmState(n) === "unrated" ? "No Elo yet." : "Not enough series to chart."}</p>`}</section>`;
}
function tmEloPts(n) {
  const tr = (T[n] && T[n].trace) || [];
  if (tr.length < 2) return [];
  const cut = TM.range === "season" ? `${DATA.as_of.slice(0, 4)}-01-01` : daysBefore(DATA.as_of, +TM.range);
  const inR = tr.filter(p => p[0] >= cut), before = tr.filter(p => p[0] < cut);
  // the Elo held at the start of the range (carried from the last series before it) and up to today
  const pts = [...(before.length ? [[cut, before[before.length - 1][1], 1]] : []), ...inR.map(p => [p[0], p[1], 0])];
  if (pts.length && pts[pts.length - 1][0] < DATA.as_of) pts.push([DATA.as_of, pts[pts.length - 1][1], 1]);
  return pts.filter((p, i) => !pts[i + 1] || pts[i + 1][0] !== p[0]);
}
// a monotone cubic through the points: smooth, and it never overshoots a real value
function tmCurve(P) {
  const n = P.length, dx = [], sl = [], m = [];
  for (let i = 0; i < n - 1; i++) { dx[i] = P[i + 1][0] - P[i][0]; sl[i] = (P[i + 1][1] - P[i][1]) / dx[i]; }
  m[0] = sl[0]; m[n - 1] = sl[n - 2];
  for (let i = 1; i < n - 1; i++) m[i] = sl[i - 1] * sl[i] <= 0 ? 0 : 3 * (dx[i - 1] + dx[i]) / ((2 * dx[i] + dx[i - 1]) / sl[i - 1] + (dx[i] + 2 * dx[i - 1]) / sl[i]);
  let d = `M${P[0][0].toFixed(1)},${P[0][1].toFixed(1)}`;
  for (let i = 0; i < n - 1; i++) { const h = dx[i] / 3;
    d += ` C${(P[i][0] + h).toFixed(1)},${(P[i][1] + m[i] * h).toFixed(1)} ${(P[i + 1][0] - h).toFixed(1)},${(P[i + 1][1] - m[i + 1] * h).toFixed(1)} ${P[i + 1][0].toFixed(1)},${P[i + 1][1].toFixed(1)}`; }
  return d;
}
function tmDrawElo() {
  const box = document.getElementById("tmChart");
  if (!box) return;
  const n = box.dataset.team, pts = tmEloPts(n), W = box.clientWidth, H = box.clientHeight;
  if (W < 50 || H < 50) return;
  if (pts.length < 2) { box.innerHTML = `<p class="empty">No series in this range.</p>`; return; }
  const L = 44, R = 62, Tp = 20, B = 26;
  const ys = pts.map(p => p[1]), mn = Math.min(...ys), mx = Math.max(...ys);
  const step = mx - mn > 200 ? 50 : mx - mn > 60 ? 25 : 10;
  const lo = Math.floor((mn - 6) / step) * step, hi = Math.ceil((mx + 6) / step) * step;
  const t0 = Date.parse(pts[0][0]), t1 = Date.parse(pts[pts.length - 1][0]);
  const x = d => L + (Date.parse(d) - t0) / (t1 - t0 || 1) * (W - L - R), y = v => Tp + (hi - v) / (hi - lo) * (H - Tp - B);
  let grid = [];
  for (let v = lo; v <= hi; v += step) grid.push(v);
  while (grid.length > 6) grid = grid.filter((_, i) => i % 2 === 0);
  // date ticks: days for 7D / 30D, months beyond
  const ticks = [], days = (t1 - t0) / 864e5;
  if (days <= 45) { const every = days <= 10 ? 1 : 7; for (let k = 0; k <= days; k += every) ticks.push(new Date(t0 + k * 864e5).toISOString().slice(0, 10)); }
  else { const d = new Date(pts[0][0] + "T00:00:00Z"); d.setUTCDate(1); d.setUTCMonth(d.getUTCMonth() + 1); while (d.getTime() <= t1) { ticks.push(d.toISOString().slice(0, 10)); d.setUTCMonth(d.getUTCMonth() + 1); } }
  let lastX = -1e9;
  const tk = ticks.filter(d => { const xx = x(d); if (xx - lastX < 56 || xx > W - R - 16) return false; lastX = xx; return true; });
  const P = pts.map(p => [x(p[0]), y(p[1])]), path = tmCurve(P);
  const last = P[P.length - 1], now = ys[ys.length - 1], up = now >= ys[0];
  const iPk = ys.indexOf(mx), pk = P[iPk];
  box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" width="${W}" height="${H}" role="img" aria-label="${esc(`Elo of ${n}, ${TM.range === "season" ? "this season" : `last ${TM.range} days`}: from ${ys[0]} to ${now}, high ${mx}, low ${mn}`)}">
    <defs>
      <linearGradient id="tmFill" x1="0" y1="${Tp}" x2="0" y2="${H - B}" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="var(--acc)" stop-opacity=".34"/><stop offset=".55" stop-color="var(--acc)" stop-opacity=".1"/><stop offset="1" stop-color="var(--acc)" stop-opacity="0"/></linearGradient>
      <linearGradient id="tmStroke" x1="${L}" y1="0" x2="${W - R}" y2="0" gradientUnits="userSpaceOnUse"><stop offset="0" stop-color="var(--acc)" stop-opacity=".55"/><stop offset="1" stop-color="var(--acc)"/></linearGradient>
    </defs>
    ${grid.map(v => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line2)" stroke-dasharray="2 5"/><text x="${L - 10}" y="${y(v) + 4}" text-anchor="end" font-size="11" fill="var(--dim)">${v}</text>`).join("")}
    <line x1="${L}" x2="${W - R}" y1="${H - B}" y2="${H - B}" stroke="var(--line2)"/>
    ${tk.map(d => `<text x="${x(d).toFixed(1)}" y="${H - 7}" text-anchor="middle" font-size="11" fill="var(--dim)">${days <= 45 ? fmtDay(d) : MONTHS[+d.slice(5, 7) - 1]}</text>`).join("")}
    <path d="${path} L${last[0].toFixed(1)},${H - B} L${P[0][0].toFixed(1)},${H - B} Z" fill="url(#tmFill)"/>
    <path d="${path}" fill="none" stroke="url(#tmStroke)" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>
    ${mx > ys[0] && iPk < P.length - 1 ? `<circle cx="${pk[0].toFixed(1)}" cy="${pk[1].toFixed(1)}" r="3" fill="var(--acc)"/><text x="${Math.max(L + 34, Math.min(W - R - 34, pk[0])).toFixed(1)}" y="${(pk[1] - 11).toFixed(1)}" text-anchor="middle" font-size="13" font-weight="700" fill="var(--text)" letter-spacing=".02em">Peak ${mx}</text>` : ""}
    <line x1="${last[0].toFixed(1)}" x2="${W - R + 6}" y1="${last[1].toFixed(1)}" y2="${last[1].toFixed(1)}" stroke="var(--acc)" stroke-opacity=".5" stroke-dasharray="2 3"/>
    <circle cx="${last[0].toFixed(1)}" cy="${last[1].toFixed(1)}" r="3.6" fill="var(--acc)" stroke="var(--panel)" stroke-width="1.5"/>
    <g transform="translate(${W - R + 8},${(last[1] - 11).toFixed(1)})"><rect width="${R - 12}" height="22" rx="4" fill="var(--bg)" stroke="${up ? "var(--acc)" : "var(--loss)"}" stroke-opacity=".7"/><text x="${(R - 12) / 2}" y="15" text-anchor="middle" font-size="12" font-weight="700" fill="${up ? "var(--acc)" : "var(--loss)"}">${now}</text></g>
    <g class="tm-hv" visibility="hidden"><line y1="${Tp}" y2="${H - B}" stroke="var(--text)" stroke-opacity=".35" stroke-dasharray="3 3"/><circle r="4" fill="var(--acc)" stroke="var(--panel)" stroke-width="2"/></g>
  </svg><div class="tm-tip" hidden></div>`;
  box._pts = pts.map((p, i) => ({ x: P[i][0], y: P[i][1], p }));
}
// the S/A series behind a chart point (the context file's rated results, by date)
function tmEloTip(n, p, prev) {
  const cx = CTX.got[`t:${teamSlug(n)}`], day = p[0];
  const games = cx && cx.results ? cx.results.filter(r => r.p === "rated" && r.d === day) : ((T[n] || {}).results || []).filter(r => r.date === day).map(r => ({ o: r.opp, w: r.won ? 1 : 0, sc: r.score, ev: r.event }));
  const dv = prev == null ? null : p[1] - prev;
  return `<b>${p[2] ? (day === DATA.as_of ? "Today" : `From ${fmtDate(day)}`) : fmtDate(day)}</b><span>Elo <strong>${p[1]}</strong>${dv ? ` <em class="${dv > 0 ? "win" : "loss"}">${tcSign(dv)}</em>` : ""}</span>
    ${p[2] ? "" : games.slice(0, 3).map(g => `<span class="tm-tg"><i class="${g.w ? "win" : "loss"}">${g.w ? "W" : "L"}</i> ${esc(g.sc || "")} vs ${esc(shortName(g.o))}</span>`).join("")}`;
}
document.addEventListener("pointermove", e => {
  const box = e.target.closest && e.target.closest("#tmChart");
  if (!box || !box._pts) return;
  const r = box.getBoundingClientRect(), mx = e.clientX - r.left;
  let k = 0;
  box._pts.forEach((q, i) => { if (Math.abs(q.x - mx) < Math.abs(box._pts[k].x - mx)) k = i; });
  const q = box._pts[k], g = box.querySelector(".tm-hv"), tip = box.querySelector(".tm-tip");
  g.setAttribute("visibility", "visible");
  g.querySelector("line").setAttribute("x1", q.x); g.querySelector("line").setAttribute("x2", q.x);
  g.querySelectorAll("circle").forEach(c => { c.setAttribute("cx", q.x); c.setAttribute("cy", q.y); });
  tip.innerHTML = tmEloTip(box.dataset.team, q.p, k ? box._pts[k - 1].p[1] : null);
  tip.hidden = false;
  const tw = tip.offsetWidth, th = tip.offsetHeight;
  tip.style.left = `${Math.min(r.width - tw - 4, Math.max(4, q.x + 12 + tw > r.width ? q.x - tw - 12 : q.x + 12))}px`;
  tip.style.top = `${Math.max(4, Math.min(r.height - th - 4, q.y - th / 2))}px`;
});
document.addEventListener("pointerout", e => {
  const box = e.target.closest && e.target.closest("#tmChart");
  if (!box || (e.relatedTarget && box.contains(e.relatedTarget))) return;
  const g = box.querySelector(".tm-hv"), tip = box.querySelector(".tm-tip");
  if (g) g.setAttribute("visibility", "hidden");
  if (tip) tip.hidden = true;
});

/* the model's picks for this team: the home page's Latest results rows, newest first */
function tmPicks(n) {
  const ms = Object.values(MATCH).filter(m => m.finished && m.pred && (m.t1 === n || m.t2 === n) && m.w1 !== m.w2 && !mxHidden(m))
    .sort((p, q) => ((q.day || "") + (q.when || "")).localeCompare((p.day || "") + (p.when || "")));
  return `<section class="ho-res ho-p tm-picks" aria-labelledby="tmPkT"><header class="ho-h">${HI.clock}<div><h2 id="tmPkT">Model's picks</h2></div></header>
    ${ms.length ? `${moreBox("tm-scroll", ms, m => hoResRow(m).replace('class="ho-rr"', `class="ho-rr ${winnerOf(m) === n ? "won" : "lost"}"`))}<a class="ho-rf" href="#record" data-tmrec="${esc(n)}"><span>Every call</span>${HI.arrow}</a>`
      : `<p class="empty">${tmState(n) === "unrated" ? "No calls for this team yet." : "No finished series with a model call for this team yet."}</p>`}</section>`;
}

/* per map: of the times a map was played in this team's finished S/A series, how often the
   simulated veto had it (a pick or the decider) */
function tmVetoMaps(n) {
  const per = {};
  for (const m of Object.values(MATCH)) {
    if (!m.finished || !m.pred || !(m.maps || []).length || (m.t1 !== n && m.t2 !== n)) continue;
    const V = vetoFor(decode(m.pred), [1, 3, 5].includes(m.bo) ? m.bo : 3);
    if (!V || !V.maps) continue;
    const played = m.maps.map(x => x.map), full = played.length >= V.maps.length;
    for (const mp of new Set([...V.veto.map(x => x.map), ...played])) {
      const step = V.veto.find(x => x.map === mp);
      // a decider the series never reached (a 2-0) says nothing either way
      if (step && step.verb === "decider" && !full && !played.includes(mp)) continue;
      const simIn = !!step && step.verb !== "bans", r = per[mp] || (per[mp] = [0, 0]);
      r[1]++; if (simIn === played.includes(mp)) r[0]++;
    }
  }
  return per;
}

/* roster: the matchup page's player cards (each opens the player's HLTV page) */
function tmRoster(n, cx) {
  let L = lineupOf(n, null);
  const ro = cx && cx.roster;
  if (!L.players.length && ro && ro.five && ro.five.length) L = { players: ro.five.map(k => ({ ...(DATA.players[k] || { id: k, name: "" }), id: (DATA.players[k] || {}).id || k })), coach: [], subs: [] };
  const S = (DATA.stats || {}).players || {};
  const card = p => { const st = ((S[pkey(p.id)] || {}).teams || []).find(x => x.team === n);
    const inner = `<span class="pl-top">${flag(p.flag)}<span class="nick cond">${esc(p.id)}</span>${p.igl ? `<span class="chip plain" title="In-game leader">IGL</span>` : ""}</span>
      <span class="real">${esc(p.name || " ")}</span><span class="real tm-ps">${st ? `${st.n} series · ${tcPct(st.w, st.n)} won` : "&nbsp;"}</span><span class="real tm-ps">${st ? `since ${fmtDay(st.from)} ${st.from.slice(0, 4)}` : "&nbsp;"}</span>`;
    return pkey(p.id) ? `<a class="player" ${pext(p.id)} title="${esc(p.id)} on HLTV">${inner}</a>` : `<div class="player">${inner}</div>`; };
  const foot = [...L.coach.map(c => `<span>${flag(c.flag)} Coach <b>${esc(c.id)}</b></span>`), ...(L.subs.length ? [`<span>Bench: ${L.subs.map(s => `<b>${plink(s.id)}</b>`).join(", ")}</span>`] : [])];
  return `<section class="ho-p tm-ros"><header class="ho-h">${TMI.user}<div><h2>Roster</h2></div></header>
    ${L.players.length ? `<div class="lineup a tm-lu">${L.players.map(card).join("")}</div>` : `<p class="empty">Lineup not announced yet.</p>`}
    ${foot.length ? `<div class="lu-foot">${foot.join("")}</div>` : ""}</section>`;
}

/* A long list in a scroll box (a team's history and picks: hundreds of rows, ~10 in view) renders its first
   MORE_N rows with the page and the next MORE_N each time the box scrolls near its end, so a page change
   lays out ~1,000 elements, not ~5,000. MORE holds the rest for the current page; route() clears it. */
const MORE = new Map(), MORE_N = 40;
let moreSeq = 0;
function moreBox(cls, items, row) {
  if (items.length <= MORE_N) return `<div class="${cls}">${items.map(row).join("")}</div>`;
  const id = String(++moreSeq);
  MORE.set(id, { items, row, at: MORE_N });
  return `<div class="${cls}" data-more="${id}">${items.slice(0, MORE_N).map(row).join("")}</div>`;
}
function moreFill(box) {
  const m = MORE.get(box.dataset.more);
  if (!m) return;
  while (m.at < m.items.length && box.scrollTop + box.clientHeight * 2 >= box.scrollHeight) {
    box.insertAdjacentHTML("beforeend", m.items.slice(m.at, m.at + MORE_N).map(m.row).join(""));
    m.at += MORE_N;
  }
  if (m.at >= m.items.length) { MORE.delete(box.dataset.more); delete box.dataset.more; }
}
document.addEventListener("scroll", e => { const t = e.target; if (t && t.dataset && t.dataset.more) moreFill(t); }, { capture: true, passive: true });

/* match history: every series of both planes, newest first; B-tier is shown, never used by the model */
function tmHistory(n, cx, rs) {
  const f = TM.hist, list = rs.filter(r => f === "all" || (f === "sa" ? r.t !== "B" : r.t === "B"));
  const seg = cx ? `<div class="seg" role="group" aria-label="Tiers shown">${[["all", "All"], ["sa", "S/A"], ["b", "B-tier"]].map(([k, l]) => `<button type="button" data-tmh="${k}" aria-pressed="${f === k}">${l}</button>`).join("")}</div>` : "";
  const row = r => { const [a, b] = String(r.sc || "").split("-");
    return `<div class="tm-hr"><span class="tm-hd">${fmtDay(r.d)}<small>${r.d.slice(0, 4)}</small></span><span class="tm-res ${r.w ? "W" : "L"}">${r.w ? "W" : "L"}</span>
      <span class="tm-ho">${logo(r.o, "sm")}${teamA(r.o, esc(r.o), "tm-hl")}</span>
      <span class="tm-hs ${r.w ? "won" : "lost"}">${r.sc ? `<b class="${r.w ? "" : "l"}">${esc(a)}</b><i></i><b class="${r.w ? "l" : ""}">${esc(b)}</b>` : `<small>${r.w ? "won" : "lost"}</small>`}</span>
      <span class="tm-he"><span>${esc(r.ev)}</span>${r.env === "lan" ? `<small>LAN</small>` : r.env === "online" ? `<small>Online</small>` : ""}</span></div>`; };
  return `<section class="ho-p tm-hist"><header class="ho-h">${TMI.list}<div><h2>Match history</h2></div>${seg}</header>
    ${list.length ? moreBox("tm-scroll", list, row) : `<p class="empty">No series in the data.</p>`}</section>`;
}

/* maps: the current pool, the team's record on each (365 days) and how often the veto simulation
   had the map right: picked when it was played, banned when it was not. "Rounds" (a team with an rt/
   file): how its S/A maps of the last year ran against what its map odds alone give (tmRounds) */
function tmMaps(n, cx) {
  const rt = !!(DATA.rtix && DATA.rtix.t.includes(n));
  const seg = rt ? `<div class="seg" role="group" aria-label="Maps view">${[["rec", "Results"], ["rnd", "Rounds"]].map(([k, l]) => `<button type="button" data-tmm="${k}" aria-pressed="${TM.maps === k}">${l}</button>`).join("")}</div>` : "";
  const head = `<header class="ho-h">${TMI.map}<div><h2>Maps</h2></div>${seg}</header>`;
  if (rt && TM.maps === "rnd") return `<section class="ho-p tm-maps">${head}${tmRounds(n)}</section>`;
  const rec = {};
  if (cx && cx.maps) for (const [m, v] of Object.entries(cx.maps)) rec[m] = { p: v.all[0], w: v.all[1] };
  else for (const [m, v] of Object.entries((scT(n) || {}).maps || {})) rec[m] = { p: v.n, w: v.w };
  const vt = tmVetoMaps(n), z = { p: 0, w: 0 };
  const rows = (DATA.pool || []).map(m => ({ m, ...(rec[m] || z), v: vt[m] || [0, 0] })).sort((p, q) => q.p - p.p || q.w - p.w);
  const pct = (k, t) => t ? tcPct(k, t) : `<span class="dim">-</span>`;
  return `<section class="ho-p tm-maps">${head}<div class="tm-scroll"><table class="tm-mt"><thead><tr><th>Map</th><th class="n">Record</th><th class="n">Win rate</th>
    <th class="n" title="Series where the simulated veto had this map right: picked when it was played, banned when it was not">Veto right</th></tr></thead><tbody>
    ${rows.map(r => `<tr><td><span class="tc-mp"><span class="tc-mth" style="${mapBg(r.m)}"></span><b>${esc(r.m)}</b></span></td>
      <td class="n${r.p < 3 ? " few" : ""}">${r.p ? `${r.w}-${r.p - r.w}` : `<span class="dim">-</span>`}</td><td class="n${r.p < 3 ? " few" : ""}"${r.p && r.p < 3 ? ` title="Fewer than 3 maps"` : ""}>${pct(r.w, r.p)}</td>
      <td class="n" title="${esc(r.v[1] ? `${r.m}: right in ${r.v[0]} of ${r.v[1]} series` : `${r.m}: no simulated veto on record`)}">${pct(r.v[0], r.v[1])}</td></tr>`).join("")}</tbody></table></div></section>`;
}
/* the Maps panel's Rounds view (rt/ file, insights/round_tendencies.py): per map and over all maps (S/A, last 12
   months), the numbers only. Leans and their words belong to the notes and The Read (rtPart), never here (Jack,
   2026-11-10). Colour is the team's side of the result against what its own map odds give: green better, red
   worse, white when the gap is inside one standard error or the sample is under 5. Rounds and over 21.5 are
   neither good nor bad, so they stay white. */
function tmRounds(n) {
  const R = rtOf(n);
  if (R === undefined) return linesSk("Loading round tendencies…", 4);
  if (!R || !R.all) return `<p class="empty">No round data for this team.</p>`;
  const dash = `<span class="dim">-</span>`;
  // k of t seen against e expected; up: more is good for the team
  const tone = (k, t, e, up) => { if (t < 5) return ""; const p = e / t, se = Math.sqrt(t * p * (1 - p)) || 1, d = (k - e) / se;
    return d >= 1 ? (up ? " up" : " dn") : d <= -1 ? (up ? " dn" : " up") : ""; };
  const share = (k, t, e, up, what) => t ? `<td class="n${t < 3 ? " few" : ""}${tone(k, t, e, up)}" title="${esc(`${what} ${k} of ${t}, about ${Math.round(e)} expected from the map odds`)}">${Math.round(k / t * 100)}%</td>` : `<td class="n">${dash}</td>`;
  const row = (label, x, all) => `<tr${all ? ` class="tm-rta"` : ""}><td>${label}</td><td class="n${x.n < 3 ? " few" : ""}">${x.n}</td>
    <td class="n${x.n < 3 ? " few" : ""}" title="${esc(`${x.rounds} rounds a map, about ${x.rounds_exp} expected from the map odds`)}">${x.rounds.toFixed(1)}</td>
    <td class="n${x.n < 3 ? " few" : ""}" title="${esc(`Over 21.5 on ${x.over} of ${plural(x.n, "map")}, about ${Math.round(x.over_exp)} expected from the map odds`)}">${Math.round(x.over / x.n * 100)}%</td>
    ${share(x.big_wins, x.wins, x.big_wins_exp, true, "Won by 6 or more in")}${share(x.big_losses, x.losses, x.big_losses_exp, false, "Lost by 6 or more in")}</tr>`;
  const maps = Object.entries(R.maps || {}).sort((p, q) => q[1].n - p[1].n || (p[0] < q[0] ? -1 : 1));
  const mapCell = m => `<span class="tc-mp"><span class="tc-mth" style="${mapBg(m)}"></span><b>${esc(m)}</b></span>`;
  return `<div class="tm-scroll tm-rt"><table class="tm-mt"><thead><tr><th>Map</th><th class="n">Maps</th><th class="n" title="Rounds a map">Rounds</th>
    <th class="n" title="Share of maps over 21.5 rounds">Over 21.5</th><th class="n" title="Share of wins by 6 or more rounds. Green: more than the map odds give, red: fewer">Won 6+</th>
    <th class="n" title="Share of losses by 6 or more rounds. Green: fewer than the map odds give, red: more">Lost 6+</th></tr></thead><tbody>
    ${row(`<b>All maps</b>`, R.all, true)}${maps.map(([m, x]) => row(mapCell(m), x, false)).join("")}</tbody></table></div>`;
}
document.addEventListener("click", e => {
  const b = e.target.closest("[data-tmm]");
  if (b && TM.maps !== b.dataset.tmm) { TM.maps = b.dataset.tmm; rerender(); }
});

/* next match: the home page's Up next card for this team, with the model's chance */
function tmNext(n) {
  const list = Object.values(MATCH).filter(m => !m.finished && (m.t1 === n || m.t2 === n) && m.day && m.day >= daysBefore(DATA.as_of, 1)).sort((a, b) => mxT(a) - mxT(b));
  const f = list[0];
  if (!f) return `<section class="ho-un tm-un"><span class="ho-unl">Next match</span><h2 class="ho-unt">Nothing scheduled</h2><p class="ho-uns">No upcoming match for this team.</p></section>`;
  const opp = f.t1 === n ? f.t2 : f.t1, bo = [1, 3, 5].includes(f.bo) ? f.bo : 3;
  const pred = f.pred && isTeamSlot(f.t1) && isTeamSlot(f.t2) ? decode(f.pred) : null, V = pred && vetoFor(pred, bo), mp = V && V.maps && V.maps[0];
  const p = pred ? pFor(pred, bo).p : null, q = p == null ? null : f.t1 === n ? p : 1 - p;
  const then = list[1] ? `Then ${fmtDay(mxDay(list[1]))} vs ${isTeamSlot(list[1].t1 === n ? list[1].t2 : list[1].t1) ? shortName(list[1].t1 === n ? list[1].t2 : list[1].t1) : "TBD"}` : "";
  return `<section class="ho-un tm-un" style="${mp ? mapBg(mp) : ""}" aria-labelledby="tmUnT">
    <span class="ho-unl${isLive(f) ? " live" : ""}">${isLive(f) ? "Live now" : "Next match"}</span>
    <h2 class="ho-unt" id="tmUnT" title="${esc(`${n} vs ${opp}`)}">${esc(shortName(n))} <i>vs</i> ${esc(isTeamSlot(opp) ? shortName(opp) : "TBD")}</h2>
    <p class="ho-uns">${esc(dayTime(f))} • Bo${bo}</p>
    ${q != null ? `<p class="tm-unp"><b class="${q >= .5 ? "win" : "loss"}">${displayPercent([q, 1 - q], 0)[0]}%</b> model's chance for ${esc(shortName(n))}</p>` : ""}
    ${then ? `<p class="tm-unt">${esc(then)}</p>` : ""}
    <a class="ho-btn" href="#m-${f.id}">View preview${HI.arrow}</a></section>`;
}

// A team outside the inlined ranking waits for ctx/index.json: the page's panels as grey lines
// (the Notes skeleton's .fx-sk) instead of a line of text; shown after .3s so a fast load never flashes it
function tmSkeleton() {
  const p = (cls, n) => `<section class="ho-p ${cls}"><div class="fx-sk">${"<i></i>".repeat(n)}</div></section>`;
  return `<div class="tmg tm-skel" aria-busy="true" role="status" aria-label="Loading the team">${p("tm-hero", 3)}${p("tm-un", 3)}${p("tm-elo", 4)}${p("tm-ros", 5)}${p("tm-picks", 6)}${p("tm-hist", 6)}${p("tm-maps", 4)}</div>`;
}
// The context index (every team with a page) is lazy: first paint makes no fetch (CLAUDE.md). The views
// that need it ask (team, tournament pages); otherwise it loads quietly on the visitor's first move, so
// search lists unrated teams and later redraws link unranked names as before.
(() => {
  const evs = ["pointermove", "touchstart", "keydown", "scroll", "focusin"];
  const once = () => { for (const ev of evs) removeEventListener(ev, once, true); ctxLoad("idx", "ctx/index.json", true); };
  for (const ev of evs) addEventListener(ev, once, { capture: true, passive: true });
})();
const tpFollowed = n => { try { return ((window.FO_ALERTS && window.FO_ALERTS.load()) || {}).teams?.includes(n); } catch (_) { return false; } };
function viewTeam(slugv) {
  ctxLoad("idx", "ctx/index.json");
  const ix = ctxIdx(), n = BY_SLUG[slugv] || (ix && ix.bySlug[slugv] ? ix.bySlug[slugv].n : null);
  if (!n) {
    if (!("idx" in CTX.got)) return `${pageHead("Team")}${tmSkeleton()}`;
    return `${pageHead("Team")}<section class="ho-p"><p class="empty">Team not found. <a class="tm-lnk" href="#rankings">All teams</a></p></section>`;
  }
  const key = `t:${slugv}`;
  ctxLoad(key, `ctx/teams/${slugv}.json`);
  const cx = CTX.got[key] || null, rs = tmResults(n, cx);
  const rg = T[n] ? REGION[regionOf(n)] : "";
  const crumb = `<nav class="crumb" aria-label="Breadcrumb"><a href="#rankings">Rankings</a><span>/</span>${rg ? `<span>${esc(rg)}</span><span>/</span>` : ""}<span>${esc(n)}</span></nav>`;
  return `${pageHead(n, crumb)}<div class="tmg">
    ${tmHero(n, cx, rs)}${tmNext(n)}
    ${tmEloPanel(n)}${tmRoster(n, cx)}
    ${tmHistory(n, cx, rs)}${tmMaps(n, cx)}${tmPicks(n)}
  </div>`;
}
// the team page fills the window on desktop: the grid runs down to the footer, lists scroll inside their panels
function tmFit() {
  const g = document.querySelector(".tmg");
  if (!g) return;
  // the grid's top does not depend on its own height, so it is measured without clearing it first, and written only
  // when it changes: clearing and re-setting it forced extra full layouts of a 4,000-element page on every click
  let want = "";
  if (matchMedia("(min-width: 1101px) and (min-height: 720px)").matches) {
    const pad = parseFloat(getComputedStyle($("#view")).paddingBottom) || 0, foot = $("#siteFoot");
    want = `${Math.max(600, Math.round(innerHeight - (g.getBoundingClientRect().top + scrollY) - pad - (foot ? foot.offsetHeight : 0)))}px`;
  }
  if (g.style.height !== want) g.style.height = want;
  tmDrawElo();
}
addEventListener("resize", () => tmFit());
document.addEventListener("click", e => {
  const r = e.target.closest("[data-tmr]");
  if (r) { TM.range = r.dataset.tmr; rerender(); return; }
  const h = e.target.closest("[data-tmh]");
  if (h) { TM.hist = h.dataset.tmh; rerender(); return; }
  const rc = e.target.closest("[data-tmrec]");
  if (rc) { rec.team = rc.dataset.tmrec; return; }
  const fo = e.target.closest("[data-tpfol]");
  if (fo && window.FO_ALERTS && window.FO_ALERTS.toggle) { window.FO_ALERTS.toggle(fo.dataset.tpfol); rerender(); }
});


// Put in a matchup: the team goes in Team 1, the link then opens Home
on("click", "[data-cmp]", (e, cmp) => { desk.a = cmp.dataset.cmp; desk.b = CMP_NAMES.find(n => n !== desk.a); desk.feat = null; });
