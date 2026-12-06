/* ---------------- home (v9): the dashboard ----------------
   Coming up and Up next across the top, the matchup court with the Elo rankings
   beside it, then the section tabs over the simulated veto, what moves the number
   and the series scores, with the latest results down the right. Every figure is
   read from the bundle; the court and its marks use the two teams' own colours. */
// a shorter team name for tight spots (cards, map tiles); the full name stays in titles and links
const shortName = t => String(t || "").replace(/^Team\s+/i, "").replace(/\s+(Esports|eSports|Gaming|Team|Club)$/i, "").trim() || String(t || "");
const dayTime = m => { const d = localDay(m.when) || m.day; return `${d ? dayWord(d) : "Date to be announced"}${m.when ? ` • ${clock(m.when)} ${tz(m.when)}` : ""}`; };
const HTABS = [["overview", "Overview"], ["analytics", "Analytics"], ["h2h", "Head-to-head"], ["veto", "Veto simulation"]];
const homeUi = { cuScroll: 0 };

// the fixtures the court's arrows step through: Coming up's list, where both teams have a call
const hoFixtures = next => next.filter(m => m.pred && T[m.t1] && T[m.t2]);
function hoNav(next) {
  const list = hoFixtures(next), i = list.findIndex(m => m.id === desk.feat && m.t1 === desk.a && m.t2 === desk.b);
  // the arrows wrap: past the last match comes the first again, and before the first the last
  const n = list.length;
  if (i < 0) return { list, prev: list[n - 1] || null, next: list[0] || null };
  return { list, prev: n > 1 ? list[(i - 1 + n) % n] : null, next: n > 1 ? list[(i + 1) % n] : null };
}

// A tournament with nothing left to play shows its finished series here instead, in the same cards
// (final score under the names, the pre-match odds in the bar).
function hoComingOrPlayed(up, done, e, all) {
  return up.length || !done.length ? hoComing(up, `Coming up at ${shortEv(e.name)}`, all) : hoComing(done, `Played at ${shortEv(e.name)}`, all, true);
}
// one coming (or played) match as Home's card: both logos, names, time, the split win bar and both percents
// d: how a team is shown (the Major passes MJ_SHOW, its display aliases); every other view the defaults
const HO_SHOW = { name: shortName, full: t => t, logo, color: undefined };
function hoFxCard(m, fin = false, d = HO_SHOW) {
    const e = EV_BY[m.ev], bo = [1, 3, 5].includes(m.bo) ? m.bo : 3, pred = m.pred ? decode(m.pred) : null;
    let bar = `<span class="ho-fxbar none" aria-hidden="true"></span>`, na = "", nb = "";
    if (pred) {
      const p = pFor(pred, bo).p, [sa, sb] = displayPercent([p, 1 - p], 0), [c1, c2] = pairColors(m.t1, m.t2, d.color);
      bar = `<span class="ho-fxbar" style="--c1:${c1};--c2:${c2};--p:${(p * 100).toFixed(1)}%" role="img" aria-label="${esc(`${d.full(m.t1)} ${sa}%, ${d.full(m.t2)} ${sb}% to win`)}"><i></i><i></i></span>`;
      na = `<span style="color:color-mix(in srgb, ${c1} 80%, #fff)">${sa}%</span>`;
      nb = `<span style="color:color-mix(in srgb, ${c2} 80%, #fff)">${sb}%</span>`;
    }
    return `<article class="ho-fx">
      ${d.logo(m.t1)}<a class="ho-fxl" href="#m-${m.id}" title="${esc(`${d.full(m.t1)} vs ${d.full(m.t2)}, ${e.name}, ${m.stage}`)}"><b>${esc(d.name(m.t1))} <i>vs</i> ${esc(d.name(m.t2))}</b><span>${fin ? `${mxHidden(m) ? "Score hidden" : `<strong class="ho-fxs">${m.w1}–${m.w2}</strong>`} · ${esc(fmtDate(m.day))}` : esc(dayTime(m))}</span></a>${d.logo(m.t2)}
      ${bar}
      <span class="ho-fxn">${na || "<span></span>"}<span class="ho-fxe">${favBtn(e)}<span>${esc(fin ? m.stage || shortEv(e.name) : shortEv(e.name))}${m.bo !== 3 ? `<span class="ho-fxbo">, Bo${m.bo}</span>` : ""}</span></span>${nb || "<span></span>"}</span>
    </article>`;
}
function hoComing(next, title = "Coming up", all = "#events", fin = false) {
  const card = m => hoFxCard(m, fin);
  return `<section class="ho-cu ho-p" aria-labelledby="hoCuT">
    <header class="ho-h${title.length > 12 ? " long" : ""}">${HI.clock}<div><h2 id="hoCuT">${esc(title)}</h2></div><a class="ho-all" href="${all}">View all${HI.arrow}</a>
      <div class="ho-pg" role="group" aria-label="Scroll the matches"><button type="button" data-cupg="-1" aria-label="Earlier matches" disabled>${HI.prev}</button><button type="button" data-cupg="1" aria-label="Later matches">${HI.next}</button></div></header>
    ${next.length ? `<div class="ho-cards" id="hoCards">${next.map(card).join("")}</div>`
      : `<p class="empty">No matches scheduled in this snapshot.<a class="btn" href="#events">See tournaments</a></p>`}
  </section>`;
}
// the arrows are only enabled when there is more to scroll to
function hoPagerSync(sc) {
  const pg = sc && sc.closest(".ho-cu") && sc.closest(".ho-cu").querySelector(".ho-pg");
  if (!pg) return;
  const [l, r] = pg.querySelectorAll("button"), max = sc.scrollWidth - sc.clientWidth;
  l.disabled = sc.scrollLeft <= 2; r.disabled = sc.scrollLeft >= max - 2;
}

function hoUpNext(f) {
  if (!f) return `<section class="ho-un" aria-labelledby="hoUnT"><span class="ho-unl">Up next</span><h2 class="ho-unt" id="hoUnT">Nothing scheduled</h2>
    <p class="ho-uns">No upcoming match has a model call in this snapshot.</p><a class="ho-btn" href="#events">See tournaments${HI.arrow}</a></section>`;
  const pred = decode(f.pred), bo = [1, 3, 5].includes(f.bo) ? f.bo : 3, V = vetoFor(pred, bo), mp = V && V.maps[0];
  const live = recentLive(f), e = EV_BY[f.ev];
  return `<section class="ho-un" style="${mp ? mapBg(mp) : ""}" aria-labelledby="hoUnT">
    <span class="ho-unl${live ? " live" : ""}">${live ? "Live now" : "Up next"}</span>
    <h2 class="ho-unt" id="hoUnT" title="${esc(`${f.t1} vs ${f.t2}, ${e.name}`)}">${esc(shortName(f.t1))} <i>vs</i> ${esc(shortName(f.t2))}</h2>
    <p class="ho-uns">${esc(dayTime(f))}</p>
    <a class="ho-btn" href="#m-${f.id}" aria-label="${esc(`View the preview of ${f.t1} vs ${f.t2}`)}">View preview${HI.arrow}</a>
  </section>`;
}

function hoEvCard(e, m, extra) {
  const pred = m.pred ? decode(m.pred) : null, bo = [1, 3, 5].includes(m.bo) ? m.bo : 3, V = pred && vetoFor(pred, bo), mp = V && V.maps[0];
  return `<section class="ho-un ho-evc" style="${mp ? mapBg(mp) : ""}" aria-labelledby="hoUnT">
    <span class="ho-unl${isLive(m) ? " live" : ""}">${isLive(m) ? "Live now" : m.finished ? "Final" : "This match"}</span>
    <h2 class="ho-unt" id="hoUnT">${esc(shortEv(e.name))}</h2>
    <p class="ho-uns">${esc(m.stage || "")}${m.stage ? " • " : ""}${esc(dayTime(m))}</p>${extra || ""}
    <a class="ho-btn" href="#e-${e.slug}">View tournament${HI.arrow}</a>
  </section>`;
}

function hoCourt(pred, a, b, o, bo) {
  const F = pred ? pFor(pred, bo) : null;
  const shown = pred ? displayPercent([F.p, 1 - F.p]) : null;
  const st = t => o.sim === "all" ? simTeam(t) : null;   // the simulator's own row: sim Elo, form of every tier
  const dots = t => {
    const r = (st(t) ? st(t).f.map(([date, opp, won, score, tier]) => ({ date, opp, won: !!won, score, event: `${tier}-tier`, bt: tier !== "S/A" }))
      : formRows(t)).slice(0, 5).reverse();
    if (!r.length) return `<span class="ho-dots small dim">No series yet</span>`;
    return `<span class="ho-dots" role="img" aria-label="${esc(`Last ${r.length} series, oldest first: ${r.map(x => `${x.won ? "won" : "lost"}${x.bt ? " (B-tier)" : ""}`).join(", ")}`)}">${r.map(x =>
      `<i class="${x.won ? "W" : "L"}${x.bt ? " bt" : ""}" title="${esc(`${x.won ? "Won" : "Lost"} ${x.score} vs ${x.opp}, ${fmtDay(x.date)}${x.bt ? `, ${x.event} (B-tier, not counted)` : ""}`)}"><b></b>${x.won ? "W" : "L"}</i>`).join("")}</span>`;
  };
  const rank = t => st(t) ? `<b>${T[t] && T[t].rank ? `#${T[t].rank}` : T[t] ? "Unranked" : "B-tier"}</b><i aria-hidden="true"></i><span title="Elo with B-tier and qualifier series at a quarter weight, as on the rest of the site. The simulation also counts them in form, map records and the veto, so this can differ a little from the team page.">ELO ${st(t).elo}</span>`
    : !T[t] ? `<span>No results in the data</span>`
    : `<b>${T[t].rank ? `#${T[t].rank}` : "Unranked"}</b><i aria-hidden="true"></i><span>${T[t].series ? `ELO ${T[t].elo}` : "No series yet"}</span>`;
  // the Change button sits under the win probability (under the form when there is no call)
  const chgBtn = (t, cls, i, label = "Change") => `<button type="button" class="ho-chg" data-chg="${cls}" aria-haspopup="dialog" aria-label="${esc(`Change Team ${i + 1}, now ${t}`)}">${ICON.swap}${label}</button>`;
  const side = (t, cls, i, chg = chgBtn(t, cls, i)) => `<div class="ho-side ${cls}">
      ${T[t] ? `<a class="ho-clogo" href="#t-${T[t].slug}" aria-label="${esc(t)} team page">${logo(t, "xl")}</a>` : `<span class="ho-clogo">${logo(t, "xl")}</span>`}
      <div class="ho-id">
        ${T[t] ? `<a class="ho-name" href="#t-${T[t].slug}">${esc(t)}</a>` : `<span class="ho-name">${esc(t)}</span>`}
        <span class="ho-rank" title="${esc(eloLine(t))}">${rank(t)}</span>
        ${dots(t)}${shown ? "" : chg}
      </div>
      ${shown ? `<div class="ho-pct"><span class="ho-big" aria-label="${esc(`${t} ${shown[i]}% to win`)}">${shown[i]}<small>%</small></span><span class="ho-lbl" aria-hidden="true">Win probability</span>${chg}</div>` : ""}
    </div>`;
  let pick = "", psc = "", bar = o.sim === "wait" ? barSk("Loading the simulation…") : `<p class="empty">No model call: one of these teams has no results in the data.</p>`;
  if (pred) {
    {
      // the predicted series score in the centre, left team first (a BO1 shows 1-0 for the pick);
      // a simulation shows its most likely score too, labelled as simulated, never as a pick
      const set = scoreSet(pred, bo), top = set[predictedIdx(set, F.p)], lowc = !o.sim && [a, b].some(thinTeam);
      // a simulation looks exactly like a real call; the caution mark beside the label says it is not one
      const note = o.sim ? `Not an official Faceoff prediction. ${SIM_TIP[o.sim]}` : lowc ? THIN_TIP : "";
      if (top) psc = `<span class="ho-psc${note ? " lowc" : ""}" role="img" aria-label="${esc(`${o.sim === "show" ? "Example" : o.sim ? "Simulated" : "Predicted"} series score: ${shortName(winOf(top) ? a : b)} ${scoreFrom(top, winOf(top))}${o.sim ? ". Not an official Faceoff prediction" : ""}`)}"${note ? ` title="${esc(note)}"` : ""}><span><b><span class="sa">${top.a}</span><i>–</i><span class="sb">${top.b}</span></b><small>${note ? `<span class="rfi">${ICON.caution}</span>` : ""}Predicted series score</small></span></span>`;
    }
    bar = `<div class="cbar"><div class="bar" role="img" title="The striped part is the range the model thinks the real chance falls in; a wider stripe means it's less sure. The white line is the estimate." aria-label="${esc(`${a} ${shown[0]}%, ${b} ${shown[1]}%; likely range for ${a} ${pct(F.band[0], 2)} to ${pct(F.band[1], 2)}`)}">
        <div class="fill" data-w="${(F.p * 100).toFixed(2)}"></div>
        <div class="band" data-l="${(F.band[0] * 100).toFixed(2)}" data-bw="${((F.band[1] - F.band[0]) * 100).toFixed(2)}"
          style="left:50%;width:0;--split:${(F.band[1] > F.band[0] ? (F.p - F.band[0]) / (F.band[1] - F.band[0]) * 100 : 50).toFixed(2)}%"></div>
        <div class="mk" data-w="${(F.p * 100).toFixed(2)}"></div></div></div>`;
  }
  const nav = o.nav || {};
  const arw = (d, m, cls) => `<button type="button" class="ho-arw ${cls}" data-fxnav="${d}"${m ? ` data-go="${m.id}"` : ""} ${m ? `aria-label="${esc(`${d < 0 ? "Previous" : "Next"} ${String(m.id).startsWith("show-") ? "example matchup" : "match"}: ${m.t1} vs ${m.t2}`)}" title="${esc(`${m.t1} vs ${m.t2}`)}"` : `aria-label="${d < 0 ? "No earlier match" : "No later match"}" disabled`}>${d < 0 ? HI.prev : HI.next}</button>`;
  const thin = o.sim ? [] : [a, b].filter(thinTeam);
  // no Live chip: the centre's "Live scoreline" says it, and a live court looks like any other
  const chips = o.verdict || "";
  const mid = `<div class="ho-mid">
      ${evHead(o)}
      <div class="ho-vsrow">${arw(-1, nav.prev, "a")}${o.centre || psc || `<span class="ho-vs" aria-hidden="true">VS</span>`}${arw(1, nav.next, "b")}</div>
      ${bar}${pick ? `<div class="ho-callrow">${pick}</div>` : ""}${chips ? `<div class="ho-chips">${chips}</div>` : ""}
    </div>`;
  return `<section class="ho-court${pred && thin.length ? " thin" : ""}" aria-label="${esc(`${a} against ${b}`)}">${side(a, "a", 0)}${mid}${side(b, "b", 1)}<div class="ho-chgrow">${chgBtn(a, "a", 0, `Change ${esc(shortName(a))}`)}${chgBtn(b, "b", 1, `Change ${esc(shortName(b))}`)}</div></section>`;
}

// the matchup's tournament: its logo (transparent art, no box) when we have one, else its name;
// a stage after the name ("Event • Stage") stays as text under the logo
function evHead(o) {
  if (!o.evName) return "";
  const src = o.ev && IMG.events[o.ev.slug];
  if (!src) return `<span class="ho-fmt">${esc(o.evName)}</span>`;
  const stage = o.evName.split(" • ").slice(1).join(" • ");
  // optical size: every logo gets about the same area, not the same box, so a wide wordmark (EWC) or a dense
  // one (FPG) is not oversized and a tall emblem (Asian Champions League) is not shrunk to nothing.
  // k scales the height from the box (var(--evh)); a 2.16:1 logo (PGL) sits at the full box height.
  const r = (IMG.evar || {})[o.ev.slug], k = r ? Math.min(1.2, Math.pow(2.16 / r, .6)) : 1;
  const fit = r ? ` style="height:calc(var(--evh) * ${k.toFixed(3)});width:auto;max-width:min(100%, calc(var(--evh) * 2.8))"` : "";
  return `<span class="ho-evh"><span class="ho-evbox"><img class="ho-evlogo" src="${src}" alt="${esc(o.ev.name)}" title="${esc(o.ev.name)}" decoding="sync"${fit}></span>${stage ? `<span class="ho-evst">${esc(stage)}</span>` : ""}</span>`;
}

function hoStand(top) {
  const on = PAIR || [];
  // both matchup teams always get a row, at their real rank, so the gap to the leaders shows; the other rows are the top teams
  const pair = on.filter(n => T[n] && T[n].rank);
  const list = top.filter(n => !pair.includes(n)).slice(0, 5 - pair.length).concat(pair).sort((x, y) => T[x].rank - T[y].rank);
  const rows = list.map((n, i) => {
    const r = T[n].results || [], w = r.filter(x => x.won).length;
    const last = r.slice(0, 5);
    const jump = i && T[n].rank - T[list[i - 1]].rank > 1 ? " jmp" : "";
    const cls = (on[0] === n ? " oa" : on[1] === n ? " ob" : "") + jump;
    return `<a class="ho-tr${cls}" href="#t-${T[n].slug}"${cls.trim() && cls.trim() !== "jmp" ? ` title="${esc(n)} is in the matchup"` : ""}><span class="rk">${T[n].rank}</span><span class="nm">${logo(n, "sm")}<span>${esc(shortName(n))}</span></span>
      <span class="wlr" title="${esc(`${w} won, ${r.length - w} lost in the last ${r.length} series`)}">${w}-${r.length - w}</span>
      <span class="form5" role="img" aria-label="${esc(`last five: ${last.map(x => x.won ? "won" : "lost").join(", ") || "no results"}`)}">${last.slice().reverse().map(x => `<i class="${x.won ? "W" : "L"}"></i>`).join("")}</span></a>`;
  }).join("");
  return `<section class="ho-st ho-p" aria-labelledby="hoStT">
    <header class="ho-h">${HI.bars}<div><h2 id="hoStT">Elo rankings</h2></div></header>
    <div class="ho-tbl"><div class="ho-tr hd" aria-hidden="true"><span>#</span><span>Team</span><span title="Series won and lost, last 10">W-L 10</span><span></span></div>${rows}</div>
  </section>`;
}

// the matchup tabs; Market only for a match the build knows has a mapped Polymarket market (DATA.mkt)
const hoTabList = m => mktEntry(m) ? HTABS.concat([["market", "Market"]]) : HTABS;
// results: false; true (live: the veto tab shows the maps played, as "Results"); "hide" (finished: the maps
// panel at the top already shows every map, so there is no Results tab)
function hoTabs(bo, fixed = false, results = false, m = null) {
  const list = hoTabList(m).filter(([k]) => !(results === "hide" && k === "veto"));
  if (!list.some(([k]) => k === desk.tab)) desk.tab = "overview";
  const tabs = list.map(([k, l]) => `<button type="button" role="tab" id="hoTab-${k}" data-dtab="${k}" aria-selected="${desk.tab === k}" aria-controls="hoBody" tabindex="${desk.tab === k ? 0 : -1}">${ICON[k]}${results && k === "veto" ? "Results" : l}</button>`).join("");
  const fmt = `<div class="seg" role="group" aria-label="Series format">${(fixed ? [bo] : [1, 3, 5]).map(n => `<button type="button" data-bo="${n}" aria-pressed="${n === bo}"${fixed ? " disabled" : ""}>Bo${n}</button>`).join("")}</div>`;
  return `<div class="ho-tabs"><div class="ho-tl" role="tablist" aria-label="Matchup sections">${tabs}</div>
    <div class="ho-tr2"><span class="lbl">Format</span>${fmt}${fixed ? "" : `<button type="button" class="ho-swap" id="exSwap" aria-label="Swap the two teams" title="Swap teams">${ICON.swap}</button>`}</div></div>`;
}

// One veto step drawn as a map card, the same on the overview (hoVeto) and the Veto tab (desk.js tape): the step's
// badge (ban red, pick green, decider silver) and the team that took it, the map's name, and each team's win rate on
// it. stat(team, cls) draws one team's figure.
const VC_ICO = {
  bans: `<svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="8" cy="8" r="5.6" fill="none" stroke="currentColor" stroke-width="2"/><path d="M4.1 11.9 11.9 4.1" stroke="currentColor" stroke-width="2"/></svg>`,
  picks: `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M2.6 8.6 6.3 12.2 13.6 4.4" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round"/></svg>`,
  decider: `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M8 2.2v10.6M4.6 13.4h6.8M2.8 4.4h10.4M2.8 4.4 1 9h3.6zM13.2 4.4 11.4 9H15z" fill="none" stroke="currentColor" stroke-width="1.4" stroke-linejoin="round"/></svg>`,
};
function vetoFace(s, who, a, b, stat) {
  const tag = s.verb === "decider" ? "Decider" : s.verb === "bans" ? "Ban" : "Pick";
  return `<span class="vc-top"><i class="vc-tag">${VC_ICO[s.verb] || ""}${tag}</i>${who ? `<span class="vc-who">${logo(who, "xs")}<em>${esc(shortName(who))}</em></span>` : ""}</span>
    <b class="vc-nm">${esc(s.map)}</b>
    <span class="vc-foot">${stat(a, "ct")}<i class="vc-sep" aria-hidden="true"></i>${stat(b, "t")}</span>`;
}

function hoVeto(pred, a, b, bo) {
  const V = vetoFor(pred, bo);
  const when = pred.mr ? "90 days before this series" : "last 90 days";
  const head = `<header class="ho-h">${HI.veto}<div><h2>Simulated veto <small>historical map records · every map played, 90 days</small></h2></div></header>`;
  if (!V) return `<section class="ho-p ho-veto">${head}<p class="empty">This map pool has fewer than five maps, so there is no best-of-five veto to simulate.</p></section>`;
  const cards = V.veto.map((s, i) => {
    const who = s.side === "A" ? a : s.side === "B" ? b : null;
    const cls = s.verb === "bans" ? "k-ban" : s.verb === "picks" ? "k-pick" : "k-dec";
    const tag = s.verb === "decider" ? "Decider" : s.verb === "bans" ? "Ban" : "Pick";
    const st = (t, c) => {
      // every map played counts the same, whatever the event's tier (mapShown; display only); the count is in the tip
      const v = mapShown(pred, t, s.map), few = v && v[1] < MAP_MIN;
      return `<span class="${c}${v ? "" : " na"}${few ? " few" : ""}" title="${esc(mapTip(t, s.map, v, null, when))}">${logo(t, "xs")}<b>${v ? `${Math.round(v[0] * 100)}%` : "N/A"}</b></span>`;
    };
    return `<button type="button" class="ho-map vc ${cls} ${s.side === "A" ? "sa" : s.side === "B" ? "sb" : ""}" style="${mapBg(s.map)}" data-vspot="${esc(s.map)}" title="${esc(`${s.map}: ${s.verb === "decider" ? "decider" : `${shortName(who)} ${tag.toLowerCase()}`}`)}" aria-label="${esc(`Step ${i + 1}, ${s.map}: ${s.verb === "decider" ? "decider" : `${who} ${tag.toLowerCase()}`}. Open the full veto`)}">
      ${vetoFace(s, who, a, b, st)}</button>`;
  }).join("");
  return `<section class="ho-p ho-veto">${head}<div class="ho-maps" style="--n:${V.veto.length}" role="group" aria-label="Veto, in order">${cards}</div></section>`;
}

// the engine's factor contributions; rows it shows but never counts (map veto, map depth) are left out
// The evidence behind the form rows (build_viewer.form_ev_row): per team, series in the
// last 30 days, days since the last series (and the gap before it), and results against
// what the Elo expected over 90 days; plus the guardrail flags (build_viewer.form_guard).
function formEvidence(pred, a, b) {
  if (!pred.ev) return "";
  const fav = pred.p >= 0.5 ? a : b, dog = fav === a ? b : a;
  const line = (t, e) => {
    const [n30, ds, pg, res, nw] = e;
    const last = ds == null ? "no rated series yet" : ds === 0 ? "played today" : `last series ${ds} day${ds === 1 ? "" : "s"} ago`;
    const gap = pg != null && pg >= 30 && ds != null && ds <= 7 ? ` after a ${pg}-day gap` : "";
    const trend = nw ? `; ${res >= 0 ? "+" : "−"}${Math.abs(res).toFixed(1)} wins vs Elo expectation over ${nw} series (90 days)` : "";
    return `<li class="${n30 < 2 ? "thin" : ""}"><b>${esc(shortName(t))}</b> ${n30} series in 30 days, ${last}${gap}${trend}</li>`;
  };
  const flags = pred.guard.map(g => g === "disagree"
    ? `<p class="fx-ev-note">Form and rating disagree: results against expectation favour ${esc(shortName(dog))}, the rating favours ${esc(shortName(fav))}. Shown for context; in past calls like this the rating was the better guide.</p>`
    : `<p class="warn">Thin evidence: ${esc(shortName(g === "thin_a" ? a : b))} ${pred.ev[g === "thin_a" ? 0 : 1][0] === 1 ? "has played one rated series" : "has played no rated series"} in 30 days, so the form rows say little.</p>`).join("");
  return `<div class="fx-ev"><p class="fx-ev-h">Evidence behind the form rows</p><ul>${line(a, pred.ev[0])}${line(b, pred.ev[1])}</ul>${flags}</div>`;
}

function hoFactors(pred, a, b) {
  const rows = pred.factors.map(f => ({ f, ev: pred.fx ? factFor(f.factor, pred.fx, a, b) : { kind: "data", text: (LABELS[f.factor] || ["", ""])[1] } }))
    .filter(x => x.ev.kind !== "info");
  const mx = Math.max(4, ...rows.map(x => Math.abs(x.f.pp)));
  const html = rows.map(({ f, ev }) => {
    const [nm, sub] = LABELS[f.factor] || [f.factor, ""];
    const pp = f.pp, flat = Math.abs(pp) < 0.05, off = flat || ev.kind !== "data";
    const val = ev.kind === "nodata" ? "n/a" : flat ? "0.0" : `${pp > 0 ? "+" : "−"}${Math.abs(pp).toFixed(1)}`;
    const side = pp > 0 ? "a" : "b";
    return `<div class="ho-frow${off ? " off" : ""}" title="${esc(`${sub}. ${ev.text}`)}"><span>${esc(nm)}</span>
      <span class="ho-trk" aria-hidden="true">${off ? "" : `<b class="${side}" style="width:${(Math.abs(pp) / mx * 100).toFixed(1)}%"></b>`}</span>
      <span class="ho-fv ${off ? "" : side}">${val}</span></div>`;
  }).join("");
  const warns = pred.warn.map(w => {
    let t = w;
    for (const [k, [n]] of Object.entries(LABELS)) t = t.split(`'${k}'`).join(n);
    return `<p class="warn">${esc(t)}</p>`;
  }).join("");
  const ev = formEvidence(pred, a, b) + warns;
  return `<section class="ho-p ho-fac"><header class="ho-h">${HI.bars}<div><h2>What moves the number</h2>
    <p>Points toward <span class="ct">${esc(shortName(a))}</span> (+) or <span class="t">${esc(shortName(b))}</span> (−)</p></div>
    ${ev ? `<span class="fxev-w"><button type="button" class="fxev-b" data-fxev="1" aria-expanded="${!!desk.evOpen}" aria-haspopup="dialog">Evidence${pred.warn.length ? ` <i>${pred.warn.length}</i>` : ""}</button>
      ${desk.evOpen ? `<div class="fxev-pop" role="dialog" aria-label="Evidence behind the numbers">${ev}</div>` : ""}</span>` : ""}</header>${html}</section>`;
}

function hoDist(pred, a, b, bo) {
  const set = scoreSet(pred, bo), shown = displayPercent(set.map(x => x.p)), top = predictedIdx(set, pFor(pred, bo).p), mx = Math.max(...set.map(x => x.p));
  const cols = set.map((x, i) => {
    const w = winOf(x), who = w ? a : b, sc = scoreFrom(x, w);
    return `<div class="ho-dc ${w ? "a" : "b"}${i === top ? " top" : ""}" title="${esc(`${who} ${sc}: ${shown[i]}%${i === top ? ", the predicted score" : ""}`)}">
      <span>${esc(shortName(who))} ${sc}</span><span class="ho-db"><b style="width:${(x.p / mx * 100).toFixed(1)}%"></b></span><span class="ho-dp">${shown[i]}%</span></div>`;
  }).join("");
  return `<section class="ho-p ho-dist"><header class="ho-h">${HI.bars}<div><h2>Series score distribution <small>(Bo${bo})</small></h2></div></header>
    <div class="ho-dg" style="--n:${set.length}">${cols}</div></section>`;
}

// the two teams of a result row on one line: logo and name each, "vs" between, and the two scores at
// the right split by a hairline, the winner's bright and the loser's dimmed. `sc` = [score1, score2],
// or null for a match not played yet
function rrTeams(m, w, sc) {
  const side = (t, i) => `<span class="ho-rs"${!t && slotSource(m, i) ? ` title="${esc(slotSource(m, i).title)}"` : ""}>${logo(t, "sm")}<em>${t ? esc(shortName(t)) : "TBD"}</em></span>`;
  const score = i => `<b${w && [m.t1, m.t2][i] !== w ? ' class="l"' : ""}>${sc[i]}</b>`;
  return `<span class="ho-rt">${side(m.t1, 0)}<i class="ho-rx">vs</i>${side(m.t2, 1)}<span class="ho-sc">${sc ? `${score(0)}<i aria-hidden="true"></i>${score(1)}` : ""}</span></span>`;
}
// one Latest results row (home, match pages, a team's picks)
function hoResRow(m) {
  // the same verdict as before: the model's pre-match pick against the winner
  const w = winnerOf(m), p = m.pred ? decode(m.pred).p : null, fav = p == null ? null : p >= .5 ? m.t1 : m.t2;
  const e = EV_BY[m.ev];
  const meta = `<span class="ho-rm">${evImg(e, "ho-re")}<b>${esc(shortEv(e.name))}</b><span class="ho-rd">${fmtDate(m.day)}</span>`;
  if (mxHidden(m)) return `<a class="ho-rr" href="#m-${m.id}" aria-label="${esc(`${e.name}, ${fmtDay(m.day)}: ${m.t1} vs ${m.t2}, score hidden`)}">${meta}<span class="ho-chip none">Score hidden</span></span>${rrTeams(m, null, ["–", "–"])}</a>`;   // spoiler-free mode (FE-A)
  return `<a class="ho-rr" href="#m-${m.id}" aria-label="${esc(`${e.name}, ${fmtDay(m.day)}: ${m.t1} ${m.w1}, ${m.t2} ${m.w2}${fav ? `. Model call ${missLabel(fav === w, Math.max(p, 1 - p)).toLowerCase()}` : ""}`)}">
    ${meta}${fav ? verdict(fav === w, Math.max(p, 1 - p)) : `<span class="ho-chip none">No call</span>`}</span>
    ${rrTeams(m, w, [m.w1, m.w2])}</a>`;
}
function hoResults(done, empty = "No finished series in this snapshot.", more = "#matches.results") {
  return `<section class="ho-res ho-p" aria-labelledby="hoResT"><header class="ho-h">${HI.clock}<div><h2 id="hoResT">Latest results</h2></div></header>
    ${done.length ? done.map(hoResRow).join("") + `<a class="ho-rf" href="${more}"><span>Latest results</span>${HI.arrow}</a>` : `<p class="empty">${esc(empty)}</p>`}</section>`;
}

function hoBody(pred, a, b, o, bo) {
  const pool = (o.ev && o.ev.pool.length ? o.ev.pool : null) || DATA.pool;
  const caution = (o.sim ? "" : thinNote(a, b)) + rfNote(rfSides(o.rf, a, b), a, b);
  const none = o.sim === "wait" ? linesSk("Loading the simulation…") : `<p class="empty">No model call: one of these teams has no results in the data.</p>`;
  if (desk.tab === "lineups") desk.tab = "h2h";   // the lineups now sit in the Head-to-head tab
  // Analytics never scrolls: its sections are split into pages that fit the panel (anPaginate), with arrows
  if (desk.tab === "analytics") return anBody(pred, a, b, o, bo, pool);
  if (desk.tab === "market" && o.mk) { mktWatch(o.mk); return mkTab(o.mk); }
  // the two lineups stacked on the left, the meetings beside them at the same height
  if (desk.tab === "h2h") return `<div class="h2h-tab"><div class="h2h-grid"><div class="h2h-lu">${lineup(a, "a", o.ev, o.rs && o.rs.a)}${lineup(b, "b", o.ev, o.rs && o.rs.b)}</div>${h2hList(a, b)}</div></div>`;
  if (desk.tab === "pools") return poolCompare(a, b, pool);
  if (desk.tab === "notes") desk.tab = "overview";   // the model's read now sits in Overview
  // the tab body is the one box: no second panel inside it, and the map spotlight takes the room that is left
  // a finished series: the maps it was played on fill this tab; the overview keeps the simulated veto like any pre-match page
  if (desk.tab === "veto" && o.played) return `<section class="vt-tab rs-tab"><header class="ho-h">${HI.veto}<div><h2>Results <small>tap a map for CT and T halves</small></h2></div></header>${o.played}</section>`;
  // a finished match's pick / ban chances live in its tournament's vd/ file (vdWait), put back on its call when in
  if (desk.tab === "veto" && pred && o.vm) {
    if (vdWait(o.vm)) return `<section class="vt-tab"><header class="ho-h">${HI.veto}<div><h2>Simulated veto</h2></div></header>${linesSk("Loading the veto…")}</section>`;
    pred.vd = pred.vd || o.vm.pred.vd || null;
  }
  if (desk.tab === "veto") return pred ? `<section class="vt-tab"><header class="ho-h">${HI.veto}<div><h2>Simulated veto <small>${vetoFor(pred, bo) ? "choose a map to see who it suits" : ""}</small></h2></div></header>${vetoBody(pred, a, b, bo)}</section>` : none;
  // a finished series (match page): its recap takes the simulated veto's place; The Read stays the pre-match read
  const top = o.recap || (pred ? hoVeto(pred, a, b, bo) : "");
  return pred ? `<div class="ho-one ho-ov2">${top}<div class="ho-ovb"><div class="ho-ovl">${hoDist(pred, a, b, bo)}</div><div class="ho-ovr">${o.notes || ""}</div></div></div>` : none;
}

function viewHome() {
  const f = featuredMatch();
  if (!desk.a || !desk.b) homeMatchup();
  const m = desk.feat && MATCH[desk.feat];
  const isFeat = m && m.t1 === desk.a && m.t2 === desk.b;
  let pred, o;
  if (isFeat) {
    pred = decode(m.pred);
    const e = EV_BY[m.ev];
    o = { ev: e, evName: shortEv(e.name), centre: m.finished || isLive(m) ? centreFor(m) : "", verdict: verdictFor(m, pred), live: recentLive(m), rf: m.rf, rs: m.rs, vm: m };
  } else {
    // a pair with a real upcoming match shows that match's official call, as the featured match does
    const fx = fixtureOf(desk.a, desk.b);
    if (fx) { loadMatch(fx); return viewHome(); }
    if (showIdx() >= 0) {
      pred = decode(DATA.pairs[`${desk.a}|${desk.b}`]);
      o = { rf: rfTool(null, desk.a, desk.b), sim: "show" };
    } else {
    // any other pair is a simulation: every tier, odds only, no pick (o.sim: "all" | "sa" fallback | "wait")
    simLoad("idx", "sim/index.json");
    const sa = simTeam(desk.a);
    if (sa) simLoad(sa.s, `sim/teams/${sa.s}.json`);
    const file = sa && SIM.got[sa.s];
    const failed = SIM.got.idx === null || (simIdx() && !sa) || (sa && SIM.got[sa.s] === null);
    const sa2 = failed ? pairCode(null, desk.a, desk.b) : null;   // the S/A grid's file may still be on its way
    pred = file ? decode(file.p[desk.b]) : failed ? decode(sa2) : null;
    o = { rf: rfTool(null, desk.a, desk.b), sim: file ? "all" : failed && sa2 !== undefined ? "sa" : "wait" };
    }
  }
  o.notes = isFeat ? matchNotes(m, EV_BY[m.ev], pred, desk.bo) : "";
  if (isFeat && mktEntry(m)) o.mk = { m, pred, bo: desk.bo, ent: mktEntry(m) };
  const key = `${desk.a}|${desk.b}`;
  if (desk.key !== key) { desk.key = key; desk.spot = null; desk.tab = "overview"; }
  PAIR = [desk.a, desk.b];
  const bo = desk.bo, L = homeLists();
  o.nav = hoNav(L.next);
  const si = showIdx(), n = SHOWCASE.length;
  if (!o.nav.list.length && si >= 0 && n > 1) {
    const at = i => ({ id: `show-${i}`, t1: SHOWCASE[i][0], t2: SHOWCASE[i][1] });
    o.nav = { list: [], prev: at((si - 1 + n) % n), next: at((si + 1) % n) };
  }
  return `${pageHead("Home")}<div class="ho">
    ${hoComing(L.next, "Upcoming Picks")}${hoUpNext(f)}${hoCourt(pred, desk.a, desk.b, o, bo)}${hoStand(L.top)}${hoTabs(bo, false, false, isFeat ? m : null)}
    <div class="ho-body" id="hoBody" role="tabpanel" aria-labelledby="hoTab-${desk.tab}">${hoBody(pred, desk.a, desk.b, o, bo)}</div>
    ${hoResults(L.done)}
  </div>${builder()}`;
}


// the dashboard (Home, a match page, a tournament's Matchup tab): format, veto map, the court's arrows, the card
// pager, the section tabs, the swap, the featured match, then the Evidence popover
// a new format has its own veto: start the spotlight on that format's first played map
on("click", "[data-bo]", (e, bo) => { if (bo.disabled) return; desk.bo = +bo.dataset.bo; desk.spot = null; rerender(); return true; });
on("click", "[data-vspot]", (e, vs) => { desk.spot = vs.dataset.vspot; desk.tab = "veto"; rerender(); const t = $(`.tape .tm[data-spot="${CSS.escape(desk.spot)}"]`); if (t) t.focus({ preventScroll: true }); return true; });
on("click", "[data-fxnav]", (e, fn) => {
  if (fn.disabled) return;
  // on a match page the arrows step through that tournament's matches
  if (location.hash.startsWith("#m-")) {
    // the next match opens where the visitor is, not at the top (it is a new page to the router)
    if (fn.dataset.go) { stayY = window.scrollY; location.hash = `m-${fn.dataset.go}`; }
    return true;
  }
  if (/^show-\d+$/.test(fn.dataset.go || "")) {   // Home's example matchups
    showPair(+fn.dataset.go.slice(5) % SHOWCASE.length); rerender();
    const b = $(`[data-fxnav="${fn.dataset.fxnav}"]`); if (b && !b.disabled) b.focus({ preventScroll: true });
    return true;
  }
  const nav = hoNav(homeLists().next), m = +fn.dataset.fxnav < 0 ? nav.prev : nav.next;
  if (m) { loadMatch(m); rerender(); const b = $(`[data-fxnav="${fn.dataset.fxnav}"]`); if (b && !b.disabled) b.focus({ preventScroll: true }); }
  return true;
});
on("click", "[data-cupg]", (e, pg) => {
  const sc = $("#hoCards");
  if (sc) {
    // iOS Safari scrolls the page itself (to the top) when a scroll-snap row is scrolled with scrollTo({behavior:
    // "smooth"}). So the row is moved by hand: snapping off, scrollLeft stepped each frame (an element's scrollLeft
    // never moves the page), snapping back on once it rests exactly on a card. The page is held where it was
    // until then as a safety net.
    const y = scrollY;
    // step to the exact start of the next page of cards (a card is the row's width plus a gap, so scrolling by
    // the row's width stopped between two cards; iOS Safari then left it there, half a card each side)
    const cards = [...sc.children], r0 = sc.getBoundingClientRect(), pl = parseFloat(getComputedStyle(sc).paddingLeft) || 0;
    const pos = cards.map(c => sc.scrollLeft + c.getBoundingClientRect().left - r0.left - pl);
    const cw = cards.length ? cards[0].getBoundingClientRect().width : sc.clientWidth, gap = cards.length > 1 ? pos[1] - pos[0] - cw : 0;
    const per = Math.max(1, Math.floor((sc.clientWidth + gap + 1) / (cw + gap)));
    const at = Math.max(0, pos.findIndex(x => x >= sc.scrollLeft - 2));
    const to = Math.max(0, Math.min(cards.length - 1, at + +pg.dataset.cupg * per));
    const x1 = Math.min(pos[to] || 0, sc.scrollWidth - sc.clientWidth), x0 = sc.scrollLeft;
    const dur = matchMedia("(prefers-reduced-motion: reduce)").matches ? 0 : 320, t0 = performance.now();
    cancelAnimationFrame(sc._cuAnim || 0);
    sc.style.scrollSnapType = "none";
    const step = now => {
      const k = dur ? Math.min(1, (now - t0) / dur) : 1;
      sc.scrollLeft = x0 + (x1 - x0) * (1 - Math.pow(1 - k, 3));   // ease-out
      if (Math.abs(scrollY - y) > 2) scrollTo(0, y);
      if (k < 1) { sc._cuAnim = requestAnimationFrame(step); return; }
      sc.scrollLeft = x1;
      // snapping back on once the next frame has the final position, so there is nothing left to snap
      sc._cuAnim = requestAnimationFrame(() => { sc.style.scrollSnapType = ""; sc._cuAnim = 0; if (Math.abs(scrollY - y) > 2) scrollTo(0, y); hoPagerSync(sc); });
    };
    sc._cuAnim = requestAnimationFrame(step);
  }
  return true;
});
on("click", "[data-dtab]", (e, dt) => { desk.tab = dt.dataset.dtab; desk.anPage = 0; rerender(); return true; });
on("click", "#exSwap", () => { [desk.a, desk.b] = [desk.b, desk.a]; desk.feat = null; rerender(); return true; });
on("click", "[data-feat]", (e, ft) => { if (ft.disabled) return; const f = featuredMatch(); if (f) loadMatch(f); rerender(); return true; });
on("click", "[data-fxev]", () => { desk.evOpen = !desk.evOpen; rerender(); return true; });
// a click anywhere else closes the Evidence popover (and goes on to whatever was clicked)
on("click", null, e => { if (desk.evOpen && !e.target.closest(".fxev-w")) { desk.evOpen = false; rerender(); } });
