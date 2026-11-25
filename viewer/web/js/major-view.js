/* ---- rendering ---- */
// one Swiss match: two team rows (score once played, else each side's model chance), then Bo, time or live state
function mjMatch(m) {
  const live = isLive(m), w = winnerOf(m), bo = boOf(m), both = isTeamSlot(m.t1) && isTeamSlot(m.t2);
  const pred = both && m.pred ? decode(m.pred) : null, p = pred ? pFor(pred, bo).p : null;
  const pp = p == null ? null : displayPercent([p, 1 - p], 0);
  const row = (t, sc, i) => `<div class="mj-t${!isTeamSlot(t) ? " tbd" : w ? (t === w ? " won" : " lost") : ""}">${isTeamSlot(t) ? mjLogo(t, "sm") : `<span class="logo sm logo-ph" aria-hidden="true"></span>`}<span class="nm">${esc(isTeamSlot(t) ? mjName(t) : "To be decided")}</span>${m.finished || live ? `<b>${sc}</b>` : pp ? `<em>${pp[i]}%</em>` : ""}</div>`;
  const cur = live ? m.maps.find(x => !x.w) || m.maps[m.maps.length - 1] : null;
  const day = localDay(m.when) || m.day;
  const call = m.finished && both ? callOf(m) : null;
  const foot = live ? `<span class="mj-live">Live</span>${cur ? `<span>${esc(cur.map || "")} ${cur.s1 ?? ""}-${cur.s2 ?? ""}</span>` : ""}`
    : m.finished ? (call ? `<span title="${esc(`The model's pre-match pick: ${call.fav} at ${call.favPct}%`)}">Model ${esc(mjName(call.fav))} ${call.favPct}%</span>${verdict(call.hit, call.fp)}` : "")
    : `<span>${esc(day ? `${wday(day)} ${fmtDay(day)}${m.when ? ` ${clock(m.when)}` : ""}` : "Time to be set")}</span>`;
  const tip = pp ? `Model's pre-match chances: ${mjFull(m.t1)} ${pp[0]}%, ${mjFull(m.t2)} ${pp[1]}%` : "";
  const mk = both && mktEntry(m) ? `<a class="mj-mk" href="#m-${m.id}" data-mkgo="${esc(m.id)}" title="Polymarket prices on the match's Market tab">Market</a>` : "";
  const teams = `${row(m.t1, m.w1, 0)}${row(m.t2, m.w2, 1)}`;
  return `<div class="mj-m${live ? " live" : ""}${m.finished ? " done" : ""}${both ? "" : " open"}">${both ? `<a class="mj-ma" href="#m-${m.id}"${tip ? ` title="${esc(tip)}"` : ""}>${teams}</a>` : teams}<div class="mj-f"><span class="mj-bo">Bo${bo}</span>${foot}${mk}</div></div>`;
}
// the round shown on a phone: the one in play, else the last with a result, else round 1
function mjRoundNow(st) {
  const r = st.rounds.find(r => r.groups.some(g => g.list.some(m => !m.finished && isTeamSlot(m.t1) && isTeamSlot(m.t2))));
  const last = [...st.rounds].reverse().find(r => r.groups.some(g => g.list.some(m => m.finished)));
  return (r || last || st.rounds[0]).r;
}
function mjRounds(st, e) {
  const key = `${e.slug}|${st.n}`, on = MJ.round[key] || mjRoundNow(st);
  const chips = `<div class="mj-rch" role="group" aria-label="Round">${st.rounds.map(r => `<button type="button" data-mjround="${r.r}" data-mjkey="${key}" aria-pressed="${r.r === on}">Round ${r.r}</button>`).join("")}</div>`;
  const cols = st.rounds.map(r => `<div class="mj-col${r.r === on ? " on" : ""}"><h3>Round ${r.r}</h3>${r.groups.map(g => `<div class="mj-g"><h4><span class="mj-rec">${g.rec}</span>${g.bo.length === 1 ? `<small>Bo${g.bo[0]}</small>` : ""}</h4>${g.list.map(mjMatch).join("")}</div>`).join("") || `<p class="empty">Not drawn yet.</p>`}</div>`).join("");
  return evSec(MJ_I.swiss, "Rounds", "Swiss, three wins advance", `${chips}<div class="mj-sw">${cols}</div>`, "mj-rounds");
}
// teams by their current record: the six final buckets, and the records still in play
function mjBuckets(st, sf) {
  const rows = mjOrder(st), by = {};
  if (!rows.length) return "";
  const link = t => `<a href="${T[t] ? `#t-${T[t].slug}` : "#major"}" title="${esc(mjFull(t))}">${mjLogo(t, "sm")}<span>${esc(mjName(t))}</span></a>`;
  // before the first result: the seeds (the stage file's, else the round 1 order)
  if (!rows.some(r => r.w || r.l)) {
    const seeds = sf && Array.isArray(sf.teams) && sf.teams.length && sf.teams.every(x => x.n) ? sf.teams.map(x => x.n) : st.teams;
    return `<ol class="mj-seeds">${seeds.map((t, i) => `<li><span class="dim">${i + 1}</span>${link(t)}</li>`).join("")}</ol>`;
  }
  for (const r of rows) (by[mjRecTxt(r)] = by[mjRecTxt(r)] || []).push(r.team);
  const keys = Object.keys(by).sort((a, b) => (+b[0] - +b[2]) - (+a[0] - +a[2]) || +b[0] - +a[0]);
  const cls = k => +k[0] === 3 ? " up" : +k[2] === 3 ? " out" : "";
  return `<div class="mj-bk" role="list" aria-label="Teams by record">${keys.map(k => `<div class="mj-b${cls(k)}" role="listitem"><span class="mj-rec">${k}</span><span class="mj-bt">${by[k].map(link).join("")}</span></div>`).join("")}</div>`;
}
// the probability table: per team its record, Difficulty Score and the simulation's chances
function mjOdds(st, sim, e) {
  const rows = mjOrder(st);
  if (!rows.length) return evSec(HI.bars, "Chances", "", `<p class="empty">The teams for this stage are not set yet.</p>`, "mj-odds");
  const wait = sim === undefined, have = !!sim;
  const P = (t, rs) => have ? rs.reduce((s, r) => s + ((sim.p[t] || {})[r] || 0), 0) : null;
  // once the stage has results the table follows the standings; before, the chance to advance
  const list = have && !st.started ? [...rows].sort((a, b) => P(b.team, ["3-0", "3-1", "3-2"]) - P(a.team, ["3-0", "3-1", "3-2"]) || (b.w - b.l) - (a.w - a.l)) : rows;
  const cell = (x, hi) => `<td class="n${x == null ? " dim" : ""}">${x == null ? (wait ? `<i class="mj-sk"></i>` : "–") : `<span class="mj-pc${hi && x >= .5 ? " hi" : ""}">${mjPct(x)}</span>`}</td>`;
  const sub = have ? `${(sim.runs || 0).toLocaleString()} simulated stages${sim.as_of ? ` · ${esc(fmtDay(sim.as_of))}` : ""}` : wait ? "Loading the simulation…" : "No simulation for this stage";
  const tbl = `<div class="tablewrap"><table class="mj-tb"><thead><tr><th>Team</th><th class="n">W-L</th><th class="n mj-xd" title="Difficulty Score: the sum of each opponent's wins minus losses in this stage">Diff.</th><th class="n" title="Chance to finish 3-0">3-0</th><th class="n" title="Chance to finish 3-1 or 3-2">3-1/3-2</th><th class="n" title="Chance to finish 0-3">0-3</th><th class="n" title="Chance to advance with any winning record">Advance</th></tr></thead><tbody>
    ${list.map(r => {
      const t = r.team, adv = P(t, ["3-0", "3-1", "3-2"]);
      const st8 = r.w === 3 ? " up" : r.l === 3 ? " out" : "";
      return `<tr class="${st8 ? `mj${st8.trim()}` : ""}"><td><a class="mj-tn" href="${T[t] ? `#t-${T[t].slug}` : "#major"}">${mjLogo(t, "sm")}<span>${esc(mjName(t))}</span></a></td><td class="n mj-wl${st8}">${mjRecTxt(r)}</td><td class="n mj-xd dim">${r.diff > 0 ? "+" : ""}${r.diff}</td>${cell(P(t, ["3-0"]))}${cell(P(t, ["3-1", "3-2"]))}${cell(P(t, ["0-3"]))}${cell(adv, true)}</tr>`;
    }).join("")}</tbody></table></div>`;
  return evSec(HI.bars, "Chances", sub, `${st.started ? mjBuckets(st) : ""}${tbl}<p class="mj-note">From the model's simulation of the rest of the stage with Valve's pairing rules. Statistics, not advice: do your own research.</p>`, "mj-odds");
}
// Every Major match of the day in play (live first), else of the next match day, else the last day played:
// the Major runs two series at a time, so the page lists them all rather than one "now playing" card
function mjDay(e) {
  const ms = evMs(e).filter(m => isTeamSlot(m.t1) && isTeamSlot(m.t2) && (m.when || m.day));
  const dayOf = m => m.day || localDay(m.when);   // the event's match day (a Singapore day runs over midnight in the Americas)
  const days = [...new Set(ms.map(dayOf))].sort();
  const live = ms.filter(isLive);
  const today = live.length ? dayOf(live[0]) : days.find(d => d >= DATA.as_of && ms.some(m => dayOf(m) === d && !m.finished)) || days[days.length - 1];
  const list = ms.filter(m => dayOf(m) === today).sort((a, b) => (isLive(b) - isLive(a)) || byTime(a, b));
  const head = live.length ? "Live and today" : today && today >= DATA.as_of ? "Next match day" : "Latest match day";
  const row = m => {
    const bo = boOf(m), pred = m.pred ? decode(m.pred) : null, p = pred ? pFor(pred, bo).p : null, lv = isLive(m), w = winnerOf(m);
    const pp = p == null ? null : displayPercent([p, 1 - p], 0);
    const cur = lv ? m.maps.find(x => !x.w) || m.maps[m.maps.length - 1] : null;
    const side = (t, i) => `<span class="mj-ns${w ? (t === w ? " won" : " lost") : ""}">${mjLogo(t, "sm")}<b>${esc(mjName(t))}</b></span>`;
    const mid = lv || m.finished ? `<span class="mj-nsc">${m.w1}<i>-</i>${m.w2}</span>` : pp ? `<span class="mj-nvs"><span class="mj-pp"><b class="${p > .5 ? "fav" : ""}">${pp[0]}%</b> · <b class="${p < .5 ? "fav" : ""}">${pp[1]}%</b></span><span class="mj-vs">vs</span></span>` : `<span class="mj-nvs">vs</span>`;
    const st = m.stage.replace(/^Stage (\d+) Round \d.*/, "Stage $1");
    return `<li class="${lv ? "live" : ""}"><span class="mj-dt">${lv ? `<span class="mj-live">Live</span>` : esc(m.when ? clock(m.when) : "")}<small>${esc(st)} · Bo${bo}${cur ? ` · ${esc(cur.map || "")} ${cur.s1 ?? ""}-${cur.s2 ?? ""}` : ""}</small></span>
      <a class="mj-nr" href="#m-${m.id}" title="${esc(matchName(m))}: match page">${side(m.t1, 0)}${mid}${side(m.t2, 1)}</a>${mktEntry(m) ? `<a class="mj-mk" href="#m-${m.id}" data-mkgo="${esc(m.id)}">Market</a>` : `<span></span>`}</li>`;
  };
  return `<section class="ho-p mj-now" aria-labelledby="mjNowT"><header class="ho-h">${live.length ? MJ_I.live : HI.clock}<div><h2 id="mjNowT">${head}${today ? ` <small>${esc(`${wday(today)} ${fmtDay(today)}`)}</small>` : ""}</h2></div><a class="ho-all" href="#e-${e.slug}.matches">Schedule${HI.arrow}</a></header>
    ${list.length ? `<ul class="mj-nl">${list.map(row).join("")}</ul>` : `<p class="empty">No matches scheduled yet.</p>`}</section>`;
}
// stage dates from the event's format lines ("Stage 1: November 24th - 27th, 2026"), else from its matches
function mjStageDates(e, label, st) {
  const f = (e.format || []).find(([d, t]) => d === 1 && t.toLowerCase().startsWith(label.toLowerCase() + ":"));
  if (f) return f[1].slice(label.length + 1).trim().replace(/(\d)(st|nd|rd|th)\b/g, "$1").replace(/,\s*\d{4}$/, "");
  return st && st.from ? `${fmtDay(st.from)}${st.to && st.to !== st.from ? ` – ${fmtDay(st.to)}` : ""}` : "";
}
function mjTimeline(e, stages, cur) {
  const po = e.matches.filter(m => m.kind === "playoffs");
  const items = stages.map(st => {
    const k = `stage${st.n}`, adv = Object.values(st.rec).filter(r => r.w === 3).length;
    const state = st.done ? "Done" : st.started ? "In play" : k === cur ? "Next" : "To come";
    return [k, `Stage ${st.n}`, mjStageDates(e, `Stage ${st.n}`, st), st.done ? `${adv} advanced` : st.started ? `${Object.values(st.rec).filter(r => r.w < 3 && r.l < 3).length} teams still playing` : `${st.teams.length || 16} teams`, state];
  });
  if (po.length) {
    const fin = finalOf(e), poStarted = po.some(m => m.finished || isLive(m));
    items.push(["playoffs", "Playoffs", mjStageDates(e, "Playoffs", null), fin ? `${mjName(fin.w)} won` : "8 teams, single elimination", fin ? "Done" : poStarted ? "In play" : cur === "playoffs" ? "Next" : "To come"]);
  }
  return `<ol class="mj-tl">${items.map(([k, l, d, s, state]) => `<li class="${k === cur ? "on" : ""}${state === "Done" ? " done" : ""}"><a href="#major.${k}"><span class="mj-tls">${esc(state)}</span><b>${esc(l)}</b><span>${esc(d)}</span><small>${esc(s)}</small></a></li>`).join("")}</ol>`;
}
// the Major's own header: its crest and gold, a large title (no tier badge), dates, place, prize, teams
function mjHero(e) {
  const n = evTeamCount(e), crest = (IMG.events || {})[e.slug], st = e.status;
  const nm = String(e.name || ""), m = nm.match(/^(.*?Major)\s+(.+)$/i);
  const title = m ? `${esc(m[1])}<span>${esc(m[2])}</span>` : esc(nm);
  const meta = [[tzDates(e), ""], [tzPlace(e), ""], [prizeTxt(e), " prize pool"], [n ? String(n) : "", " teams"]].filter(x => x[0]);
  return `<section class="mj-hero" aria-labelledby="mjT">
    <div class="mj-hero-t"><span class="mj-hero-l${st === "live" ? " live" : ""}">${esc(evStatus(e))}</span>
      <h2 id="mjT">${title}</h2>
      <p class="mj-hero-m">${meta.map(([v, t]) => `<span>${t ? `<b>${esc(v)}</b>${esc(t)}` : esc(v)}</span>`).join("")}</p>
      <p class="mj-hero-k"><a href="#e-${e.slug}">Tournament page${HI.arrow}</a></p></div>
    ${crest ? `<img class="mj-crest" src="${crest}" alt="">` : ""}
  </section>`;
}
// the header: the event card, the stage timeline and the two matches on now (or next)
function mjHead(e, stages, cur, sub = "") {
  const majors = mjMajors();
  const pick = majors.length > 1 ? `<label class="mj-evsel"><span class="sr-only">Major</span><select id="mjEv">${majors.map(x => `<option value="${x.slug}"${x.slug === e.slug ? " selected" : ""}>${esc(x.name)}</option>`).join("")}</select></label>` : "";
  if (sub) {
    const st = stages.find(s => `stage${s.n}` === sub), label = st ? `Stage ${st.n}` : "Playoffs", dates = mjStageDates(e, label, st);
    const crest = (IMG.events || {})[e.slug];
    return `${pageHead("Major", pick)}<div class="mj-context">${crest ? `<img class="logo" src="${crest}" alt="">` : ""}<b>${esc(e.name)}</b><span>${esc(label)}</span>${dates ? `<span>${esc(dates)}</span>` : ""}<a href="#major">Event overview${HI.arrow}</a></div>`;
  }
  return `<div class="mj-top">
    ${mjHero(e)}
    ${mjDay(e)}
  </div>${pageHead("Major", pick)}`;
}
function mjStageView(e, st) {
  const pe = mjbStage(e, st);   // the Pick'Em predictor once the stage file is in (Pick'Em predictor section below)
  if (pe) return pe;
  const sim = mjSim(e, `stage${st.n}`);
  // a stage not seeded yet: its projected field from the event simulation (who reaches it, who goes through)
  if (st.teams.length < 16 && !sim) return `<div class="mj-stage">${mjRounds(st, e)}${mjProjected(e, st.n)}</div>`;
  return `<div class="mj-stage">${mjRounds(st, e)}${mjOdds(st, sim, e)}</div>`;
}
// the event simulation (model/swiss.py simulate_event, the event file's "sim"): per team P(reach stage k)
// "s<k>", P(advance from it) "a<k>", then "sf", "final", "win"; undefined while it loads, null when absent
function mjEvSim(e) {
  const f = mjEventFile(e);
  if (f === undefined) return undefined;
  return f && f.sim && f.sim.teams && typeof f.sim.teams === "object" ? f.sim : null;
}
const mjTLink = t => `<a class="mj-tn" href="${T[t] ? `#t-${T[t].slug}` : "#major"}">${mjLogo(t, "sm")}<span>${esc(mjName(t))}</span></a>`;
function mjProjected(e, n) {
  const es = mjEvSim(e), s = `s${n}`, a = `a${n}`;
  const rows = es ? Object.entries(es.teams).filter(([, x]) => (x[s] || 0) > 0).sort((p, q) => (q[1][s] - p[1][s]) || (q[1][a] - p[1][a])) : [];
  const body = rows.length ? `<div class="tablewrap"><table class="mj-tb"><thead><tr><th>Team</th><th class="n" title="Chance to play in this stage">Reach</th><th class="n" title="Chance to advance from this stage">Advance</th></tr></thead><tbody>${rows.slice(0, 24).map(([t, x]) => `<tr><td>${mjTLink(t)}</td><td class="n">${x[s] >= .9995 ? `<span class="dim">Invited</span>` : mjPct(x[s])}</td><td class="n"><span class="mj-pc${x[a] >= .5 ? " hi" : ""}">${mjPct(x[a])}</span></td></tr>`).join("")}</tbody></table></div>`
    : `<p class="empty">${es === undefined ? "Loading the simulation…" : "The field is set when the stage before it ends."}</p>`;
  return evSec(HI.bars, "Chances", `<span class="mj-proj">Projected</span>${es ? ` · ${(es.n || 0).toLocaleString()} simulated Majors` : ""}`, `${body}<p class="mj-note">Projected: the eight invited teams and the teams most likely to come through the stage before. Statistics, not advice: do your own research.</p>`, "mj-odds");
}
function mjPlayoffs(e) {
  const blocks = bracketBlocks(playoffCols(e));
  const es = mjEvSim(e);
  let odds = "";
  // once the eight are seeded, the playoffs file's own simulation (swiss.simulate_playoffs), else the event's
  const pf = mjStageFile(e, "playoffs"), ps = pf && pf.sim && Array.isArray(pf.sim.teams) ? pf.sim.teams : null;
  const rows = ps ? ps.map(x => [x.team, { a3: 1, sf: x.sf, final: x.final, win: x.win }]).sort((a, b) => b[1].win - a[1].win)
    : es ? Object.entries(es.teams).filter(([, x]) => (x.a3 || 0) > .0005 || (x.win || 0) > 0).sort((a, b) => b[1].win - a[1].win || b[1].final - a[1].final || (b[1].a3 || 0) - (a[1].a3 || 0)) : [];
  if (rows.length) odds = evSec(HI.bars, "Chances", "reach each round, from the simulation", `<div class="tablewrap"><table class="mj-tb"><thead><tr><th>Team</th><th class="n">Playoffs</th><th class="n">Semifinal</th><th class="n">Final</th><th class="n">Champion</th></tr></thead><tbody>${rows.slice(0, 12).map(([t, x]) => `<tr><td>${mjTLink(t)}</td>${[x.a3, x.sf, x.final, x.win].map(v => `<td class="n">${mjPct(v)}</td>`).join("")}</tr>`).join("")}</tbody></table></div><p class="mj-note">Statistics, not advice: do your own research.</p>`, "mj-odds");
  if (!blocks.length) return `<div class="mj-stage"><div class="evt">${evSec(TZI.bracket, "Playoffs", "", `<p class="empty">The bracket is drawn when Stage 3 ends: quarterfinals 1 v 8, 4 v 5, 2 v 7 and 3 v 6 by final Stage 3 seed.</p>`)}</div>${odds || `<div class="evt">${evSec(HI.bars, "Chances", "", `<p class="empty">${es === undefined ? "Loading the simulation…" : "No simulation of the playoffs yet."}</p>`)}</div>`}</div>`;
  const br = blocks.map(([fam, cs]) => evSec(TZI.bracket, esc(fam), cs.some(c => c.list.some(m => !m.finished && !isLive(m) && m.t1 && m.t2 && m.pred)) ? "Percentages are the model's pre-match chances" : "", bracketHtml(cs, bracketMatch))).join("");
  return `<div class="evt ev-br mj-po">${br}${odds}</div>`;
}
// Overview: the stage in play at a glance (its records and the top of its chances) and each stage's state
function mjOverview(e, stages, cur) {
  const st = stages.find(s => `stage${s.n}` === cur);
  const sim = st ? mjSim(e, cur) : null, es = mjEvSim(e);
  const bar = (t, x) => `<li>${mjTLink(t)}<span class="mj-bar"><i style="width:${(x * 100).toFixed(1)}%"></i></span><b>${mjPct(x)}</b></li>`;
  const loading = x => `<p class="empty">${x === undefined ? "Loading the simulation…" : "The simulation appears here once the teams are set."}</p>`;
  // the stage in play: each team's chance to advance
  const adv = st ? (sim ? `<ol class="mj-adv">${[...st.teams].map(t => [t, MJ_FINAL.slice(0, 3).reduce((s, k) => s + ((sim.p[t] || {})[k] || 0), 0)]).sort((a, b) => b[1] - a[1]).map(([t, x]) => bar(t, x)).join("")}</ol>` : loading(sim)) : "";
  // the champion: the top 8 of the event simulation
  const ch = es ? Object.entries(es.teams).sort((a, b) => (b[1].win || 0) - (a[1].win || 0)).slice(0, 8) : [];
  const champ = ch.length ? `<ol class="mj-adv one">${ch.map(([t, x]) => bar(t, x.win || 0)).join("")}</ol>` : loading(es);
  return `<div class="mj-ovw">
    ${st ? evSec(HI.bars, `Stage ${st.n}: chance to advance`, sim ? "from the simulation" : "", adv, "mj-advs", `<a class="ho-all" href="#major.${cur}">Rounds${HI.arrow}</a>`) : mjPlayoffs(e)}
    <div class="evt">
      ${evSec(MJ_I.major, "Champion", es ? `${(es.n || 0).toLocaleString()} simulated Majors` : "", champ, "", `<a class="ho-all" href="#major.playoffs">Playoffs${HI.arrow}</a>`)}
    </div>
    ${st ? evSec(MJ_I.swiss, st.started ? "Records" : "Seeds", `Stage ${st.n}`, mjBuckets(st, mjStageFile(e, cur)) || `<p class="empty">No results yet.</p>`, "mj-recs") : ""}
    ${mjPast(e)}
  </div>`;
}
// the model's record on the Majors already played (the calls of each tournament's Model record tab), with
// the Bo1s apart: that is where Swiss upsets happen
function mjPast(e) {
  const past = EV.filter(x => x.swiss && /\bmajor\b/i.test(x.name) && x.status === "finished" && x.slug !== e.slug).sort((a, b) => b.start.localeCompare(a.start)).slice(0, 6);
  const rows = past.map(x => {
    const cs = x.matches.map(callOf).filter(Boolean), b1 = x.matches.filter(m => boOf(m) === 1).map(callOf).filter(Boolean);
    return cs.length ? [x, cs.filter(c => c.hit).length, cs.length, b1.filter(c => c.hit).length, b1.length] : null;
  }).filter(Boolean);
  if (!rows.length) return "";
  const pc = (h, n) => n ? `${(h / n * 100).toFixed(1)}%` : "–";
  return evSec(TZI.cup, "Past Majors", "the model's calls", `<div class="tablewrap"><table class="mj-tb"><thead><tr><th>Major</th><th class="n">Right</th><th class="n">Share</th><th class="n">Bo1 right</th></tr></thead><tbody>${rows.map(([x, h, n, h1, n1]) => `<tr><td><a href="#e-${x.slug}.model">${esc(shortEv(x.name))}</a></td><td class="n">${h}/${n}</td><td class="n">${pc(h, n)}</td><td class="n dim">${n1 ? `${h1}/${n1}` : "–"}</td></tr>`).join("")}</tbody></table></div><p class="mj-note">Each series' pre-match favourite against the result, as on the tournament's Model record tab.</p>`, "mj-past");
}

/* ---- Pick'Em ---- */
// The coin: Valve counts challenges (activate the coin, submit each set, 5+ correct in each Swiss stage, the
// playoff accuracy ones); the levels are the rules' "coin" (data-contract 5). Only this stage's challenge has
// a chance yet: the later stages are simulated once their teams are known, so the page names what each level
// needs and gives the one chance it has, never a made-up total.
function mjCoin(rules, p, stage) {
  const c = rules.coin;
  if (!c) return "";
  const lv = Object.entries(c).sort((a, b) => a[1] - b[1]);
  const top = lv.length ? lv[lv.length - 1][1] : 0;
  return `<div class="mj-coin" role="list" aria-label="Coin levels">${lv.map(([name, n]) => `<div role="listitem"><span>${esc(name)}</span><b>${n}</b><small>challenge${n === 1 ? "" : "s"}</small></div>`).join("")}</div>
    <p class="mj-note">The coin counts challenges: activating it and submitting each set (5 of them) get to ${Math.min(5, top)}; each stage's ${rules.need}+ correct and the playoff picks add the rest${top ? `, and ${lv[lv.length - 1][0]} needs all ${top}` : ""}. ${p != null ? `This set's chance at Stage ${stage.slice(5)}'s challenge: <b>${mjPct(p, 1)}</b>. ` : ""}${rules.verified ? "" : "Valve has not published this Major's Pick'Em rules yet: these are the last Majors' rules."}</p>`;
}
function mjPickem(e, stages, cur, want) {
  const swiss = stages.map(s => `stage${s.n}`);
  const stage = swiss.includes(want) ? want : swiss.includes(cur) ? cur : swiss.find(k => !stages.find(s => `stage${s.n}` === k).done) || swiss[0];
  const st = stages.find(s => `stage${s.n}` === stage);
  const tabs = `<div class="mj-rch mj-pst" role="group" aria-label="Stage">${swiss.map(k => `<a href="#major.pickem.${k}"${k === stage ? ` aria-current="page"` : ""}>Stage ${k.slice(5)}</a>`).join("")}</div>`;
  if (!st) return `<div class="evt">${evSec(MJ_I.pick, "Pick'Em", "", `<p class="empty">The Swiss stages are not drawn yet.</p>`)}</div>`;
  const sim = mjSim(e, stage);
  if (sim === undefined) return `<div class="evt mj-pk">${evSec(MJ_I.pick, "Pick'Em", "", `${tabs}${linesSk("Loading the simulation…", 6)}`)}</div>`;
  if (!sim || !sim.teams.length) return `<div class="evt mj-pk">${evSec(MJ_I.pick, "Pick'Em", "", `${tabs}<p class="empty">No simulation for Stage ${stage.slice(5)} yet: it is built once its sixteen teams are known.</p>`)}</div>`;
  const picks = mjPicks(e, stage, sim), sc = mjScore(sim, picks), need = sc.need;
  const slotOf = t => (sim.rules.slots.find(s => picks[s.k].includes(t)) || {}).k || "";
  // the slots: each pick with its hit chance; an empty place says what goes there
  const slots = sim.rules.slots.map(s => `<div class="mj-sl mj-sl-${s.k}"><h4>${esc(s.label)} <small>${picks[s.k].length}/${s.n}</small></h4><ul>${Array.from({ length: s.n }, (_, i) => {
    const t = picks[s.k][i];
    return t ? `<li><button type="button" class="mj-pt" data-mjpick="${esc(t)}" data-mjslot="${s.k}" title="Remove ${esc(t)} from ${esc(s.label)}">${mjLogo(t, "sm")}<span>${esc(mjName(t))}</span><b>${mjPct(mjHitP(sim, t, s))}</b><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M7 7l10 10M17 7L7 17"/></svg></button></li>` : `<li class="mj-empty">Empty</li>`;
  }).join("")}</ul></div>`).join("");
  // the set: expected correct, the chance of the stage's Pick'Em point (need+), and the whole distribution
  const full = sc.total === sc.max;
  const dist = `<div class="mj-dist" role="img" aria-label="${esc(`Chance of each number of correct picks: ${sc.dist.map((x, k) => `${k}: ${mjPct(x)}`).join(", ")}`)}">${sc.dist.map((x, k) => `<span class="${k >= need ? "ok" : ""}" title="${k} correct: ${mjPct(x, 1)}"><i style="height:${Math.max(2, x / Math.max(...sc.dist, 1e-9) * 100).toFixed(1)}%"></i><small>${k}</small></span>`).join("")}</div>`;
  const ladder = `<ul class="mj-lad">${Array.from({ length: sc.max - need + 1 }, (_, i) => need + i).filter(k => k <= sc.max).slice(0, 6).map(k => `<li${k === need ? ` class="key"` : ""}><span>${k}+ correct${k === need ? " (the stage's Pick'Em point)" : ""}</span><b>${mjPct(sc.atLeast(k), 1)}</b></li>`).join("")}</ul>`;
  const sum = `<div class="mj-sum">
    <div class="mj-k"><span>Expected correct</span><b>${sc.exp.toFixed(2)}<i>/</i>${sc.max}</b><small>${full ? "the sum of each pick's chance" : `${sc.total} of ${sc.max} picks made`}</small></div>
    <div class="mj-k acc"><span>Chance of ${need}+ correct</span><b>${sim.S ? mjPct(sc.atLeast(need), 1) : "–"}</b><small>${sim.S ? `counted over ${sim.S.toLocaleString()} simulated stages` : "no sample in this file"}</small></div>
  </div>${sim.S && sc.total ? dist + ladder : ""}${mjCoin(sim.rules, sim.S && full ? sc.atLeast(need) : null, stage)}`;
  const best = MJ.best[`${e.slug}|${stage}`] || "";
  const sug = `<div class="mj-sug" role="group" aria-label="The model's picks">
    <span>Show the model's picks:</span>
    <button type="button" class="lnk" data-mjbest="exp" aria-pressed="${best === "exp"}">Most expected correct</button>
    ${sim.S ? `<button type="button" class="lnk" data-mjbest="coin" aria-pressed="${best === "coin"}">Best chance of ${need}+</button>` : ""}
    ${sc.total ? `<button type="button" class="lnk" data-mjclear="1">Clear picks</button>` : ""}
  </div>
  <p class="mj-note">${best === "coin" ? `The set the model scores highest for ${need}+ correct; it can give up a little expected value for steadier picks. ` : best === "exp" ? "The set the model scores highest for expected correct picks. " : ""}These are statistics from the model's simulation, not advice: do your own research. Your picks are kept only in this browser. Picking winners on the <a class="lnk" href="#major.${stage}">Stage ${stage.slice(5)} bracket</a> fills these slots with the set it gives.</p>`;
  // every team: its chance for each slot, a button per slot, and its path on demand
  const order = [...sim.teams].sort((a, b) => MJ_FINAL.slice(0, 3).reduce((s, k) => s + (sim.p[b][k] || 0), 0) - MJ_FINAL.slice(0, 3).reduce((s, k) => s + (sim.p[a][k] || 0), 0));
  const teamRow = t => {
    const on = slotOf(t), r = st.rec[t];
    const btn = s => {
      const full = !picks[s.k].includes(t) && picks[s.k].length >= s.n;
      return `<button type="button" class="mj-sb${on === s.k ? " on" : ""}" data-mjpick="${esc(t)}" data-mjslot="${s.k}" aria-pressed="${on === s.k}"${full ? ` title="${esc(s.label)} is full: remove a pick first"` : ""}><span>${esc(s.label === "Advances" ? "Adv" : s.label)}</span><b>${mjPct(mjHitP(sim, t, s))}</b></button>`;
    };
    const open = MJ.open === t;
    return `<li class="${on ? "picked" : ""}${open ? " open" : ""}"><div class="mj-tr">
      <button type="button" class="mj-tx" data-mjopen="${esc(t)}" aria-expanded="${open}">${mjLogo(t, "sm")}<span>${esc(mjName(t))}</span>${r && (r.w || r.l) ? `<small>${mjRecTxt(r)}</small>` : ""}</button>
      <span class="mj-sbs">${sim.rules.slots.map(btn).join("")}</span></div>${open ? mjWhy(t, sim, st) : ""}</li>`;
  };
  return `<div class="mj-pk">
    <section class="evs mj-pkl">${tabs}<header class="ho-h">${MJ_I.pick}<div><h2>Your picks <small>Stage ${stage.slice(5)}</small></h2></div></header>
      ${sug}<div class="mj-sls">${slots}</div>${sum}</section>
    <section class="evs mj-pkt"><header class="ho-h">${ICON.lineups}<div><h2>Teams <small>chance per pick</small></h2></div></header>
      <p class="mj-note">Tap a chance to pick the team for that slot; tap a name for its path. A team goes in one slot only. 3-0 counts only a 3-0; Advances counts a 3-1 or 3-2; 0-3 counts only a 0-3.</p>
      <ul class="mj-tl2">${order.map(teamRow).join("")}</ul></section>
  </div>`;
}
// one team's path through the stage: its chance of each final record and, by round, who it most likely
// meets and its chance to win there (from the simulation's path table, when the file has one)
function mjWhy(t, sim, st) {
  const p = sim.p[t] || {};
  const recs = `<div class="mj-wr">${sim.recs.map(r => `<span class="${+r[0] === 3 ? "up" : "out"}"><small>${r}</small><b>${mjPct(p[r] || 0)}</b></span>`).join("")}</div>`;
  // each round still to play (the file's rounds: {r: {team: {play, win, opp: [[team, share of runs]]}}}):
  // the chance it plays it, its likeliest opponents when it does, its chance to win that match
  const rs = Object.keys(sim.rounds).map(Number).sort((a, b) => a - b).map(r => [r, (sim.rounds[r] || {})[t]]).filter(([, x]) => x && x.play > 0);
  const steps = rs.length ? `<ol class="mj-path">${rs.map(([r, x]) => `<li><span class="mj-pr">Round ${r}${x.play < .995 ? ` <small>${mjPct(x.play)}</small>` : ""}</span><span>${(x.opp || []).slice(0, 3).map(([o, q]) => `${esc(mjName(o))} <span class="dim">${mjPct(q / (x.play || 1))}</span>`).join(", ") || "-"}</span><b title="Chance to win that match">${mjPct(x.win)}</b></li>`).join("")}</ol><p class="mj-note">Each round still to play: the chance it gets there (when not certain), its likeliest opponents and its chance to win that match.</p>` : "";
  const r = st.rec[t], played = r ? r.opp.map(o => `${esc(mjName(o))}`).join(", ") : "";
  const lose = MJ_FINAL.slice(3).reduce((s, k) => s + (p[k] || 0), 0);
  const top = [...MJ_FINAL].sort((a, b) => (p[b] || 0) - (p[a] || 0))[0];
  const end = `${lose >= .5 ? `Out in ${mjPct(lose)} of runs` : `Through in ${mjPct(1 - lose)} of runs`}; the likeliest finish is ${top} (${mjPct(p[top] || 0)}).`;
  return `<div class="mj-why">${recs}<p>${end}${played ? ` Played so far: ${played}.` : ""}</p>${steps}</div>`;
}

