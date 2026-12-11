/* ================= FE-A: #matches (Match Center: Live / Upcoming / Results) and #simulate (pick'em) ================= */
// Match Center state: filters in MX.f (localStorage "fo.mx"), spoiler-free setting "fo.spoil" (also read by
// hoResults). Simulate: picks "fo.picks" {matchId: team} and score calls "fo.pscore" {matchId: "2-1"}.
// All of it lives in this browser's storage only: every visitor (browser) has their own picks, nothing is shared.
const MX_F0 = { tour: "", rg: "", tier: "", bo: "", imp: 0, q: "", map: "", miss: false };
const MX = (() => {
  const f = { ...MX_F0 };
  let spoil = false;
  try {
    const v = JSON.parse(localStorage.getItem("fo.mx") || "null");
    if (v && typeof v === "object") for (const k in f) if (typeof v[k] === typeof f[k]) f[k] = v[k];
  } catch (_) { /* defaults */ }
  return { f, spoil, day: "", win: 0, sort: { k: "start", d: 1 }, rlim: 30, open: new Set(), rev: new Set(), pg: {} };
})();
const mxLoad = k => { try { const v = JSON.parse(localStorage.getItem(k) || "{}"); return v && typeof v === "object" && !Array.isArray(v) ? v : {}; } catch (_) { return {}; } };
const PICKS = mxLoad("fo.picks"), PSCORE = mxLoad("fo.pscore");
function mxSave() {
  try {
    localStorage.setItem("fo.mx", JSON.stringify(MX.f)); localStorage.setItem("fo.spoil", MX.spoil ? "1" : "0");
    localStorage.setItem("fo.picks", JSON.stringify(PICKS)); localStorage.setItem("fo.pscore", JSON.stringify(PSCORE));
  } catch (_) { /* not kept */ }
}
// spoiler-free mode: a finished series' score stays hidden until its "Show score" is clicked. Its switch went with
// the Results filter bar (2026-12-11), so it is off for every visitor (the old "fo.spoil" value is no longer read)
function mxHidden(m) { return MX.spoil && !!m && m.finished && !MX.rev.has(m.id); }

const WDL = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const mxDay = m => localDay(m.when) || m.day;
const mxT = m => { const d = whenDate(m.when); return d ? d.getTime() : Date.parse(m.day + "T23:59:00Z"); };
const mxReg = t => REGION[regionOf(t)] || "";
const mxRank = t => T[t]?.rank || null;

// The model's pre-match chance for t1 in this series' own format, and its likely range
// (as home's Coming up: pFor(decode(m.pred), bo)); a match without a stored call falls back to the pair's call.
function mxPB(m) {
  let pred = m.pred ? decode(m.pred) : null;
  if (!pred && T[m.t1] && T[m.t2]) pred = matchupPred(EV_BY[m.ev], m.t1, m.t2);
  return pred ? pFor(pred, boOf(m)) : null;
}
const mxP = m => { const r = mxPB(m); return r ? r.p : null; };
// Importance, 0-3. Points, summed then rounded down and capped at 3:
//   +1    the event is S-Tier;
//   +1    a bracket (playoff) round: kind "playoffs" whose stage is not a plain "Matches, round n" list day;
//   +1    the grand final (on top of the playoff point);
//   +1    both teams in the Elo top 10 (the worse-ranked of the two decides),
//   +0.5  both in the Elo top 20 (an unranked team counts as outside both).
function mxStars(m) {
  const e = EV_BY[m.ev], st = m.stage || "";
  let pts = e && e.tl === "S" ? 1 : 0;
  if (m.kind === "playoffs" && !/^matches\b/i.test(st)) pts += 1;
  if (/grand final/i.test(st)) pts += 1;
  const r1 = mxRank(m.t1), r2 = mxRank(m.t2), worst = r1 && r2 ? Math.max(r1, r2) : 1e9;
  pts += worst <= 10 ? 1 : worst <= 20 ? .5 : 0;
  return Math.min(3, Math.floor(pts));
}
const MX_IMP = ["Low", "Medium", "High", "Top"];
const mxImp = m => { const n = mxStars(m); return `<span class="mc-imp i${n}" title="Importance ${n} of 3: tier, stage and the teams' Elo ranks">${MX_STAR(n >= 2)}${MX_IMP[n]}</span>`; };
// confidence tiers of the model's favourite, and the record the model has at each tier (its own calls)
const MX_TIERS = [[.7, "Strong"], [.6, "Lean"], [0, "Toss-up"]];
const mxTier = fp => MX_TIERS.find(([lo]) => fp >= lo)[1];
let MX_REC = null;
function mxRecord() {
  if (MX_REC) return MX_REC;
  const r = { all: [0, 0] }; for (const [, l] of MX_TIERS) r[l] = [0, 0];
  for (const m of Object.values(MATCH)) {
    const c = m.w1 !== m.w2 ? callOf(m) : null;
    if (!c) continue;
    const t = r[mxTier(c.fp)]; t[1]++; r.all[1]++; if (c.hit) { t[0]++; r.all[0]++; }
  }
  return (MX_REC = r);
}

function mxUpcoming() {
  const from = daysBefore(DATA.as_of, 1);
  return Object.values(MATCH).filter(m => isTeamSlot(m.t1) && isTeamSlot(m.t2) && !m.finished && m.day && m.day >= from).sort((a, b) => mxT(a) - mxT(b));
}
function mxResults() {
  const from = daysBefore(DATA.as_of, 30);
  return Object.values(MATCH).filter(m => m.finished && m.t1 && m.t2 && m.day && m.day >= from && m.w1 !== m.w2).sort((a, b) => mxT(b) - mxT(a));
}

/* ---- filters ---- */
function mxFilter(list, tab) {
  const f = MX.f, q = f.q.trim().toLowerCase();
  return list.filter(m => (!f.tour || m.ev === f.tour) && (!f.tier || EV_BY[m.ev].tl === f.tier) && (!f.bo || boOf(m) === +f.bo)
    && (!f.rg || mxReg(m.t1) === f.rg || mxReg(m.t2) === f.rg) && mxStars(m) >= f.imp
    && (!q || m.t1.toLowerCase().includes(q) || m.t2.toLowerCase().includes(q) || shortName(m.t1).toLowerCase().includes(q) || shortName(m.t2).toLowerCase().includes(q))
    && (tab !== "results" || ((!f.map || m.maps.some(x => x.map === f.map)) && (!f.miss || ((c => c && !c.hit)(callOf(m)))))));
}
// a filter box and its own drop-down list (a listbox in the site's style, not the OS menu);
// opened, moved through and chosen by mouse or keyboard (mxDd below)
const mxBox = (k, icon, label, opts) => {
  const cur = opts.find(([v]) => String(v) === String(MX.f[k])) || opts[0];
  return `<div class="mc-dw" data-mxdd="${k}">
    <button type="button" class="mc-box${String(MX.f[k]) !== String(opts[0][0]) ? " set" : ""}" aria-haspopup="listbox" aria-expanded="false" aria-controls="mxdd-${k}" aria-label="${esc(`${label}: ${cur[1]}`)}">${icon}<span class="mc-bx"><small>${label}</small><b>${esc(cur[1])}</b></span>
      <svg class="mc-dd" viewBox="0 0 12 8" aria-hidden="true"><path d="M1.5 1.5L6 6l4.5-4.5"/></svg></button>
    <div class="mc-menu" id="mxdd-${k}" role="listbox" aria-label="${label}" hidden>${opts.map(([v, l]) =>
      `<button type="button" class="mc-opt" role="option" tabindex="-1" data-mxv="${esc(String(v))}" aria-selected="${String(MX.f[k]) === String(v)}">${MC_CK}<span>${esc(l)}</span></button>`).join("")}</div>
  </div>`;
};
function mxFilterBar(all, tab) {
  const f = MX.f;
  const tours = [...new Set(all.map(m => m.ev))].map(s => EV_BY[s]).sort((a, b) => a.start < b.start ? 1 : -1);
  const regs = Object.values(REGION).filter(r => all.some(m => mxReg(m.t1) === r || mxReg(m.t2) === r));
  const maps = tab === "results" ? [...new Set(all.flatMap(m => m.maps.map(x => x.map)))].sort() : [];
  const box = [
    mxBox("tour", MC_I.trophy, "Tournament", [["", "All tournaments"], ...tours.map(e => [e.slug, shortEv(e.name)])]),
    mxBox("rg", MC_I.globe, "Region", [["", "All regions"], ...regs.map(r => [r, r])]),
    mxBox("tier", MC_I.layers, "Tier", [["", "All tiers"], ["S", "S-Tier"], ["A", "A-Tier"]]),
    mxBox("bo", MC_I.pad, "Match format", [["", "All formats"], ["1", "Bo1"], ["3", "Bo3"], ["5", "Bo5"]]),
    mxBox("imp", MC_I.star, "Importance", [[0, "All importance"], [1, "Medium and up"], [2, "High and up"], [3, "Top only"]]),
    tab === "results" ? mxBox("map", MC_I.map, "Map", [["", "All maps"], ...maps.map(x => [x, x])]) : "",
  ].join("");
  const chips = [];
  const lab = { tour: v => `Tournament: ${shortEv(EV_BY[v].name)}`, rg: v => `Region: ${v}`, tier: v => `Tier: ${v}-Tier`, bo: v => `Format: Bo${v}`,
    imp: v => `Importance: ${MX_IMP[v]}+`, map: v => `Map: ${v}`, q: v => `Team: ${v}` };
  if (MX.day) chips.push([`day`, `Date: ${fmtDay(MX.day)}`]);
  for (const k of ["tour", "rg", "tier", "bo", "imp", "q", ...(tab === "results" ? ["map"] : [])]) if (f[k] && (k !== "tour" || EV_BY[f[k]])) chips.push([k, lab[k](f[k])]);
  const extra = tab === "results" ? `<label class="mc-ck"><input type="checkbox" data-mxf="miss"${f.miss ? " checked" : ""}><span>Misses only</span></label>
    <label class="mc-ck"><input type="checkbox" data-mxf="spoil"${MX.spoil ? " checked" : ""}><span>Hide scores</span></label>` : "";
  return `<section class="mc-p mc-fb"><div class="mc-boxes">${box}
      <label class="mc-q">${MC_I.search}<input type="search" data-mxq="1" value="${esc(f.q)}" placeholder="Search teams…" aria-label="Search teams"></label></div>
    <div class="mc-chips">${chips.length ? chips.map(([k, l]) => `<button type="button" class="mc-chip" data-mxx="${k}" aria-label="Remove ${esc(l)}">${esc(l)}<span aria-hidden="true">×</span></button>`).join("") : `<span class="mc-nof">No filters applied</span>`}${extra}
      <button type="button" class="mc-reset" data-mxreset="1"${chips.length ? "" : " disabled"}>${MC_I.reset}Reset filters</button></div></section>`;
}

/* ---- the date strip and the status tabs ---- */
function mxDateStrip(list, newestFirst = false) {
  const days = [...new Set(list.map(mxDay))].sort();
  if (newestFirst) days.reverse();
  if (MX.day && !days.includes(MX.day)) MX.day = "";
  const per = 5, maxW = Math.max(0, days.length - per);
  MX.win = Math.min(Math.max(0, MX.win), maxW);
  const shown = days.slice(MX.win, MX.win + per);
  const chip = d => { const o = dObj(d); return `<button type="button" class="mc-dc${MX.day === d ? " on" : ""}" data-mxday="${d}"><b>${MON[o.getUTCMonth()]} ${o.getUTCDate()}</b><span>${WDL[o.getUTCDay()].slice(0, 3)}</span></button>`; };
  return `<div class="mc-ds"><button type="button" class="mc-arw" data-mxwin="-1"${MX.win ? "" : " disabled"} aria-label="Earlier days">${HI.prev}</button>
    <button type="button" class="mc-dc all${MX.day ? "" : " on"}" data-mxday=""><b>All</b><span>${days.length} days</span></button>${shown.map(chip).join("")}
    <button type="button" class="mc-arw" data-mxwin="1"${MX.win < maxW ? "" : " disabled"} aria-label="Later days">${HI.next}</button></div>`;
}
// Results is the page's default (#matches; #matches.results still opens it), Upcoming its second tab
function mxStatusTabs(s, n) {
  const t = [["results", "", "Results", n.res], ["upcoming", ".upcoming", "Upcoming", n.up]];
  return `<nav class="mc-st" aria-label="Match status">${t.map(([k, h, l, c]) => `<a href="#matches${h}" class="${s === k ? "on" : ""}"${s === k ? ' aria-current="page"' : ""}>${l}<em>${c}</em></a>`).join("")}</nav>`;
}

/* ---- rows ---- */
const mxTeamCell = (t, w = "") => {
  const r = mxRank(t);
  return `<span class="mc-tm ${w}">${logo(t, "sm")}<b title="${esc(t)}">${esc(shortName(t))}</b>${r ? `<i>#${r}</i>` : ""}</span>`;
};
function mxProb(m, pb) {
  if (!pb) return `<span class="mc-pr none" title="No model call for this match"><b>–</b><span class="mc-bar"></span><b>–</b></span>`;
  const p = pb.p, [sa, sb] = displayPercent([p, 1 - p], 0);
  return `<span class="mc-pr" title="${esc(`Faceoff: ${m.t1} ${sa}%, ${m.t2} ${sb}%`)}"><b class="${p >= .5 ? "fav" : ""}">${sa}%</b><span class="mc-bar"><i style="width:${(p * 100).toFixed(1)}%"></i></span><b class="${p < .5 ? "fav" : ""}">${sb}%</b></span>`;
}
function mxConf(m, pb) {
  if (!pb) return `<span class="mc-cf dim">No call</span>`;
  const t1 = pb.p >= .5, fp = t1 ? pb.p : 1 - pb.p, b = pb.band || [pb.p, pb.p];
  const lo = t1 ? b[0] : 1 - b[1], hi = t1 ? b[1] : 1 - b[0], tier = mxTier(fp), rec = mxRecord()[tier];
  const tip = `${tier}: the model's favourites at this confidence have won ${rec[1] ? Math.round(rec[0] / rec[1] * 100) : "–"}% (${rec[0]} of ${rec[1]})`;
  return `<span class="mc-cf" title="${esc(tip)}"><em class="mc-tier ${tier === "Toss-up" ? "tu" : tier.toLowerCase()}">${tier}</em><span class="dim">${Math.round(lo * 100)}–${Math.round(hi * 100)}%</span><span class="mc-rec">${rec[1] ? `${Math.round(rec[0] / rec[1] * 100)}% won` : ""}</span></span>`;
}
const mxEvCell = m => { const e = EV_BY[m.ev]; return `<span class="mc-ev"><b title="${esc(e.name)}">${esc(shortEv(e.name))}</b><span>${esc(m.stage || "")}</span></span>`; };
const MC_CHEV = `<span class="mc-chv">${HI.next}</span>`;

function mxUpRow(m) {
  const live = isLive(m), pb = mxPB(m);
  const st = live ? `<span class="mc-s live"><b>Live</b><em>${m.w1}:${m.w2}</em></span>` : `<span class="mc-s">${esc(clock(m.when) || "TBA")}</span>`;
  return `<a class="mc-r" href="#m-${m.id}" aria-label="${esc(`${m.t1} vs ${m.t2}, ${EV_BY[m.ev].name}, ${m.stage}`)}">
    ${st}<span class="mc-mu">${mxTeamCell(m.t1)}<span class="mc-vs">vs</span>${mxTeamCell(m.t2)}</span>${mxProb(m, pb)}${mxConf(m, pb)}${mxEvCell(m)}<span class="mc-bo">Bo${boOf(m)}</span>${mxImp(m)}${MC_CHEV}</a>`;
}
function mxResRow(m) {
  const c = callOf(m), hid = mxHidden(m), w = hid ? null : winnerOf(m);
  const side = t => !w ? "" : w === t ? "won" : "lost";
  const sc = hid ? `<button type="button" class="mc-rev" data-mxrev="${esc(m.id)}">Show score</button>`
    : `<span class="mc-sc" title="${esc(m.maps.map(x => `${x.map} ${x.s1}-${x.s2}`).join(", "))}"><b class="${w === m.t1 ? "w" : ""}">${m.w1}</b><i>:</i><b class="${w === m.t2 ? "w" : ""}">${m.w2}</b></span>`;
  let pc = `<span class="mc-pc dim">No call</span>`;
  if (c) {
    const wp = c.hit ? c.fp : 1 - c.fp, fp = Math.round(c.fp * 100);
    pc = `<span class="mc-pc">${logo(c.fav, "sm")}<b>${fp}%</b>${hid ? `<span class="mc-hm dim">?</span>` : verdict(c.hit, c.fp)}</span>`;
  }
  const open = !hid && MX.open.has(m.id) && m.maps.length;
  const tg = hid || !m.maps.length ? `<span class="mc-chv"></span>`
    : `<button type="button" class="mc-chv mc-tg${open ? " on" : ""}" data-mxmaps="${esc(m.id)}" aria-expanded="${!!open}" aria-label="Map scores">${HI.next}</button>`;
  const maps = open ? `<div class="mc-mp">${m.maps.map(x => `<span>${esc(x.map)} <b class="${x.s1 > x.s2 ? "w" : ""}">${x.s1}</b>-<b class="${x.s2 > x.s1 ? "w" : ""}">${x.s2}</b>${x.ot ? " <i>OT</i>" : ""}</span>`).join("")}</div>` : "";
  return `<div class="mc-r rs"><a class="mc-a" href="#m-${m.id}" aria-label="${esc(`${m.t1} vs ${m.t2}, ${EV_BY[m.ev].name}, ${m.stage}`)}"></a>
    <span class="mc-s dim">${esc(clock(m.when) || "")}</span><span class="mc-mu">${mxTeamCell(m.t1, side(m.t1))}${sc}${mxTeamCell(m.t2, side(m.t2))}</span>${pc}${mxEvCell(m)}<span class="mc-bo">Bo${boOf(m)}</span>${mxImp(m)}${tg}${maps}</div>`;
}

/* ---- the list: always MX_ROWS slots tall (a day heading takes one slot), paged with arrows ----
   However many matches there are (3 or 30), the panel keeps one size; a page that starts in the
   middle of a day repeats that day's heading. MX_ROWS follows the window height (mxFit): a tall
   screen fills down to the footer, a short one pages sooner. */
let MX_ROWS = 8;
const MX_ROWS_MIN = 6, MX_ROWS_MAX = 40;
// the last list built (its arguments), so mxFit can rebuild just the list when the slot count changes
let MX_LAST = null;
function mxDayHead(d, n) {
  const o = dObj(d), w = dayWord(d);
  return `<div class="mc-dh"><b>${WDL[o.getUTCDay()]}, ${MON[o.getUTCMonth()]} ${o.getUTCDate()}, ${o.getUTCFullYear()}</b>${/^To/.test(w) ? `<span class="mc-tw">${w}</span>` : ""}<em>${n} ${n === 1 ? "match" : "matches"}</em></div>`;
}
function mxPaged(days, row, scope, padCls, noun = "matches") {
  MX_LAST = [days, row, scope, padCls, noun];
  const R = MX_ROWS, pages = [];
  let cur = [];
  const close = () => { if (cur.length) pages.push(cur); cur = []; };
  for (const [d, ms] of days) {
    if (cur.length >= R - 1) close();
    cur.push(mxDayHead(d, ms.length));
    for (const m of ms) {
      if (cur.length >= R) { close(); cur.push(mxDayHead(d, ms.length)); }
      cur.push(row(m));
    }
  }
  close();
  const n = days.reduce((a, [, ms]) => a + ms.length, 0), np = Math.max(1, pages.length);
  const pg = Math.min(Math.max(0, MX.pg[scope] || 0), np - 1), slots = pages[pg] || [];
  const body = `<div class="mc-db" style="--mx-rows:${R}">${slots.join("")}${`<div class="${padCls} mc-pad" aria-hidden="true"></div>`.repeat(Math.max(0, R - slots.length))}</div>`;
  const foot = `<div class="mc-ft"><span>${n} ${noun}${np > 1 ? ` · page ${pg + 1} of ${np}` : ""}</span><span class="mc-pgr">
    <button type="button" class="mc-arw" data-mxpg="${scope}" data-dir="-1"${pg ? "" : " disabled"} aria-label="Previous page">${HI.prev}</button>
    <button type="button" class="mc-arw" data-mxpg="${scope}" data-dir="1"${pg < np - 1 ? "" : " disabled"} aria-label="Next page">${HI.next}</button></span></div>`;
  return body + foot;
}

/* ---- the table: sortable headers, one section per day ---- */
const MX_SORT = {
  start: m => mxT(m),
  prob: m => { const p = mxP(m); return p == null ? -1 : Math.max(p, 1 - p); },
  conf: m => { const p = mxP(m); return p == null ? -1 : Math.max(p, 1 - p); },
  event: m => EV_BY[m.ev].name,
  imp: m => mxStars(m),
};
function mxTable(list, tab) {
  const res = tab === "results", s = MX.sort;
  const cols = res ? [["start", "Start"], ["", "Matchup"], ["conf", "Model call"], ["event", "Event"], ["", "Format"], ["imp", "Importance"]]
    : [["start", "Start"], ["", "Matchup"], ["prob", "Model win probability"], ["conf", "Confidence · range · record"], ["event", "Event"], ["", "Format"], ["imp", "Importance"]];
  const head = `<div class="mc-hd${res ? " rs" : ""}" role="row">${cols.map(([k, l]) => k ? `<button type="button" data-mxsort="${k}" class="${s.k === k ? "on" : ""}">${l}${MC_I.sort}</button>` : `<span>${l}</span>`).join("")}<span></span></div>`;
  const key = MX_SORT[s.k] || MX_SORT.start, dir = res && s.k === "start" ? -s.d : s.d;
  const days = [];
  for (const m of list) { const d = mxDay(m); let g = days.find(x => x[0] === d); if (!g) days.push(g = [d, []]); g[1].push(m); }
  days.sort((a, b) => res ? (a[0] < b[0] ? 1 : -1) : (a[0] < b[0] ? -1 : 1));
  const row = res ? mxResRow : mxUpRow;
  for (const [, ms] of days) ms.sort((a, b) => { const x = key(a), y = key(b); return (x < y ? -1 : x > y ? 1 : 0) * dir || mxT(a) - mxT(b); });
  return `<section class="mc-p mc-tb">${head}${mxPaged(days, row, tab || "up", res ? "mc-r rs" : "mc-r")}</section>`;
}

/* ---- right column: top model picks, shown only while the record backs them ---- */
// The claim it makes is checked live against the model's own calls: favourites at 70%+ must have
// won clearly more often than the model's overall rate (the 95% Wilson range's low end above it),
// on at least 30 calls. If the record ever stops backing that, the panel disappears.
function mxSide(up) {
  const r = mxRecord(), st = r.Strong, all = r.all;
  if (st[1] < 30 || !all[1]) return "";
  const [lo, hi] = wilsonJS(st[0], st[1], 1.96), base = all[0] / all[1];
  if (lo <= base) return "";
  const picks = up.filter(m => !isLive(m)).map(m => [m, mxP(m)]).filter(([, p]) => p != null && Math.max(p, 1 - p) >= .7)
    .sort((a, b) => Math.max(b[1], 1 - b[1]) - Math.max(a[1], 1 - a[1])).slice(0, 4);
  const pct = x => `${Math.round(x * 100)}%`;
  const recRows = MX_TIERS.map(([, l]) => { const t = r[l], [a, b] = wilsonJS(t[0], t[1], 1.96); return `<tr><td>${l}</td><td class="r">${t[1]}</td><td class="r"><b>${t[1] ? pct(t[0] / t[1]) : "–"}</b></td><td class="r dim">${t[1] ? `${pct(a)}–${pct(b)}` : ""}</td></tr>`; }).join("");
  const pick = ([m, p]) => {
    const fav = p >= .5 ? m.t1 : m.t2, opp = fav === m.t1 ? m.t2 : m.t1, fp = Math.max(p, 1 - p);
    return `<a class="mc-tp" href="#m-${m.id}"><span class="mc-tpt">${logo(fav, "sm")}<b>${esc(shortName(fav))}</b><span class="dim">vs</span>${logo(opp, "sm")}<span>${esc(shortName(opp))}</span></span>
      <strong>${pct(fp)}</strong><span class="mc-tpm">${esc(dayWord(mxDay(m)))} · ${esc(clock(m.when) || "TBA")} · ${esc(shortEv(EV_BY[m.ev].name))}</span><span class="mc-tpb"><i style="width:${(fp * 100).toFixed(1)}%"></i></span></a>`;
  };
  return `<aside class="mc-side"><div class="mc-side-in">
    <section class="mc-p mc-sp"><header class="mc-sh">${MC_I.chart}<div><h2>Top model picks</h2><p>Favourites at 70%+ have won <b>${pct(st[0] / st[1])}</b> of ${st[1]} calls (95% range ${pct(lo)}–${pct(hi)}), against ${pct(base)} for all calls.</p></div></header>
      ${picks.length ? picks.map(pick).join("") : `<p class="empty">No upcoming match has a 70%+ favourite right now.</p>`}</section>
    <section class="mc-p mc-sp"><header class="mc-sh">${MC_I.target}<div><h2>Record by confidence</h2><p>Every finished call, by how sure the model was.</p></div></header>
      <table class="mc-rt"><thead><tr><th>Confidence</th><th class="r">Calls</th><th class="r">Won</th><th class="r">95% range</th></tr></thead><tbody>${recRows}</tbody></table>
      <a class="mc-more" href="#record">Full track record ${HI.arrow}</a></section></div></aside>`;
}

/* ---- Results, the page's default: the window's numbers, its highlights, every finished series as a card ----
   Highlights: a Live Call (a green play of the plays record) that won, an upset the model called (its favourite
   ranked 3+ Elo places below the other team, and it won), a Strong call (70%+) that hit in a High or Top match.
   Every finished series of the window is listed (no filters). The Live Calls come from the plays record's monthly files (lazy, DATA.playix; only the months the 30-day window
   touches, so at most two files whatever the record's age); until they are in, the rest of the page is shown. */
const MX_BOLT = `<svg class="mr-bolt" viewBox="0 0 24 24" aria-hidden="true"><path d="M13.5 2.5L5.5 13.5h5.5l-1 8 8.5-11.5h-5.5z"/></svg>`;
const mxCents = px => `${Math.round(px * 100)}¢`;
function mxPlays() {
  const ix = DATA.playix, by = {};
  if (!ix || !ix.m || !ix.m.length) return { by, state: "none" };
  const from = daysBefore(DATA.as_of, 31).slice(0, 7).replace("-", "m");   // file names are "<YYYY>m<MM>"
  let wait = false;
  for (const mo of ix.m.filter(x => x >= from)) {
    const f = lazyFile(`plays/${ix.v}/${mo}.json`);
    if (f === undefined) { wait = true; continue; }
    if (!Array.isArray(f)) continue;
    for (const p of f) if (p.rating === "green" && (p.res === "won" || p.res === "lost") && p.mid) (by[p.mid] = by[p.mid] || []).push(p);
  }
  return { by, state: wait ? "loading" : "ok" };
}
// what a finished series says about the model: its call, the Live Calls on it, an upset it called
function mxFacts(m, plays) {
  const c = callOf(m), lc = plays[m.id] || [];
  let upset = null;
  if (c && c.hit) {
    const opp = c.fav === m.t1 ? m.t2 : m.t1, rf = mxRank(c.fav), ro = mxRank(opp);
    if (rf && ro && rf - ro >= 3) upset = { rf, ro, opp };
  }
  return { c, lc, lw: lc.filter(p => p.res === "won"), ll: lc.filter(p => p.res === "lost"), upset,
    strong: !!(c && c.fp >= .7), miss: !!(c && !c.hit) };
}
const mxTm = (t, w, right) => { const r = mxRank(t);
  return `<span class="mr-t${w ? (w === t ? " won" : " lost") : ""}${right ? " r" : ""}">${logo(t, "sm")}<b title="${esc(t)}">${esc(shortName(t))}</b>${r ? `<i>#${r}</i>` : ""}</span>`; };
const mxScore = (m, w) => `<span class="mr-sc" title="${esc(m.maps.map(x => `${x.map} ${x.s1}-${x.s2}`).join(", "))}"><b class="${w === m.t1 ? "w" : ""}">${m.w1}</b><i>:</i><b class="${w === m.t2 ? "w" : ""}">${m.w2}</b></span>`;

function mxHighlights(list, F) {
  const out = [];
  for (const m of list) {
    const x = F.get(m.id);
    for (const p of x.lw) out.push({ m, x, k: "live", s: 3 + (1 - p.px), p });
    if (x.upset) out.push({ m, x, k: "upset", s: 2 + Math.min(1, (x.upset.rf - x.upset.ro) / 20) });
    else if (x.c && x.c.hit && x.strong && mxStars(m) >= 2) out.push({ m, x, k: "strong", s: 1 + x.c.fp });
  }
  const seen = new Set();
  return out.sort((a, b) => b.s - a.s || mxT(b.m) - mxT(a.m)).filter(h => !seen.has(h.m.id) && seen.add(h.m.id)).slice(0, 6);
}
function mxHlCard(h) {
  const { m, x, k } = h, w = winnerOf(m), c = x.c;
  const tag = k === "live" ? `${MX_BOLT}Live Call · won` : k === "upset" ? "Called the upset" : "Strong call · hit";
  const sit = k === "live" && typeof PL_SIT === "object" ? PL_SIT[h.p.sit] : "";
  const line = k === "live" ? `Called ${esc(shortName(h.p.team))} in play at ${mxCents(h.p.px)}${sit ? ` · ${esc(sit.toLowerCase())}` : ""}`
    : k === "upset" ? `Model backed #${x.upset.rf} ${esc(shortName(c.fav))} over #${x.upset.ro} ${esc(shortName(x.upset.opp))} at ${Math.round(c.fp * 100)}%`
    : `Model had ${esc(shortName(c.fav))} at ${Math.round(c.fp * 100)}%`;
  return `<a class="mr-hc k-${k}" href="#m-${m.id}" aria-label="${esc(`${tag.replace(/<[^>]+>/g, "")}: ${m.t1} ${m.w1}-${m.w2} ${m.t2}`)}">
    <span class="mr-hk">${tag}</span>
    <span class="mr-hmu">${mxTm(m.t1, w)}${mxScore(m, w)}${mxTm(m.t2, w, true)}</span>
    <span class="mr-hd">${line}</span>
    <span class="mr-hf">${esc(shortEv((EV_BY[m.ev] || { name: "" }).name))}${m.stage ? ` · ${esc(m.stage)}` : ""} · ${esc(dayWord(mxDay(m)))}</span></a>`;
}
// The results board (a trading-terminal layout): a series is two lines, one a team, with its series score (the
// winner's in a solid box), each map's rounds in a column of its own (a box score; the map is named in the cell's tip),
// the model's chance for that team (its favourite's in bold), the Live Call on it as a slanted badge, and the call's verdict.
// A row is a link to the match page.
const MX_RF = [["", "All"], ["hit", "Correct"], ["miss", "Incorrect"], ["live", "Live Calls"]];
const mxRfOk = (k, x) => !k || (k === "hit" ? !!(x.c && x.c.hit) : k === "miss" ? x.miss : x.lc.length > 0);
const MX_MAPCOLS = 5;
const MX_X = `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round"/></svg>`;
function mxResCard(m, x) {
  const w = winnerOf(m), c = x.c, e = EV_BY[m.ev] || { name: "" };
  const k = c ? (c.hit ? "hit" : "miss") : "";
  const lc = x.lc[0];
  // a side of the versus line: logo by the score, the winner bright, the loser dim
  const side = (t, i) => `<span class="tb-tm ${i ? "b" : "a"}${w === t ? " won" : ""}">${logo(t, "sm")}<b>${esc(shortName(t))}</b>${mxRank(t) ? `<i>#${mxRank(t)}</i>` : ""}</span>`;
  const maps = m.maps.slice(0, MX_MAPCOLS).filter(y => y && y.s1 != null).map(y =>
    `<span title="${esc(`${y.map}: ${shortName(m.t1)} ${y.s1}-${y.s2} ${shortName(m.t2)}${y.ot ? " (overtime)" : ""}`)}"><b class="${y.s1 > y.s2 ? "w" : ""}">${y.s1}</b>-<b class="${y.s2 > y.s1 ? "w" : ""}">${y.s2}</b></span>`).join("");
  const score = `<span class="tb-mid"><span class="tb-sc"><b class="${w === m.t1 ? "w" : ""}">${m.w1}</b><i>:</i><b class="${w === m.t2 ? "w" : ""}">${m.w2}</b></span>${maps ? `<span class="tb-maps">${maps}</span>` : ""}</span>`;
  // the model: its favourite and how sure it was; a Live Call under it, green when it won, red when it lost
  const model = c ? `<span class="tb-mdl"><span class="tb-fv" title="${esc(`Model: ${shortName(c.fav)} ${Math.round(c.fp * 100)}% to win`)}">${logo(c.fav, "xs")}<b>${Math.round(c.fp * 100)}%</b></span>${lc ? `<span class="tb-lb ${lc.res === "won" ? "w" : "l"}" title="${esc(`Live Call on ${lc.team} at ${mxCents(lc.px)}${PL_SIT[lc.sit] ? `, ${PL_SIT[lc.sit].toLowerCase()}` : ""}: ${lc.res}`)}">${MX_BOLT}${esc(shortName(lc.team))} ${mxCents(lc.px)}</span>` : ""}</span>` : `<span class="tb-mdl"><span class="tb-fv none">–</span></span>`;
  // the verdict as the veto cards' badge (home.js vetoFace): slanted, green with a tick or red with a cross
  const verdictTag = c ? `<span class="tb-v ${k}">${c.hit ? VC_ICO.picks : MX_X}${c.hit ? "Correct" : "Incorrect"}</span>` : `<span class="tb-v none">No call</span>`;
  const hl = x.lw.length ? " hl-live" : x.upset ? " hl-up" : "";
  return `<a class="tb-r${hl}" href="#m-${m.id}" aria-label="${esc(`${m.t1} ${m.w1}, ${m.t2} ${m.w2}, ${e.name}${m.stage ? `, ${m.stage}` : ""}. Open the match`)}">
    <span class="tb-when">${esc(clock(m.when) || "")}<small>BO${boOf(m)}</small></span>
    ${side(m.t1, 0)}${score}${side(m.t2, 1)}${model}
    <span class="tb-vc">${verdictTag}${x.upset ? `<span class="tb-up">Upset called</span>` : ""}</span></a>`;
}
// Next up: the next series by day, each matchup centred on its start time (a live one shows its score)
function mxNextUp(up) {
  const next = up.slice().sort((a, b) => (isLive(b) - isLive(a)) || mxT(a) - mxT(b)).slice(0, 6);
  let last = "";
  const rows = next.map(m => {
    const d = isLive(m) ? "Live now" : dayWord(mxDay(m)), head = d !== last ? `<div class="mr-nd">${esc(d)}</div>` : "";
    last = d;
    return `${head}<a class="mr-nx" href="#m-${m.id}" aria-label="${esc(`${m.t1} vs ${m.t2}, ${d}${isLive(m) ? "" : ` ${clock(m.when) || ""}`}`)}">
      <span class="mr-t2 a"><b>${esc(shortName(m.t1))}</b>${logo(m.t1, "sm")}</span>
      <span class="mr-nt${isLive(m) ? " lv" : ""}">${isLive(m) ? `${m.w1}:${m.w2}` : esc(clock(m.when) || "TBA")}</span>
      <span class="mr-t2 b"><b>${esc(shortName(m.t2))}</b>${logo(m.t2, "sm")}</span></a>`;
  }).join("");
  return `<section class="mc-p mc-sp mr-nxs"><header class="mc-sh">${MC_I.chart}<div><h2>Next up</h2></div></header>
    ${next.length ? `<div class="mr-nl">${rows}</div>` : `<p class="empty">No matches scheduled right now.</p>`}<a class="mc-more" href="#matches.upcoming">Full schedule ${HI.arrow}</a></section>`;
}
document.addEventListener("click", e => {
  const r = e.target.closest && e.target.closest("[data-mxrf]");
  if (r) { MX.rf = r.dataset.mxrf; MX.rlim = 30; rerender(); return; }
});
function mxRecTable() {
  const r = mxRecord(), pct = x => `${Math.round(x * 100)}%`;
  const rows = MX_TIERS.map(([, l]) => { const t = r[l], [a, b] = wilsonJS(t[0], t[1], 1.96); return `<tr><td>${l}</td><td class="r">${t[1]}</td><td class="r"><b>${t[1] ? pct(t[0] / t[1]) : "–"}</b></td><td class="r dim">${t[1] ? `${pct(a)}–${pct(b)}` : ""}</td></tr>`; }).join("");
  return `<section class="mc-p mc-sp"><header class="mc-sh">${MC_I.target}<div><h2>Record by confidence</h2><p>Every finished call, by how sure the model was.</p></div></header>
    <table class="mc-rt"><thead><tr><th>Confidence</th><th class="r">Calls</th><th class="r">Won</th><th class="r">95% range</th></tr></thead><tbody>${rows}</tbody></table>
    <a class="mc-more" href="#record">Full track record ${HI.arrow}</a></section>`;
}
function mxResultsView(up, res) {
  const P = mxPlays(), base = res, list = res, F = new Map(base.map(m => [m.id, mxFacts(m, P.by)]));
  const facts = [...F.values()], calls = facts.map(x => x.c).filter(Boolean), hits = calls.filter(c => c.hit).length;
  const st = calls.filter(c => c.fp >= .7), sth = st.filter(c => c.hit).length;
  const lw = facts.reduce((a, x) => a + x.lw.length, 0), ll = facts.reduce((a, x) => a + x.ll.length, 0), ups = facts.filter(x => x.upset).length;
  const pc = (a, b) => b ? `${Math.round(a / b * 100)}%` : "–", spoil = MX.spoil;
  const tile = (cls, label, big, sub) => `<div class="mr-k ${cls}"><span>${label}</span><b>${big}</b><em>${sub}</em></div>`;
  const sum = `<div class="mr-sum">${tile("", "Series played", base.length, "last 30 days")}
    ${tile("c", "Model called right", spoil ? "–" : pc(hits, calls.length), spoil ? "scores hidden" : `${hits} of ${calls.length} calls`)}
    ${tile("c", "Strong calls", spoil ? "–" : `${sth}<small>of ${st.length}</small>`, "70%+ favourites that won")}
    ${tile("g", `${MX_BOLT}Live Calls`, spoil ? "–" : P.state === "loading" ? "…" : `${lw}–${ll}`, P.state === "none" ? "none in this window" : "won – lost")}
    ${tile("a", "Upsets called", spoil ? "–" : ups, "model backed the lower-ranked team")}</div>`;
  const H = spoil ? [] : mxHighlights(base, F);
  const hlSec = spoil ? "" : `<section class="mc-p mr-hl"><header class="mr-hh"><h2>Highlights</h2><p>The model's best moments of the last 30 days${P.state === "loading" ? " · loading Live Calls…" : ""}</p></header>
    ${H.length ? `<div class="mr-hs">${H.map(mxHlCard).join("")}</div>` : `<p class="empty">No standout results in this window yet.</p>`}</section>`;
  let body;
  const rf = MX.rf || "", rows = list.filter(m => mxRfOk(rf, F.get(m.id)));
  const tabs = `<div class="tb-tabs" role="group" aria-label="Show">${MX_RF.map(([v, l]) => `<button type="button" data-mxrf="${v}" aria-pressed="${rf === v}">${v === "live" ? MX_BOLT : ""}${l}<em>${list.filter(m => mxRfOk(v, F.get(m.id))).length}</em></button>`).join("")}</div>`;
  if (!list.length) body = `<section class="mc-p"><p class="empty">No finished series in the last 30 days.</p></section>`;
  else {
    const shown = rows.slice(0, MX.rlim), days = [];
    for (const m of shown) { const d = mxDay(m); let g = days.find(y => y[0] === d); if (!g) days.push(g = [d, []]); g[1].push(m); }
    const dh = (d, ms) => { const o = dObj(d), cs = ms.map(m => F.get(m.id).c).filter(Boolean), h = cs.filter(c => c.hit).length;
      return `<div class="tb-dh"><b>${WDL[o.getUTCDay()]}</b><span>${MON[o.getUTCMonth()]} ${o.getUTCDate()}</span>${cs.length ? `<em>${h} of ${cs.length} correct</em>` : ""}</div>`; };
    body = `<section class="mc-p tb">
      <header class="tb-hd"><div><h2>Match history</h2><p>Completed series and how the model did</p></div>${tabs}</header>
      ${shown.length ? days.map(([d, ms]) => dh(d, ms) + ms.map(m => mxResCard(m, F.get(m.id))).join("")).join("") : `<p class="empty">No series fit this view.</p>`}
      ${rows.length > shown.length ? `<div class="mr-more"><button type="button" class="btn" data-mxmore="1">Show more (${rows.length - shown.length} left)</button></div>` : ""}</section>`;
  }
  return `<div class="mc">
    ${pageHead("Match center")}
    <section class="mc-p mc-top mr-top">${sum}${mxStatusTabs("results", { up: up.length, res: res.length })}</section>
    ${hlSec}
    <div class="mc-grid"><div class="mc-main">${body}</div>
      <aside class="mc-side"><div class="mc-side-in">${mxNextUp(up)}${mxRecTable()}</div></aside></div></div>`;
}
function viewMatches(sub) {
  if (sub === "pickem") return viewSimulate();
  const s = sub === "upcoming" ? "upcoming" : "results";
  if (MX.tab !== s) { MX.tab = s; MX.win = 0; MX.day = ""; MX.pg = {}; MX.rlim = 30; }
  const up = mxUpcoming(), res = mxResults();
  if (s === "results") return mxResultsView(up, res);
  const all = up;
  const fl = mxFilter(all, s), list = MX.day ? fl.filter(m => mxDay(m) === MX.day) : fl;
  const empty = msg => `<section class="mc-p"><p class="empty">${esc(msg)} ${fl.length !== all.length || MX.day ? `<button type="button" class="btn" data-mxreset="1">Reset filters</button>` : ""}</p></section>`;
  const body = !list.length ? empty(all.length ? "No matches fit these filters." : "No matches scheduled in this snapshot.") : mxTable(list, s);
  return `<div class="mc">
    ${pageHead("Match center")}
    <div class="mc-grid"><div class="mc-main mc-one">
      <section class="mc-p mc-top">${mxDateStrip(fl, false)}${mxStatusTabs(s, { up: up.length, res: res.length })}</section>
      ${mxFilterBar(all, s)}${body}</div>${mxSide(up)}</div></div>`;
}
