// ---- map data provenance (map_record.py, docs/fixes/fix-map-data-provenance.md) ----
// The model counts maps from tracked S/A main events only (mapRec). What the site SHOWS counts every
// map in the 90 days, every tier the same (mapShown, owner 2026-12-01). Records are point in time:
// maps dated before the day only.
const [MAP_WIN, MAP_LOW_COV, MAP_MIN] = DATA.mapcfg || [90, 0.7, 5];
const plural = (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`;
const mapDay = pred => (pred && pred.dy) || DATA.as_of;
// map_record.record(): {counted, all: {map: [won, n]}, events: {map: [[event, won, n, ref]]}, maps: [counted, all], coverage}
const MAPLOG_CACHE = {};
const EV_NAME = Object.fromEntries((DATA.events || []).map(e => [e.name, e]));   // the maplog names events by name
function mapLog(t, day, win = MAP_WIN) {
  const key = `${t}|${day}|${win}`;
  if (MAPLOG_CACHE[key]) return MAPLOG_CACHE[key];
  const L = DATA.maplog || {}, out = { counted: {}, all: {}, events: {}, maps: [0, 0], coverage: null };
  const rows = L.t && L.t[t];
  if (rows && L.base) {
    const b = Date.parse(L.base + "T00:00:00Z") / 864e5, hi = Date.parse(day + "T00:00:00Z") / 864e5 - b, lo = hi - win;
    const ev = {};
    for (const [d, e, m, won, ref] of rows) {
      if (d < lo || d >= hi) continue;
      const mp = L.mp[m];
      for (const k of ref ? ["all"] : ["all", "counted"]) { const r = out[k][mp] || (out[k][mp] = [0, 0]); r[0] += won; r[1] += 1; }
      const kk = `${mp}\u0000${L.ev[e]}\u0000${ref}`, r = ev[kk] || (ev[kk] = [0, 0, d]); r[0] += won; r[1] += 1; if (d > r[2]) r[2] = d;
      out.maps[1] += 1; if (!ref) out.maps[0] += 1;
    }
    for (const [kk, [w, n, last]] of Object.entries(ev)) { const [mp, e, ref] = kk.split("\u0000"); (out.events[mp] = out.events[mp] || []).push([e, w, n, +ref, last]); }
    // most recent activity first: an event still running (the team has played there, it is not finished)
    // above finished ones, then the last day the team played there, newest first
    const going = e => { const x = EV_NAME[e]; return x && x.status !== "finished" ? 1 : 0; };
    for (const l of Object.values(out.events)) l.sort((x, y) => going(y[0]) - going(x[0]) || y[4] - x[4] || x[3] - y[3] || y[2] - x[2] || x[0].localeCompare(y[0]));
    if (out.maps[1]) out.coverage = out.maps[0] / out.maps[1];
  }
  return (MAPLOG_CACHE[key] = out);
}
// What the site SHOWS for a team on a map (owner, 2026-12-01): every map played in the 90 days, whatever the event's
// tier, one record, so a team that plays more lower-tier events simply shows more maps. -> [win rate, maps] or null.
// Display only: the veto simulation and the win chances still use the counted record (mapRec).
function mapShown(pred, t, mp) {
  const a = mapLog(t, mapDay(pred)).all[mp];
  return a && a[1] ? [a[0] / a[1], a[1]] : mapRec(pred, t, mp);
}
// the counted record in words, sample first, always with the percentage; N/A when the map was never played
function mapCountedText(v) {
  if (!v || !v[1]) return `N/A: no maps played`;
  const [w, n] = v;
  return `${plural(n, "map")} · ${w}-${n - w} · ${Math.round(w / n * 100)}%`;
}
// the reference record, only when it adds maps the counted record does not have
function mapRefText() {
  return "";   // every event counts the same in what the site shows (mapShown): no separate reference record
}
// which tournaments a map's games came from, the one played most recently first
const covPct = c => c == null ? "no maps" : `${Math.round(c * 100)}%`;
// the veto header's coverage line and the low-coverage flag (either team below MAP_LOW_COV)
// teams whose maps are mostly outside the counted events: one line each, for Notes or under a map table
function mapLowItems(pred, a, b) {
  return [a, b].map(t => [t, mapLog(t, mapDay(pred))]).filter(([, r]) => r.coverage != null && r.coverage < MAP_LOW_COV)
    .map(([t, r]) => `<b>${esc(shortName(t))}</b> low map coverage: map rates use ${r.maps[0]} of ${r.maps[1]} maps, so they are partial`);
}
function mapCoverage() {
  return "";   // the rates shown now cover every map played (mapShown), so there is no partial-coverage warning
}
// a map number in a small slot: sample first; "few" below MAP_MIN (no percentage)
function mapSlot(v) {
  if (!v) return "N/A";
  return v[1] < MAP_MIN ? `${plural(v[1], "map")}` : `${v[1]} · ${Math.round(v[0] * 100)}%`;
}
function mapTip(t, mp, v, rec, when) {
  return `${t}, ${mp} (${when}): ${mapCountedText(v ? [Math.round(v[0] * v[1]), v[1]] : null)}`;
}

// Pick and ban chances for a format (the build's compact form, see build_viewer.vd_encode):
// five thousandths per pool map in pool order, in two base-32 characters each.
const B32 = "0123456789abcdefghijklmnopqrstuv";
function vdFor(pred, bo) {
  const c = pred && pred.vd && pred.vd[String(bo)];
  if (!c || !c.pl || !c.m) return null;
  const maps = [...c.pl].map(ch => (DATA.vmaps || [])[VCODE.indexOf(ch)]);
  const k = bo === 1 ? 3 : 5;   // chances per map: a BO1 has no picks
  const rows = maps.map((map, i) => {
    const v = Array.from({ length: k }, (_, n) => {
      const j = (i * k + n) * 2;
      return (B32.indexOf(c.m[j]) * 32 + B32.indexOf(c.m[j + 1])) / 1000;
    });
    if (!map || v.length !== k || c.m.length !== maps.length * k * 2 || v.some(x => !(x >= 0 && x <= 1))) return null;
    return k === 3 ? { map, pa: 0, pb: 0, dec: v[0], ba: v[1], bb: v[2], played: v[0] }
      : { map, pa: v[0], pb: v[1], dec: v[2], ba: v[3], bb: v[4], played: v[0] + v[1] + v[2] };
  });
  if (rows.some(r => !r)) return null;
  const names = s => [...(s || "")].map(ch => (DATA.vmaps || [])[VCODE.indexOf(ch)]).filter(Boolean);
  return { rows, startA: typeof c.st === "number" ? c.st / 1000 : null,
    masked: { a: names((c.mk || [])[0]), b: names((c.mk || [])[1]) },
    cold: { a: (c.cd || "").includes("a"), b: (c.cd || "").includes("b") }, warn: Array.isArray(c.w) ? c.w : [] };
}
/* The matchup grids (viewer/build_viewer.py pair_shards): DATA.pairs, every rated pair today, and
   DATA.epairs, each tournament's own grid, are not in the page. DATA.pshard lists the files:
   pairs/<v>/<team slug>.json and pairs/<v>/e/<event slug>/<team slug>.json, each {team 2: call} for
   one team 1, fetched the first time a view asks and kept for the visit. The page keeps inline only
   the calls a list needs at first paint (a match with no stored call). pairCode is the one reader:
   -> the coded call, null (no such pair, or its file failed), or undefined (its file is on its way). */
/* Every content-hashed lazy file (pairs/, h2h/, vd/, rt/, major/) is read through lazyGet: its JSON, or null when
   it failed. Each build deletes the last build's folders, so a page left open across a deploy asks for files that
   are gone, and the host caches that 404 as immutable: a 404 is asked once more past the browser cache, and a file
   still missing runs the fresh-data check at once (freshNow), which marks the page out of date (STALE.on) and
   offers the reload. */
const STALE = { on: false };
// a Major stage or the playoffs whose file went with an older build: a note in its place, never an empty Pick'Em
const mjStaleNote = (ico, title, sub) => STALE.on ? `<div class="mj-stage">${evSec(ico, title, sub, `<p class="mi-stale mj-stale" role="status">The site has updated since this page loaded, so this stage could not load. <button type="button" data-mjreload>Refresh the page</button></p>`)}</div>` : "";
document.addEventListener("click", ev => { if (ev.target.closest && ev.target.closest("#view [data-mjreload]")) location.reload(); });
let freshNow = () => {};   // set by the fresh-data check below
const LAZY_MISS = {};
function lazyGet(url) {
  const get = o => fetch(url, o).then(r => r.ok ? r.json() : r.status === 404 ? LAZY_MISS : null);
  return get().then(j => j === LAZY_MISS ? get({ cache: "reload" }) : j).catch(() => null)
    .then(j => { if (j !== LAZY_MISS) return j; freshNow(); return null; });
}
// a file with a fixed name that each deploy rewrites in place (ctx/, sim/): asked past the browser cache, no stale retry
const plainGet = url => fetch(url, { cache: "no-cache" }).then(r => r.ok ? r.json() : null).catch(() => null);
/* The one lazy-file accessor. Every store of files read after a click (PAIRS, LAZY, RTS, MJF, SIM, CTX) is a
   lazyStore: {got, wait, ask} by key, and store.read(key, url, quiet) answers the file (loaded; null when it is
   absent or failed) or undefined (on its way). The first read fetches it, once per visit; a later read while it is
   on its way waits for the same fetch. quiet: a warm-up fetch that does not count as a view asking for the file.
   Options: get(url) the fetch (default lazyGet, the content-hashed folders and the stale-build check), keep(j) what
   is stored (default the object, else null) and done(key, value, asked), the store's own re-render rule once the
   file lands (asked: a view, not only a warm-up, asked for it). */
function lazyStore(o = {}) {
  const S = { got: {}, wait: {}, ask: {} }, get = o.get || lazyGet, keep = o.keep || (j => j && typeof j === "object" ? j : null);
  S.read = (key, url, quiet) => {
    if (key in S.got) return S.got[key];
    if (!quiet) S.ask[key] = 1;
    if (!S.wait[key]) S.wait[key] = get(url).then(j => {
      S.got[key] = keep(j); delete S.wait[key];
      const asked = !!S.ask[key]; delete S.ask[key];
      if (o.done) o.done(key, S.got[key], asked);
    });
    return undefined;
  };
  return S;
}
// the pages that show a pair's call redraw when a file a view asked for lands
const PAIRS = lazyStore({ done: (url, f, asked) => { if (asked && /^#?(home|compare)?$|^#e-|^#major/.test(location.hash)) rerender(); } });
// quiet: a prefetch (pairWarm) that never redraws the page when it lands, unless a view asks for the same file meanwhile
function pairFile(url, quiet) { return PAIRS.read(url, url, quiet); }
function pairCode(ev, a, b) {
  const inl = ev ? (DATA.epairs[ev] || {}) : DATA.pairs, k = `${a}|${b}`;
  if (inl[k]) return inl[k];
  const ix = DATA.pshard, have = ix && (ev ? (ix.e[ev] || []) : ix.p);
  if (!have || !have.includes(a) || !T[a]) return null;
  const f = pairFile(`${PAIR_DIR}/${ix.v}/${ev ? `e/${ev}/` : ""}${T[a].slug}.json`);
  return f === undefined ? undefined : (f && f[b]) || null;
}
const PAIR_DIR = "pairs";
// a promise that settles once team a's file for that grid is in (or failed): for code that cannot re-render
function pairReady(ev, a) {
  if (pairCode(ev, a, "") !== undefined) return Promise.resolve();
  const ix = DATA.pshard;
  return PAIRS.wait[`${PAIR_DIR}/${ix.v}/${ev ? `e/${ev}/` : ""}${T[a].slug}.json`] || Promise.resolve();
}
// Warm on intent (below): fetch, quietly, the files matchupPred(e, a, b) will read, in its order: the
// tournament's file for team 1, then today's when that file lacks the pair. Nothing for an inline pair.
function pairWarm(ev, a, b) {
  const ix = DATA.pshard, k = `${a}|${b}`;
  if (!ix || !T[a] || !T[b] || a === b) return;
  const file = g => `${PAIR_DIR}/${ix.v}/${g ? `e/${g}/` : ""}${T[a].slug}.json`;
  const today = () => { if (!DATA.pairs[k] && ix.p.includes(a)) pairFile(file(null), true); };
  if (!ev) return today();
  if ((DATA.epairs[ev] || {})[k]) return;
  if (!(ix.e[ev] || []).includes(a)) return today();
  const u = file(ev), f = pairFile(u, true);
  if (f === undefined) PAIRS.wait[u].then(() => { if (!(PAIRS.got[u] || {})[b]) today(); });
  else if (!(f || {})[b]) today();
}
// the tournament's own grid first (stand-ins, its map pool), else today's: undefined while a file loads
function matchupPred(e, a, b) {
  const ec = e ? pairCode(e.slug, a, b) : null;
  if (ec === undefined) return undefined;
  if (ec) {
    const p = decode(ec);
    if (e.status === "finished" && DATA.emr && DATA.emr[e.slug]) p.mr = DATA.emr[e.slug];   // records as of the event's first day
    return p;
  }
  const c = pairCode(null, a, b);
  return c === undefined ? undefined : decode(c);
}
/* Lazy stores beside the page (viewer/build_viewer.py lazy_files), the matchup grids' pattern: files in a
   content-hashed folder, an index in DATA naming the files that exist (DATA.h2hix, DATA.vdix), one reader
   each that answers loaded, absent or still loading. A file is fetched once per visit, never at first paint;
   a failed one reads as absent, so its view shows its usual no-data state. */
const LAZY = lazyStore({ done: () => {
  // the matchup tabs that read these files (Home, a match page, a tournament's Matchup tab)
  if (/^#?(home|compare)?$|^#[em]-/.test(location.hash) && ["h2h", "analytics", "veto"].includes(desk.tab)) rerender();
  else if (/^#record(\.\w+)?$/.test(location.hash)) rerender();   // the Stats page: the live calls (Calls tab)
  else if (/^#matches(\.results)?$/.test(location.hash)) rerender();   // Match Center's Results: the Live Calls
} });
function lazyFile(url) { return LAZY.read(url, url); }
// head-to-head meetings, newest first (build_viewer h2h_shards: one file per team, every pair it is in):
// -> the list ([] when the two never met), null (its file failed) or undefined (its file is on its way).
// Either team's file answers, so a pair costs one fetch: b's when it is already in, else a's.
function h2hOf(a, b) {
  const ix = DATA.h2hix;
  if (!ix || !T[a] || !T[b] || !ix.t.includes(a) || !ix.t.includes(b)) return [];   // no file: they never met
  const url = t => `h2h/${ix.v}/${T[t].slug}.json`, fb = LAZY.got[url(b)];
  if (fb) return fb[a] || [];
  const f = lazyFile(url(a));
  return f === undefined ? undefined : f ? f[b] || [] : null;
}
// a finished match's pick / ban chances (build_viewer vd_shards: one file per tournament): true while the file
// loads; once it is in, the chances go back on the match's own call (m.pred.vd) as built; a failed file leaves none
function vdWait(m) {
  const ix = DATA.vdix, c = m && m.pred;
  if (!ix || !c || c.vd || !m.finished || !ix.e.includes(m.ev)) return false;
  const f = lazyFile(`vd/${ix.v}/${m.ev}.json`);
  if (f === undefined) return true;
  if (f && f[m.id]) c.vd = f[m.id];
  return false;
}
// a team's round tendencies (build_viewer rt_shards, insights/round_tendencies.py: its S/A maps of the last year
// against what its map odds give): the file's object, null (no file: no maps in the data, or it failed) or
// undefined (on its way). Read only by the team page's Maps panel and an upcoming match's read, after a click.
const RTS = lazyStore({ done: () => { if (/^#[tm]-/.test(location.hash)) rerender(); } });
function rtOf(t) {
  const ix = DATA.rtix;
  if (!ix || !T[t] || !ix.t.includes(t)) return null;
  const url = `rt/${ix.v}/${T[t].slug}.json`;
  return RTS.read(url, url);
}
// a curve of DATA.rtix.c at map chance p (round_tendencies.Baseline.at: linear on the logit grid, flat past the ends)
function rtAt(arr, p) {
  const [lo, step, n] = DATA.rtix.c.g, q = Math.min(Math.max(p, 1e-4), 1 - 1e-4);
  const x = (Math.min(Math.max(Math.log(q / (1 - q)), lo), lo + step * (n - 1)) - lo) / step, i = Math.min(Math.floor(x), n - 2), f = x - i;
  return arr[i] * (1 - f) + arr[i + 1] * f;
}
// the matchup's expected rounds on its likely maps from the map odds, plus the two teams' over-21.5 leans
// (round_tendencies.match_line, same words); never the pair's own history (it does not carry forward)
function rtLine(pred, a, b, bo, A, B) {
  const c = DATA.rtix && DATA.rtix.c, V = pred && vetoFor(pred, bo);
  if (!c || !V || !V.maps || !V.maps.length || !V.map_p) return "";
  const lean = x => (x && x.lean && x.lean.over && x.lean.over[0]) || 0, flag = x => !!(x && (x.flags || []).includes("over"));
  const la = lean(A), lb = lean(B), fa = flag(A), fb = flag(B), na = shortName(a), nb = shortName(b);
  const ps = V.maps.map((_, i) => V.map_p[i]).filter(p => p > 0 && p < 1);
  if (!ps.length) return "";
  const rounds = ps.reduce((s, p) => s + rtAt(c.tot, p), 0) / ps.length;
  const over = Math.min(.98, Math.max(.02, ps.reduce((s, p) => s + rtAt(c.over, p), 0) / ps.length + la + lb));
  const lw = x => x > 0 ? "long" : "short";
  const tail = fa && fb && (la > 0) === (lb > 0) ? `both teams lean ${lw(la)}` : fa && fb ? `${na} lean ${lw(la)}, ${nb} ${lw(lb)}`
    : fa || fb ? `${fa ? na : nb} lean ${lw(fa ? la : lb)}, ${fa ? nb : na} show no lean on the total` : "neither team leans on the total beyond its odds";
  return `Expected rounds per map ~${rounds.toFixed(1)} on the likely maps (${V.maps.slice(0, ps.length).join(", ")}); over 21.5 about ${Math.round(over * 100)}%; ${tail}.`;
}

