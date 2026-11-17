/* ---------------- following a tournament: hub, open slots, next opponents ----------------
   Everything here re-reads the schedule, the results and each match's own pre-match call
   (m.pred). No number is made up: a percentage shown is always one match's own model chance,
   and it says which match. Event state comes from the build (e.status, from the event dates
   and the data's as-of day); match order comes from the schedule's own times. */
const FOLLOW = {
  hubNext: 6,        // "Next up" rows in the hub: about one match day of a big event, without burying the tables
  hubRecent: 4,      // "Latest results" rows in the hub: the last few series; the day list below has the rest
  homeSoonDays: 14,  // home page: an upcoming event that starts within two weeks gets a card
  homeCards: 3,      // home page: at most this many tournament cards, so the matchup desk stays near the top
};
const byTime = (a, b) => (a.day || "9999").localeCompare(b.day || "9999") || (a.when || "").localeCompare(b.when || "");
const boOf = m => [1, 3, 5].includes(m.bo) ? m.bo : 3;
// a match not played yet that is still current: dated no earlier than the day before the data's as-of day
// (the same rule as the home page's "Coming up"; older unfinished records are page rot, not fixtures)
const pendingNow = m => !m.finished && !isLive(m) && m.day && m.day >= daysBefore(DATA.as_of, 1);

// Playoff matches as bracket columns, one per stage name, in date order
function playoffCols(e) {
  const cols = [];
  for (const m of e.matches.filter(m => m.kind === "playoffs").sort((x, y) => (x.day || "").localeCompare(y.day || ""))) {
    let c = cols.find(c => c.name === m.stage);
    if (!c) cols.push(c = { name: m.stage, list: [] });
    c.list.push(m);
  }
  return cols;
}

// Where each playoff match's teams come from and where its winner goes, for single-elimination
// trees only (bracketShape: every round half the one before, slots 2k-1 and 2k feed slot k).
// {id: {from: [id, id], loser: bool, next: id}}; built once, on first use.
let FEED = null;
function feeds() {
  if (FEED) return FEED;
  FEED = {};
  const at = id => FEED[id] = FEED[id] || {};
  for (const e of EV) for (const [, cs] of bracketBlocks(playoffCols(e))) {
    const { rounds, third, tree } = bracketShape(cs);
    if (!tree) continue;
    rounds.forEach((c, i) => c.list.forEach((m, j) => {
      const nx = rounds[i + 1] && rounds[i + 1].list[j >> 1];
      if (nx) at(m.id).next = nx.id;
      if (i) at(m.id).from = [rounds[i - 1].list[2 * j], rounds[i - 1].list[2 * j + 1]].map(x => x && x.id);
    }));
    // the third-place match is played by the two losers of the round before the final
    const semis = rounds[rounds.length - 2];
    if (semis && semis.list.length === 2) for (const c of third) for (const m of c.list) Object.assign(at(m.id), { from: semis.list.map(x => x.id), loser: true });
  }
  return FEED;
}
const loserOf = m => m.finished ? (winnerOf(m) === m.t1 ? m.t2 : m.t1) : null;
// a short name for a match: its two teams, else its round and bracket slot ("Semifinal 1")
const matchName = m => m.t1 && m.t2 ? `${m.t1} vs ${m.t2}` : `${m.stage}${m.slot ? " " + m.slot : ""}`;
// The match that fills an open slot of match m (side 0 = Team 1, 1 = Team 2), as
// {html, title}; null when the bracket shape gives no source. The two candidates are
// listed favourite first by that match's own pre-match call; no new number is shown.
function slotSource(m, side) {
  const f = feeds()[m.id];
  if (!f || !f.from) return null;
  const src = f.from.map(id => MATCH[id]);
  const sent = x => x && x.finished && [m.t1, m.t2].includes(f.loser ? loserOf(x) : winnerOf(x));
  // one side already filled: the open side comes from the feeder that has not sent its team yet
  const open = src.filter(x => x && !sent(x));
  const x = (m.t1 || m.t2) && open.length === 1 ? open[0] : src[side];
  if (!x) return null;
  const role = f.loser ? "Loser" : "Winner";
  if (x.finished) {
    const t = f.loser ? loserOf(x) : winnerOf(x);
    return { html: esc(t), title: `${t}: ${role.toLowerCase()} of ${matchName(x)} (${x.w1}-${x.w2}); the schedule has not filled this slot yet` };
  }
  if (x.t1 && x.t2 && x.pred) {
    const p = pFor(decode(x.pred), boOf(x)).p, pair = displayPercent([p, 1 - p]);
    // for "Loser of", the underdog is the likelier one to arrive, so it is listed first
    const aFirst = (p >= .5) !== !!f.loser;
    const [u, v] = aFirst ? [x.t1, x.t2] : [x.t2, x.t1];
    return { html: `<small>${role}:</small> ${esc(u)} <i>or</i> ${esc(v)}`,
      title: `${role} of ${x.stage}: ${x.t1} vs ${x.t2}. Model's pre-match chances for that match: ${x.t1} ${pair[0]}%, ${x.t2} ${pair[1]}%` };
  }
  return { html: `<small>${role} of</small> ${esc(matchName(x))}`, title: `${role} of ${matchName(x)}` };
}
// Where the winner of match m goes next: {m: next match, opp: html for the other slot}, or null
function nextStep(m) {
  const f = feeds()[m.id];
  const nx = f && f.next && MATCH[f.next];
  if (!nx) return null;
  const nf = feeds()[nx.id] || {};
  const side = nf.from ? nf.from.indexOf(m.id) : -1;
  if (side < 0) return null;
  const oppT = side === 0 ? nx.t2 : nx.t1;
  const os = oppT ? null : slotSource(nx, 1 - side);
  return { m: nx, opp: oppT ? `${logo(oppT, "xs")}<b>${esc(oppT)}</b>` : os ? `<span title="${esc(os.title)}">${os.html}</span>` : "To be decided" };
}
// The model's pre-match call on a finished match, for the format played
function callOf(m) {
  if (!m.finished || !m.pred || !m.t1 || !m.t2) return null;
  const p = pFor(decode(m.pred), boOf(m)).p, pair = displayPercent([p, 1 - p]);
  const fav = p >= .5 ? m.t1 : m.t2, w = winnerOf(m), fp = Math.max(p, 1 - p);
  return { fav, w, hit: fav === w, fp, favPct: p >= .5 ? pair[0] : pair[1], label: missLabel(fav === w, fp) };
}
// A team's next scheduled series in one group / Swiss stage, as a small cell: opponent and the
// model's pre-match chance for this team in that series
function nextInGroup(e, name, team) {
  const m = e.matches.filter(m => m.kind === "groups" && m.t1 && m.t2 && (m.t1 === team || m.t2 === team) && groupKey(m.stage) === name && !m.finished)
    .sort(byTime)[0];
  if (!m) return "";
  const opp = m.t1 === team ? m.t2 : m.t1;
  const p = m.pred ? pFor(decode(m.pred), boOf(m)).p : null;
  const mine = p == null ? null : displayPercent([p, 1 - p])[m.t1 === team ? 0 : 1];
  return `<a href="#m-${m.id}" title="${esc(`${isLive(m) ? "Playing now" : "Next"}: vs ${opp}${mine != null ? `; model's pre-match chance for ${team}: ${mine}%` : ""}`)}">${logo(opp, "xs")}${mine != null ? `<b class="${+mine >= 50 ? "fav" : ""}">${mine}%</b>` : `<span class="dim">vs</span>`}</a>`;
}
// The visitor's own day label for a match day: Today / Tomorrow / "Wed 14 Oct"
function dayWord(d) {
  const now = new Date(), iso = x => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
  const tom = new Date(now.getFullYear(), now.getMonth(), now.getDate() + 1);
  return d === iso(now) ? "Today" : d === iso(tom) ? "Tomorrow" : `${wday(d)} ${fmtDay(d)}`;
}
// The model's record on the finished series of one event, plus its biggest miss
function evRecord(e) {
  const calls = e.matches.map(m => ({ m, c: callOf(m) })).filter(x => x.c);
  if (!calls.length) return null;
  const hits = calls.filter(x => x.c.hit).length;
  const upset = calls.filter(x => !x.c.hit).sort((a, b) => b.c.fp - a.c.fp)[0] || null;
  return { n: calls.length, hits, upset };
}

// Home page: the tournaments running now and the ones about to start, each with its next series.
// Respects the tier filter chosen on the Tournaments page.

function evTeamsList(e) {
  const fromParts = e.participants.map(p => p.team);
  const fromMatches = e.matches.flatMap(m => [m.t1, m.t2]).filter(Boolean);
  return [...new Set([...fromParts, ...fromMatches])].sort((a, b) => (T[b]?.elo || 0) - (T[a]?.elo || 0));
}

// Teams: one row a team, its rank and Elo, the lineup it brings (stand-ins in amber) and its coach
function evTeams(e) {
  const list = evTeamsList(e).filter(isTeamSlot);
  if (!list.length) return evEmpty(ICON.lineups, "Teams", "Teams for this tournament have not been announced yet.");
  const row = t => {
    const L = lineupOf(t, e), tt = T[t];
    const pl = L.players.length ? L.players.map(p => `<span class="ev-pl${p.standin ? " si" : p.igl ? " igl" : ""}" title="${esc(`${p.name}${p.igl ? ", in-game leader" : ""}${p.standin ? ", stand-in" : ""}`)}">${flag(p.flag)}${plink(p.id)}</span>`).join("")
      : `<span class="dim">Lineup not announced yet</span>`;
    return `<div class="ev-tr">${evName(t, "nm", true)}<span class="n">${tt?.rank ? "#" + tt.rank : "-"}</span><span class="n">${tt ? tt.elo : "-"}</span><span class="ev-pls">${pl}</span><span class="ev-co">${L.coach.map(c => `${flag(c.flag)}<span>${esc(c.id)}</span>`).join("") || `<span class="dim">-</span>`}</span></div>`;
  };
  return `<div class="evt">${evSec(ICON.lineups, `${list.length} teams`, `${e.status === "finished" ? "Lineups as played" : "Announced lineups"} · <span class="ev-k igl">IGL</span> <span class="ev-k si">Stand-in</span>`,
    `<div class="ev-tt"><div class="ev-tr hd" aria-hidden="true"><span>Team</span><span class="n" title="Our Elo rank">Rank</span><span class="n">Elo</span><span>Lineup</span><span>Coach</span></div>${list.map(row).join("")}</div>`)}</div>`;
}

// The pair picked on Build a matchup (both teams rated, never the same team): the two best by Elo to start
// peek: the same pair on a copy, nothing stored (a warm on hover must not pick for the visitor)
function evPair(e, peek) {
  const list = evTeamsList(e).filter(t => T[t]);
  if (list.length < 2) return null;
  const s = peek ? { ...evPick[e.slug] } : (evPick[e.slug] = evPick[e.slug] || {});
  // first visit: the match the court was showing (live, latest or next), so opening the tab keeps the pair
  if (!s.a && !s.b) { const f = evFeatured(evMs(e)); if (f && T[f.t1] && T[f.t2]) { s.a = f.t1; s.b = f.t2; } }
  if (!s.a || !list.includes(s.a)) s.a = list[0];
  if (!s.b || !list.includes(s.b) || s.b === s.a) s.b = list.find(t => t !== s.a);
  s.next = s.next || "a";
  return s;
}
// Matchup: the court above shows the pair (Change opens the chooser with this event's teams), and the
// tab is Home's overview for it; ratings as of today, or the event's first day once it is over
function evMatchup(e) {
  const s = evPair(e);
  if (!s) return evEmpty(ICON.h2h, "Matchup", "Matchups open once at least two teams are announced.");
  const pred = matchupPred(e, s.a, s.b), bo = desk.bo;
  const ctl = `<div class="ho-tr2"><span class="lbl">Format</span><div class="seg" role="group" aria-label="Series format">${[1, 3, 5].map(n => `<button type="button" data-bo="${n}" aria-pressed="${n === bo}">Bo${n}</button>`).join("")}</div><button type="button" class="ho-swap" data-eswap="${e.slug}" aria-label="Swap the two teams" title="Swap teams">${ICON.swap}</button></div>`;
  if (!pred) return `<div class="evt">${evSec(ICON.h2h, "Matchup", "", pred === undefined ? linesSk("Loading the matchup…") : `<p class="empty">No model call: one of these teams has no results in the data.</p>`, "ev-mu", ctl)}</div>`;
  const veto = hoVeto(pred, s.a, s.b, bo).replace("</header>", `<span class="ev-asof">${e.status === "finished" ? `Ratings as of ${fmtDate(e.start)}` : `Ratings as of ${fmtDate(DATA.as_of)}`}</span>${ctl}</header>`);
  return `<div class="ho-one ho-ov2 ev-mu">${veto}<div class="ho-ovb"><div class="ho-ovl">${hoDist(pred, s.a, s.b, bo)}</div><div class="ho-ovr">${pairNotes(s.a, s.b, e, pred, bo)}</div></div></div>`;
}

/* Model record: every series the model called at this tournament, finished and still to play, with the
   record, how sure it was and how that held up. Every number comes from each match's own pre-match call
   (m.pred, the format played); nothing is recomputed. */
const evCallF = {};   // slug -> "done" | "hit" | "miss" | "next"
function evCalls(e) {
  return evMs(e).filter(m => m.t1 && m.t2 && m.pred && isTeamSlot(m.t1) && isTeamSlot(m.t2)).map(m => {
    const pred = decode(m.pred), bo = boOf(m), p = pFor(pred, bo).p, pickA = p >= .5, pick = pickA ? m.t1 : m.t2;
    const fp = Math.max(p, 1 - p), pct = displayPercent([p, 1 - p])[pickA ? 0 : 1];
    const set = scoreSet(pred, bo), psc = bo === 1 ? "" : scoreFrom(set[predictedIdx(set, p)], pickA);
    const done = m.finished && m.w1 !== m.w2, w = winnerOf(m);
    const asc = done ? (pickA ? `${m.w1}-${m.w2}` : `${m.w2}-${m.w1}`) : "";   // the result, the pick's maps first
    return { m, bo, pick, fp, pct, psc, done, hit: done && w === pick, exact: done && !!psc && psc === asc, hide: mxHidden(m) };
  });
}
function evModel(e) {
  const C = evCalls(e), done = C.filter(c => c.done && !c.hide), hits = done.filter(c => c.hit), next = C.filter(c => !c.m.finished);
  const n = done.length, pc = (k, t) => t ? `${(k / t * 100).toFixed(1)}%` : "-";
  const exp = done.reduce((t, c) => t + c.fp, 0);   // the hits the model's own chances expected
  const exact = done.filter(c => c.psc), ex = exact.filter(c => c.exact).length;
  const up = done.filter(c => !c.hit).sort((a, b) => b.fp - a.fp)[0];
  const tiles = `<div class="tm-ks ev-ks">${[
    evTile("Record", n ? `${hits.length}-${n - hits.length}` : "-", n ? `${n} finished series called` : "no finished series yet", n ? (hits.length * 2 >= n ? "win" : "loss") : ""),
    evTile("Called right", pc(hits.length, n), n ? "the favourite won" : "-", "acc"),
    evTile("Expected hits", n ? exp.toFixed(1) : "-", n ? `from its own odds · got ${hits.length} (${hits.length - exp >= 0 ? "+" : ""}${(hits.length - exp).toFixed(1)})` : "-"),
    evTile("Exact score", exact.length ? `${ex}<i>/</i>${exact.length}` : "-", exact.length ? `${pc(ex, exact.length)} of Bo3 / Bo5 scorelines` : "no Bo3 / Bo5 played"),
    evTile("Biggest miss", up ? `${Math.round(up.fp * 100)}%` : "-", up ? `${esc(shortName(up.pick))} lost to ${esc(shortName(up.pick === up.m.t1 ? up.m.t2 : up.m.t1))}` : "no misses yet", up ? "loss" : ""),
  ].join("")}</div>`;
  // the list: one row a call, filtered by Hit / Miss / still to play
  const pick = { done: C.filter(c => c.m.finished), hit: hits, miss: done.filter(c => !c.hit), next };
  let f = evCallF[e.slug] || "done";
  if (!pick[f].length) f = pick.done.length ? "done" : "next";
  const tabs = `<div class="ev-days ev-cf" role="group" aria-label="Show calls">${[["done", "Played"], ["hit", "Hits"], ["miss", "Misses"], ["next", "To play"]].map(([k, l]) =>
    `<button type="button" data-evcall="${k}" data-ev="${e.slug}" aria-pressed="${k === f}"${pick[k].length ? "" : " disabled"}><b>${l}</b><span>${pick[k].length}</span></button>`).join("")}</div>`;
  // one row a call, like a team page's match history: date, the two teams facing each other around the
  // score, the model's pick and chance, its predicted scoreline, and how it went
  const row = c => {
    const m = c.m, w = winnerOf(m), d = localDay(m.when) || m.day, opp = c.pick === m.t1 ? m.t2 : m.t1;
    const played = (m.finished || isLive(m)) && !c.hide;
    const team = (t, r) => `<span class="ev-ct${r ? " r" : ""}${w && w !== t ? " l" : ""}">${logo(t, "sm")}<em>${esc(shortName(t))}</em></span>`;
    const sc = played ? `<b${w && w !== m.t1 ? ' class="l"' : ""}>${m.w1}</b><i>:</i><b${w && w !== m.t2 ? ' class="l"' : ""}>${m.w2}</b>` : `<i>${c.hide ? "–" : "vs"}</i>`;
    const res = c.hide ? `<span class="ev-pend">Hidden</span>` : c.done ? verdict(c.hit, c.fp) : isLive(m) ? `<span class="ev-live">Live</span>` : `<span class="ev-pend">${esc(m.when ? clock(m.when) : "To play")}</span>`;
    return `<a class="ev-cr" href="#m-${m.id}" title="${esc(`${m.stage}. Model's pre-match pick: ${c.pick} at ${c.pct}% over ${opp}${c.psc ? `, ${c.psc} most likely` : ""}`)}">
      <span class="ev-cd">${esc(d ? `${wday(d)} ${fmtDay(d)}` : "TBA")}</span>
      <span class="ev-cm">${team(m.t1, true)}<span class="ev-cs">${sc}</span>${team(m.t2, false)}</span>
      <span class="ev-cp">${logo(c.pick, "xs")}<b>${esc(shortName(c.pick))}</b><em>${c.pct}%</em></span>
      <span class="ev-cx${c.exact && !c.hide ? " ok" : ""}"${c.exact && !c.hide ? ` title="Exact scoreline"` : ""}>${c.psc || "–"}</span>
      <span class="ev-vd">${res}</span></a>`;
  };
  const list = `<div class="ev-cl"><div class="ev-cr hd" aria-hidden="true"><span>Date</span><span class="c">Match</span><span>Model pick</span><span class="c">Predicted</span><span class="e">Result</span></div>${(f === "next" ? pick[f] : pick[f].slice().reverse()).map(row).join("")}</div>`;
  // how sure it was, and how that held up: three bands of the favourite's chance
  const band = (lo, hi, l) => {
    const b = done.filter(c => c.fp >= lo && c.fp < hi), k = b.filter(c => c.hit).length, ex2 = b.reduce((t, c) => t + c.fp, 0);
    return `<div class="ev-bd"><span class="l">${l}</span><span class="r">${b.length ? `${k}-${b.length - k}` : "-"}</span>
      <span class="tm-vb" title="${esc(b.length ? `${k} of ${b.length} right; the model's own odds expected ${ex2.toFixed(1)}` : "No calls in this band")}"><i class="${!b.length ? "" : k / b.length >= .6 ? "hi" : k / b.length >= .4 ? "mid" : "lo"}" style="width:${b.length ? (k / b.length * 100).toFixed(1) : 0}%"></i></span>
      <span class="p">${pc(k, b.length)}</span></div>`;
  };
  const days = [...new Set(done.map(c => c.m.day).filter(Boolean))].sort().reverse();
  const byDay = days.map(d => {
    const b = done.filter(c => c.m.day === d), k = b.filter(c => c.hit).length;
    return `<div class="ev-bd"><span class="l">${esc(`${wday(d)} ${fmtDay(d)}`)}</span><span class="r">${k}-${b.length - k}</span><span class="tm-vb"><i class="${k / b.length >= .6 ? "hi" : k / b.length >= .4 ? "mid" : "lo"}" style="width:${(k / b.length * 100).toFixed(1)}%"></i></span><span class="p">${pc(k, b.length)}</span></div>`;
  }).join("");
  const side = evSec(HI.bars, "By confidence", "The favourite's pre-match chance", `<div class="ev-bds">${band(.5, .6, "50–60%")}${band(.6, .7, "60–70%")}${band(.7, 1.01, "70% and up")}</div>`)
    + (byDay ? evSec(TZI.cal, "By day", "", `<div class="ev-bds">${byDay}</div>`) : "");
  return `<div class="evt">
    <section class="evs">${tiles}</section>
    <div class="evc2 ev-mod"><div class="evcol">${evSec(HI.spark, "Every call", "", `${tabs}${list}`)}</div><div class="evcol">${side}</div></div>
  </div>`;
}


// the Model record's Played / Hits / Misses / To play filter; the Matchup tab's swap
on("click", "[data-evcall]", (e, ecf) => { if (ecf.disabled) return; evCallF[ecf.dataset.ev] = ecf.dataset.evcall; rerender(); return true; });
on("click", "[data-eswap]", (e, es) => { const s = evPick[es.dataset.eswap]; if (s) [s.a, s.b] = [s.b, s.a]; rerender(); return true; });
