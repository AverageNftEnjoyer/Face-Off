/* ---------------- roster caution flags (roster_flags.py) ----------------
   A team fielding a stand-in or a recently changed lineup. DISPLAY ONLY: a flag
   never changes a number on the page. Each flag is {k, src, r, since?, thru?}:
   k "standin" | "change", r the reason line. Point-in-time: a match's flags
   (m.rf) use only what was known before its day; DATA.rflags holds the flags
   for the matchup tools (now = today; ev = per tournament). One component:
   No badge on cards, rows or the court; the reasons show in Notes (rfItems) and the team page (rfPanel). */
const RF_SRC = {
  event: () => "Listed as a stand-in for this tournament. Those lists carry no dates, so the player may have played only some of its matches.",
  lineups: f => `From published five-man lineups${f.thru ? `, known through ${fmtDate(f.thru)}` : ""}; they lag results by up to a month, so a newer change may be missing.`,
  squad: f => `From the team's squad history, as of ${fmtDate(f.thru)}.`,
  override: () => "From a roster move entered by hand.",
};
const RF_WHY = {
  standin: "Stand-ins are where the model misses most.",
  change: "A new lineup alone has not made past calls less accurate; shown for context.",
};
const RF_FOOT = "A caution only: not counted in the win chances.";
// [[team, flags], ...] for a match's two sides; empty when no side is flagged
const rfSides = (rf, a, b) => rf ? [[a, rf.a || []], [b, rf.b || []]].filter(([, l]) => l.length) : [];
// flags for a matchup tool: a tournament's own list (its stand-ins apply) or today's
function rfTool(e, a, b) {
  const src = (e ? (DATA.rflags.ev || {})[e.slug] : DATA.rflags.now) || {};
  return src[a] || src[b] ? { a: src[a] || [], b: src[b] || [] } : null;
}
const rfSev = sides => sides.some(([, l]) => l.some(f => f.k === "standin")) ? "standin" : "change";
const rfText = sides => sides.map(([t, l]) => l.map(f => `${t}: ${f.r}`).join("; ")).join("; ");
// the full reasons, with where each comes from and how far it can be trusted
function rfPanel(sides, cls = {}) {
  if (!sides.length) return "";
  const sev = rfSev(sides);
  const rows = sides.flatMap(([t, l]) => l.map(f => `<li class="${f.k}"><span class="rflag ${f.k}" aria-hidden="true">${ICON.caution}</span><span><b class="${cls[t] || ""}">${esc(t)}</b> ${esc(f.r)}${f.igl ? " (the in-game leader)" : ""}
    <span class="small dim">${esc((RF_SRC[f.src] || (() => ""))(f))}</span></span></li>`)).join("");
  return `<section class="panel rfpanel ${sev}"><h2>Treat with caution <span class="dim">roster</span></h2><ul>${rows}</ul>
    <p class="small dim">${RF_WHY[sev]} ${RF_FOOT}</p></section>`;
}
// the one roster caution a matchup shows, in Overview only: a thin line, the yellow caution icon first,
// one short item per flagged team (how long the five has played together sits in Head-to-head)
function rfItems(sides, a, b) {
  const fresh = DATA.rfresh || {};
  const items = sides.flatMap(([t, l]) => l.map(f => `<b>${esc(t)}</b> ${esc(f.k === "change" ? f.r.split(";")[0] : f.r)}${f.igl ? " (the in-game leader)" : ""}`));
  for (const t of [a, b]) {
    if ((fresh.fail || {})[t]) items.push(`<b>${esc(t)}</b> roster data may be out of date`);
    else if ((fresh.absent || {})[t]) items.push(`<b>${esc(t)}</b> roster not verified`);
  }
  return items;
}
// Teams with no S/A-tier series in the last 90 days or none at all (a team playing only B-tier events
// can still be ranked: the ranking counts a series of any tier). Their Elo is kept current
// by their B-tier results at a quarter of an S/A step (ADR-001 amendment 2), but their form, map records
// and veto evidence are S/A only and old, so the page calls the call low confidence and shows their
// B-tier form and map rates beside it: display only, the model counts none of them.
const lastRated = t => (((T[t] || {}).results || [])[0] || {}).date || null;
const thinTeam = t => !lastRated(t) || lastRated(t) < daysBefore(DATA.as_of, 90);
const THIN_TIP = "Low confidence: this team has played no S-tier or A-tier series lately. Its Elo follows its B-tier results (each counts a quarter of an S/A series), but the model's form, map records and veto read S/A series only, so they are old. Form dots with a ring and map rates marked B-tier come from B-tier events; they are shown, not counted.";
function thinItems(a, b) {
  return [a, b].filter(thinTeam).map(t => { const d = lastRated(t);
    return `<b>${esc(shortName(t))}</b> ${d ? `has no S/A-tier series since ${fmtDate(d)}` : "has no S/A-tier series"}: low confidence. Its Elo follows its B-tier results (a quarter of an S/A step), but the model's form and map records are S/A only. Its form and map rates here include B-tier events, which the model does not count`; });
}
// the simulator (no pick): what its odds are built from, for the label's tooltip and Notes
const SIM_TIP = {
  show: "An example matchup between two of the most-played teams: they have no match scheduled. These are the model's odds from S/A series, shown for interest, and never recorded.",
  all: "A simulation with every tier we have: S/A, B-tier and qualifier series. A B-tier series counts a quarter as much as an S/A series in Elo, and fully in form, map records and the veto. It is not a prediction: the site only makes picks for S/A-tier matches, and simulations are never recorded.",
  sa: "The simulation data did not load, so these are the S/A-only odds. It is not a prediction: the site only makes picks for S/A-tier matches.",
};
const simItems = sim => [sim === "all"
  ? "<b>Simulation, not a prediction</b>: these odds use every tier, B-tier and qualifiers included (a B-tier series counts a quarter as much as an S/A series in Elo, fully in form and map records). Picks are only made for S/A-tier matches"
  : "<b>Simulation, not a prediction</b>: the all-tier data did not load, so these odds use S/A-tier series only"];
function thinNote(a, b) {
  const items = thinItems(a, b);
  return items.length ? `<p class="rfnote" title="${esc(THIN_TIP)}"><span class="rfi" aria-label="Low confidence">${ICON.caution}</span><span>${items.join(`<span class="sep"> · </span>`)}</span></p>` : "";
}
// the last series of every tier, newest first: B-tier ones (the bundle's lower list) only for a thin team
function formRows(t) {
  const r = ((T[t] || {}).results || []).map(x => ({ ...x, bt: false }));
  if (!thinTeam(t)) return r;
  const l = ((T[t] || {}).lower || []).map(x => ({ date: x.date, opp: x.opp, won: x.won, score: x.score, event: x.event, bt: true }));
  return r.concat(l).sort((x, y) => y.date.localeCompare(x.date));
}
const rfTip = sides => `Treat with caution. ${sides.length ? RF_WHY[rfSev(sides)] + " " : ""}${RF_FOOT}`;
function rfNote(sides, a, b) {
  const items = rfItems(sides, a, b);
  if (!items.length) return "";
  const tip = rfTip(sides);
  return `<p class="rfnote" title="${esc(tip)}"><span class="rfi" aria-label="Treat with caution">${ICON.caution}</span><span>${items.join(`<span class="sep"> · </span>`)}</span></p>`;
}
// Overview's Notes: one line per thing to keep in mind (roster cautions), the yellow icon first
/* ---------------- roster state (roster_state.py) ----------------
   Each side's Liquipedia squad as of the match day: how many series this exact five
   has played together, the last moves and when. DISPLAY ONLY, like the flags.
   m.rs = {a, b}: {t: [series, maps], a: as-of, c: last move, d: days, n, m: [[date, player, in|out]]}.
   DATA.rfresh.fail lists teams whose roster data failed checks/roster_freshness.py; DATA.rfresh.absent
   the teams Liquipedia has no page for (roster unverified). */
// the lineup box's roster lines (m.rs side): how long this five has played together, the recent moves
function rsCore(s) {
  if (!s) return [];
  const [n, maps] = s.t;
  const tog = n ? `<b>${n}</b> series together (${maps} maps)` : "<b>No series</b> together yet";
  const last = !(s.m || []).length && s.c ? ` · last move ${esc(fmtDate(s.c))}` : "";
  const by = {};
  for (const [d, p, k] of s.m || []) (by[d] = by[d] || []).push(`${esc(p)} <span class="${k}">${k}</span>`);
  const moves = Object.entries(by).map(([d, l]) => `${esc(fmtDate(d))}: ${l.join(", ")}`).join("; ");
  return [`<span>Core ${tog}${last}</span>`, ...(moves ? [`<span class="rs-moves">Moves ${moves}</span>`] : [])];
}
// players who came in with a recent move get a "New" tag on their card
const rsJoined = s => Object.fromEntries((s && s.m || []).filter(([, , k]) => k === "in").map(([d, p]) => [p.toLowerCase(), d]));

