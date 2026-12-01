/* ---- matchup dialog content: the winner decision first, with the full evidence available below.
   Opening a matchup is explicit; hovering the centered bracket never loads a second information panel. ---- */
function mjInfoHtml(e, k, key) {
  MJ.iw = false;
  const md = MJ.mdl[`${e.slug}|${k}`], x = key && md && md.byKey[key];
  if (!x || !x.a || !x.b) return `<div class="mi-workspace"><p class="mi-muted" style="padding:1.2rem">Teams are not set yet. Complete the earlier round or previous stage to see this matchup.</p></div>`;
  const real = x.fx && x.fx.m, mm = real && MATCH[real.id];
  const A = real && (real.t1 === x.b) ? x.b : x.a, B = A === x.a ? x.b : x.a;   // the published call's order
  const sf = k === "playoffs" ? md.pf : md.sf, bo = x.bo;
  let pred = mm && mm.pred ? decode(mm.pred) : null;
  if (!pred) { pred = matchupPred(e, A, B); if (pred === undefined) MJ.iw = true; }
  let p = mjbProb(e, sf, A, B, bo, real);
  if (p === undefined) { MJ.iw = true; p = null; }
  const ld = real && (localDay(real.when) || real.day);
  const when = real && real.when ? `${wday(ld)} ${fmtDay(ld)} · ${clock(real.when)}` : ld ? `${wday(ld)} ${fmtDay(ld)}` : "";
  const sc = x.lock && real ? (A === real.t1 ? [real.w1, real.w2] : [real.w2, real.w1]) : null;
  const stageLab = k === "playoffs" ? "Playoffs" : `Stage ${String(k).replace(/\D/g, "").padStart(2, "0") || "01"}`;
  const roundLab = k === "playoffs" ? (x.r || "Playoffs") : `Round ${x.r}`;
  const wn = k === "playoffs" ? x.win : x.win != null ? md.names[x.win] : null;
  const pp = p == null ? null : displayPercent([p, 1 - p], 0);
  const band = pred && pFor(pred, bo).band;
  const validBand = band && band.length === 2 && band.every(Number.isFinite);
  const conf = validBand ? Math.round(Math.min(99, Math.max(1, (1 - (band[1] - band[0])) * 100))) : null;
  const [ca, cb] = pairColors(A, B, mjColor);
  const crest = (IMG.site && IMG.site.crest) || (IMG.events || {})[e.slug];
  const h = h2hOf(A, B);
  if (h === undefined) MJ.iw = true;
  // past matches, analytics style: one column per team, newest first, opponent + series score
  const recent = t => {
    const rs = formRows(t).slice(0, 5);
    if (!rs.length) return `<p class="mi-muted">No rated series yet.</p>`;
    const w = rs.filter(x => x.won).length;
    return `<div class="mi-past-t"><header>${teamA(t, mjLogo(t, "sm"))}<b>${teamA(t, esc(mjName(t)))}</b><span title="Last ${rs.length} series">${w}–${rs.length - w}</span></header>${rs.map(x => {
      const sc = /^\d+-\d+$/.test(x.score || "") ? x.score : (x.won ? "W" : "L");
      return `<div class="mi-pm ${x.won ? "W" : "L"}" title="${esc(`${x.won ? "Won" : "Lost"} vs ${mjFull(x.opp)}, ${fmtDay(x.date)}${x.event ? ` · ${x.event}` : ""}`)}">${teamA(x.opp, mjLogo(x.opp, "xs"))}<b>${teamA(x.opp, esc(mjName(x.opp)))}</b><em>${esc(sc)}</em></div>`;
    }).join("")}</div>`;
  };
  const formRow = t => recent(t);
  // head-to-head, analytics style: wins each side over a bar in the team colours, then the meetings (left = A)
  const h2h = (() => {
    if (h === undefined) return `<p class="mi-muted">Loading meetings…</p>`;
    if (!h || !h.length) return `<p class="mi-muted">${h === null ? "Head-to-head unavailable." : "These two have not met in the data."}</p>`;
    const list = h.slice(0, 6), aw = list.filter(r => r.winner === A).length, bw = list.length - aw;
    const sum = `<div class="mi-h2s"><span class="mi-h2s-t">${mjLogo(A, "sm")}<b>${aw}</b></span><span class="mi-h2s-bar" aria-hidden="true"><i style="width:${(aw / list.length * 100).toFixed(1)}%"></i></span><span class="mi-h2s-t r"><b>${bw}</b>${mjLogo(B, "sm")}</span><small>${plural(list.length, "meeting")}</small></div>`;
    return `${sum}<div class="mi-h2h">${list.map(r => {
      const wa = r.winner === A;
      const sc = (r.score ? (r.a === A ? String(r.score) : String(r.score).split("-").reverse().join("-")) : (wa ? "1-0" : "0-1")).split("-");
      const side = (t, won, right) => `<span class="mi-h2t${right ? " r" : ""}${won ? " won" : ""}">${right ? `${teamA(t, mjLogo(t, "xs"))}<b>${teamA(t, esc(mjName(t)))}</b>` : `<b>${teamA(t, esc(mjName(t)))}</b>${teamA(t, mjLogo(t, "xs"))}`}</span>`;
      return `<div class="mi-h2h-row"><span class="mi-h2d"><b>${esc(fmtDate(r.date))}</b><small title="${esc(r.event || "")}">${esc(r.event ? shortEv(r.event) : "")}</small></span>${side(A, wa, false)}<span class="sc"><i${wa ? ' class="w"' : ""}>${esc(sc[0])}</i>:<i${wa ? "" : ' class="w"'}>${esc(sc[1])}</i></span>${side(B, !wa, true)}</div>`;
    }).join("")}</div>`;
  })();
  const mapsHtml = mjInfoMapCards(pred, A, B, bo);
  const scores = pred ? scoreSet(pred, bo) : [];
  const shown = scores.length ? displayPercent(scores.map(s => s.p), 0) : [];
  const top = scores.length && p != null ? predictedIdx(scores, p) : -1;
  const scoreCards = scores.length
    ? `<div class="mi-scores">${scores.map((s, i) => `<div class="mi-score${i === top ? " on" : ""}"><b>${esc(scoreFrom(s, true))}</b><small>${shown[i] == null ? "—" : `${shown[i]}%`}</small></div>`).join("")}</div>`
    : `<p class="mi-muted">${MJ.iw ? "Loading scorelines…" : "No scoreline estimate."}</p>`;
  const eloA = (T[A] || {}).elo, eloB = (T[B] || {}).elo;
  const eloDiff = eloA != null && eloB != null ? eloA - eloB : null;
  const metaA = [(T[A] || {}).rank ? `#${T[A].rank} World` : "", eloA != null ? `${eloA} Elo` : ""].filter(Boolean).join(" · ");
  const metaB = [(T[B] || {}).rank ? `#${T[B].rank} World` : "", eloB != null ? `${eloB} Elo` : ""].filter(Boolean).join(" · ");
  const pick = (t, side) => x.lock
    ? `<button type="button" class="mi-pick ${side}" disabled aria-pressed="${wn === t}">${wn === t ? `Winner · ${esc(mjName(t))}` : esc(mjName(t))}${sc && wn === t ? ` ${sc[0]}–${sc[1]}` : ""}</button>`
    : `<button type="button" class="mi-pick ${side}" data-mjdlg-pick="${esc(t)}" aria-pressed="${wn === t}" aria-label="${esc(`Pick ${mjFull(t)} to win`)}">Pick ${esc(mjName(t))}</button>`;
  const chance = (pct, side) => `<div class="mi-chance" aria-label="${esc(pct == null ? "No model call" : `${pct} percent win chance`)}"><b>${pct == null ? "—" : `${pct}%`}</b><small>Win chance</small></div>`;
  const stakes = mjInfoStakes(md, k, x).replace(/^<p class="mj-dsk"><span>Stakes<\/span>/, "").replace(/<\/p>$/, "");
  const full = real && real.id ? `<a class="mi-full" href="#m-${real.id}">Full match analysis →</a>` : `<a class="mi-full" href="#e-${esc(e.slug)}">Tournament page →</a>`;
  const side = (t, s, pct, meta) => `<div class="mi-side ${s}"><div class="mi-side-top"><div class="mi-side-id">${teamA(t, mjLogo(t, "lg"))}<span><b>${teamA(t, esc(mjName(t)))}</b>${meta ? `<small>${esc(meta)}</small>` : ""}</span></div>${chance(pct, s)}</div>${pick(t, s)}</div>`;
  return `<div class="mi-workspace" style="--ct:${ca};--t:${cb}">
    <header class="mi-top"><div class="mi-top-l">${crest ? `<img class="mi-crest" src="${crest}" alt="">` : ""}<div class="mi-top-meta"><b>${esc(e.name)}</b><span>${esc(stageLab)} <i>/</i> ${esc(roundLab)} <i>/</i> Bo${bo}</span></div></div><div class="mi-top-r">${when ? `<span>${esc(when)}</span>` : ""}${sc ? `<span>Final ${sc[0]}–${sc[1]}</span>` : ""}<button type="button" class="hbtn" data-mjdx aria-label="Close matchup details">${ICON.close}</button></div></header>
    <section class="mi-hero" aria-label="Matchup">
      <div class="mi-banner">
        ${side(A, "a", pp ? pp[0] : null, metaA)}
        ${side(B, "b", pp ? pp[1] : null, metaB)}
      </div>
      ${p == null && !pred && STALE.on ? `<p class="mi-stale" role="status">The site has updated since this page loaded, so this matchup's numbers could not load. <button type="button" data-mjreload>Refresh the page</button></p>` : ""}
    </section>
    <div class="mi-body mi-evidence" aria-label="Match evidence">
      <div class="mi-col">
        <section class="mi-card"><h3>Match outlook</h3><div class="mi-statgrid"><div class="mi-stat"><span>Model confidence</span><b>${conf == null ? "—" : `${conf}%`}</b></div><div class="mi-stat"><span>Model range</span><b>${validBand ? `${Math.round(band[0] * 100)}–${Math.round(band[1] * 100)}%` : "—"}</b></div><div class="mi-stat"><span>Elo differential</span><b>${eloDiff == null ? "—" : `${eloDiff > 0 ? "+" : ""}${eloDiff}`}</b></div></div></section>
        <section class="mi-card"><h3>Past matches</h3><div class="mi-past">${formRow(A)}${formRow(B)}</div></section>
        <section class="mi-card"><h3>Head-to-head</h3>${h2h}</section>
      </div>
      <div class="mi-col">
        <section class="mi-card"><h3>Map analysis</h3>${mapsHtml || `<p class="mi-muted">${MJ.iw ? "Loading map evidence…" : "No map prediction available."}</p>`}</section>
        <section class="mi-card"><h3>Exact score probabilities <small>Bo${bo}</small></h3>${scoreCards}</section>
      </div>
    </div>
    <footer class="mi-foot"><span>${stakes}</span>${full}</footer>
  </div>`;
}
function mjInfoMapCards(pred, A, B, bo) {
  const V = pred ? vetoFor(pred, bo) : null, steps = (V && V.veto) || [], likely = (V && V.maps) || [];
  if (!steps.length) return "";
  const chance = m => {
    const i = likely.indexOf(m);
    if (i >= 0 && V.map_p && V.map_p[i] != null) return V.map_p[i];
    const pool = ((pred.pool_by_format || {})[String(bo)] || {})[m];
    if (pool != null) return pool;
    return pred.pool_p && pred.pool_p[m] != null ? pred.pool_p[m] : null;
  };
  const who = s => mjName(s.side === "A" ? A : B);
  const recLine = (t, m) => {
    const v = mapShown(pred, t, m);
    if (!v || !v[1]) return `<span>${esc(mjName(t))} <b>—</b></span>`;
    return `<span>${esc(mjName(t))} <b>${Math.round(v[0] * 100)}%</b> · ${v[1]} played</span>`;
  };
  let list;
  if (bo === 1) {
    const vd = vdFor(pred, 1);
    if (vd) list = vd.rows.slice().sort((x, y) => y.played - x.played).slice(0, 3).map((r, i) => [r.map, `${i ? "" : "Most likely · "}${Math.round(r.played * 100)}% to be played`]);
    else {
      const dec = steps.find(s => s.verb === "decider"), bans = steps.filter(s => s.verb === "bans").slice(-2).reverse();
      list = [[dec.map, "Most likely · decider"], ...bans.map(s => [s.map, `last ${who(s)} ban`])];
    }
  } else list = likely.map((m, i) => { const s = steps.find(v => v.map === m); return [m, s && s.verb === "picks" ? `Map ${i + 1} · ${who(s)} pick` : "Decider"]; });
  return `<div class="mi-maps">${list.map(([m, tx]) => {
    const q = chance(m), pa = q == null ? null : Math.round(q * 100), pb = pa == null ? null : 100 - pa;
    const bars = pa == null
      ? `<span class="mi-muted">No estimate</span>`
      : `<div class="mi-map-split" style="--pa:${pa}%"><span>${pa}%</span><i><b></b></i><span>${pb}%</span></div>`;
    return `<div class="mi-map"><span class="mi-map-image" style="${mapBg(m)}" aria-hidden="true"></span><div class="mi-map-meta"><b>${esc(m)}</b><small>${esc(tx)}</small></div><div class="mi-map-bars"><div class="mi-map-recs">${recLine(A, m)}${recLine(B, m)}</div>${bars}</div></div>`;
  }).join("")}</div>`;
}

function mjInfoRoster(e, A, B) {
  const team = t => {
    const L = lineupOf(t, e);
    const rows = L.players.map(p => `<li>${flag(p.flag)}${plink(p.id)}${p.igl ? "<small>IGL</small>" : ""}${p.standin ? "<small>Stand-in</small>" : ""}${p.name ? `<small>${esc(p.name)}</small>` : ""}</li>`).join("");
    return `<div class="mj-roster"><h4>${esc(mjFull(t))}</h4>${rows ? `<ul>${rows}</ul>` : `<p>Lineup not announced yet.</p>`}<p>${L.source === "event" ? "Tournament lineup" : "Current roster · tournament lineup not announced"}${L.coach.length ? ` · Coach ${L.coach.map(p => plink(p.id)).join(", ")}` : ""}${L.subs.length ? ` · Substitutes ${L.subs.map(p => plink(p.id)).join(", ")}` : ""}</p></div>`;
  };
  return `<div class="mi-rosters">${team(A)}${team(B)}</div>`;
}
const mjInfoSec = (t, body) => body ? `<section class="mj-is"><h3>${t}</h3>${body}</section>` : "";
// 2. what the match decides, in Swiss terms
function mjInfoStakes(md, k, x) {
  let s;
  if (k === "playoffs") s = x.c === "f" ? "Winner is the champion" : `Winner → ${x.c === "q" ? "semifinal" : "grand final"} · Loser is out`;
  else {
    const W = md.rules.wins || 3, L = md.rules.losses || 3, [w, l] = x.rec.split("-").map(Number);
    const nx = (a, b) => { const bo = mjpBo(md.rules, x.r + 1, a, b, a, b); return `${a}-${b} <small>(next Bo${bo})</small>`; };
    const win = w + 1 >= W ? "<b>advances</b>" : `→ ${nx(w + 1, l)}`, lose = l + 1 >= L ? "<b>is eliminated</b>" : `→ ${nx(w, l + 1)}`;
    s = w + 1 >= W && l + 1 >= L ? "Winner <b>advances</b>, loser <b>out</b>" : `Winner ${win} · Loser ${lose}`;
  }
  return `<p class="mj-dsk"><span>Stakes</span>${s}</p>`;
}
// 3. each team's stage chances if it wins and if it loses this match: the rest of the stage simulated in the page
// from the bracket as it stands (real results, the visitor's picks up to this round), this match fixed both ways
const mjRng = seed => () => { seed |= 0; seed = seed + 0x6D2B79F5 | 0; let t = Math.imul(seed ^ seed >>> 15, 1 | seed); t = t + Math.imul(t ^ t >>> 7, 61 | t) ^ t; return ((t ^ t >>> 14) >>> 0) / 4294967296; };
const MJ_IMP = {};   // per bracket state and match: {a: [...], b: [...]}; cleared with the page
function mjImpact(e, md, x) {
  const names = md.names;
  if (names.some(t => !t) || md.k === "playoffs") return null;
  const P = mjbGet(e, md.k), keep = Object.fromEntries(Object.entries(P).filter(([q]) => +q.split("|")[0] <= x.r && q !== x.sk));
  const ck = `${e.slug}|${md.k}|${x.sk}|${JSON.stringify(keep)}`;
  if (MJ_IMP[ck]) return MJ_IMP[ck];
  const fixed = {};
  for (const R of md.run.rounds) for (const y of R.ms) if (y.fx) (fixed[R.r] = fixed[R.r] || []).push(y.fx);
  // each pair's chance: the scheduled match's call, else the stage file's grid, else Elo (no fetch)
  const g = md.sf && md.sf.grid, gi = g && g.t ? names.map(t => g.t.indexOf(t)) : names.map(() => -1), memo = {};
  const prob = (i, j, bo, fx) => {
    const m = fx && fx.m;
    if (m && m.p != null && (m.bo || bo) === bo && (m.t1 === names[i] || m.t1 === names[j])) return m.t1 === names[i] ? m.p : 1 - m.p;
    const q = `${i}|${j}|${bo}`;
    if (q in memo) return memo[q];
    const M = g && g[`p${bo}`], a = gi[i], b = gi[j];
    return (memo[q] = a >= 0 && b >= 0 && M && M[a] && M[a][b] != null ? M[a][b] : mjbElo(names[i], names[j]));
  };
  const ia = names.indexOf(x.a), ib = names.indexOf(x.b), W = md.rules.wins || 3, L = md.rules.losses || 3, N = 2500;   // 2,500 runs each way: about 0.1 s
  const run = force => {
    const rnd = mjRng(ck.length * 7919 + (force === ia ? 1 : 2)), c = { [ia]: [0, 0, 0], [ib]: [0, 0, 0] };
    for (let s = 0; s < N; s++) {
      const res = mjpRun(16, md.rules, fixed, (r, hi, lo, bo, fx) => {
        if (r === x.r && ((hi === ia && lo === ib) || (hi === ib && lo === ia))) return force;
        if (r <= x.r) { const v = keep[`${r}|${mjbPair(names[hi], names[lo])}`]; if (v === names[hi]) return hi; if (v === names[lo]) return lo; }
        return rnd() < prob(hi, lo, bo, fx) ? hi : lo;
      });
      for (const t of [ia, ib]) { const w = res.w[t], l = res.l[t]; if (w >= W) { c[t][0]++; if (!l) c[t][1]++; } else if (l >= L && !w) c[t][2]++; }
    }
    return c;
  };
  const t0 = performance.now(), ra = run(ia), rb = run(ib);
  MJ.impMs = performance.now() - t0;
  const f = v => v.map(n => n / N);
  return (MJ_IMP[ck] = { [x.a]: { w: f(ra[ia]), l: f(rb[ia]) }, [x.b]: { w: f(rb[ib]), l: f(ra[ib]) } });
}
function mjInfoImpact(e, md, x, A, B) {
  if (x.lock) return "";
  const im = mjImpact(e, md, x);
  if (!im) return "";
  let p = mjbProb(e, md.sf, A, B, x.bo, x.fx && x.fx.m);
  if (p == null) p = mjbElo(A, B);
  const pt = { [A]: p, [B]: 1 - p };
  const pc = v => `${Math.round(v * 100)}%`;
  const team = t => {
    const q = im[t], now = q.w.map((v, i) => pt[t] * v + (1 - pt[t]) * q.l[i]);
    const line = (lab, i, cls) => `<div class="mj-ir2${cls}"><span>${lab}</span><b>${pc(now[i])}</b><b class="up">${pc(q.w[i])}</b><b class="dn">${pc(q.l[i])}</b></div>`;
    return `<div class="mj-imt"><div class="mj-imn">${mjLogo(t, "sm")}<span>${esc(mjName(t))}</span></div>${line("Advance", 0, " main")}${[now[1], q.w[1], q.l[1]].some(v => v > 0) ? line("3-0", 1, "") : ""}${[now[2], q.w[2], q.l[2]].some(v => v > 0) ? line("0-3", 2, "") : ""}</div>`;
  };
  return mjInfoSec(`Pick'Em impact <small>stage chances if it wins or loses</small>`, `<div class="mj-im"><div class="mj-ir2 hd"><span></span><span>Now</span><span>If wins</span><span>If loses</span></div>${team(A)}${team(B)}</div>`);
}
// the playoffs: each team's chance to reach the final and win (the playoff simulation, else the event's)
function mjInfoPoChance(e, md, A, B) {
  const ps = md.pf && md.pf.sim && Array.isArray(md.pf.sim.teams) ? md.pf.sim.teams : null, es = mjEvSim(e);
  const g = t => { const r = ps && ps.find(x => x.team === t); if (r) return [r.final, r.win]; const q = es && es.teams[t]; return q ? [q.final, q.win] : null; };
  const a = g(A), b = g(B);
  if (!a && !b) return "";
  const row = (t, v) => `<div class="mj-imt"><div class="mj-imn">${mjLogo(t, "sm")}<span>${esc(mjName(t))}</span></div><div class="mj-ir2 main"><span>Final · Champion</span><b></b><b>${v ? mjPct(v[0]) : "–"}</b><b>${v ? mjPct(v[1]) : "–"}</b></div></div>`;
  return mjInfoSec("Playoff chances", `<div class="mj-im">${row(A, a)}${row(B, b)}</div>`);
}
// 4. the three maps most likely played: a Bo3's two picks and the decider; a Bo1's three most likely (the veto's
// pick / ban chances when the call has them, else the decider and the last two bans). Both teams' 90-day records,
// the model's chance on the map for this pair
function mjInfoMaps(pred, A, B, bo) {
  const V = pred ? vetoFor(pred, bo) : null, steps = (V && V.veto) || [], likely = (V && V.maps) || [];
  if (!steps.length) return "";
  const chance = m => {
    const i = likely.indexOf(m);
    if (i >= 0 && V.map_p && V.map_p[i] != null) return V.map_p[i];
    const pool = ((pred.pool_by_format || {})[String(bo)] || {})[m];
    if (pool != null) return pool;
    return pred.pool_p && pred.pool_p[m] != null ? pred.pool_p[m] : null;
  };
  const who = s => mjName(s.side === "A" ? A : B);
  let list;   // [map, tag, key]
  if (bo === 1) {
    const vd = vdFor(pred, 1);
    if (vd) list = vd.rows.slice().sort((x, y) => y.played - x.played).slice(0, 3).map((r, i) => [r.map, `${i ? "" : "Most likely · "}${Math.round(r.played * 100)}% to be played`, !i]);
    else {
      const dec = steps.find(s => s.verb === "decider"), bans = steps.filter(s => s.verb === "bans").slice(-2).reverse();
      list = [[dec.map, "Most likely · decider", true], ...bans.map(s => [s.map, `last ${who(s)} ban`, false])];
    }
  } else list = likely.map((m, i) => { const s = steps.find(v => v.map === m); return [m, s && s.verb === "picks" ? `Map ${i + 1} · ${who(s)} pick` : "Decider", false]; });
  const rec = (t, m) => { const v = mapShown(pred, t, m); return v && v[1] ? `<span class="mi-record"><b>${Math.round(v[0] * 100)}%</b><small>${v[1]} played</small></span>` : `<span class="mi-map-na" title="No rated map record">—</span>`; };
  const table = rows => `<table class="mi-map-table"><caption class="sr-only">Map records and model win probabilities</caption><thead><tr><th scope="col">Map / veto</th><th scope="col">${esc(mjName(A))}<br>Win / played</th><th scope="col">${esc(mjName(B))}<br>Win / played</th><th scope="col">Model<br>${esc(mjName(A))} → ${esc(mjName(B))}</th></tr></thead><tbody>${rows.map(([m, tx]) => { const q = chance(m);
    return `<tr><td><span class="mi-map-name"><span class="mi-map-image" style="${mapBg(m)}" aria-hidden="true"></span><span><b>${esc(m)}</b><small>${esc(tx)}</small></span></span></td><td>${rec(A, m)}</td><td>${rec(B, m)}</td><td>${q == null ? `<span class="mi-map-na">No estimate</span>` : `<span class="mi-map-odds"><span class="${q >= .5 ? "edge" : ""}">${Math.round(q*100)}%</span><span class="${q < .5 ? "edge" : ""}">${100-Math.round(q*100)}%</span></span><span class="mi-map-line" aria-hidden="true"><i style="width:${(q*100).toFixed(1)}%"></i></span>`}</td></tr>`; }).join("")}</tbody></table>`;
  const shown = new Set(list.map(r => r[0])), remaining = steps.filter(s => !shown.has(s.map)).map(s => [s.map, `${who(s)} ${s.verb} · hypothetical`]);
  return `${table(list)}${remaining.length ? `<details class="mi-method" id="mi-map-rest"><summary>Remaining map pool (${remaining.length})</summary>${table(remaining)}</details>` : ""}<details class="mi-method" id="mi-map-method"><summary>Sources & interpretation</summary><p>Historical S/A records · 90 days before ${esc(mapDay(pred))}. Model values are ${esc(mjName(A))} then ${esc(mjName(B))}${bo === 1 ? ". Play probability comes from the veto simulation" : ", conditional on reaching each selected map"}. Remaining maps are hypothetical forced-play estimates; insufficient evidence shows no estimate. History is context, not a direct win probability.</p></details>`;
}
// 7. round tendencies, only when a team is flagged for leaning long or short against its map odds
function mjInfoRt(pred, A, B, bo) {
  if (!pred || !DATA.rtix) return "";
  const a = rtOf(A), b = rtOf(B);
  if (a === undefined || b === undefined) { MJ.iw = true; return ""; }
  const fl = x => !!(x && (x.flags || []).includes("over"));   // rtLine's own flag: a lean on the round total
  if (!fl(a) && !fl(b)) return "";
  const line = rtLine(pred, A, B, bo, a, b);
  return line ? `<p><b>Rounds</b> ${esc(line)}</p>` : "";
}
// roster cautions for this event (the stage files' lines: stand-ins, new players)
function mjInfoRf(e, A, B) {
  const ls = [];
  for (const t of [A, B]) {
    const seen = new Set();
    for (const k of [...MJ_SWISS, "playoffs"]) {
      const f = mjStageFile(e, k), r = f && Array.isArray(f.teams) ? f.teams.find(x => x && x.n === t) : null;
      for (const s of (r && r.rf) || []) if (!seen.has(s)) { seen.add(s); ls.push(`${esc(mjName(t))}: ${esc(s)}`); }
    }
  }
  return ls.length ? `<p><span class="rfi">${ICON.caution}</span>${ls.join(" · ")}</p>` : "";
}
// nothing picked: a short how-to, then every team's chance
function mjInfoDefault(e, k, md) {
  const po = k === "playoffs";
  const how = `<div class="mj-in mj-in0"><header class="mj-ih"><div><b>Pick'Em predictor</b><small>${po ? "Playoffs" : `Stage ${k.slice(5)}`}</small></div></header>
    <ul class="mj-how"><li><span><b>Open a matchup</b> to review both teams, then choose a winner.${po ? "" : " Later rounds pair again with Valve's rules."}</span></li>
    <li><span><b>Your pick saves</b> and closes the details. Open the next matchup when you are ready.</span></li>
    <li><span><b>Shuffle</b> picks at random, weighted by the model; <b>Higher seed</b> picks by seed.</span></li></ul></div>`;
  return how + mjInfoTop(e, k);
}
function mjInfoTop(e, k) {
  // every team: [name, main chance, 3-0, 0-3] (the last two only from a Swiss stage's own simulation)
  let rows = [], lab = "", sub = "", wait = false, three = false;
  if (k === "playoffs") {
    const pf = mjStageFile(e, "playoffs"), ps = pf && pf.sim && Array.isArray(pf.sim.teams) ? pf.sim.teams : null, es = mjEvSim(e);
    rows = ps ? ps.map(x => [x.team, x.win]) : es ? Object.entries(es.teams).filter(([, x]) => (x.a3 || 0) > .0005 || (x.win || 0) > 0).map(([t, x]) => [t, x.win || 0]) : [];
    lab = "Chance to win the Major"; sub = ps ? "playoff simulation" : "event simulation"; wait = !ps && es === undefined;
  } else {
    const sim = mjSim(e, k), n = +k.slice(5), P = (t, rs) => rs.reduce((s, r) => s + (sim.p[t][r] || 0), 0);
    if (sim) { rows = Object.keys(sim.p).map(t => [t, P(t, ["3-0", "3-1", "3-2"]), P(t, ["3-0"]), P(t, ["0-3"])]); three = true; lab = "Chance to advance"; sub = `${(sim.runs || 0).toLocaleString()} simulations`; }
    else {
      const es = mjEvSim(e);
      if (es) { rows = Object.entries(es.teams).filter(([, x]) => (x[`s${n}`] || 0) > 0).map(([t, x]) => [t, x[`a${n}`] || 0]); lab = "Chance to advance"; sub = "projected"; }
      wait = sim === undefined || es === undefined;
    }
  }
  rows = rows.sort((a, b) => b[1] - a[1] || (b[2] || 0) - (a[2] || 0)).slice(0, 16);
  const hd = `<li class="hd" aria-hidden="true"><span>Team</span><span></span><span>${k === "playoffs" ? "Win" : "Adv."}</span>${three ? "<span>3-0</span><span>0-3</span>" : ""}</li>`;
  const body = rows.length ? `<ol class="mj-tc${three ? " x3" : ""}">${hd}${rows.map(([t, x, a, z]) => `<li>${mjTLink(t)}<span class="mj-tcb" aria-hidden="true"><i style="width:${(x * 100).toFixed(1)}%"></i></span><b>${mjPct(x)}</b>${three ? `<small>${mjPct(a)}</small><small>${mjPct(z)}</small>` : ""}</li>`).join("")}</ol>`
    : `<p class="mj-note">${wait ? "Loading the simulation…" : "The chances appear once the stage's teams are set."}</p>`;
  return `<div class="mj-in mj-in0"><header class="mj-ih"><div><b>Top chances</b>${lab ? `<small>${esc(`${lab} · ${sub}`)}</small>` : ""}</div></header>${body}</div>`;
}
// One matchup at a time. The dialog owns its event/stage/key instead of depending on a sidebar,
// so a late lazy-file response cannot repaint a different matchup or reopen a dismissed dialog.
const MJ_DIALOG = { token: 0, slug: null, stage: null, key: null, trigger: null, restore: true, busy: false, timer: 0 };
function mjDialogElement() {
  let d = document.getElementById("mjDlg");
  if (d) return d;
  document.body.insertAdjacentHTML("beforeend", `<dialog class="sdlg mj-dlg" id="mjDlg" aria-labelledby="mjDlgTitle"><header class="sdlg-h"><h2 id="mjDlgTitle" class="sr-only" tabindex="-1">Matchup</h2></header><div class="sdlg-b"></div></dialog>`);
  d = document.getElementById("mjDlg");
  d.addEventListener("click", ev => {
    if (ev.target.closest && ev.target.closest("[data-mjdx]")) mjDialogClose();
  });
  // Native dialog Escape handling keeps its focus trap and closes without changing a pick.
  d.addEventListener("close", () => {
    if (d.open) return; // a queued close event must not clear a freshly reopened matchup
    clearTimeout(MJ_DIALOG.timer);
    MJ_DIALOG.token++;
    const last = { ...MJ_DIALOG };
    MJ_DIALOG.slug = MJ_DIALOG.stage = MJ_DIALOG.key = null;
    MJ_DIALOG.trigger = null;
    MJ_DIALOG.busy = false;
    requestAnimationFrame(() => {
      if (!last.restore || !/^#major(\.|$)/.test(location.hash) || (mjEvent() || {}).slug !== last.slug) return;
      const cards = [...document.querySelectorAll(".mj-pe [data-mjx]")];
      const card = cards.find(x => x.dataset.mjx === last.key && x.closest(".mj-pe").dataset.mjk === last.stage);
      const target = card || (last.trigger && last.trigger.isConnected ? last.trigger : null);
      if (target) target.focus({ preventScroll: true });
    });
  });
  return d;
}
function mjDialogClose(restore = true) {
  const d = document.getElementById("mjDlg");
  MJ_DIALOG.restore = restore;
  clearTimeout(MJ_DIALOG.timer);
  if (d && d.open) d.close();
}
function mjInfoPaint(e, k, key, tries = 0, token = MJ_DIALOG.token) {
  const d = document.getElementById("mjDlg");
  if (!d || !d.open || token !== MJ_DIALOG.token || MJ_DIALOG.slug !== e.slug || MJ_DIALOG.stage !== k || MJ_DIALOG.key !== key) return;
  const md = mjbModel(e, k), x = md && md.byKey[key];
  if (!x) { mjDialogClose(); return; }
  const body = d.querySelector(".sdlg-b"), active = document.activeElement;
  const focusedPick = active && active.dataset && active.dataset.mjdlgPick;
  const focusedHref = active && active.closest && active.closest("a[href]") && active.closest("a[href]").getAttribute("href");
  const detailKey = el => el.id || ((el.querySelector("summary") || {}).textContent || "").replace(/\s+/g, " ").trim();
  const details = new Map([...body.querySelectorAll("details")].map(el => [detailKey(el), el.open]));
  const focusedSummary = active && active.matches && active.matches("summary") ? detailKey(active.closest("details")) : null;
  const evidence = body.querySelector(".mi-evidence"), focusedEvidence = active === evidence;
  const workspace = body.querySelector(".mi-workspace"), workspaceScroll = workspace ? workspace.scrollTop : 0;
  const hadFocus = body.contains(active), scroll = body.scrollTop, evidenceScroll = evidence ? evidence.scrollTop : 0;
  const html = mjInfoHtml(e, k, key);
  if (body.innerHTML !== html) {
    body.innerHTML = html;
    for (const el of body.querySelectorAll("details")) if (details.has(detailKey(el))) el.open = details.get(detailKey(el));
    body.scrollTop = scroll;
    const nextEvidence = body.querySelector(".mi-evidence");
    if (nextEvidence) nextEvidence.scrollTop = evidenceScroll;
    const nextWorkspace = body.querySelector(".mi-workspace");
    if (nextWorkspace) nextWorkspace.scrollTop = workspaceScroll;
    const restore = focusedPick ? [...body.querySelectorAll("[data-mjdlg-pick]")].find(b => b.dataset.mjdlgPick === focusedPick)
      : focusedHref ? [...body.querySelectorAll("a[href]")].find(a => a.getAttribute("href") === focusedHref)
      : focusedSummary ? [...body.querySelectorAll("details")].find(el => detailKey(el) === focusedSummary)?.querySelector("summary") : focusedEvidence ? nextEvidence : null;
    if (restore) restore.focus({ preventScroll: true });
    else if (hadFocus) d.querySelector("#mjDlgTitle").focus({ preventScroll: true });
  }
  d.querySelector("#mjDlgTitle").textContent = `${x.a ? mjName(x.a) : "To be decided"} vs ${x.b ? mjName(x.b) : "To be decided"}`;
  if (MJ.iw && tries < 15) {
    clearTimeout(MJ_DIALOG.timer);
    MJ_DIALOG.timer = setTimeout(() => mjInfoPaint(e, k, key, tries + 1, token), 400);
  }
}
function mjDialogOpen(e, k, key, trigger) {
  const md = mjbModel(e, k);
  if (!md || !md.byKey[key]) return;
  const d = mjDialogElement();
  clearTimeout(MJ_DIALOG.timer);
  MJ_DIALOG.token++;
  MJ_DIALOG.slug = e.slug; MJ_DIALOG.stage = k; MJ_DIALOG.key = key;
  MJ_DIALOG.trigger = trigger || null; MJ_DIALOG.restore = true; MJ_DIALOG.busy = false;
  d.dataset.mjk = k;
  d.dataset.mjx = key;
  d.querySelector(".sdlg-b").innerHTML = "";
  if (!d.open) d.showModal();
  mjInfoPaint(e, k, key);
  d.querySelector("#mjDlgTitle").focus({ preventScroll: true });
}
function mjDialogPick(team) {
  const d = document.getElementById("mjDlg"), e = mjEvent();
  if (!d || !d.open || MJ_DIALOG.busy || !e || e.slug !== MJ_DIALOG.slug) return;
  const k = MJ_DIALOG.stage, md = mjbModel(e, k), x = md && md.byKey[MJ_DIALOG.key];
  // Choices are checked against the current draw, not trusted from a stale DOM attribute.
  if (!x || x.lock || !x.a || !x.b || (team !== x.a && team !== x.b)) return;
  MJ_DIALOG.busy = true;
  for (const b of d.querySelectorAll("[data-mjdlg-pick]")) b.disabled = true;
  const ck = `${e.slug}|${k}`, P = { ...mjbGet(e, k), [x.sk]: team };
  MJ.sel[ck] = x.key;
  mjbPut(e, k, P);
  mjbCommit(e, k);
  // This is the owner's explicit pick-and-close flow. Other dismissals never submit a choice.
  mjDialogClose();
  rerender();
  requestAnimationFrame(mjbAfter);
}
addEventListener("hashchange", () => mjDialogClose(false));

