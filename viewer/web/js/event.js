/* ---------------- one tournament ---------------- */
const dayPick = {};
const evPick = {};      // slug -> {a, b, next}
const evMap = {};       // slug -> the map whose standings are open on that tournament page

// Every team's record on one map at one tournament, from every map with a winner
// played there so far (so day 5 includes days 1-4; it grows with each refresh).
function mapStandings(e, mp) {
  const by = {};
  let maps = 0;
  const days = new Set();
  for (const m of e.matches) {
    if (!m.t1 || !m.t2) continue;
    for (const x of m.maps || []) {
      if (x.map !== mp || (x.w !== 1 && x.w !== 2)) continue;
      maps++; if (m.day) days.add(m.day);
      const has = x.s1 != null && x.s2 != null;
      for (const [t, mine, won] of [[m.t1, 1, x.w === 1], [m.t2, 2, x.w === 2]]) {
        const r = by[t] = by[t] || { team: t, w: 0, l: 0, rf: 0, ra: 0, rounds: false };
        if (won) r.w++; else r.l++;
        if (has) { r.rf += mine === 1 ? x.s1 : x.s2; r.ra += mine === 1 ? x.s2 : x.s1; r.rounds = true; }
      }
    }
  }
  const rows = Object.values(by).sort((p, q) =>
    q.w / (q.w + q.l) - p.w / (p.w + p.l) || (q.w + q.l) - (p.w + p.l) || (q.rf - q.ra) - (p.rf - p.ra) || p.team.localeCompare(q.team));
  return { rows, maps, days: days.size };
}
function mapPlays(e, mp) {
  let n = 0;
  for (const m of e.matches) for (const x of m.maps || []) if (x.map === mp && (x.w === 1 || x.w === 2)) n++;
  return n;
}
/* The tournament tabs, in the home and team pages' parts: every tab IS the tab panel (no box inside the
   box), its sections split by hairlines and headed like home's panels; numbers in the team page's tiles,
   lists in its rows. */
const evSec = (icon, title, sub, body, cls = "", extra = "") => `<section class="evs${cls ? " " + cls : ""}"><header class="ho-h">${icon}<div><h2>${title}${sub ? ` <small>${sub}</small>` : ""}</h2></div>${extra}</header>${body}</section>`;
const evTile = (lbl, big, sub, cls = "") => `<div class="tm-k${cls ? " " + cls : ""}"><span>${lbl}</span><b>${big}</b><small>${sub}</small></div>`;
const evEmpty = (icon, title, text) => `<div class="evt">${evSec(icon, title, "", `<p class="empty">${text}</p>`)}</div>`;
// a team's name as a link to its page (logo, name), or plain text for a team the site does not rate
const evName = (t, cls = "nm", short = false) => {
  const nm = t ? esc(short ? shortName(t) : t) : "To be decided";
  return T[t] ? `<a class="${cls}" href="#t-${T[t].slug}" title="${esc(t)}">${logo(t, "sm")}<span>${nm}</span></a>` : `<span class="${cls}">${logo(t, "sm")}<span>${nm}</span></span>`;
};

// One schedule row (not evRow, the tournaments list's card): time and format, the two teams, the score (played) or the model's pre-match chances
// (not yet), and the stage with Live or the model's verdict at the right. The whole row is the link.
function evSchedRow(m) {
  const a = m.t1, b = m.t2, live = isLive(m), w = winnerOf(m), pred = decode(m.pred), bo = boOf(m);
  // the visitor's own clock; if that falls on another calendar day than the event's, say which
  const ld = localDay(m.when), other = ld && m.day && ld !== m.day;
  const time = `<span class="ev-tm"><b>${m.when ? clock(m.when) : "TBA"}</b><small>${other ? `${esc(wday(ld))} · ` : ""}Bo${bo}</small></span>`;
  const side = (t, i) => {
    const src = !t ? slotSource(m, i) : null;   // an open slot names the match that fills it
    return `<span class="ev-t${i ? " r" : ""}${w && t !== w ? " l" : ""}"${src ? ` title="${esc(src.title)}"` : ""}>${logo(t, "sm")}<em>${t ? esc(shortName(t)) : src ? src.html : "To be decided"}</em></span>`;
  };
  let mid;
  if (m.finished || live) mid = `<span class="ev-sc"><b${w && w !== a ? ' class="l"' : ""}>${m.w1}</b><i aria-hidden="true"></i><b${w && w !== b ? ' class="l"' : ""}>${m.w2}</b></span>`;
  else if (pred && a && b) {
    const p = pFor(pred, bo).p, [sa, sb] = displayPercent([p, 1 - p], 0), [c1, c2] = pairColors(a, b);
    mid = `<span class="ev-pr" title="${esc(`Model's pre-match chances: ${a} ${sa}%, ${b} ${sb}%`)}"><b style="color:color-mix(in srgb, ${c1} 80%, #fff)">${sa}%</b><span class="ho-fxbar" style="--c1:${c1};--c2:${c2};--p:${(p * 100).toFixed(1)}%" aria-hidden="true"><i></i><i></i></span><b style="color:color-mix(in srgb, ${c2} 80%, #fff)">${sb}%</b></span>`;
  } else mid = `<span class="ev-vs">vs</span>`;
  const c = m.finished ? callOf(m) : null;
  const st = live ? `<span class="ev-live">Live</span>` : c ? `<span title="${esc(`Model favoured ${c.fav} at ${c.favPct}%`)}">${verdict(c.hit, c.fp)}</span>` : "";
  const inner = `${time}${side(a, 0)}${mid}${side(b, 1)}<span class="ev-st">${st}<small title="${esc(m.stage)}">${esc(m.stage)}</small></span>`;
  return a && b ? `<a class="ev-r" href="#m-${m.id}">${inner}</a>` : `<div class="ev-r">${inner}</div>`;
}

// The sections a tournament page has, each only when the event's data can fill it:
// [sub-route, label, icon]. "" is the Overview.
function tzSections(e) {
  const teams = evTeamsList(e).filter(isTeamSlot);
  return [
    ["", "Overview", ICON.overview],
    e.matches.length ? ["matches", "Matches", TZI.cal] : null,
    evCalls(e).length ? ["model", "Model record", HI.spark] : null,
    playoffCols(e).length ? ["bracket", "Bracket", TZI.bracket] : null,
    teams.length ? ["teams", "Teams", ICON.lineups] : null,
    (e.pool || []).length ? ["maps", "Map stats", ICON.pools] : null,
    teams.filter(t => T[t]).length >= 2 ? ["matchup", "Matchup", ICON.h2h] : null,
  ].filter(Boolean);
}
// the event's matches as the site's match records (with .ev), in schedule order
const evMs = e => e.matches.map(x => MATCH[x.id] || Object.assign({}, x, { ev: e.slug })).sort(byTime);
// The court's match: the live one, else the latest result, else the next one with both teams set
function evFeatured(ms) {
  const both = ms.filter(m => isTeamSlot(m.t1) && isTeamSlot(m.t2));
  return both.filter(isLive)[0] || both.filter(m => m.finished).pop() || both.filter(m => !m.finished)[0] || null;
}
// Right of the court: the current group / Swiss table in the home standings rows (top five;
// the Standings tab has all of it), else the playoff matches, else the field by our Elo rank
function evStandPanel(e) {
  const groups = groupTables(e);
  if (groups.length) {
    // the stage whose last series is the most recent one (the play-in gives way to the group stage)
    const last = e.matches.filter(m => m.kind === "groups" && m.t1 && m.t2 && (m.finished || isLive(m))).sort(byTime).pop();
    const [name, rows] = (last && groups.find(([n]) => n === groupKey(last.stage))) || groups[groups.length - 1];
    const on = PAIR || [];
    const row = (r, i) => {
      const cls = on[0] === r.team ? " oa" : on[1] === r.team ? " ob" : "";
      const inner = `<span class="rk">${i + 1}</span><span class="nm">${logo(r.team, "sm")}<span>${esc(shortName(r.team))}</span></span><span class="wlr">${r.w}-${r.l}</span><span class="wlr">${r.mw}-${r.ml}</span>`;
      return T[r.team] ? `<a class="ho-tr${cls}" href="#t-${T[r.team].slug}">${inner}</a>` : `<div class="ho-tr${cls}">${inner}</div>`;
    };
    return `<section class="ho-st ho-p" aria-labelledby="hoStT">
      <header class="ho-h">${HI.bars}<div><h2 id="hoStT">${esc(e.swiss && /group stage/i.test(name) ? "Swiss stage" : name)} <small>Series won-lost</small></h2></div></header>
      <div class="ho-tbl"><div class="ho-tr hd" aria-hidden="true"><span>#</span><span>Team</span><span>W-L</span><span>Maps</span></div>${rows.slice(0, 5).map(row).join("")}</div>
    </section>`;
  }
  const po = evMs(e).filter(m => m.kind === "playoffs");
  if (po.some(m => m.t1 || m.t2)) {   // an all-TBD bracket says nothing yet: show the field instead
    // the round being played now: the first one with an unfinished match, else the final rounds
    const open = po.find(m => !m.finished), stage = open ? open.stage : po[po.length - 1].stage;
    const list = po.filter(m => m.stage === stage).slice(0, 4);
    return `<section class="ho-st ho-p" aria-labelledby="hoStT"><header class="ho-h">${TZI.bracket}<div><h2 id="hoStT">${esc(stage)}</h2></div><a class="ho-all" href="#e-${e.slug}.bracket">Bracket${HI.arrow}</a></header>
      ${list.map(evMatchRow).join("")}</section>`;
  }
  return evSeeds(e);
}
// one match in the home page's result-row pattern: when, the two teams, the score or "vs", Bo
function evMatchRow(m) {
  const w = winnerOf(m), played = m.finished || isLive(m), d = localDay(m.when) || m.day;
  const live = isLive(m);
  const inner = `<span class="ho-rm"><b class="ho-rw">${esc(d ? dayWord(d) : "Date TBA")}</b><span class="ho-rd">${esc([m.when ? clock(m.when) : "", m.stage].filter(Boolean).join(" • "))}</span>${live ? `<span class="ho-chip live">Live</span>` : `<span class="ho-chip none">Bo${boOf(m)}</span>`}</span>
    ${rrTeams(m, w, played ? [m.w1, m.w2] : null)}`;
  const cls = `ho-rr${live ? " v-live" : ""}`;
  return m.t1 && m.t2 ? `<a class="${cls}" href="#m-${m.id}">${inner}</a>` : `<div class="${cls}">${inner}</div>`;
}
// The right rail on every section: what is next at this event, then its latest results
function evRail(e, ms) {
  // three next matches, so the latest results under them keep room for rows of their own
  const next = [...ms.filter(isLive), ...ms.filter(m => pendingNow(m) || (!m.finished && !isLive(m) && !m.day && e.status !== "finished"))].slice(0, 3);
  const done = ms.filter(m => m.finished && m.t1 && m.t2 && m.w1 !== m.w2).reverse().slice(0, 5);
  return `<div class="ho-res ho-rail">
    <section class="ho-res ho-p" aria-labelledby="evNxT"><header class="ho-h">${HI.clock}<div><h2 id="evNxT">Next matches</h2></div><a class="ho-all" href="#e-${e.slug}.matches">Schedule${HI.arrow}</a></header>
      ${next.length ? next.map(evMatchRow).join("") : `<p class="empty">${e.status === "finished" ? "The event is over." : "No further matches scheduled."}</p>`}</section>
    ${hoResults(done, "No finished series at this tournament yet.", `#e-${e.slug}.matches`)}
  </div>`;
}

function viewEvent(slug, sub) {
  ctxLoad("idx", "ctx/index.json");   // links to teams outside the ranking
  const e = EV_BY[slug];
  if (!e) return `<p>Tournament not found. <a class="btn" href="#events">All tournaments</a></p>`;
  const secs = tzSections(e);
  if (!secs.some(([k]) => k === sub)) sub = "";
  const ms = evMs(e);
  const up = ms.filter(m => isTeamSlot(m.t1) && isTeamSlot(m.t2) && !m.finished && m.day && m.day >= daysBefore(DATA.as_of, 1));
  // the court: the same component and inputs as the match page; on Build a matchup, the pair picked there
  const f = evFeatured(ms);
  const pk = sub === "matchup" ? evPair(e) : null;
  let court;
  if (pk) {
    const pred = matchupPred(e, pk.a, pk.b);
    PAIR = [pk.a, pk.b];
    court = hoCourt(pred, pk.a, pk.b, { ev: e, evName: shortEv(e.name), centre: "", nav: {}, sim: pred === undefined ? "wait" : null }, desk.bo)
      .replace('class="ho-court', 'class="ho-court ev-chg');
  } else if (f) {
    const pred = decode(f.pred), bo = boOf(f);
    PAIR = [f.t1, f.t2];
    const o = { ev: e, evName: `${shortEv(e.name)} • ${f.stage}`, centre: f.finished || isLive(f) ? centreFor(f) : "", live: isLive(f), rf: f.rf, rs: f.rs, nav: {},
      verdict: `${verdictFor(f, pred)}<a class="chip plain" href="#m-${f.id}">${isLive(f) ? "Live match" : f.finished ? "Latest result" : "Next match"}: match page</a>` };
    court = hoCourt(pred, f.t1, f.t2, o, bo);
  } else court = evAbout(e, `style="grid-area:court"`);
  let body;
  if (sub === "teams") body = evTeams(e);
  else if (sub === "matchup") body = evMatchup(e);
  else if (sub === "matches") body = evDays(e);
  else if (sub === "bracket") body = evBrackets(e);
  else if (sub === "model") body = evModel(e);
  else if (sub === "maps") body = evPoolPanel(e);
  else body = evOverview(e);
  const tabs = `<div class="ho-tabs"><nav class="ho-tl" aria-label="Tournament sections">${secs.map(([k, l, i]) => `<a href="#e-${slug}${k ? "." + k : ""}"${k === sub ? ` aria-current="page"` : ""}>${i}${l}</a>`).join("")}</nav></div>`;
  return `<nav class="crumb" aria-label="Breadcrumb"><a href="#events">Tournaments</a><span>/</span><span>${esc(e.name)}</span></nav>
  <div class="ho ho-m ho-ev">
    ${hoComingOrPlayed(up, ms.filter(m => isTeamSlot(m.t1) && isTeamSlot(m.t2) && m.finished && m.w1 !== m.w2 && m.day).sort(byTime).reverse(), e, `#e-${slug}.matches`)}
    ${evCardHtml(e, favBtn(e, true), "h1")}
    ${court}${evStandPanel(e)}${tabs}
    <div class="ho-body" id="hoBody">${body}</div>
    ${evRail(e, ms)}
  </div>${pk ? builder() : ""}`;
}
// what the winners of the live and next series play next (single-elimination brackets only)
function evPaths(e) {
  const ms = [...e.matches.filter(isLive), ...e.matches.filter(m => pendingNow(m) && m.t1 && m.t2)].sort(byTime).slice(0, FOLLOW.hubNext);
  const steps = ms.map(m => ({ m, s: nextStep(m) })).filter(x => x.s);
  if (!steps.length) return "";
  return evSec(TZI.bracket, "What the winners play next", "", `<dl class="ev-dl">${steps.map(({ m, s }) => `<div><dt>${esc(matchName(m))}</dt><dd><a href="#m-${s.m.id}">${esc(s.m.stage)}${s.m.day ? `, ${esc(wday(localDay(s.m.when) || s.m.day))} ${esc(fmtDay(localDay(s.m.when) || s.m.day))}` : ""}</a> vs ${s.opp}</dd></div>`).join("")}</dl>`);
}
// Overview: the event in numbers, the facts, how the model has called it, the format and the map pool
function evOverview(e) {
  const n = evTeamCount(e), rg = regionCount(e), rec = evRecord(e), fin = finalOf(e);
  const all = e.matches.filter(m => m.t1 && m.t2), played = all.filter(m => m.finished).length;
  const total = dayDiff(e.start, e.end) + 1, today = Math.min(Math.max(dayDiff(e.start, DATA.as_of) + 1, 1), total);
  const P = e.placements || {}, alive = evTeamsList(e).filter(t => isTeamSlot(t) && (!P[t] || P[t].label === "Still playing")).length;
  const first = (e.prizes || []).find(x => x.from === 1 && x.usd);
  const tiles = `<div class="tm-ks ev-ks">${[
    evTile("Prize pool", prizeTxt(e) || "-", first ? `${usd(first.usd)} to the winner` : "not announced", "acc"),
    evTile("Teams", n || "-", !n ? "to be announced" : e.status === "live" ? `${alive} still in` : `from ${rg} region${rg === 1 ? "" : "s"}`),
    e.status === "live" ? evTile("Day", `${today}<i>/</i>${total}`, tzDates(e)) : e.status === "upcoming" ? evTile("Starts", fmtDay(e.start), startsIn(e)) : evTile("Days", total, tzDates(e)),
    evTile("Series played", all.length ? `${played}<i>/</i>${all.length}` : "-", !all.length ? "no schedule yet" : e.status === "finished" ? "every series on record" : "of the schedule so far"),
    rec ? evTile("Model calls", `${rec.hits}-${rec.n - rec.hits}`, `${(rec.hits / rec.n * 100).toFixed(1)}% called right`, rec.hits * 2 >= rec.n ? "win" : "loss") : evTile("Model calls", "-", "no finished series yet"),
  ].join("")}</div>`;
  const u = rec && rec.upset;
  const facts = [
    fin ? ["Champion", `${evName(fin.w, "ev-tn")} <span class="dim">${fin.sw}–${fin.sl} over ${esc(fin.l)} in the final</span>`] : e.champion ? ["Champion", evName(e.champion, "ev-tn")] : null,
    ["Dates", esc(tzDates(e))],
    [e.venue || tzPlace(e) ? "Location" : "", esc([e.venue, tzPlace(e)].filter(Boolean).join(", "))],
    [fmtShort(e) ? "Format" : "", esc(fmtShort(e))],
    [e.organizer ? "Organizer" : "", esc(e.organizer || "")],
    u ? ["Biggest miss", `<a href="#m-${u.m.id}">${esc(u.c.w)} beat ${esc(u.c.fav)}</a> <span class="dim">the model had ${esc(u.c.fav)} at ${u.c.favPct}%</span>`] : null,
  ].filter(x => x && x[0]);
  const about = evSec(TZI.info, "About", "", `<dl class="ev-dl">${facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${v}</dd></div>`).join("")}</dl>`);
  const fmt = (e.format || []).length ? evSec(TZI.bracket, "Format", "", `<ul class="ev-fmt">${e.format.map(([dd, t]) => `<li class="d${dd}">${esc(t)}</li>`).join("")}</ul>`) : "";
  const pool = (e.pool || []).length ? evSec(ICON.pools, "Map pool", "", `<div class="ev-pool">${e.pool.map(mp => {
    const k = mapPlays(e, mp);
    return `<a class="ev-pt" href="#e-${e.slug}.maps" data-evmap="${esc(mp)}" data-ev="${e.slug}" style="${mapBg(mp)}" title="${esc(`${mp}: every team's record on it at this tournament`)}"><b>${esc(mp)}</b><small>${k ? `played ${k}×` : "not played yet"}</small></a>`;
  }).join("")}</div>`, "ev-poolsec", `<a class="ho-all" href="#e-${e.slug}.maps">Map stats${HI.arrow}</a>`) : "";
  const left = about + evPaths(e);
  return `<div class="evt fill ev-ov">
    <section class="evs">${tiles}</section>
    ${fmt ? `<div class="evc2"><div class="evcol">${left}</div><div class="evcol">${fmt}</div></div>` : left}
    ${pool}
  </div>`;
}


// a tournament's day; the map whose standings Map stats shows (a pool tile on the Overview, a link, also opens that tab)
on("click", "[data-day]", (e, day) => { dayPick[day.dataset.ev] = day.dataset.day; rerender(); return true; });
on("click", "[data-evmap]", (e, em) => {
  evMap[em.dataset.ev] = em.dataset.evmap;
  if (em.tagName !== "A") rerender();
  return true;
});
