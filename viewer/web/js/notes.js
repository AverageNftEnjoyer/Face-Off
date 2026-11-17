/* ---------------- match page ---------------- */
/* ---------------- matchup notes ----------------
   Context, never signal: NOTES (viewer/notes_data.py page_payload) is shown as
   it comes and is read by nothing else on the page. NOTES === undefined means a
   deferred load still on its way (skeleton); null means this build has none. */
const NX_OPEN = new Set();   // notes the visitor has opened, kept across re-renders of the same page
const NX_SRC = { matches: "From results", lineups: "From lineups" };
// a note's stable id (notes.py) when the bundle carries it; older bundles fall back to its text
const nxKey = (ctx, n) => `${ctx}|${n.id || `${n.rule}|${n.team_scope}|${n.headline}`}`;
function noteItem(n, ctx) {
  const k = nxKey(ctx, n), open = NX_OPEN.has(k), rumor = n.kind === "rumor";
  const id = "nx" + Array.from(k).reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 7).toString(36);
  const age = +n.age_days || 0;
  const srcUrl = extHref(n.source_url, "src");
  const src = srcUrl
    ? `<a href="${esc(srcUrl)}" target="_blank" rel="noopener">${esc(n.source || "Source")} ↗</a>`
    : `<span class="nx-src">${esc(NX_SRC[n.source] || (n.source ? `From ${n.source}` : ""))}</span>`;
  return `<li class="nx-n${rumor ? " rumor" : ""}">
    <button type="button" class="nx-q" data-nx="${esc(k)}" aria-expanded="${open}" aria-controls="${id}">
      <span class="nx-hl">${rumor ? `<span class="nx-rum">RUMOR</span>` : ""}${esc(n.headline)}</span>
      <span class="nx-age${age > 7 ? " old" : ""}"${age > 7 ? ` title="Older than a week"` : ""}>${age === 0 ? "today" : `${age}d old`}</span>
    </button>
    <div class="nx-ev" id="${id}"${open ? "" : " hidden"}>${n.evidence ? `<span>${esc(n.evidence)}</span>` : ""}${src}</div></li>`;
}
const noteList = (ns, ctx, cls = "") => `<ul class="nx-list${cls}">${ns.map(n => noteItem(n, ctx)).join("")}</ul>`;
// the Notes tab and the team facts use the site's own panels (.ho-p / .panel, condensed titles)
HI.facts = svgI(`<path d="M6.5 3.5h8l3.5 3.5v13.5h-11.5zM14.5 3.5V7H18M9.5 11.5h5M9.5 15h5M9.5 18h3"/>`);
const fxHead = (title, sub, icon = HI.facts) => `<header class="ho-h">${icon}<div><h2>${title}</h2>${sub ? `<p>${sub}</p>` : ""}</div></header>`;
// A matchup whose pair file is still loading: grey shapes where the bar or panel goes (shown after
// .3s, so a fast load never flashes them); the words stay for screen readers. A failed fetch is
// "no data", never "loading", so these never spin forever.
const barSk = label => `<div class="ld-sk" role="status" aria-label="${esc(label)}"><div class="bar bar-sk" aria-hidden="true"></div><div class="bar-skn" aria-hidden="true"><i></i><i></i></div></div>`;
const linesSk = (label, n = 4) => `<div class="ld-sk" role="status" aria-label="${esc(label)}"><div class="fx-sk" aria-hidden="true">${"<i></i>".repeat(n)}</div></div>`;
function notesSkeleton(title = "The facts") {
  return `<section class="ho-p fx-box" aria-busy="true" aria-label="${esc(title)}, loading">${fxHead(esc(title), "Loading…")}
    <div class="fx-sk" aria-hidden="true"><i></i><i></i><i></i><i></i></div></section>`;
}
const fxMsg = (title, html) => `<section class="ho-p fx-box">${fxHead(esc(title), "")}<p class="fx-msg">${html}</p></section>`;
/* "Why the model picks X", at the top of the Notes tab: plain words, no figures (the figures are
   in the panels around it). Part one is the model's own reasons (the counted factors); part two is
   everything else a fan would weigh (rest, schedule, streaks, roster stability, the map veto, past
   meetings, player form), labelled as context that is not in the number. An AI-written version
   (insights/notes_summarize.py, NOTES.sum, scheduled matches) replaces it while the model's call
   still matches the one it was written from (same favourite, within 5 points). */
const WHY_DRIFT = 0.05;
// "a", "a and b", "a, b and c"
const whyList = xs => xs.length < 2 ? (xs[0] || "") : `${xs.slice(0, -1).join(", ")} and ${xs[xs.length - 1]}`;
const whyCap = t => t.charAt(0).toUpperCase() + t.slice(1);
function whyModel(pred, a, b, bo) {
  const F = pFor(pred, bo), fav = F.p >= 0.5 ? a : b, dog = fav === a ? b : a;
  const pf = fav === a ? F.p : 1 - F.p, width = F.band[1] - F.band[0];
  const open = pf < 0.53 ? `${a} and ${b} look almost dead even, and the model gives ${fav} only the barest of edges`
    : pf < 0.58 ? `This one leans slightly toward ${fav}, but it is close enough that either side can take it`
    : pf < 0.68 ? `The model has ${fav} as the favourite, with ${dog} very much in with a chance`
    : pf < 0.8 ? `${fav} go in as clear favourites, and the model expects them to come through more often than not`
    : `${fav} are strong favourites here, and the model would be surprised to see them lose`;
  const sure = width > 0.35 ? `It is not very sure of that read, though: the range of likely outcomes is wide.`
    : width > 0.22 ? `It holds that view with moderate confidence.` : `It is fairly confident in that read.`;
  // the factor-by-factor reasons live in Analytics; this text says what the pick means, not what the bars say
  let t = `${open}. ${sure} `;
  if (pf < 0.68) t += `${dog} do not lead on any one count, but the gap is small enough to close. `;
  if (pred.warn && pred.warn.some(w => /VOLATIL/i.test(w))) t += `Results lately have strayed from what the ratings expect, so an upset is more likely than usual. `;
  t += pf < 0.58 ? `Expect it to be settled on the day, by the maps and by who starts better.`
    : pf < 0.8 ? `A win for ${dog} would be a mild surprise, not a shock.`
    : `A win for ${dog} would count as a real upset.`;
  return { fav, dog, text: t.trim() };
}
// the cautions under the rule-written read: thin data, roster flags, low map coverage
const plainText = html => { const d = document.createElement("div"); d.innerHTML = html; return d.textContent.trim(); };
function whyFacts(pred, a, b, m) {
  const caution = [...thinItems(a, b), ...rfItems(rfSides(m && m.rf, a, b), a, b), ...(pred ? mapLowItems(pred, a, b) : [])].map(plainText);
  return { caution };
}
/* Post-match recap at the top of a finished match's Notes tab: the AI-written one
   (insights/notes_summarize.py, NOTES.recap; house style: cause first, map by map, the model
   check, what's next) when there is one, else a rule-based recap from the same match data. */
/* Rule-written text: what a visitor reads when the match has no AI text (NOTES.recap / NOTES.sum),
   which is now most matches. Same shape as insights/notes_summarize.py asks the AI for (a read:
   headline, summary, what decides it, the underdog's way through; a recap: headline, the cause, map
   by map, the model check, what's next), built only for the match on screen from the page's own
   data as known before it was played: the call (pred.fx factor inputs, pred.mr map records, the
   simulated veto), the season's maps in MATCH, the event's own matches and T[t].results. No fetches.
   Phrasings vary with the match id (the same text on every visit); a sentence whose data is missing
   is left out, never replaced by a vague one. */
const rwHash = s => Array.from(String(s)).reduce((h, c) => (h * 31 + c.charCodeAt(0)) >>> 0, 17);
const rwPick = (id, slot, xs) => { const ok = xs.filter(Boolean); return ok.length ? ok[rwHash(`${id}|${slot}`) % ok.length] : ""; };
const rwAt = x => { const t = x.when ? Date.parse(x.when) : NaN; return isNaN(t) ? Date.parse(`${x.day}T12:00:00Z`) : t; };
const rwOrder = (x, m) => x.when && m.when ? rwAt(x) - rwAt(m) : x.day < m.day ? -1 : x.day > m.day ? 1 : 0;
const rwBefore = (x, m) => x.id !== m.id && rwOrder(x, m) < 0;
const rwAfter = (x, m) => x.id !== m.id && rwOrder(x, m) > 0;
// "Falcons's" -> "Falcons'", "a 8-4" -> "an 8-4"
const rwTidy = t => String(t).replace(/(\w)([sS])'s\b/g, "$1$2'").replace(/\b([Aa]) (8|11|18|80)(?=\D|$)/g, "$1n $2");
const rwScore = (x, t) => x.t1 === t ? `${x.w1}-${x.w2}` : `${x.w2}-${x.w1}`;
// a stage worth naming in a sentence ("the semifinal"); group and Swiss rounds read badly, so none
const rwStage = s => /final|quarterfinal|third-place|round of \d/i.test(s || "") ? String(s).charAt(0).toLowerCase() + String(s).slice(1) : "";
// one team going into a match: its S/A results, its last 12 season maps (overtimes), its run at this
// event and whether the event is in its home country, all from before the match
function rwTeam(t, m, e) {
  const day = m.day || DATA.as_of;
  const res = ((T[t] || {}).results || []).filter(r => r.date && r.date < day);
  const maps = [], ser = [];
  for (const x of Object.values(MATCH)) {
    if (!x.finished || !x.maps || (x.t1 !== t && x.t2 !== t) || !rwBefore(x, m)) continue;
    if (x.w1 !== x.w2) ser.push(x);
    x.maps.forEach((mp, i) => { if (mp.w) maps.push({ at: rwAt(x), i, won: (mp.w === 1) === (x.t1 === t), ot: mp.ot > 0 }); });
  }
  const last = maps.sort((p, q) => q.at - p.at || q.i - p.i).slice(0, 12), ot = last.filter(x => x.ot);
  const run = ((e && e.matches) || []).filter(x => x.finished && x.w1 !== x.w2 && (x.t1 === t || x.t2 === t) && rwBefore(x, m))
    .sort((p, q) => rwAt(p) - rwAt(q));
  const won = x => winnerOf(x) === t, end = run[run.length - 1];
  // the series streak over the season's tournament pages (same-day series in order, unlike T.results)
  ser.sort((p, q) => rwAt(q) - rwAt(p));
  let n = 0; while (n < ser.length && won(ser[n]) === won(ser[0])) n++;
  const s0 = ser[0], o0 = s0 && (s0.t1 === t ? s0.t2 : s0.t1);
  let rn = 0; while (rn < run.length && won(run[run.length - 1 - rn]) === won(end)) rn++;
  const loc = (T[t] || {}).location;
  return { t, S: shortName(t), streak: s0 ? { won: won(s0), n, last: { score: rwScore(s0, t), opp: o0, event: (EV_BY[s0.ev] || {}).name } } : null,
    rest: res.length ? dayDiff(res[0].date, day) : null, lastDay: res.length ? res[0].date : null,
    maps: last.length, otN: ot.length, otW: ot.filter(x => x.won).length, otL: ot.filter(x => !x.won).length,
    run: run.length ? { sw: run.filter(won).length, sl: run.filter(x => !won(x)).length, n: rn, won: won(end), last: end,
      mw: run.reduce((s, x) => s + (x.t1 === t ? x.w1 : x.w2), 0), ml: run.reduce((s, x) => s + (x.t1 === t ? x.w2 : x.w1), 0) } : null,
    home: !!(e && loc && e.country && loc === e.country && e.type !== "Online" && !/online/i.test(m.stage || "")) };
}
// a team's 90-day record on a map as [won, played], from the call's own day
const rwRec = (pred, t, mp) => { const r = mapRec(pred, t, mp); return r ? [Math.round(r[0] * r[1]), r[1]] : null; };
/* The post-match recap from the match data: {head, paras}, or null when no map has a winner. */
function recapRule(m, pred, a, b) {
  const id = m.id, P = (s, xs) => rwPick(id, s, xs), bo = m.bo || 3, e = EV_BY[m.ev], evS = e ? shortEv(e.name) : "";
  const W = m.w1 > m.w2 ? a : b, L = W === a ? b : a, WS = shortName(W), LS = shortName(L);
  const F = pFor(pred, bo), fav = F.p >= 0.5 ? a : b, pf = Math.max(F.p, 1 - F.p), upset = fav !== W, FS = shortName(fav);
  const V = vetoFor(pred, bo), exp = (V && V.maps) || [];
  const chanceA = mp => { const i = exp.indexOf(mp); return i >= 0 && V.map_p && V.map_p[i] != null ? V.map_p[i] : pred.pool_p && pred.pool_p[mp] != null ? pred.pool_p[mp] : null; };
  const info = m.maps.filter(mp => mp.map && (mp.w === 1 || mp.w === 2)).map((mp, i) => {
    const win = mp.w === 1 ? a : b, one = win === a, sc = mp.s1 != null && mp.s2 != null ? (one ? [mp.s1, mp.s2] : [mp.s2, mp.s1]) : null;
    let half = null;
    const s1 = mp.side1, s2 = mp.side2, f = mp.first1 === "ct" ? "ct" : mp.first1 === "t" ? "t" : null;
    if (s1 && s2 && f) {
      const o = f === "ct" ? "t" : "ct", h1 = [s1[f], s2[o]], h2 = [s1[o], s2[f]];
      if ([...h1, ...h2].every(v => Number.isInteger(v) && v >= 0) && h1[0] + h1[1] === 12)
        half = one ? { w1: h1[0], l1: h1[1], w2: h2[0], l2: h2[1], s1: f.toUpperCase(), s2: o.toUpperCase() }
          : { w1: h1[1], l1: h1[0], w2: h2[1], l2: h2[0], s1: o.toUpperCase(), s2: f.toUpperCase() };
    }
    const ca = chanceA(mp.map);
    return { map: mp.map, i, win, wS: shortName(win), sc, scT: sc ? `${sc[0]}-${sc[1]}` : "", d: sc ? sc[0] - sc[1] : null,
      ot: mp.ot > 0 && sc != null, half, inVeto: exp.includes(mp.map), cW: ca == null ? null : W === a ? ca : 1 - ca };
  });
  if (!info.length) return null;
  const won = info.filter(o => o.win === W), lost = info.filter(o => o.win !== W), sweep = !lost.length;
  const clinch = info[info.length - 1], decider = bo > 1 && info.length === bo && !sweep;
  const comeback = won.find(o => o.half && o.half.l1 - o.half.w1 >= 2), otWin = won.find(o => o.ot);
  const blow = won.filter(o => o.d != null).sort((p, q) => q.d - p.d)[0];
  const close = won.filter(o => o.d != null).map(o => o.d), minD = close.length === won.length && close.length ? Math.min(...close) : null;
  const halfAt = o => !o.half ? "" : o.half.w1 >= o.half.l1 ? `after leading ${o.half.w1}-${o.half.l1} at the half` : `from ${o.half.w1}-${o.half.l1} down at the half`;
  const CW = rwTeam(W, m, e), CL = rwTeam(L, m, e);
  // the lede: why the winner won, and the map it says it on
  let lede, ledeMap = null, kind;
  if (bo === 1) { ledeMap = clinch; kind = "bo1";
    lede = clinch.ot ? `${WS} won the only map, ${clinch.map}, ${clinch.scT} in overtime.`
      : `${WS} won the only map, ${clinch.map}${clinch.scT ? `, ${clinch.scT}` : ""}${clinch.half && clinch.half.w1 >= 8 ? `, on the back of a ${clinch.half.w1}-${clinch.half.l1} first half on ${clinch.half.s1}` : clinch.half && clinch.half.w1 < clinch.half.l1 ? `, ${halfAt(clinch)}` : ""}.`; }
  else if (decider && clinch.ot) { ledeMap = clinch; kind = "decider";
    lede = P("ld", [`It went the distance, and the decider on ${clinch.map} needed overtime before ${WS} closed it ${clinch.scT}.`,
      `${WS} won it the hard way: the series went to a ${clinch.map} decider, and that went to overtime before they took it ${clinch.scT}.`]); }
  else if (decider) { ledeMap = clinch; kind = "decider";
    lede = P("ld", [`It went to a decider on ${clinch.map}, and ${WS} won it${clinch.scT ? ` ${clinch.scT}` : ""}${clinch.half ? ` ${halfAt(clinch)}` : ""}.`,
      `${clinch.map} settled it: ${WS} took the decider${clinch.scT ? ` ${clinch.scT}` : ""}${clinch.half ? ` ${halfAt(clinch)}` : ""}.`]); }
  else if (otWin) { ledeMap = otWin; kind = "ot";
    lede = P("ld", [`The swing map was ${otWin.map}: ${WS} won it ${otWin.scT} in overtime.`, `${otWin.map} went to overtime, and ${WS} came out of it ${otWin.scT} winners.`]); }
  else if (comeback) { ledeMap = comeback; kind = "comeback";
    lede = P("ld", [`${WS} turned it on ${comeback.map}, coming back from ${comeback.half.w1}-${comeback.half.l1} down at the half to win ${comeback.scT}.`,
      `The turning point was ${comeback.map}, where ${WS} trailed ${comeback.half.w1}-${comeback.half.l1} at the half and won the second ${comeback.half.w2}-${comeback.half.l2} on ${comeback.half.s2}.`]); }
  else if (sweep && minD != null && minD >= 5) { kind = "clean";
    lede = P("ld", [`${WS} never let ${LS} into it: no map finished closer than ${minD} rounds.`, `This was one-way traffic, with ${WS} winning every map by ${minD} rounds or more.`]); }
  else if (blow && blow.d >= 8) { ledeMap = blow; kind = "blow";
    lede = `${blow.map} set the tone: ${WS} won it ${blow.scT}${blow.half && blow.half.w1 >= 8 ? `, with a ${blow.half.w1}-${blow.half.l1} first half on ${blow.half.s1}` : ""}.`; }
  else { kind = sweep ? "sweep" : "plain";
    const maxD = close.length === won.length && close.length ? Math.max(...close) : null;
    lede = !sweep ? `${WS} dropped ${whyList(lost.map(o => o.map))} but won the other ${won.length === 2 ? "two" : won.length === 3 ? "three" : won.length}.`
      : maxD != null && maxD <= 4 ? P("ld", [`${WS} won ${won.length === 2 ? "both" : `all ${won.length}`} maps, none of them by more than ${maxD} rounds.`, `${WS} won every map, each by ${maxD} rounds or fewer.`])
      : `${WS} won ${won.length === 2 ? "both" : `all ${won.length}`} maps.`; }
  if (upset && pf >= 0.6) lede = `${LS} were clear favourites going in, and ${WS} beat them anyway. ${lede}`;
  // one pre-match storyline the result connects to
  const otMap = ledeMap && ledeMap.ot ? ledeMap : null;
  const tie = otMap && CW.otN >= 2 ? `Overtime was familiar ground for ${WS}: ${CW.otN} of their previous ${CW.maps} maps had gone that far.`
    : otMap && CL.otN >= 2 && CL.otL > CL.otW ? `For ${LS} it was another overtime lost: they had been ${CL.otW}-${CL.otL} in overtimes over their previous ${CL.maps} maps.`
    : CW.home && !CL.home && e ? `They did it at home, at a LAN in ${e.city || e.country}.`
    : CW.run && CW.run.sl === 0 && CW.run.sw >= 2 ? `It keeps them unbeaten at ${evS}: ${CW.run.sw + 1} series, ${CW.run.sw + 1} wins.`
    : CL.run && CL.run.sw === 0 && CL.run.sl >= 1 ? `${LS} are still without a series win at ${evS}.` : "";
  // map by map, skipping the map the lede already told
  const mapLine = o => {
    const H = o.half, s = `m${o.i}`;
    if (!o.scT) return `${o.wS} won ${o.map}.`;
    if (o.ot) return P(s, [`${o.map} went to overtime, and ${o.wS} took it ${o.scT}.`, `${o.wS} won ${o.map} ${o.scT} in overtime.`]);
    if (H && H.l1 - H.w1 >= 2) return `${o.wS} trailed ${H.w1}-${H.l1} at the half on ${o.map} and came back with a ${H.w2}-${H.l2} second half on ${H.s2} to win ${o.scT}.`;
    if (H && H.w1 >= 8) return P(s, [`${o.wS} took ${o.map} ${o.scT}, built on a ${H.w1}-${H.l1} first half on ${H.s1}.`, `A ${H.w1}-${H.l1} first half on ${H.s1} set up ${o.wS}'s ${o.scT} on ${o.map}.`]);
    if (H && Math.abs(H.w1 - H.l1) <= 2 && H.w2 - H.l2 >= 4) return `${o.map} was ${H.w1}-${H.l1} at the half before ${o.wS} pulled away on ${H.s2} to win ${o.scT}.`;
    if (o.d != null && o.d <= 2) return P(s, [`${o.map} was tight, and ${o.wS} edged it ${o.scT}.`, `${o.wS} squeezed out ${o.map} ${o.scT}.`]);
    return P(s, [`${o.wS} took ${o.map} ${o.scT}.`, `${o.map} went to ${o.wS}, ${o.scT}.`]);
  };
  const per = info.filter(o => o !== ledeMap).map(mapLine).join(" ");
  // the model's call against the result
  const pc = `${Math.round(pf * 100)}%`, sl = bo === 5 ? pred.score5 : bo === 3 ? pred.score : null;
  let modal = null;
  if (sl) { const k = Object.entries(sl).filter(([, v]) => v != null).sort((p, q) => q[1] - p[1])[0]; if (k) modal = k[0].slice(2).replace("_", "-"); }
  const real = `${m.w1}-${m.w2}`;   // team A first, like the scoreline keys
  const favSc = s => fav === a ? s : s.split("-").reverse().join("-");
  const missMap = won.filter(o => o.cW != null && o.cW < 0.45).sort((p, q) => p.cW - q.cW)[0];
  const top = (pred.factors || []).filter(f => Math.abs(f.pp) >= 0.05 && (pred.fx ? factFor(f.factor, pred.fx, a, b).kind === "data" : true))
    .sort((p, q) => Math.abs(q.pp) - Math.abs(p.pp))[0];
  const rested = top ? `${(LABELS[top.factor] || [top.factor])[0].toLowerCase()}${pred.fx ? ` (${factFor(top.factor, pred.fx, a, b).text})` : ""}` : "";
  let check;
  if (!upset) check = modal && modal === real
    ? `The model had ${FS} at ${pc} and called it right, down to the ${favSc(real)} it saw as the likeliest score.`
    : `The model had ${FS} at ${pc} and called it right${pf < 0.58 ? ", though it saw the matchup as close" : modal ? `, though it expected ${favSc(modal)} rather than ${favSc(real)}` : ""}.`;
  else {
    const mm = missMap ? `${WS} won ${missMap.map}, where it gave them only ${Math.round(missMap.cW * 100)}%` : "";
    check = `${pf >= 0.6 ? `The model had ${FS} at ${pc}, so this goes down as an upset.` : `The model leaned ${FS} at ${pc}, and the lean did not hold.`}${rested ? ` Its call rested mainly on ${rested}${mm ? `, and ${mm}` : ""}.` : mm ? ` ${mm}.` : ""}`;
  }
  let veto = "";
  if (bo > 1 && exp.length) {
    const off = info.filter(o => !o.inVeto).map(o => o.map);
    veto = !off.length ? P("vt", [`Every map played was one the simulated veto expected.`, `The maps went as the simulated veto expected.`])
      : off.length === info.length ? `None of the maps played were on the simulated veto, which expected ${whyList(exp)}.`
      : `${whyList(off)} ${off.length > 1 ? "were" : "was"} not on the simulated veto, which expected ${whyList(exp)}.`;
  }
  // what's next for both teams at the event, when the event's own matches say
  const next = t => ((e && e.matches) || []).filter(x => (x.t1 === t || x.t2 === t) && rwAfter(x, m)).sort((p, q) => rwAt(p) - rwAt(q))[0];
  const nextLine = t => {
    const TS = shortName(t), x = next(t);
    if (x) {
      const opp = x.t1 === t ? x.t2 : x.t1, stg = rwStage(x.stage);
      if (!opp) return "";
      if (x.finished && x.w1 !== x.w2) return `${TS} went on to ${winnerOf(x) === t ? "beat" : "lose to"} ${shortName(opp)} ${rwScore(x, t)}${stg ? ` in the ${stg}` : ""}.`;
      return x.finished ? "" : `${TS} play ${shortName(opp)} next${stg ? ` in the ${stg}` : ""}${x.day ? ` on ${fmtDay(x.day)}` : ""}.`;
    }
    if (!e || e.status !== "finished") return "";
    const pl = e.placements && e.placements[t];
    if (e.champion === t) return `The win made ${TS} champions of ${evS}.`;
    return pl && pl.label ? `That was ${TS}'s last series at ${evS}; they finished ${pl.label}.` : "";
  };
  const plW = e && e.placements && e.placements[W], plL = e && e.placements && e.placements[L];
  const both = e && e.status === "finished" && !next(W) && !next(L) && e.champion !== W && plW && plL && plW.label && plL.label;
  const what = both ? `It was the last series at ${evS} for both: ${WS} finished ${plW.label}, ${LS} ${plL.label}.`
    : [nextLine(W), nextLine(L)].filter(Boolean).join(" ");
  // the headline: a take, not the score
  const hm = ledeMap ? ledeMap.map : "";
  const tail = kind === "decider" ? ` in a ${hm} decider` : kind === "ot" ? ` through overtime on ${hm}` : kind === "comeback" ? ` with a comeback on ${hm}` : "";
  const head = upset && pf >= 0.6 ? P("hd", [`${WS} upset ${LS}${tail}`, `${WS} knock off favourites ${LS}${tail}`])
    : kind === "bo1" ? (clinch.ot ? `${WS} edge ${LS} in overtime on ${hm}` : `${WS} beat ${LS} on ${hm}`)
    : kind === "decider" ? P("hd", [`${WS} take the ${hm} decider against ${LS}`, `${hm} decider goes ${WS}'s way`])
    : kind === "ot" ? `${WS} edge ${LS} through overtime on ${hm}`
    : kind === "comeback" ? `${WS} turn ${hm} around to beat ${LS}`
    : kind === "clean" ? P("hd", [`${WS} sweep ${LS} without a close map`, `${WS} make short work of ${LS}`])
    : sweep ? P("hd", [`${WS} sweep ${LS}`, `${WS} beat ${LS} in straight maps`])
    : P("hd", [`${WS} get past ${LS}`, `${WS} come through against ${LS}`]);
  const paras = [[lede, tie].filter(Boolean).join(" "), per, [check, veto].filter(Boolean).join(" "), what].filter(Boolean);
  return { head: rwTidy(head), paras: paras.map(rwTidy) };
}
/* The pre-match read from the page's data: {head, summary, keys: [{title, detail}], path}. The
   storylines the AI prompt leads with (home crowd, roster, overtime habit, event run, streaks,
   form against the rating, rest, the last meeting), strongest first, then the map that decides it. */
function readRule(pred, a, b, m, bo) {
  m = m || { id: `${a}|${b}`, day: DATA.as_of };
  const id = m.id, P = (s, xs) => rwPick(id, s, xs), e = m.ev ? EV_BY[m.ev] : null, evS = e ? shortEv(e.name) : "";
  const F = pFor(pred, bo), fav = F.p >= 0.5 ? a : b, dog = fav === a ? b : a, pf = Math.max(F.p, 1 - F.p);
  const FS = shortName(fav), DS = shortName(dog), x = pred.fx, ia = t => t === a;
  const C = { [a]: rwTeam(a, m, e), [b]: rwTeam(b, m, e) };
  // the call's own inputs (factFor): 30-day record and expected wins, last five, strong maps, stand-ins
  const f30 = t => x ? (ia(t) ? [x[1], x[2], x[3] / 10] : [x[4], x[5], x[6] / 10]) : null;
  const l5 = t => x ? (ia(t) ? [x[7], x[8]] : [x[9], x[10]]) : null;
  const deep = t => x ? (ia(t) ? x[13] : x[14]) : null;
  const ros = t => x ? (ia(t) ? Math.floor(x[16] / 4) : x[16] % 4) : 0;
  const hw = x ? [x[11], x[12]] : [0, 0];
  const V = vetoFor(pred, bo), vm = (V && V.maps) || [], vp = (V && V.map_p) || [];
  const chance = (t, i) => vp[i] == null ? null : ia(t) ? vp[i] : 1 - vp[i];
  const steps = (V && V.veto) || [];
  const pickOf = t => steps.find(s => s.verb === "picks" && s.side === (ia(t) ? "A" : "B"));
  const dec = bo > 1 ? steps.find(s => s.verb === "decider" && vm.includes(s.map)) : null;
  // storylines: k orders them like notes_summarize.KIND_ORDER; weak/lever feed the underdog's path
  const lines = [];
  for (const t of [a, b]) {
    const c = C[t], S = c.S, o = C[t === a ? b : a], rs = m.rs && m.rs[ia(t) ? "a" : "b"], r = ros(t);
    const where = e ? e.city || e.country : "";
    if (c.home && !o.home) lines.push({ k: 0, t, strong: 1, head: `${S} on home soil in ${where}`,
      open: P(`h${t}`, [`${S} are at home for this one: the LAN is in ${e.city ? `${e.city}, ` : ""}${e.country}, where they are based.`, `${S} play this one at home, at a LAN in ${where}.`]),
      title: `${S} at home`, detail: `${S} are based in ${e.country}, and this LAN is ${e.city ? `in ${e.city}` : "there"}.`, lever: `use the home crowd in ${where}` });
    if (r) lines.push({ k: 1, t, strong: 1, head: r === 2 ? `${S} without their in-game leader` : P(`si${t}`, [`${S} turn to a stand-in`, `A stand-in in the ${S} lineup`, `${S} patch up the lineup with a stand-in`]),
      open: `${S} ${r === 1 ? "are playing with a stand-in" : r === 2 ? "are missing their in-game leader" : "have a stand-in in their in-game leader's place"}.`,
      title: r === 2 ? `${S} without their IGL` : `A stand-in for ${S}`, detail: `The lineup listed for ${S} has ${r === 1 ? "a stand-in in it" : r === 2 ? "no in-game leader from the regular five" : "a stand-in calling in place of the in-game leader"}.`,
      weak: `${S} are ${r === 1 ? "playing with a stand-in" : "without their usual in-game leader"}`, gap: `punish a ${S} lineup ${r === 1 ? "with a stand-in" : "without its in-game leader"}` });
    else if (rs && rs.t && rs.t[0] <= 3 && !(rs.n && (rs.n[0] > 3 || rs.n[1]))) lines.push({ k: 1, t, strong: 1, head: P(`nf${t}`, [`${S}'s new five meets ${o.S}`, `An untested ${S} five faces ${o.S}`]),
      open: `${S}'s current five has played ${rs.t[0] ? `only ${rs.t[0]} series` : "no series"} together.`,
      title: `${S}'s new five`, detail: `${rs.t[0] ? `This lineup has ${rs.t[0]} series together` : "This lineup has not played a series together yet"}${rs.c ? `; the last change was on ${fmtDate(rs.c)}` : ""}.`,
      weak: `${S}'s new five is still unproven`, gap: `test a ${S} five that has barely played together` });
    else if (rs && rs.c && rs.d != null && rs.d <= 30) lines.push({ k: 1, t, strong: 1, head: P(`lc${t}`, [`${S} after a lineup change`, `${S} still settling a new lineup`, `A changed ${S} take on ${o.S}`]),
      open: `${S} changed their lineup ${rs.d} days before this match.`, title: `${S} changed the lineup`,
      detail: `Their latest change came on ${fmtDate(rs.c)}, ${rs.d} days out.`, weak: `${S} are only ${rs.d} days into a new lineup`, gap: `catch ${S} early in a new lineup` });
    if (c.otN >= 2 && c.otW !== c.otL && (c.otL > c.otW || c.otN >= 3)) { const bad = c.otL > c.otW;
      lines.push({ k: 2, t, strong: 1, head: bad ? P(`ot${t}`, [`${S}'s overtime problem`, `Overtime keeps biting ${S}`, `${S} keep losing the long maps`]) : P(`ot${t}`, [`${S} keep winning overtimes`, `${S} thrive when maps go long`]),
        open: `${S} have gone to overtime on ${c.otN} of their last ${c.maps} maps and are ${c.otW}-${c.otL} in those.`,
        title: bad ? `${S}'s overtime problem` : `${S} close out overtimes`, detail: `${c.otN} of their last ${c.maps} maps went to overtime; they won ${c.otW} and lost ${c.otL}.`,
        ...(bad && o.otN >= 2 && o.otL > o.otW ? {} : bad ? { weak: `${S} are ${c.otW}-${c.otL} in recent overtimes`, gap: `drag maps to overtime, where ${S} are ${c.otW}-${c.otL} lately` } : { lever: `push maps into overtime, where they are ${c.otW}-${c.otL} lately` }) }); }
    const R = c.run;
    if (R && e && R.sw + R.sl >= 2) { const opp = R.last.t1 === t ? R.last.t2 : R.last.t1, clean = R.sl === 0 && R.sw >= 2, none = R.sw === 0 && R.sl >= 2;
      lines.push({ k: 3, t, strong: R.n >= 2, head: clean ? `${S} arrive unbeaten at ${evS}` : none ? `${S} still winless at ${evS}` : `${S}'s run at ${evS}`,
        open: `${S} are ${R.sw}-${R.sl} in series at ${evS}${R.n >= 2 ? `, with ${R.n} ${R.won ? "wins" : "losses"} in a row` : ""}.`,
        title: clean ? `${S} unbeaten here` : none ? `${S} still looking for a win` : `${S} at ${evS}`,
        detail: `${R.sw}-${R.sl} in series and ${R.mw}-${R.ml} in maps at this event so far${opp ? `; last time out they ${R.won ? "beat" : "lost to"} ${shortName(opp)} ${rwScore(R.last, t)}` : ""}.`,
        ...(clean ? { lever: `carry their unbeaten run at ${evS} into it` } : none ? { weak: `${S} have not won a series at ${evS}` } : {}) }); }
    const K = c.streak;
    if (K && K.n >= 3 && !(R && R.n >= K.n)) lines.push({ k: 4, t, strong: 0, head: K.won ? `${S} ride a ${K.n}-series winning run` : `${S} need to end a ${K.n}-series slide`,
      open: `${S} have ${K.won ? "won" : "lost"} their last ${K.n} series.`, title: K.won ? `${S}'s ${K.n}-series run` : `${S}'s ${K.n}-series slide`,
      detail: `${/^\d+-\d+$/.test(K.last.score || "") && K.last.opp ? `The latest was a ${K.last.score} ${K.won ? "win over" : "loss to"} ${shortName(K.last.opp)}${K.last.event ? ` at ${shortEv(K.last.event)}` : ""}.` : `${K.n} ${K.won ? "wins" : "losses"} in a row in S/A series.`}`,
      ...(K.won ? { lever: `keep a ${K.n}-series winning run going` } : { weak: `${S} have lost ${K.n} series in a row` }) });
    const f = f30(t);
    if (f && f[0] + f[1] >= 4 && Math.abs(f[0] - f[2]) >= 1.5) { const up = f[0] > f[2];
      lines.push({ k: 5, t, strong: 0, head: up ? `${S} winning more than their rating says` : `${S} below their usual level`,
        open: `${S} are ${f[0]}-${f[1]} over the last 30 days, ${up ? "well above" : "well short of"} the ${f[2].toFixed(1)} wins their Elo pointed to.`,
        title: up ? `${S} outperforming` : `${S} underperforming`, detail: `${f[0]}-${f[1]} in the last 30 days, against about ${f[2].toFixed(1)} wins expected from their Elo.`,
        ...(up ? { lever: `keep up a month in which they have won ${f[0]} of ${f[0] + f[1]}` } : { weak: `${S} have won only ${f[0]} of ${f[0] + f[1]} in the last 30 days` }) }); }
    if (c.rest != null && c.rest >= 21) lines.push({ k: 6, t, strong: 0, head: `${S} back after ${c.rest} days away`,
      open: `${S} have not played an S/A series in ${c.rest} days.`, title: `${S} back from a break`,
      detail: `Their last S/A series was on ${fmtDate(c.lastDay)}, ${c.rest} days before this one.`, weak: `${S} have not played an S/A series in ${c.rest} days`, gap: `get at ${S} early, after ${c.rest} days without an S/A series` });
  }
  // the last meeting (this season's tournament pages) and the past year's record (the call's input)
  const met = (typeof anMeetings === "function" ? anMeetings(a, b) : []).filter(y => y.w1 !== y.w2 && rwBefore(y, m)).sort((p, q) => rwAt(q) - rwAt(p));
  const yr = hw[0] + hw[1] >= 2 ? (hw[0] === hw[1] ? `the past year's meetings are level at ${hw[0]}-${hw[1]}` : `${shortName(hw[0] > hw[1] ? a : b)} lead ${Math.max(...hw)}-${Math.min(...hw)} over the past year`) : "";
  if (met.length) { const L0 = met[0], lw = winnerOf(L0), ll = lw === a ? b : a, ev0 = EV_BY[L0.ev];
    lines.push({ k: 7, t: lw, strong: 0, head: `${shortName(ll)} look to reverse the last meeting`,
      open: `${shortName(lw)} won the last meeting ${rwScore(L0, lw)}${ev0 ? ` at ${shortEv(ev0.name)}` : ""}.`, title: `${shortName(lw)} won the last meeting`,
      detail: `${rwScore(L0, lw)}${ev0 ? ` at ${shortEv(ev0.name)}` : ""}${L0.day ? ` on ${fmtDate(L0.day)}` : ""}${yr ? `; ${yr}` : ""}.` }); }
  else if (yr) lines.push({ k: 7, t: null, strong: 0, head: "", open: `${whyCap(yr)}.`, title: hw[0] === hw[1] ? "Level in past meetings" : `${shortName(hw[0] > hw[1] ? a : b)} have had the better of it`, detail: `${whyCap(yr)}.` });
  lines.sort((p, q) => q.strong - p.strong || p.k - q.k);
  // the map that decides it: the simulated veto's decider, else its most even map
  let mapKey = null, M = "";
  if (vm.length) {
    const i = dec ? vm.indexOf(dec.map) : vm.map((mp, j) => [j, Math.abs((vp[j] ?? 0.5) - 0.5)]).sort((p, q) => p[1] - q[1])[0][0];
    M = vm[i];
    const rf = rwRec(pred, fav, M), rd = rwRec(pred, dog, M), parts = [];
    if (rf) parts.push(`${FS} have won ${rf[0]} of ${rf[1]}`);
    if (rd) parts.push(rf ? `${DS} ${rd[0]} of ${rd[1]}` : `${DS} have won ${rd[0]} of ${rd[1]}`);
    const recs = parts.length ? `${parts.join(" and ")} there over the last 90 days` : "";
    mapKey = bo === 1 ? { title: `All on ${M}`, detail: `One map decides it, and the simulated veto lands on ${M}${recs ? `: ${recs}` : ""}.` }
      : dec ? { title: `${M} as the decider`, detail: `${M} is the decider on the simulated veto${recs ? `; ${recs}` : ""}.` }
      : { title: `${M} is the closest map`, detail: `Of the maps the simulated veto expects, ${M} is the most even${recs ? `; ${recs}` : ""}.` };
  }
  // why the favourite is favoured, in what the data shows they do better
  const why = [], ff = f30(fav), fd = f30(dog), lf = l5(fav), ld = l5(dog), df = deep(fav), dd = deep(dog);
  const rate = v => v && v[0] + v[1] ? v[0] / (v[0] + v[1]) : 0;
  if (ff && fd && ff[0] + ff[1] >= 3 && fd[0] + fd[1] >= 2 && rate(ff) >= 0.55 && rate(ff) >= rate(fd) + 0.15) why.push(`they are ${ff[0]}-${ff[1]} over the last 30 days${fd && fd[0] + fd[1] ? ` to ${DS}'s ${fd[0]}-${fd[1]}` : ""}`);
  else if (lf && ld && lf[0] + lf[1] >= 3 && lf[0] - ld[0] >= 2) why.push(`they have won ${lf[0] === lf[0] + lf[1] ? "all" : lf[0]} of their last ${lf[0] + lf[1]} series, ${DS} ${ld[0]} of ${ld[0] + ld[1]}`);
  if (df != null && dd != null && df - dd >= 2) why.push(`their map pool is deeper, ${df} strong maps to ${dd}`);
  if (vm.length >= 2 && vm.every((_, i) => (chance(fav, i) ?? 0) > 0.55)) why.push(`they are the stronger side on every map the simulated veto expects`);
  if (hw[0] + hw[1] >= 2) { const w = ia(fav) ? hw[0] : hw[1], l = ia(fav) ? hw[1] : hw[0]; if (w > l) why.push(`they lead ${w}-${l} in meetings over the past year`); }
  if (!why.length && x && (ia(fav) ? x[0] : -x[0]) >= 50) why.push(`they come in rated ${Math.abs(x[0])} Elo points higher`);
  const fw = pf < 0.55 ? "the narrowest of favourites" : pf < 0.62 ? "slight favourites" : pf < 0.72 ? "favourites" : pf < 0.82 ? "clear favourites" : "heavy favourites";
  const r2 = why.slice(0, 2);
  const s2 = r2.length ? P("why", [`The model makes ${FS} ${fw} because ${r2[0]}${r2[1] ? `, and ${r2[1]}` : ""}.`, `The model has ${FS} as ${fw}: ${r2[0]}${r2[1] ? `, and ${r2[1]}` : ""}.`])
    : `The model makes ${FS} ${fw}.`;
  // what could flip it
  const dogMaps = vm.map((mp, i) => ({ mp, c: chance(dog, i) })).filter(o => o.c != null).sort((p, q) => q.c - p.c);
  const best = dogMaps[0] || null, pk = pickOf(dog);
  const own = best && pk && pk.map === best.mp && bo > 1 ? ", their own pick" : "";
  const br = best && rwRec(pred, dog, best.mp);
  const brT = br && br[1] >= 3 && br[0] / br[1] >= 0.4 ? `, where they have won ${br[0]} of ${br[1]} over the last 90 days` : "";
  const top = lines[0];
  const favWeak = lines.find(l => l.t === fav && l.weak && l !== top), dogUp = lines.find(l => l.t === dog && l.lever);
  const vol = (pred.warn || []).some(w => /VOLATIL/i.test(w));
  const flips = [best && `${DS}'s best chance is ${best.mp}${own}${brT}`, favWeak && favWeak.weak, vol && `results lately have strayed from what the ratings expect`].filter(Boolean).slice(0, 2);
  const flipT = flips.join(", and ");
  const s3 = flips.length ? `${P("fl", ["", "What could swing it: "])}${/^results/.test(flipT) ? whyCap(flipT) : flipT}.`
    : `A ${DS} win would be ${pf < 0.58 ? "no surprise at all" : pf < 0.72 ? "a mild surprise, not a shock" : "a real upset"}.`;
  // the opener: the strongest storyline, else the shape of the matchup
  const stg = m.stage ? rwStage(m.stage) : "";
  const base = pf < 0.55 ? P("op", [`There is very little between ${shortName(a)} and ${shortName(b)}.`, `${shortName(a)} and ${shortName(b)} are as close to even as it gets.`])
    : pf < 0.65 ? P("op", [`${FS} have the edge over ${DS}, but not by much.`, `${FS} are a step ahead of ${DS}, no more.`])
    : pf < 0.8 ? P("op", [`${FS} come in as the stronger side.`, `${FS} are the side to beat here.`])
    : P("op", [`${FS} should be too strong for ${DS}.`, `${FS} are a level above ${DS}.`]);
  const s1 = top ? top.open : stg && /^[A-Z]/.test(base) && !/^There/.test(base) ? `In this ${stg}, ${base}` : base;
  const head = top && top.head ? top.head
    : pf >= 0.72 ? P("hd", [`${FS} should have too much for ${DS}`, `${FS} the clear side against ${DS}`])
    : pf >= 0.58 ? P("hd", [`${FS} ahead, but ${DS} are within reach`, `${FS} edge it, ${DS} in range`])
    : M ? `${M} could settle ${FS} against ${DS}` : `Little to choose between ${FS} and ${DS}`;
  // what decides it: the other storylines, the deciding map; at most two a team, four in all
  const keys = [], per = {}, told = l => l === top || (l === favWeak && flips.includes(l.weak));
  for (const l of [...lines.filter(l => !told(l) && l.strong), ...(mapKey ? [mapKey] : []), ...lines.filter(l => !told(l) && !l.strong)]) {
    if (keys.length >= 4) break;
    if (l.t && (per[l.t] = (per[l.t] || 0) + 1) > 2) continue;
    keys.push({ title: l.title, detail: l.detail });
  }
  // how the underdog wins it: a map, and a storyline that helps them or hurts the favourite
  const mapPart = !best ? "" : bo === 1 ? `win ${best.mp}${brT}` : `take ${best.mp}${own}${brT}${dec && dec.map !== best.mp ? `, then win the decider on ${dec.map}` : ""}`;
  const lever = (dogUp && dogUp.lever) || (favWeak && favWeak.gap) || "";
  // a bare "win the map" says nothing: a best-of-one path needs the map's record or a storyline
  const pathTxt = bo === 1 && !brT && !lever ? "" : [mapPart, lever].filter(Boolean).join(", and ");
  return { head: rwTidy(head), summary: rwTidy([s1, s2, s3].join(" ")), keys: keys.map(k => ({ title: rwTidy(k.title), detail: rwTidy(k.detail) })),
    path: pathTxt ? rwTidy(`${whyCap(pathTxt)}.`) : "" };
}
function recapPart(m, pred, a, b) {
  if (!m || !m.finished || !m.maps || !m.maps.length || m.w1 === m.w2 || !pred) return "";
  const ai = NOTES && NOTES.recap && NOTES.recap[m.id];
  const W = shortName(m.w1 > m.w2 ? a : b), sc = m.w1 > m.w2 ? `${m.w1}-${m.w2}` : `${m.w2}-${m.w1}`;
  const r = ai ? null : recapRule(m, pred, a, b);
  const body = ai
    ? `<p class="fx-why-h">${esc(ai.headline)}</p><p class="fx-why">${esc(ai.summary)}</p>`
    : r ? `<p class="fx-why-h">${esc(r.head)}</p>${r.paras.map(p => `<p class="fx-why">${esc(p)}</p>`).join("")}`
    : `<p class="fx-why">${esc(`${W} won ${sc}.`)}</p>`;
  return `<div class="fx-part"><h3 class="fx-h3">Recap <span>${esc(W)} win ${sc}</span></h3>${body}
    ${ai ? "" : `<p class="fx-src">From the match data and the model's pre-match call. Player statistics for the match are not in our data.</p>`}</div>`;
}
function whyPart(pred, a, b, mid, bo = 3, sheet = null, played = false) {
  if (!pred) return "";
  const m = whyModel(pred, a, b, bo);
  const ai = mid && NOTES && NOTES.sum && NOTES.sum[mid];
  // the AI read of this format (written with that format's numbers; a read without `bo` is a BO3 one)
  // while the call has not moved more than WHY_DRIFT since it was written
  const fresh = ai && (ai.bo || 3) === bo && ai.favourite === m.fav && Math.abs(ai.win_prob_a - pFor(pred, bo).p) <= WHY_DRIFT;
  const cap = s => s.charAt(0).toUpperCase() + s.slice(1);
  // the AI read: headline, the read, what decides it, and the underdog's way through
  const keys = fresh && (ai.keys || []).length ? `<ul class="fx-keys">${ai.keys.map(k => `<li><b>${esc(k.title)}</b> ${esc(k.detail)}</li>`).join("")}</ul>` : "";
  const path = fresh && ai.underdog_path ? `<p class="fx-why fx-path"><b>How ${esc(shortName(ai.underdog || (m.fav === a ? b : a)))} win${played ? "" : "s"} it:</b> ${esc(ai.underdog_path)}</p>` : "";
  let body;
  if (fresh) body = `<p class="fx-why-h">${esc(ai.headline)}</p><p class="fx-why">${esc(ai.summary)}</p>${keys}${path}`;
  else {
    // no AI read: the rule-written one (readRule), same markup, then the cautions and where it comes from
    const R = readRule(pred, a, b, mid && MATCH[mid], bo), caution = whyFacts(pred, a, b, mid && MATCH[mid]).caution;
    body = `<p class="fx-why-h">${esc(R.head)}</p><p class="fx-why">${esc(R.summary)}</p>`
      + (R.keys.length ? `<ul class="fx-keys">${R.keys.map(k => `<li><b>${esc(k.title)}</b> ${esc(k.detail)}</li>`).join("")}</ul>` : "")
      + (R.path ? `<p class="fx-why fx-path"><b>How ${esc(shortName(m.dog))} win${played ? "" : "s"} it:</b> ${esc(R.path)}</p>` : "")
      + (caution.length ? `<p class="fx-why"><b>Worth knowing:</b> ${esc(caution.join(" · "))}</p>` : "")
      + `<p class="fx-src">From the match data and the model's numbers before the match.</p>`;
  }
  return `<div class="fx-part"><h3 class="fx-h3">${played ? "The model's read before the match" : "Why the model picks"} <span>${esc(shortName(m.fav))}</span></h3>${body}</div>`;
}
// the story panel: recap (finished matches) + the model's read, one card, divided by hairlines
function storyPanel(w, a, b, sheet, at) {
  if (!w) return "";
  const played = !!(w.m && w.m.finished) && !w.pre;   // w.pre: the read exactly as before the match
  const parts = (played ? recapPart(w.m, w.pred, a, b) : "") + whyPart(w.pred, a, b, w.mid, w.bo, sheet, played);
  return `<section class="ho-p fx-story">${fxHead(played ? "Match story" : "The Read", played ? "What happened, and what the model expected" : "Why the model leans the way it does", HI.spark)}
    ${parts}${w.rt && !played ? rtPart(w.pred, a, b, w.bo) : ""}<p class="fx-src fx-foot">${at ? `${at} · ` : ""}Everything beyond the model's counted factors is context only and not part of the win chance.</p></section>`;
}
/* Notes are generated on request: a panel renders as a slot (skeleton), the observer below
   asks api/notes_api.py once per canonical URL, and the answer is kept for this visit.
   Contract and caching: docs/site/notes-contracts.md section 4. */
const NX_DONE = new Map();     // url -> {status, body} once answered
const NX_WHY = new Map();      // url -> {pred, mid, bo}: what the "why" card above the facts needs
const NX_WAIT = new Map();     // url -> in-flight promise
function nxApi() {
  // ?notesapi=http://127.0.0.1:8787/api/notes_api points a local build at `python api/notes_api.py --serve`
  let o = null;
  try { o = new URLSearchParams(location.search).get("notesapi"); } catch (e) { o = null; }
  return o && /^http:\/\/(127\.0\.0\.1|localhost)(:\d+)?\//.test(o) ? o : (NOTES && NOTES.api) || "/api/notes_api";
}
function nxUrl(p) {
  const q = [["v", NOTES.v], ...["team", "a", "b", "asof", "day", "event", "limit"].filter(k => p[k]).map(k => [k, p[k]])];
  return `${nxApi()}?${q.map(([k, v]) => `${k}=${encodeURIComponent(v)}`).join("&")}`;
}
function nxGet(url) {
  if (NX_DONE.has(url)) return Promise.resolve(NX_DONE.get(url));
  if (!NX_WAIT.has(url)) {
    NX_WAIT.set(url, fetch(url, { headers: { Accept: "application/json" } })
      .then(async r => ({ status: r.status, body: await r.json().catch(() => null) }))
      .catch(() => ({ status: 0, body: null }))
      .then(r => { NX_WAIT.delete(url); if (r.status && r.status < 500 && r.body) NX_DONE.set(url, r); return r; }));
  }
  return NX_WAIT.get(url);
}
const nxTitle = kind => kind === "team" ? "Team facts" : "The facts";
const nxHid = kind => kind === "team" ? "nxTT" : "nxMT";
function nxSlotHtml(kind, url, a, b) {
  return `<div class="nx-slot" data-nx-url="${esc(url)}" data-nx-kind="${kind}" data-a="${esc(a)}" data-b="${esc(b || "")}">${notesSkeleton(nxTitle(kind))}</div>`;
}
// one panel: kind "match" (two teams) or "team"; p = the request parameters
function nxSlot(kind, p, a, b, why = null) {
  if (typeof NOTES === "undefined") return notesSkeleton(nxTitle(kind));
  if (!NOTES || !NOTES.v) return fxMsg(nxTitle(kind), "No facts available in this build.");
  const url = nxUrl(p), got = NX_DONE.get(url);
  if (why) NX_WHY.set(url, why);
  return got ? nxRender(kind, got, a, b, url) : nxSlotHtml(kind, url, a, b);
}
function nxRender(kind, r, a, b, url) {
  const body = r.body, w = kind === "match" && NX_WHY.get(url);
  const whyOnly = w ? storyPanel(w, a, b, null, "") : "";
  if (!body || !r.status || r.status >= 500)
    return whyOnly + fxMsg(nxTitle(kind), `Facts unavailable right now. <button type="button" class="btn" data-nx-retry="${esc(url)}" data-nx-kind="${kind}" data-a="${esc(a)}" data-b="${esc(b || "")}">Retry</button>`);
  if (!body.ok && body.error && body.error.code === "STALE_VERSION")
    return fxMsg(nxTitle(kind), `This page is older than the latest data. <button type="button" class="btn" data-nx-reload="1">Reload</button>`);
  const ns = body.ok ? body.notes || [] : [];
  if (kind === "team") return teamPanel(ns, a, body);
  return notesPanel(ns, a, b, `n${url}`, body, w);
}
// fill every slot the page has just rendered (any view, any tab switch)
function nxHydrate(root = document) {
  root.querySelectorAll(".nx-slot:not([data-nx-busy])").forEach(slot => {
    slot.dataset.nxBusy = "1";
    const url = slot.dataset.nxUrl;
    nxGet(url).then(r => {
      if (slot.isConnected) slot.outerHTML = nxRender(slot.dataset.nxKind, r, slot.dataset.a, slot.dataset.b, url);
    });
  });
}
new MutationObserver(() => nxHydrate()).observe(document.getElementById("view") || document.body, { childList: true, subtree: true });
document.addEventListener("click", e => {
  if (e.target.closest("[data-nx-reload]")) { location.reload(); return; }
  const b = e.target.closest("[data-nx-retry]");
  if (!b) return;
  const sec = b.closest(".fx-box");
  NX_DONE.delete(b.dataset.nxRetry);
  if (sec) sec.outerHTML = nxSlotHtml(b.dataset.nxKind, b.dataset.nxRetry, b.dataset.a, b.dataset.b);
});
// The Notes tab: the model's read (and, after a match, the recap), drawn straight from the page's
// own data. The on-request facts panel is gone, so nothing here waits on the notes API or retries.
function matchNotes(m, e, pred, bo = 3, pre = false, rt = false) {
  return pred ? storyPanel({ pred, mid: m.id, bo, m, pre, rt: rt && !m.finished }, m.t1, m.t2, null, "") : "";
}
// An upcoming match's round tendencies (match pages only: Home's first paint fetches nothing): the expected
// rounds on the likely maps and each team's flagged leans, as of today, so never on a finished match
function rtPart(pred, a, b, bo) {
  if (!DATA.rtix) return "";
  const A = rtOf(a), B = rtOf(b), h3 = `<h3 class="fx-h3">Round tendencies <span>against the map odds</span></h3>`;
  if (A === undefined || B === undefined) return `<div class="fx-part">${h3}${linesSk("Loading round tendencies…", 2)}</div>`;
  const line = rtLine(pred, a, b, bo, A, B), ss = [...((A && A.s) || []), ...((B && B.s) || [])];
  if (!line && !ss.length) return "";
  return `<div class="fx-part">${h3}${line ? `<p class="fx-why">${esc(line)}</p>` : ""}${ss.length ? `<ul class="fx-keys fx-rt">${ss.map(s => `<li>${esc(s)}</li>`).join("")}</ul>` : ""}
    <p class="fx-src">S/A maps in the data, last 12 months; expected is what each map's odds alone give. Small effects, not part of the win chance. Gaps in markets, do your own research.</p></div>`;
}
// a finished series' recap as its own panel: it takes the simulated veto's place in Overview
function recapPanel(m, pred) {
  const r = recapPart(m, pred, m.t1, m.t2);
  const W = shortName(m.w1 > m.w2 ? m.t1 : m.t2), sc = `${Math.max(m.w1, m.w2)}-${Math.min(m.w1, m.w2)}`;
  return r ? `<section class="ho-p fx-story ho-recap">${fxHead("Recap", `${esc(W)} win ${sc} · what happened, and what the model expected`, HI.spark)}${r}</section>` : "";
}
// a finished series: its own maps fill the top panel instead of the tournament's other matches
// one tile a map: its art under a dark wash, the map name, both logos with the score (the winner lit in its
// team colour, the loser dimmed) and a strip in the winner's colour; the halves stay in the Results tab
function hoMapsPlayed(m) {
  const [c1, c2] = pairColors(m.t1, m.t2), W = m.w1 > m.w2 ? m.t1 : m.t2;
  const tile = (x, i) => {
    const one = x.w === 1, wc = one ? c1 : c2, has = x.s1 != null;
    const num = (v, won) => `<b class="${won ? "w" : "l"}">${has ? v : won ? "W" : "L"}</b>`;
    return `<div class="mpt" style="${mapBg(x.map)};--wc:${wc}" role="img" aria-label="${esc(`Map ${i + 1}, ${x.map}: ${m.t1} ${has ? x.s1 : one ? "won" : "lost"}, ${m.t2} ${has ? x.s2 : one ? "lost" : "won"}${x.ot ? ", overtime" : ""}`)}">
      <span class="mpt-i">Map ${i + 1}${x.ot ? `<i>OT</i>` : ""}</span>
      <span class="mpt-n cond">${esc(x.map)}</span>
      <span class="mpt-s">${logo(m.t1, "sm")}${num(x.s1, one)}<em>:</em>${num(x.s2, !one)}${logo(m.t2, "sm")}</span>
    </div>`;
  };
  return `<section class="ho-cu ho-p ho-mp" aria-labelledby="hoCuT">
    <header class="ho-h">${HI.veto}<div><h2 id="hoCuT">Maps played</h2></div><span class="ho-mps">${esc(shortName(W))} <b>${Math.max(m.w1, m.w2)}–${Math.min(m.w1, m.w2)}</b></span></header>
    <div class="mpl" style="--n:${m.maps.length}">${m.maps.map(tile).join("")}</div></section>`;
}
function pairNotes(a, b, e, pred, bo = 3) {
  return pred ? storyPanel({ pred, mid: null, bo }, a, b, null, "") : "";
}
function teamNotes(name) { return ""; }
const nxDays = n => n == null ? "" : n <= 0 ? "same day" : n === 1 ? "1 day" : `${n} days`;
const nxRow = (k, v, sub = "") => `<div class="fx-r"><dt>${k}</dt><dd>${v}${sub ? `<span class="fx-s">${sub}</span>` : ""}</dd></div>`;
// one team's fact sheet (notes.team_sheet): always filled
function nxRows(sh, restSub = "before this match") {
  const L = sh.last, f = sh.form, r = sh.roster, rows = [];
  rows.push(nxRow("Last match", L
    ? `<span class="wl ${L.won ? "W" : "L"}">${L.won ? "W" : "L"}</span> ${esc(L.score || "")} vs ${esc(L.opp)}`
    : "No series in the data", L ? `${esc(L.event)}${L.stage ? ` (${esc(L.stage)})` : ""} · ${esc(fmtDate(L.date))}` : ""));
  if (L) rows.push(nxRow("Rest", nxDays(L.days), restSub));
  rows.push(nxRow("Schedule", `${sh.load.d14} in 14 days`, `${sh.load.d30} in the last 30`));
  if (f) rows.push(nxRow("Form", `${f.streak.result === "W" ? "Won" : "Lost"} ${f.streak.n} straight`,
    `<span class="fx-l10" aria-label="Last ${f.last10.length}, newest first: ${f.w10} won, ${f.l10} lost">${[...f.last10].map(x => `<i class="wl ${x}">${x}</i>`).join("")}</span>${f.w10}-${f.l10} in the last ${f.last10.length}`));
  if (r && r.five) {
    rows.push(nxRow("Five", esc(r.five.join(", ")), r.stand_ins && r.stand_ins.length ? `Stand-in in the latest lineup: ${esc(r.stand_ins.join(", "))}` : ""));
    rows.push(nxRow("Together", r.days_together == null ? "Not resolvable from the lineups" : `${r.at_least ? "At least " : ""}${r.days_together} days`,
      `${r.together_since ? `as this five since ${esc(fmtDate(r.together_since))}` : ""}${r.newest && r.newest.length && r.newest_since ? ` · newest: ${esc(r.newest.join(", "))} (${esc(fmtDate(r.newest_since))})` : ""}`));
  } else if (r) rows.push(nxRow("Five", "Unknown", esc(r.why || "")));
  // HLTV form facts (frozen since the web-facts fetch was retired on 2026-11-11): shown only when the
  // sheet has one, i.e. a past match read within notes_facts.FACT_MAX_AGE_DAYS of it; no empty row
  if (sh.players && sh.players.length) rows.push(nxRow("Player form",
    `<span class="fx-pf">${sh.players.map(p => { const u = extHref(p.source_url, "hltv"), t = `${esc(p.player)} ${p.rating_last30.toFixed(2)} <span class="fx-s">(${p.delta >= 0 ? "+" : ""}${p.delta.toFixed(2)})</span>`;
      return u ? `<a href="${esc(u)}" target="_blank" rel="noopener">${t}</a>` : `<span>${t}</span>`; }).join("")}</span>`,
    `rating, last 30 days (vs baseline) · HLTV, read ${esc(fmtDate(sh.players[0].observed_at))}`));
  return `<dl class="fx-dl">${rows.join("")}</dl>`;
}
function nxSheet(sh, side) {
  if (!sh) return "";
  return `<section class="ho-p fx-box fx-${side}">${fxHead(`<span class="${side === "a" ? "ct" : "t"}">${esc(shortName(sh.team))}</span> <small>facts</small>`, "")}${nxRows(sh)}</section>`;
}
function nxH2h(h, a, b) {
  if (!h) return "";
  const list = h.recent.map(m => `<li><span class="wl ${m.winner === a ? "W" : "L"}">${m.winner === a ? "W" : "L"}</span><span>${[m.score, m.event + (m.stage ? ` (${m.stage})` : "")].filter(Boolean).map(esc).join(" · ")}</span><span class="fx-s">${esc(fmtDate(m.date))}</span></li>`).join("");
  return `<section class="ho-p fx-box">${fxHead(`Head-to-head`, h.meetings ? `${h.meetings} meeting${h.meetings === 1 ? "" : "s"} in the data, from ${esc(shortName(a))}'s side` : "")}${h.meetings
    ? `<p class="fx-rec"><span class="ct">${esc(shortName(a))}</span> <b>${h.record[a]}–${h.record[b]}</b> <span class="t">${esc(shortName(b))}</span></p><ul class="fx-mt">${list}</ul>`
    : `<p class="fx-msg">They have not met in the data.</p>`}</section>`;
}
// the Notes tab, laid out like Overview: the story across the top, then team A, the meetings, team B
function notesPanel(ns, a, b, ctx, ans, w = null) {
  const sh = ans && ans.sheet;
  const at = ans && ans.asof_resolved && ans.asof_date !== "latest" ? `As known before ${esc(fmtDate(String(ans.asof_resolved).slice(0, 10)))}`
    : `As of ${esc(fmtDate(String((ans && ans.asof_resolved) || DATA.as_of).slice(0, 10)))}`;
  const story = storyPanel(w, a, b, sh, at);
  if (!sh) return `<div class="fx-wrap">${story}${fxMsg("The facts", "No facts for this matchup yet.")}</div>`;
  return `<div class="fx-wrap">${story}<div class="fx-grid">${nxSheet(sh.a, "a")}${nxH2h(sh.h2h, a, b)}${nxSheet(sh.b, "b")}</div></div>`;
}
// the team page: the same sheet in a site panel
function teamPanel(ns, name, ans) {
  const nx = NOTES && NOTES.next && NOTES.next[name];
  if (!ans || !ans.sheet) return fxMsg("Team facts", `No facts for ${esc(name)} yet.`);
  return `<section class="panel fx-box fx-team"><h2>Team facts <span class="dim">${nx ? `rest counted to the next match: vs ${esc(nx.opp)}, ${esc(fmtDate(nx.day))}` : `as of ${esc(fmtDate(String(ans.asof_resolved || DATA.as_of).slice(0, 10)))}`}</span></h2>${nxRows(ans.sheet, nx ? "before the next match" : "since their last match")}</section>`;
}
// open / close one note in place (no re-render), remembered for the next render
document.addEventListener("click", e => {
  const q = e.target.closest(".nx-q");
  if (!q) return;
  const open = q.getAttribute("aria-expanded") !== "true", ev = document.getElementById(q.getAttribute("aria-controls"));
  q.setAttribute("aria-expanded", String(open));
  if (ev) ev.hidden = !open;
  if (open) NX_OPEN.add(q.dataset.nx); else NX_OPEN.delete(q.dataset.nx);
});

