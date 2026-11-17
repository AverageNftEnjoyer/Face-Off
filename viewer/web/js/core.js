/* ---------------- shared state: what crosses feature lines ----------------
   The page script is one global scope split into parts (viewer/web/js/, in load order); a part may read any name an
   earlier part defined. These are the names more than one feature reads or writes; everything else stays inside its
   feature, named with its prefix: ho* home, ev* / tz* tournaments (one event / the list), mx* Match Center and
   Simulate, tm* team page, rk* rankings, rec* / TRACK Stats, an* Analytics tab, nx* matchup notes, mk* / mkt* Market
   tab, mj* / MJ* Major, al* alert settings.
   Data (read only, every view): DATA, IMG, FIXTURES, RESULTS, META, NOTES (boot.js: the build's data markers); T (teams
     by name), NAMES, CMP_NAMES, BY_SLUG, EV, EV_BY, MATCH (core.js, below).
   The visitor's choices, kept for the visit (a re-render reads them):
     desk (desk.js): the matchup on the dashboard (Home, a match page, a tournament's Matchup tab): teams a / b, the
       featured match, format, section tab, veto spotlight, Evidence popover (evOpen), Analytics page;
     homeUi (home.js) the card row's scroll; evPick / dayPick / evMap (event.js) and evCallF (event-follow.js) per
     tournament; tzF / tzPage / tzSel (events-list.js) the tournaments list; rec (record.js) the Stats filters, pages
     and Filters popup (fOpen); TM (team.js) the team page's range and panels; rkUi (rankings.js) the Rankings page;
     MJ (major-data.js) the Major page and its dialog; FAVS (follow.js) followed tournaments, BETA (beta.js) the beta
     key (both also in localStorage).
   Per render: PAIR (colors.js) the two teams whose colours the view uses, MORE (team.js) long lists' unrendered rows:
     route() clears both.
   Lazy files (lazy-data.js): one lazyStore each (PAIRS, LAZY, RTS, MJF, SIM, CTX), STALE (the page is older than the
     site: a lazy file went with an older build), freshNow (the fresh-data check, set in site-chrome.js). MKT
     (market.js) the Market tab's live prices; QIDX (search.js) the search index, rebuilt when CTX's index lands.
   Wiring: ON / on() (below: who handles which click), AFTER_RENDER / afterRender and ROUTES (router.js). */
/* ---------------- basics ---------------- */
const $ = s => document.querySelector(s);
const esc = s => String(s ?? "").replace(/[&<>"']/g, c => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
/* Feature-owned event handlers: on(type, selector, fn) registers fn(e, el) for events of that type inside an
   element matching selector (el = the closest one; a null selector: every event, el null). One document listener
   per type (onListen, added in interactions.js where the old central click handler was, so it keeps its place
   among the page's other listeners) runs them in the order they were registered, which is the parts' load order,
   and the first that returns true ends the event: a click-outside close registered after a feature's buttons never
   sees a click they took, and still closes on one they let through (a disabled button returns nothing). */
const ON = {};
function on(type, sel, fn) { (ON[type] || (ON[type] = [])).push([sel, fn]); }
function onListen(type, opts) {
  document.addEventListener(type, e => {
    for (const [sel, fn] of ON[type] || []) {
      const el = sel ? e.target.closest(sel) : null;
      if (sel && !el) continue;
      if (fn(e, el) === true) return;
    }
  }, opts);
}
// Every link to another site built from data goes through extHref (docs/security/19-open-redirect.md): the URL
// comes back only if it is https on a host allowed for its kind, else "" and the caller renders no link.
// vod = collectors/events.py VOD_HOSTS (exact hosts); src = insights/notes_facts.py SOURCE_HOSTS (and subdomains).
const EXT_HOSTS = {
  vod: ["youtu.be", "www.youtu.be", "youtube.com", "www.youtube.com", "m.youtube.com", "twitch.tv", "www.twitch.tv", "m.twitch.tv",
        "kick.com", "www.kick.com", "blast.tv", "www.blast.tv", "bilibili.com", "www.bilibili.com", "m.bilibili.com"],
  hltv: ["hltv.org", "www.hltv.org"],
  liquipedia: ["liquipedia.net"],
  src: ["hltv.org", "liquipedia.net", "dust2.us", "dexerto.com"],
};
function extHref(u, kind) {
  let x; try { x = new URL(String(u ?? "")); } catch (e) { return ""; }
  const hosts = EXT_HOSTS[kind] || [], h = x.hostname;
  if (x.protocol !== "https:" || x.username || x.password || x.port) return "";
  const ok = kind === "vod" ? hosts.includes(h) : hosts.some(a => h === a || h.endsWith("." + a));
  return ok ? x.href : "";
}
// an own property of a data map, never one inherited from Object.prototype (#e-constructor, #t-__proto__)
const own = (o, k) => o != null && Object.prototype.hasOwnProperty.call(o, k) ? o[k] : undefined;
const pct = (x, d = 0) => (x * 100).toFixed(d) + "%";
// Largest remainder, same rule as predictor.display_percent: `places` decimals
// on the percentage, and the returned strings sum to exactly 100.00.
function displayPercent(probs, places = 2) {
  const scale = 10 ** places, target = 100 * scale;
  const weights = probs.map(p => (Number.isFinite(p) && p > 0) ? p : 0);
  const total = weights.reduce((a, b) => a + b, 0);
  let base;
  if (!(total > 0)) {
    base = probs.map(() => 0);
    if (base.length) base[0] = target;
  } else {
    const raw = weights.map(w => w / total * target);
    base = raw.map(x => Math.floor(x + 1e-9));
    const left = target - base.reduce((a, b) => a + b, 0);
    const order = raw.map((x, i) => ({ i, frac: x - Math.floor(x + 1e-9) }))
      .sort((a, b) => b.frac - a.frac || a.i - b.i);
    for (let k = 0; k < left; k++) base[order[k].i] += 1;
  }
  return base.map(b => (b / scale).toFixed(places));
}
const T = DATA.teams;
// one ranking on every page: the Rankings page's (stats.elo_rank, active teams on the site, 1..n
// without gaps); a team outside it (no series of any tier in 90 days) has no rank
{ const er = Object.fromEntries(((DATA.stats || {}).elo_rank || []).map(r => [r[0], r[2]]));
  if (Object.keys(er).length) for (const n in T) T[n].rank = er[n] || null; }
// The site's only ranking: series Elo among teams with an Elo and a series of any tier (S/A or
// B-tier) in the last 90 days (T[t].rank, built with stats.elo_rank's rule, events.rank_active)
const eloRank = t => T[t]?.rank ?? 1e9;
const NAMES = Object.keys(T).filter(n => !T[n].inactive).sort((a, b) => eloRank(a) - eloRank(b) || (T[b].elo ?? 0) - (T[a].elo ?? 0));
// teams with series in the data; only these have matchup predictions
const CMP_NAMES = NAMES.filter(n => T[n].series > 0 && T[n].cmp !== false); // cmp: in the DATA.pairs grid (DATA.pshard.p)
const REGION = { europe: "Europe", americas: "Americas", asia: "Asia" };
// a team's region bucket from its Liquipedia region ("eu", "CIS", "South America", "Oceania", ...)
const TEAM_REGION = { eu: "europe", europe: "europe", cis: "europe", africa: "europe", "middle east": "europe",
  na: "americas", sa: "americas", "north america": "americas", "south america": "americas", americas: "americas",
  asia: "asia", china: "asia", oceania: "asia", "southeast asia": "asia", "east asia": "asia" };
const regionOf = t => TEAM_REGION[String(T[t]?.region || "").toLowerCase()] || "";
// rank within the team's region: the same Elo ranking, counted among that region's ranked teams
function regionRank(t) {
  const rg = regionOf(t);
  if (!rg || !T[t]?.rank) return null;
  return 1 + Object.keys(T).filter(x => x !== t && T[x].rank && T[x].rank < T[t].rank && regionOf(x) === rg).length;
}
const eloShort = t => T[t]?.rank ? `#${T[t].rank} Elo` : T[t]?.series ? "Unranked: no series in 90 days" : "No series yet";
const eloLine = t => !T[t] ? "No results in the data" : T[t].series ? `${T[t].rank ? `#${T[t].rank} in our Elo ranking` : "Unranked (no series in 90 days)"}, Elo ${T[t].elo}` : "No series in the data";
const pickTile = (n, attrs, sub = eloShort(n)) => `<button type="button" class="pick" ${attrs}>${logo(n, "lg")}<span class="pn">${esc(n)}</span><span class="pv">${esc(sub)}</span></button>`;
const BY_SLUG = Object.assign(Object.create(null), Object.fromEntries(Object.keys(T).map(n => [T[n].slug, n])));   // inactive teams keep their page; null prototype: #t-constructor finds nothing
const EV = DATA.events;
const EV_BY = Object.assign(Object.create(null), Object.fromEntries(EV.map(e => [e.slug, e])));   // null prototype: #e-constructor finds nothing
const MATCH = Object.create(null);
for (const e of EV) for (const m of e.matches) MATCH[m.id] = { ...m, ev: e.slug };
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const WD = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const dObj = s => new Date(s + "T12:00:00Z");
const fmtDay = s => { const d = dObj(s); return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]}`; };
const fmtDate = s => { const d = dObj(s); return `${d.getUTCDate()} ${MONTHS[d.getUTCMonth()]} ${d.getUTCFullYear()}`; };
const span = (a, b) => a === b ? fmtDate(a) : `${fmtDay(a)} to ${fmtDate(b)}`;
const wday = s => WD[dObj(s).getUTCDay()];
// Match times are stored with the event's UTC offset ("2026-10-09T18:00:00+02:00");
// show them on the visitor's own clock, labelled with their own time zone.
const whenDate = w => { const d = w ? new Date(w) : null; return d && !isNaN(d) ? d : null; };
const clock = w => { const d = whenDate(w); return d ? d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }) : null; };
const tz = w => {
  const d = whenDate(w); if (!d) return "";
  try { return (new Intl.DateTimeFormat([], { timeZoneName: "short" }).formatToParts(d).find(p => p.type === "timeZoneName") || {}).value || ""; }
  catch (e) { return ""; }
};
// the visitor's calendar day for a match time (can differ from the event's local day)
const localDay = w => { const d = whenDate(w); return d ? `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}` : null; };
const ordinal = n => n + (["th", "st", "nd", "rd"][(n % 100 > 10 && n % 100 < 14) ? 0 : n % 10] || "th");

const LABELS = {
  base_strength: ["Team strength", "Elo rating gap"],
  form_30d: ["Last 30 days", "Results vs what the rating expects"],
  form_last5: ["Last 5 series", "Recent swing vs 30-day form"],
  head_to_head: ["Head-to-head", "Meetings in the past year"],
  map_veto: ["Map pool", "Edge on the simulated veto maps"],
  roster: ["Roster", "Stand-ins and missing IGL"],
  stakes: ["Stakes", "Elimination or qualification"],
  map_depth: ["Map pool depth", "Maps played 3+ times and won 50%+, last 90 days"],
  newcomer: ["Newcomer", "Fewer than 5 series so far"],
};
const REL = { H: "Clear read", M: "Fairly clear read", L: "Close or uncertain read" };

