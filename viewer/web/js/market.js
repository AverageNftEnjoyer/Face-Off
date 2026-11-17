/* ---------------- Market tab: Polymarket prices beside the model (owner decision 2026-11-02) ----------------
   DATA.mkt (viewer/build_viewer.py market_index) says which matches have a mapped Polymarket market:
   {o: the live engine's origin or "", m: {match id: {k: match_key, ev: Polymarket event slug, n: [kinds]}}}.
   The tab appears only for those matches. Prices are never in the page (they change every few seconds):
   the tab fetches its match from the engine (engine/live_http.py, GET <o>/v1/m/<match_key>) when it is
   opened, then every MKT_LIVE_MS while the engine polls it fastest (its hot tier: T-15 min through play)
   and MKT_PRE_MS before that, only while the tab is shown and the page visible. mktSnap is the one reader: the snapshot, null (no engine, a failed
   fetch or no such match: the tab's no-data state) or undefined (on its way). First paint fetches nothing.
   Chart points and the other matches' prices come from the engine too (/v1/h, /v1/board), fetched only while the tab is open.
   Ratings (owner decision 2026-11-04): the engine works them out (engine/live_ev.py) and the tab only shows them, so the
   page and the Discord alerts cannot disagree. An engine without them shows "No estimate right now", beside "do your own research". */
const MKT = { got: Object.create(null), at: Object.create(null), wait: Object.create(null), timer: 0, view: null, painted: 0, hist: Object.create(null), histAt: Object.create(null), histWait: Object.create(null),
  board: undefined, boardAt: 0, boardWait: false, next: null, plot: null, ui: { k: null, kind: "series", range: "1d", hover: null } };
const MKT_LIVE_MS = 5000, MKT_PRE_MS = 120000, MKT_STALE_S = 30, MKT_PAINT_MS = 5000, MKT_HIST_MS = 300000, MKT_BOARD_MS = 30000;
// one GET from the live engine (engine/live_http.py): its JSON, or null (down, an error, not JSON). The Market tab's
// prices are live, so they are not a lazyStore: a snapshot is asked again on a timer and a failed refresh keeps the last one.
const mktGet = path => fetch(`${DATA.mkt.o}${path}`, { mode: "cors", credentials: "omit", referrerPolicy: "no-referrer" })
  .then(r => r.ok ? r.json() : null).catch(() => null);
const mktEntry = m => (m && m.id && DATA.mkt && own(DATA.mkt.m, m.id)) || null;
function mktLoad(key, force) {
  const origin = DATA.mkt && DATA.mkt.o;
  if (!origin || !/^[0-9a-f]{16}$/.test(key)) { MKT.got[key] = null; return; }
  if (MKT.wait[key] || (!force && key in MKT.got)) return;
  MKT.wait[key] = mktGet(`/v1/m/${key}`).then(j => {
      delete MKT.wait[key];
      if (j && typeof j === "object" && j.v === 1 && j.match_key === key && Array.isArray(j.markets)) {
        MKT.got[key] = j; MKT.at[key] = Date.now();
      } else if (!MKT.got[key]) MKT.got[key] = null;   // a failed refresh keeps the last prices, which then age into stale
      mktPaint();
    });
}
function mktSnap(key) {
  if (!(key in MKT.got)) { mktLoad(key, false); return key in MKT.got ? MKT.got[key] : undefined; }
  return MKT.got[key];
}
// one market's chart points (engine /v1/h, capped there): the array, null (a failed fetch) or undefined (on its way);
// asked again every MKT_HIST_MS, and sooner while the engine has not read the market's history yet
function mktHist(key, kind) {
  const id = `${key}/${kind}`, have = MKT.hist[id], at = MKT.histAt[id] || 0;
  const due = !(id in MKT.hist) || (have && Date.now() - at >= (have.length >= 5 ? MKT_HIST_MS : 30000));
  if (due && !MKT.histWait[id] && DATA.mkt && DATA.mkt.o) {
    MKT.histWait[id] = true;
    mktGet(`/v1/h/${key}/${kind}`).then(j => {
        delete MKT.histWait[id];
        MKT.histAt[id] = Date.now();
        if (j && j.v === 1 && Array.isArray(j.points)) MKT.hist[id] = j.points;
        else if (!MKT.hist[id]) MKT.hist[id] = null;
        mktPaint();
      });
  }
  return MKT.hist[id];
}
// every held match's series prices (engine /v1/board, capped there), for the list of other matches
function mktBoard() {
  if (!MKT.boardWait && DATA.mkt && DATA.mkt.o && Date.now() - MKT.boardAt >= MKT_BOARD_MS) {
    MKT.boardWait = true;
    mktGet("/v1/board").then(j => {
        MKT.boardWait = false;
        MKT.boardAt = Date.now();
        if (j && j.v === 1 && Array.isArray(j.matches)) { MKT.board = j.matches; mktPaint(); }
      });
  }
  return MKT.board;
}
function mktPaint() {
  const el = document.getElementById("mkBody");
  if (!el || !MKT.view) return;
  // a repaint keeps the keyboard's place and the crosshair
  const f = document.activeElement, mark = f && f.closest("#mkBody") && f.dataset.mkf;
  el.outerHTML = mkTab(MKT.view);
  MKT.painted = Date.now();
  if (mark) { const again = document.querySelector(`#mkBody [data-mkf="${mark}"]`); if (again) again.focus({ preventScroll: true }); }
  if (MKT.ui.hover != null) mkHover(MKT.ui.hover);
}
// the refresh loop runs only while the Market tab is on screen; a hidden page asks for nothing
function mktTick() {
  const v = MKT.view, el = document.getElementById("mkBody");
  if (!v || !el) { clearInterval(MKT.timer); MKT.timer = 0; return; }
  if (document.hidden) return;
  const s = MKT.got[v.ent.k], age = Date.now() - (MKT.at[v.ent.k] || 0);
  const hot = s && s.markets.some(x => x.tier === "hot");
  if (s && !MKT.wait[v.ent.k] && DATA.mkt.o && age >= (hot ? MKT_LIVE_MS : MKT_PRE_MS)) mktLoad(v.ent.k, true);
  else if (Date.now() - MKT.painted >= MKT_PAINT_MS) mktPaint();   // the "updated N s ago" times move on
}
function mktWatch(v) {
  MKT.view = v;
  if (MKT.ui.k !== v.ent.k) MKT.ui = { k: v.ent.k, kind: "series", range: isLive(v.m) ? "6h" : "1d", hover: null };   // in play: the match fills the chart
  // opening the tab asks again unless the last answer is fresh
  if (MKT.got[v.ent.k] && Date.now() - (MKT.at[v.ent.k] || 0) >= MKT_LIVE_MS) mktLoad(v.ent.k, true);
  if (!MKT.timer) MKT.timer = setInterval(mktTick, 1000);   // a 5 s timer would miss a 5 s refresh by a hair and wait 10
}
document.addEventListener("visibilitychange", () => { if (!document.hidden && MKT.timer) mktTick(); });
const mkAgo = s => s == null ? "not yet" : s < 60 ? `${Math.max(0, Math.round(s))} s ago` : s < 3600 ? `${Math.round(s / 60)} min ago` : `${Math.round(s / 3600)} h ago`;
const mkCents = x => x == null ? "–" : `${(x * 100).toFixed(1).replace(/\.0$/, "")}¢`;
const mkUsd = x => x == null ? "–" : x >= 1e6 ? `$${(x / 1e6).toFixed(1)}M` : x >= 1e4 ? `$${Math.round(x / 1e3)}k` : `$${Math.round(x).toLocaleString("en-US")}`;
const mkPct = e => `${e >= 0 ? "+" : "−"}${Math.abs(e * 100).toFixed(1)}%`;
const mkClock = (t, span) => new Date(t * 1000).toLocaleString([], span > 172800 ? { month: "short", day: "numeric" } : { hour: "numeric", minute: "2-digit" });
const mkStamp = t => new Date(t * 1000).toLocaleString([], { month: "short", day: "numeric", hour: "numeric", minute: "2-digit" });
const MK_RANGES = [["1h", "1H", 3600], ["6h", "6H", 21600], ["1d", "1D", 86400], ["all", "All", Infinity]];
const MK_WORD = { green: "Green", amber: "Monitor", red: "Pass" };   // the engine's amber is shown as Monitor (Discord too)
const mkPts = x => `${x >= 0 ? "+" : "−"}${Math.abs(x * 100).toFixed(1)}`;
const mkShare = x => `${(x * 100).toFixed(1).replace(/\.0$/, "")}`;
/* one team's row of the ticket: what it costs (the ask with its fee) and its move over the chosen range, our chance
   with its range under it, and the rating with one short line under it (the reason on a pass; EV, the "up to"
   price and the stake guide on green and amber). `r` is the series rating (engine), `rated` false on a map market
   (ratings are the series market's only); `model` the page's chance when the engine has no estimate. */
function mkRow(t, c, q, move, r, model, rated, closed) {
  const est = r && r.estimate != null ? r.estimate : model;
  const word = r && MK_WORD[r.rating] ? r.rating : "red";
  const sub = !rated || !r ? "" : word === "red" ? r.reason || "No estimate right now"
    : [r.ev != null ? `EV ${mkPct(r.ev)}` : "", r.limit_now != null ? `up to ${mkCents(r.limit_now)} now` : "",
       r.stake ? `stake ${mkShare(r.stake)}% of a bank` : "no stake at this size"].filter(Boolean).join(" · ");
  const rate = !rated ? `<span class="na">Series only</span>` : !r ? `<span class="na">No estimate right now</span>`
    : `<b class="mk-${word}">${MK_WORD[word]}</b>${r.points != null ? ` <span title="Points after costs">${mkPts(r.points)} pts</span>` : ""}`;
  return `<div class="mk-tr ${c}"><span class="n"><i class="sw" aria-hidden="true"></i>${logo(t, "sm")}<span>${esc(shortName(t))}</span></span>
    <b class="px">${closed ? "Closed" : mkCents(q.ask_net)}</b><span class="mv">${move || "–"}</span>
    <span class="v" data-l="Our chance"><b>${est == null ? "–" : `${mkShare(est)}%`}</b>${r && r.low != null ? `<small>range ${mkShare(r.low)}–${mkShare(r.high)}%</small>` : ""}</span>
    <span class="rt" data-l="Rating"><span>${rate}</span>${sub ? `<small title="${esc(sub)}">${esc(sub)}</small>` : ""}</span></div>`;
}
function mkPlayRow(r) {
  const inner = `${logo(r.team, "sm")}<span class="n"><span>${esc(shortName(r.team))} vs ${esc(shortName(r.opp))}</span><small title="${esc(r.why)}">${esc(r.why)}</small></span><span class="p">${mkCents(r.net)}</span><b class="e mk-${r.rating}">${MK_WORD[r.rating]} ${mkPts(r.points)}</b>`;
  return `<a class="mk-play" href="#m-${esc(r.id)}" data-mkgo="${esc(r.id)}">${inner}</a>`;
}

/* what the match did, read from its map-winner markets (the engine has no score feed, and needs none: a map's market
   settles the moment the map ends). For each map that has ended: when, and who won (the engine's own rule,
   live_state._trigger: two points in a row at 95 cents or more, from 15 minutes after the start). The page's own map
   list adds the map's name and score once the refresh has it. */
function mkMapEnds(s, key, flip, m) {
  const start = Date.parse(s.start) / 1000, out = [];
  if (!(Date.now() / 1000 > start + 900)) return out;
  for (const k of s.markets) {
    const n = /^map(\d)$/.exec(k.kind);
    const raw = n && mktHist(key, k.kind);
    if (!raw) continue;
    const h = raw.map(r => [r[0], flip ? 1 - r[1] : r[1]]);
    let end = null, won = 0;
    for (let i = 1; i < h.length && !end; i++) {
      if (h[i - 1][0] < start + 900) continue;
      if (h[i - 1][1] >= .95 && h[i][1] >= .95) { end = h[i - 1][0]; won = 1; }
      else if (h[i - 1][1] <= .05 && h[i][1] <= .05) { end = h[i - 1][0]; won = 2; }
    }
    if (!end && k.closed && h.length && (h[h.length - 1][1] >= .95 || h[h.length - 1][1] <= .05)) { end = h[h.length - 1][0]; won = h[h.length - 1][1] >= .95 ? 1 : 2; }
    if (!end) continue;
    const mp = (m.maps || [])[+n[1] - 1], seen = mp && mp.w === won ? mp : null;
    out.push({ k: +n[1], end, won, name: seen && seen.map ? seen.map : "", score: seen && seen.s1 != null ? (won === 1 ? `${seen.s1}-${seen.s2}` : `${seen.s2}-${seen.s1}`) : "" });
  }
  return out.sort((u, w) => u.k - w.k);
}
// the nearest point's price on a line at time t
const mkAt = (h, t) => { let j = 0; h.forEach((x, i) => { if (Math.abs(x[0] - t) < Math.abs(h[j][0] - t)) j = i; }); return h[j][1]; };
/* the chart: both teams' market price, the model's chance dashed for the team it favours against the price and
   only up to the start, and a blip on the winner's line where each map ended. A stretched 1000 x 300 box; every
   label is HTML, so nothing distorts. */
function mkChart(a, b, o) {
  if (a === undefined) return `<div class="mk-chart"><p class="mk-none">Loading price history…</p></div>`;
  const now = Date.now() / 1000, span = (MK_RANGES.find(r => r[0] === MKT.ui.range) || MK_RANGES[2])[2];
  const idx = (a || []).map((x, i) => i).filter(i => a[i][0] >= now - span);
  if (!a) return `<div class="mk-chart"><p class="mk-none">No price history right now.</p></div>`;
  if (idx.length < 5) return `<div class="mk-chart"><p class="mk-none">${a.length < 5 ? "Loading price history…" : "No price history in this range yet."}</p></div>`;
  const stride = Math.ceil(idx.length / 420), keep = idx.filter((_, j) => j % stride === 0 || j === idx.length - 1);
  const pa = keep.map(i => a[i]), pb = keep.map(i => b[i]);
  const t0 = pa[0][0], t1 = Math.max(now, pa[pa.length - 1][0]), X = t => (t - t0) / ((t1 - t0) || 1);
  const vals = pa.concat(pb).map(x => x[1]).concat(o.model != null ? [o.model] : []);
  // zoomed to the data with room above and below, so no line sits on the frame
  const vmin = Math.min(...vals), vmax = Math.max(...vals), pad = Math.max(.02, (vmax - vmin) * .14);
  const lo = Math.max(0, vmin - pad), hi = Math.min(1, vmax + pad);
  const Y = v => 1 - (v - lo) / ((hi - lo) || 1);
  const step = [.01, .02, .05, .1, .2, .25].find(s => (hi - lo) / s <= 7) || .25, ticks = [];
  for (let v = Math.ceil(lo / step - 1e-9) * step; v <= hi + 1e-9; v += step) ticks.push(v);
  const path = p => `M${p.map(x => `${(X(x[0]) * 1000).toFixed(1)} ${(Y(x[1]) * 300).toFixed(1)}`).join("L")}`;
  const hasStart = o.start >= t0 && o.start <= t1;
  const showModel = o.model != null && o.start > t0;
  const yM = showModel ? Y(o.model) * 300 : 0, xM = showModel ? X(Math.min(o.start, t1)) * 1000 : 0;
  const last = i => (i === "a" ? pa : pb)[pa.length - 1];
  const end = i => `<div class="mk-end ${i}${o.live ? " live" : ""}" style="left:${(X(last(i)[0]) * 100).toFixed(2)}%;top:${(Y(last(i)[1]) * 100).toFixed(2)}%"></div>`;
  const xs = [.1, .35, .6, .85].map(f => t0 + (t1 - t0) * f);
  // each line's last price sits on the axis in its colour; the grid labels it would cover step aside
  let ya = Y(last("a")[1]), yb = Y(last("b")[1]);
  if (Math.abs(ya - yb) < .08) { const m = (ya + yb) / 2, s = ya <= yb ? -1 : 1; ya = m + s * .04; yb = m - s * .04; }
  const tags = [["a", ya], ["b", yb]], near = v => tags.some(g => Math.abs(Y(v) - g[1]) < .07);
  // the label sits above the dashed line, or below it at the top edge or when a price line starts just above it
  const yStart = [pa, pb].map(p => Y(p[0][1]) * 300);
  const mName = o.names[o.modelSide === "b" ? 1 : 0], mBelow = yM < 30 || yStart.some(y => y < yM && yM - y < 30);
  // each ended map: a blip where its winner's line landed (its highest point within five minutes of the map's end),
  // with each team's series price ten minutes before and five after
  const blips = (o.run || []).filter(r => r.end >= t0 && r.end <= t1).map(r => {
    const c = r.won === 1 ? "a" : "b", p = c === "a" ? pa : pb;
    const at = p.filter(q => Math.abs(q[0] - r.end) <= 300).reduce((u, q) => q[1] > u[1] ? q : u, [r.end, mkAt(p, r.end)]);
    return { ...r, c, x: X(at[0]) * 100, y: Y(at[1]) * 100,
      was: [mkAt(pa, r.end - 600), mkAt(pb, r.end - 600)], now: [mkAt(pa, r.end + 300), mkAt(pb, r.end + 300)] };
  });
  const edge = x => x > 90 ? ";transform:translate(-100%,-150%)" : x < 10 ? ";transform:translate(0,-150%)" : "";
  MKT.plot = { a: pa, b: pb, X, Y, names: o.names, blips };
  return `<div class="mk-chart">
    <div class="mk-area" tabindex="0" data-mkf="plot" role="img" aria-label="${esc(o.names[0])} from ${mkCents(pa[0][1])} to ${mkCents(last("a")[1])}, ${esc(o.names[1])} from ${mkCents(pb[0][1])} to ${mkCents(last("b")[1])}${blips.map(r => `; map ${r.k} won by ${esc(o.names[r.won - 1])}`).join("")}. Use the left and right arrow keys to read it.">
      <svg viewBox="0 0 1000 300" preserveAspectRatio="none" aria-hidden="true">
        ${ticks.map(v => `<line class="mk-grid" x1="0" x2="1000" y1="${(Y(v) * 300).toFixed(1)}" y2="${(Y(v) * 300).toFixed(1)}"/>`).join("")}
        ${xs.map(t => `<line class="mk-grid" x1="${(X(t) * 1000).toFixed(1)}" x2="${(X(t) * 1000).toFixed(1)}" y1="0" y2="300"/>`).join("")}
        ${hasStart && o.start < t1 ? `<line class="mk-kick" x1="${(X(o.start) * 1000).toFixed(1)}" x2="${(X(o.start) * 1000).toFixed(1)}" y1="0" y2="300"/>` : ""}
        ${showModel ? `<line class="mk-model ${o.modelSide}" x1="0" x2="${xM.toFixed(1)}" y1="${yM.toFixed(1)}" y2="${yM.toFixed(1)}"/>` : ""}
        <path class="mk-line a" d="${path(pa)}"/><path class="mk-line b" d="${path(pb)}"/>
      </svg>${blips.map((r, k) => `<div class="mk-blip ${r.c}" data-bl="${k}" style="left:${r.x.toFixed(2)}%;top:${r.y.toFixed(2)}%"></div><span class="mk-bl ${r.c}" style="left:${r.x.toFixed(2)}%;top:${r.y.toFixed(2)}%${edge(r.x)}">Map ${r.k} · ${esc(o.names[r.won - 1])}</span>`).join("")}${showModel ? `<span class="mk-mlab ${o.modelSide}${mBelow ? " below" : ""}" style="top:${(yM / 3).toFixed(1)}%">Our chance · ${esc(mName)} ${(o.model * 100).toFixed(1)}%</span>` : ""}${end("a")}${end("b")}<div id="mkHov"></div></div>
    <div class="mk-y">${ticks.filter(v => !near(v)).map(v => `<span style="top:${(Y(v) * 100).toFixed(1)}%">${Math.round(v * 100)}¢</span>`).join("")}${tags.map(g => `<span class="last ${g[0]}" style="top:${(g[1] * 100).toFixed(1)}%">${mkCents(last(g[0])[1])}</span>`).join("")}</div>
    <div class="mk-x">${xs.map(t => `<span style="left:${(X(t) * 100).toFixed(1)}%">${esc(mkClock(t, t1 - t0))}</span>`).join("")}</div>
  </div>`;
}
// the crosshair: moved directly, so the 5 s repaint and a finger on the chart never fight
function mkHover(f) {
  const box = document.getElementById("mkHov"), pl = MKT.plot;
  MKT.ui.hover = f;
  if (!box) return;
  const dots = document.querySelectorAll("#mkBody .mk-blip");
  if (f == null || !pl) { box.innerHTML = ""; dots.forEach(d => d.classList.remove("on")); return; }
  const t = pl.a[0][0] + f * (pl.a[pl.a.length - 1][0] - pl.a[0][0]);
  let j = 0;
  pl.a.forEach((x, i) => { if (Math.abs(x[0] - t) < Math.abs(pl.a[j][0] - t)) j = i; });
  // near a map's blip: who won it, and how each team's series price moved around it
  const slack = (pl.a[pl.a.length - 1][0] - pl.a[0][0]) * .02;
  const hit = pl.blips.findIndex(r => Math.abs(t - r.end) <= slack), r = pl.blips[hit];
  dots.forEach(d => d.classList.toggle("on", +d.dataset.bl === hit));
  const row = (i, n) => { const d = r.now[i] - r.was[i]; return `<span><span>${esc(n)}</span>${mkCents(r.was[i])} → ${mkCents(r.now[i])} <em class="${d < 0 ? "dn" : "up"}">${mkPts(d)}¢</em></span>`; };
  const x = r ? r.x : pl.X(pl.a[j][0]) * 100;
  const dot = (p, c) => `<div class="mk-dot ${c}" style="left:${x.toFixed(2)}%;top:${(pl.Y(p[j][1]) * 100).toFixed(2)}%"></div>`;
  const tip = r ? `<p class="mv">${esc(pl.names[r.won - 1])} won map ${r.k}${r.name ? `, ${esc(r.name)}` : ""}${r.score ? ` ${esc(r.score)}` : ""}${row(0, pl.names[0])}${row(1, pl.names[1])}<small>Series price around ${esc(mkClock(r.end, 0))}</small></p>`
    : `<b><span>${esc(pl.names[0])}</span>${mkCents(pl.a[j][1])}</b><b><span>${esc(pl.names[1])}</span>${mkCents(pl.b[j][1])}</b><i>${esc(mkStamp(pl.a[j][0]))}</i>`;
  box.innerHTML = `<div class="mk-cross" style="left:${x.toFixed(2)}%"></div>${r ? "" : dot(pl.a, "a") + dot(pl.b, "b")}
    <div class="mk-tip" style="${x > 58 ? `right:${(100 - x + 1.5).toFixed(2)}%` : `left:${(x + 1.5).toFixed(2)}%`}">${tip}</div>`;
}
document.addEventListener("pointermove", e => {
  const a = e.target.closest && e.target.closest(".mk-area");
  if (a) { const r = a.getBoundingClientRect(); mkHover(Math.max(0, Math.min(1, (e.clientX - r.left) / r.width))); }
  else if (MKT.ui.hover != null) mkHover(null);
});
document.addEventListener("keydown", e => {
  if (!e.target.closest || !e.target.closest(".mk-area")) return;
  if (e.key === "Escape") return mkHover(null);
  if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;
  e.preventDefault();
  mkHover(Math.max(0, Math.min(1, (MKT.ui.hover == null ? 1 : MKT.ui.hover) + (e.key === "ArrowLeft" ? -.02 : .02))));
});
document.addEventListener("click", e => {
  const t = e.target.closest && e.target.closest("[data-mkkind],[data-mkrange],[data-mkgo]");
  if (!t || !t.closest("#mkBody")) return;
  if (t.dataset.mkgo) { MKT.next = t.dataset.mkgo; return; }   // the link itself navigates; the match opens on this tab
  if (t.dataset.mkkind) MKT.ui.kind = t.dataset.mkkind;
  if (t.dataset.mkrange) MKT.ui.range = t.dataset.mkrange;
  mktPaint();
});
// the plays on other matches, from the engine's board: green first, then amber at +2 points or more; starting within a day (earlier prices are thin) or in play
const MK_MIN_POINTS = .02;
function mkOther(key) {
  const board = mktBoard();
  if (!board) return "";
  const rev = Object.create(null);
  for (const id of Object.keys(DATA.mkt.m)) rev[DATA.mkt.m[id].k] = id;
  const now = Date.now(), out = [];
  for (const x of board) {
    const id = rev[x.k], b = x.best;
    if (x.k === key || !id || !MATCH[id] || x.stale || !b || b.points == null || (x.state === "pre" && Date.parse(x.start) - now > 864e5)) continue;
    if (b.rating !== "green" && !(b.rating === "amber" && b.points >= MK_MIN_POINTS)) continue;
    out.push({ id, team: b.team, opp: b.team === x.a ? x.b : x.a, rating: b.rating, points: b.points, net: b.net, why: b.rating === "green" && !/unproven/.test(b.label || "") ? `${b.label || ""}, unproven` : b.label || "" });
  }
  if (!out.length) return "";
  const rank = r => r.rating === "green" ? 0 : 1;
  return `<section class="mk-plays"><h3>Plays on other matches</h3>${out.sort((u, w) => rank(u) - rank(w) || w.points - u.points).slice(0, 5).map(mkPlayRow).join("")}</section>`;
}
function mkTab(v) {
  const { m, ent } = v, s = mktSnap(ent.k), a = m.t1, b = m.t2;
  if (s === undefined) return `<section class="mk-tab" id="mkBody"><p class="empty">Loading market prices…</p></section>`;
  if (!s || !s.markets.length) return `<section class="mk-tab" id="mkBody"><p class="empty">Market prices aren't available for this match yet.</p></section>`;
  const ui = MKT.ui, x = s.markets.find(k => k.kind === ui.kind) || s.markets[0];
  // the engine names its sides by Faceoff team (market_map team_a / team_b); turn them to this page's order
  const flip = s.a === b && s.b === a, same = s.a === a && s.b === b;
  const qa = flip ? x.b : x.a, qb = flip ? x.a : x.b;
  const start = Date.parse(s.start) / 1000, live = s.state === "live";
  const pa = x.kind === "series" && v.pred && (same || flip) ? pFor(v.pred, v.bo).p : null;   // the dashed line, up to the start
  // token a's history, as each team's price on this page; the live end comes from the snapshot, so the line moves
  const raw = mktHist(ent.k, x.kind);
  const series = c => {
    if (!raw) return raw;
    const q = c === "a" ? qa : qb, h = raw.map(r => [r[0], (c === "a") === !flip ? r[1] : 1 - r[1]]);
    return !x.closed && q.best_bid != null && q.best_ask != null ? h.concat([[Date.now() / 1000, (q.best_bid + q.best_ask) / 2]]) : h;
  };
  const ha = series("a"), hb = series("b");
  const range = (MK_RANGES.find(r => r[0] === ui.range) || MK_RANGES[2]);
  const change = h => {
    if (!h || h.length < 2) return "";
    const first = h.find(r => r[0] >= Date.now() / 1000 - range[2]) || h[0], d = h[h.length - 1][1] - first[1];
    const c = Math.abs(d) < .0005 ? "flat" : d > 0 ? "up" : "dn";
    return `<span class="mk-ch ${c}">${c === "up" ? "+" : c === "dn" ? "−" : ""}${(Math.abs(d) * 100).toFixed(1)}¢</span>`;
  };
  const elapsed = (Date.now() - (MKT.at[ent.k] || Date.now())) / 1000;
  const ages = [qa.age_s, qb.age_s].filter(t => t != null).map(t => t + elapsed), age = ages.length ? Math.max(...ages) : null;
  const stale = !x.closed && (s.poll_failing || qa.stale || qb.stale || age == null || age > x.cadence_s + MKT_STALE_S);
  // the ratings on this match: the series market's, whichever market the chart shows; worked out by the engine
  const sm = s.markets.find(k => k.kind === "series"), ra = sm && (flip ? sm.b : sm.a).rate, rb = sm && (flip ? sm.a : sm.b).rate;
  const sit = s.sit && s.sit.label ? `${esc(s.sit.label)}${s.table_version ? "" : ". No estimates right now"}` : sm ? "" : "No series market, no estimate";
  // the dashed line belongs to the team with more points after costs
  const modelSide = ra && rb && (rb.points || -9) > (ra.points || -9) ? "b" : "a";
  // the dashed line is the same chance the ticket shows for that team: the engine's estimate, else the page's
  const mr = modelSide === "a" ? ra : rb, mEst = mr && mr.estimate != null ? mr.estimate : modelSide === "a" ? pa : 1 - pa;
  const run = x.kind === "series" ? mkMapEnds(s, ent.k, flip, m) : [];
  const chart = mkChart(ha, hb, { live, start, model: pa == null ? null : mEst, modelSide, names: [shortName(a), shortName(b)], run });
  // the ticket: one line per team; the page's own chance stands in for the model until the start when the engine has no estimate
  const isSeries = x.kind === "series", mFor = c => pa == null || live ? null : c === "a" ? pa : 1 - pa;
  const ticket = `<div class="mk-tk"><div class="mk-th" aria-hidden="true"><span></span><span title="What one share costs now, fee included. It pays $1 if the team wins.">Price</span><span>Change ${range[1]}</span><span title="Our chance the team wins; the range is where we think the real chance falls">Our chance</span><span title="Green: even the low end of our range is above the price (still unproven). Monitor: our chance is above the price, but the range includes a loss. Pass: our chance is not above the price.">Rating</span></div>
    ${mkRow(a, "a", qa, change(ha), isSeries ? ra : null, mFor("a"), isSeries && !!sm, x.closed)}${mkRow(b, "b", qb, change(hb), isSeries ? rb : null, mFor("b"), isSeries && !!sm, x.closed)}</div>`;
  const early = !live && start - Date.now() / 1000 > 86400 ? `<span class="mk-note" title="These markets stay thin until hours before the match.">Early price, thin market</span>` : "";
  const down = s.poll_failing ? `<span class="mk-note">Not updating, last prices shown</span>` : "";
  const tabs = s.markets.map(k => `<button type="button" class="mk-opt${k.kind === x.kind ? " on" : ""}" data-mkkind="${esc(k.kind)}" data-mkf="kind-${esc(k.kind)}" aria-pressed="${k.kind === x.kind}">${k.kind === "series" ? `Series${s.bo ? ` Bo${esc(s.bo)}` : ""}` : `Map ${esc(k.kind.slice(3))}`}</button>`).join("");
  const ranges = MK_RANGES.map(r => `<button type="button" class="mk-opt${ui.range === r[0] ? " on" : ""}" data-mkrange="${r[0]}" data-mkf="range-${r[0]}" aria-pressed="${ui.range === r[0]}">${r[1]}</button>`).join("");
  const other = mkOther(ent.k);
  return `<section class="mk-tab mk-full" id="mkBody">
    ${ticket}
    <div class="mk-bar"><div class="mk-opts">${tabs}</div><div class="mk-opts mk-rng">${ranges}</div></div>
    <div class="mk-main${other ? " side" : ""}">${chart}${other}</div>
    <div class="mk-stats">${down}${early}${sit ? `<span>${sit}</span>` : ""}<span><b>${mkUsd(x.volume)}</b> volume</span><span><b>${mkCents(qa.spread)}</b> spread</span><span${stale ? ` class="st"` : ""}>${x.closed ? "Closed" : `Updated <b${stale ? ` class="st"` : ""}>${mkAgo(age)}</b>${stale ? ", stale" : ""}`}</span><span class="src">Prices: Polymarket</span></div></section>`;
}

