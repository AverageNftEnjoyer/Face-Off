/* ---- Pick'Em predictor: each stage as a bracket the visitor clicks through ----
   A click on a logo picks that team; every later round is paired again with Valve's rules (the pairing below is a
   port of model/swiss.py pair_group / _round_matches: W-L, then Difficulty Score, then initial seed; rounds 2-3
   highest v lowest with no rematch, with backtracking; rounds 4-5 the rulebook's 15-row table). Played matches
   lock to their result, so predicting starts from the real state. Stage 2 takes the visitor's Stage 1 qualifiers
   as seeds 9-16 (final standing order) while the real seeds are not known, Stage 3 likewise from Stage 2, and the
   playoffs (1v8, 4v5 | 2v7, 3v6) from Stage 3's final standing. A finished bracket is a Pick'Em set: every bracket
   change writes it to the Pick'Em picks (MJ_PICKS, "fo.major.pickem"), the one store the Pick'Em tab reads.
   Saved only in this browser: localStorage "fo.major.bracket" = {event slug: {stage key: {"<round>|<team>|<team>":
   winner}}} (try/catch; works without it). Growth: per Major, at most 33 picks a Swiss stage and 7 in the
   playoffs: fixed per event, never per day or per pair. Reads only the page's data and the Major's lazy files. */
/* mj-pair:start */
const MJ_P6 = [[[1, 6], [2, 5], [3, 4]], [[1, 6], [2, 4], [3, 5]], [[1, 5], [2, 6], [3, 4]], [[1, 5], [2, 4], [3, 6]],
  [[1, 4], [2, 6], [3, 5]], [[1, 4], [2, 5], [3, 6]], [[1, 6], [2, 3], [4, 5]], [[1, 5], [2, 3], [4, 6]],
  [[1, 3], [2, 6], [4, 5]], [[1, 3], [2, 5], [4, 6]], [[1, 4], [2, 3], [5, 6]], [[1, 3], [2, 4], [5, 6]],
  [[1, 2], [3, 6], [4, 5]], [[1, 2], [3, 5], [4, 6]], [[1, 2], [3, 4], [5, 6]]];
// teams are indices: index = initial seed - 1
const mjpDiff = (t, w, l, opp) => opp[t].reduce((s, o) => s + w[o] - l[o], 0);
const mjpOrder = (ts, w, l, opp) => [...ts].sort((a, b) => ((w[b] - l[b]) - (w[a] - l[a])) || (mjpDiff(b, w, l, opp) - mjpDiff(a, w, l, opp)) || a - b);
// highest seed v the lowest available with no rematch; a choice that strands a later pair is undone
function mjpGreedy(order, played) {
  if (!order.length) return [];
  const top = order[0], rest = order.slice(1);
  for (let k = rest.length - 1; k >= 0; k--) {
    if (played[top].has(rest[k])) continue;
    const sub = mjpGreedy(rest.slice(0, k).concat(rest.slice(k + 1)), played);
    if (sub) return [[top, rest[k]], ...sub];
  }
  return null;
}
function mjpGroup(order, r, played) {
  const n = order.length, h = n >> 1;
  if (r === 1) return Array.from({ length: h }, (_, k) => [order[k], order[k + h]]);
  const at = row => row.map(([a, b]) => [order[a - 1], order[b - 1]]);
  if (r >= 4 && n === 6) return at(MJ_P6.find(row => row.every(([a, b]) => !played[order[a - 1]].has(order[b - 1]))) || MJ_P6[0]);
  return mjpGreedy(order, played) || Array.from({ length: h }, (_, k) => [order[k], order[n - 1 - k]]);
}
// Bo by the record both teams carry in (the stage file's table), or {default, decisive}
function mjpBo(rules, r, wa, la, wb, lb) {
  const b = rules.bo || {};
  if (typeof b === "number") return b;
  if (Object.keys(b).some(k => k.includes("-"))) return +(b[`${wa}-${la}`] || b[`${wb}-${lb}`] || 3);
  const rr = (b.rounds || {})[r];
  if (rr) return rr;
  const W = rules.wins || 3, L = rules.losses || 3;
  return wa === W - 1 || la === L - 1 || wb === W - 1 || lb === L - 1 ? (b.decisive ?? 3) : (b.default ?? 1);
}
// round r: the drawn pairs (fixed: [{a, b, bo}]) kept, the rest by the rules; a 6-team group with some pairs drawn
// takes the top-most table row that holds them -> [{hi, lo, bo, fx}]
function mjpRound(n, r, w, l, opp, played, fixed, rules) {
  const W = rules.wins || 3, L = rules.losses || 3, alive = [];
  for (let t = 0; t < n; t++) if (w[t] < W && l[t] < L) alive.push(t);
  const live = new Set(alive), out = [], busy = new Set(), fp = new Set(), pk = (a, b) => a < b ? a * 64 + b : b * 64 + a;
  for (const f of fixed) {
    const { a, b } = f;
    if (a === b || busy.has(a) || busy.has(b) || !live.has(a) || !live.has(b) || w[a] !== w[b] || l[a] !== l[b]) continue;
    const [hi, lo] = mjpOrder([a, b], w, l, opp);
    out.push({ hi, lo, bo: f.bo || mjpBo(rules, r, w[a], l[a], w[b], l[b]), fx: f });
    busy.add(a); busy.add(b); fp.add(pk(a, b));
  }
  if (busy.size === alive.length) return out;
  const groups = {};
  for (const t of alive) (groups[`${w[t]}|${l[t]}`] = groups[`${w[t]}|${l[t]}`] || []).push(t);
  const keys = Object.keys(groups).sort((x, y) => (+y.split("|")[0] - +x.split("|")[0]) || (+x.split("|")[1] - +y.split("|")[1]));
  for (const key of keys) {
    const g = mjpOrder(groups[key], w, l, opp), rest = g.filter(t => !busy.has(t));
    if (!rest.length) continue;
    let pairs = null;
    if (r >= 4 && g.length === 6 && rest.length < 6) {
      for (const row of MJ_P6) {
        const ps = row.map(([x, y]) => [g[x - 1], g[y - 1]]), nw = ps.filter(p => !fp.has(pk(p[0], p[1])));
        if (ps.every(p => fp.has(pk(p[0], p[1])) || (!busy.has(p[0]) && !busy.has(p[1]))) && nw.length * 2 === rest.length
          && nw.every(p => !busy.has(p[0]) && !busy.has(p[1]) && !played[p[0]].has(p[1]))) { pairs = nw.map(p => mjpOrder(p, w, l, opp)); break; }
      }
    }
    if (!pairs) {
      if (rest.length % 2) continue;   // not a 16-team shape: the group is left unpaired
      pairs = rest.length === g.length ? mjpGroup(rest, r, played)
        : (mjpGreedy(rest, played) || Array.from({ length: rest.length >> 1 }, (_, k) => [rest[k], rest[rest.length - 1 - k]]));
    }
    for (const [hi, lo] of pairs) out.push({ hi, lo, bo: mjpBo(rules, r, w[hi], l[hi], w[lo], l[lo]), fx: null });
  }
  return out;
}
// the whole stage: fixed {round: [{a, b, win|null, bo}]} (the real draw and results), decide(r, hi, lo) -> the
// winner's index or null. A round is paired only once the round before is decided in full.
function mjpRun(n, rules, fixed, decide) {
  const W = rules.wins || 3, L = rules.losses || 3, w = new Array(n).fill(0), l = new Array(n).fill(0);
  const opp = Array.from({ length: n }, () => []), played = Array.from({ length: n }, () => new Set()), rounds = [];
  let open = false;
  for (let r = 1; r <= W + L - 1; r++) {
    if (open) { rounds.push({ r, paired: false, done: false, ms: [] }); continue; }
    const ms = mjpRound(n, r, w, l, opp, played, (fixed && fixed[r]) || [], rules).map(x => {
      let win = x.fx && x.fx.win != null ? x.fx.win : decide(r, x.hi, x.lo, x.bo, x.fx);
      if (win !== x.hi && win !== x.lo) win = null;
      return Object.assign(x, { win, rec: `${w[x.hi]}-${l[x.hi]}`, dh: mjpDiff(x.hi, w, l, opp), dl: mjpDiff(x.lo, w, l, opp) });
    });
    open = ms.some(x => x.win == null);
    for (const x of ms) {
      if (x.win == null) continue;
      const lo = x.win === x.hi ? x.lo : x.hi;
      w[x.win]++; l[lo]++; opp[x.hi].push(x.lo); opp[x.lo].push(x.hi); played[x.hi].add(x.lo); played[x.lo].add(x.hi);
    }
    rounds.push({ r, paired: true, done: !open, ms });
  }
  return { w, l, opp, rounds, done: !open && w.every((x, i) => x >= W || l[i] >= L) };
}
/* mj-pair:end */

const MJB_KEY = "fo.major.bracket";
const MJB = (() => { try { const v = JSON.parse(localStorage.getItem(MJB_KEY) || "null"); return v && typeof v === "object" && !Array.isArray(v) ? v : {}; } catch (_) { return {}; } })();
function mjbSave() {
  try {
    for (const s of Object.keys(MJB)) {
      for (const k of Object.keys(MJB[s] || {})) if (!MJB[s][k] || !Object.keys(MJB[s][k]).length) delete MJB[s][k];
      if (!MJB[s] || !Object.keys(MJB[s]).length) delete MJB[s];
    }
    if (Object.keys(MJB).length) localStorage.setItem(MJB_KEY, JSON.stringify(MJB)); else localStorage.removeItem(MJB_KEY);
  } catch (_) { /* not kept: the bracket lasts this visit */ }
}
const mjbGet = (e, k) => { const v = (MJB[e.slug] || {})[k]; return v && typeof v === "object" ? v : {}; };
const mjbPut = (e, k, p) => { (MJB[e.slug] = MJB[e.slug] || {})[k] = p; };
const mjbPair = (a, b) => a < b ? `${a}|${b}` : `${b}|${a}`;
const MJ_SWISS = ["stage1", "stage2", "stage3"];

// One Swiss stage as the visitor's bracket: the stage file's seeds (the visitor's qualifiers from the stage before
// where a seed is not known), its real draw and results, the visitor's picks. undefined while a file loads.
function mjbModel(e, k) {
  if (k === "playoffs") return mjbPo(e);
  const sf = mjStageFile(e, k);
  if (!sf) return sf;
  if (sf.kind !== "swiss" || !Array.isArray(sf.teams) || sf.teams.length !== 16) return null;
  const rules = Object.assign({ wins: 3, losses: 3, adv: 8 }, sf.rules || {});
  const names = sf.teams.map(x => (x && x.n) || null), proj = names.map(() => false), n0 = +k.slice(5);
  let wait = false, prevOpen = false;
  if (n0 > 1 && names.some(x => !x)) {
    const prev = mjbModel(e, `stage${n0 - 1}`);
    if (prev === undefined) wait = true;
    else if (prev && prev.done) {
      const q = prev.final.slice(0, rules.adv).filter(t => !names.includes(t));
      names.forEach((x, i) => { if (!x && q.length) { names[i] = q.shift(); proj[i] = true; } });
    } else prevOpen = true;
  }
  const idx = {};
  names.forEach((t, i) => { if (t) idx[t] = i; });
  const fixed = {};
  for (const R of sf.rounds || []) for (const m of R.m || []) {
    if (!m.t1 || !m.t2 || !(m.t1 in idx) || !(m.t2 in idx)) continue;
    const a = idx[m.t1], b = idx[m.t2], win = m.fin && (m.win === 1 || m.win === 2) ? (m.win === 1 ? a : b) : null;
    (fixed[R.r] = fixed[R.r] || []).push({ a, b, win, bo: m.bo || null, m });
  }
  const P = mjbGet(e, k), used = new Set();
  let mine = proj.some(Boolean);
  const run = mjpRun(16, rules, fixed, (r, hi, lo) => {
    if (!names[hi] || !names[lo]) return null;
    const sk = `${r}|${mjbPair(names[hi], names[lo])}`, v = P[sk];
    if (v !== names[hi] && v !== names[lo]) return null;
    used.add(sk); mine = true;
    return v === names[hi] ? hi : lo;
  });
  const W = rules.wins, L = rules.losses, all = [...Array(16).keys()];
  const ord = mjpOrder(all, run.w, run.l, run.opp), fin = {}, byKey = {};
  for (const i of ord) if (names[i] && (run.w[i] >= W || run.l[i] >= L)) (fin[`${run.w[i]}-${run.l[i]}`] = fin[`${run.w[i]}-${run.l[i]}`] || []).push(names[i]);
  for (const R of run.rounds) for (const x of R.ms) {
    x.r = R.r; x.a = names[x.hi]; x.b = names[x.lo];
    x.sk = x.a && x.b ? `${R.r}|${mjbPair(x.a, x.b)}` : `${R.r}|#${x.hi}|#${x.lo}`;
    x.key = `${k}|${x.sk}`; x.lock = !!(x.fx && x.fx.win != null);
    byKey[x.key] = x;
  }
  const md = { k, n: n0, sf, rules, names, proj, wait, prevOpen, run, final: ord.map(i => names[i]), fin, byKey, used, mine,
    done: run.done && names.every(Boolean), seedOf: t => names.indexOf(t) + 1,
    recOf: t => { const i = names.indexOf(t); return i < 0 ? null : [run.w[i], run.l[i], mjpDiff(i, run.w, run.l, run.opp)]; } };
  MJ.mdl[`${e.slug}|${k}`] = md;
  return md;
}
// The playoffs as the visitor's bracket: the real quarter-finals once drawn, else the visitor's Stage 3 standing
// (1v8, 4v5 | 2v7, 3v6); QF / SF Bo3 and the final Bo5 unless a real match says otherwise
const MJ_PO_R = [["Quarterfinal", "q", 3], ["Semifinal", "s", 3], ["Grand final", "f", 5]];
function mjbPo(e) {
  const pf = mjStageFile(e, "playoffs");
  if (pf === undefined) return undefined;
  const s3 = mjbModel(e, "stage3");
  const rs = (pf && pf.rounds) || [], ms = name => ((rs.find(x => x.r === name) || {}).m || []).slice().sort((a, b) => (a.slot || 0) - (b.slot || 0));
  const qr = ms("Quarterfinal");
  let qf = null, proj = false;
  if (qr.length === 4 && qr.every(m => m.t1 && m.t2)) qf = qr.map(m => [m.t1, m.t2]);
  else if (s3 && s3.done) { const s = s3.final; qf = [[s[0], s[7]], [s[3], s[4]], [s[1], s[6]], [s[2], s[5]]]; proj = s3.mine; }
  const seeds = s3 && s3.done ? s3.final.slice(0, 8) : qf ? [qf[0][0], qf[2][0], qf[3][0], qf[1][0], qf[1][1], qf[3][1], qf[2][1], qf[0][1]] : [];
  const P = mjbGet(e, "playoffs"), used = new Set(), byKey = {}, rounds = [];
  let cur = qf || [[null, null], [null, null], [null, null], [null, null]], mine = proj;
  for (const [name, c, bo0] of MJ_PO_R) {
    const real = ms(name);
    const list = cur.map(([a, b], i) => {
      const m = a && b ? real.find(x => (x.t1 === a && x.t2 === b) || (x.t1 === b && x.t2 === a)) || null : null;
      let win = m && m.fin && (m.win === 1 || m.win === 2) ? (m.win === 1 ? m.t1 : m.t2) : null;
      const lock = !!win, sk = a && b ? `${c}${i}|${mjbPair(a, b)}` : `${c}${i}|?`;
      if (!win && a && b && (P[sk] === a || P[sk] === b)) { win = P[sk]; used.add(sk); mine = true; }
      const x = { r: name, c, i, a, b, bo: (m && m.bo) || bo0, win, lock, fx: m ? { m } : null, sk, key: `playoffs|${sk}` };
      byKey[x.key] = x;
      return x;
    });
    rounds.push({ name, c, list });
    cur = [];
    for (let i = 0; i + 1 < list.length; i += 2) cur.push([list[i].win, list[i + 1].win]);
  }
  const md = { k: "playoffs", pf, s3, qf, proj, rounds, champ: rounds[2].list[0].win, used, byKey, mine, seeds,
    seedOf: t => seeds.indexOf(t) + 1, wait: !qf && s3 === undefined };
  MJ.mdl[`${e.slug}|playoffs`] = md;
  return md;
}
// after a change to stage k: drop the picks of k and every later stage that no longer exist, save, and write
// each changed Swiss stage's Pick'Em set
function mjbCommit(e, k) {
  const order = [...MJ_SWISS, "playoffs"];
  for (const s of order.slice(Math.max(0, order.indexOf(k)))) {
    const before = JSON.stringify(mjbGet(e, s)), md = mjbModel(e, s);
    if (!md) continue;
    const keep = Object.fromEntries(Object.entries(mjbGet(e, s)).filter(([q]) => md.used.has(q)));
    mjbPut(e, s, keep);
    if (s !== "playoffs" && (s === k || JSON.stringify(keep) !== before)) mjbSync(e, s);
  }
  mjbSave();
}
// the Pick'Em set a bracket gives: each slot's teams from the finished records (3-0; 3-1 and 3-2; 0-3)
function mjbSet(e, md) {
  const sim = mjSim(e, md.k), rules = sim ? sim.rules : mjRules(e, null), picks = {};
  for (const sl of rules.slots) picks[sl.k] = Object.entries(md.fin).filter(([r]) => sl.hit.includes(r)).flatMap(([, ts]) => ts).slice(0, sl.n);
  return { picks, rules, sim };
}
function mjbSync(e, k) {
  const md = mjbModel(e, k);
  if (!md) return;
  mjSetPicks(e, k, mjbSet(e, md).picks);
  delete MJ.best[`${e.slug}|${k}`];
}
// P(a beats b) in a best-of-bo: the scheduled match's own call, else the stage file's grid, else the event's
// matchup grid (lazy). undefined while its file loads, null with no call.
function mjbProb(e, sf, a, b, bo, m) {
  if (!a || !b) return null;
  if (m && m.p != null && (m.bo || bo) === bo && (m.t1 === a || m.t1 === b)) return m.t1 === a ? m.p : 1 - m.p;
  const g = sf && sf.grid, M = g && g[`p${bo}`], i = g && g.t ? g.t.indexOf(a) : -1, j = g && g.t ? g.t.indexOf(b) : -1;
  if (i >= 0 && j >= 0 && M && M[i] && M[i][j] != null) return M[i][j];
  const [x, y] = a < b ? [a, b] : [b, a], pred = matchupPred(e, x, y);
  if (!pred) return pred;
  const p = pFor(pred, bo).p;
  return a === x ? p : 1 - p;
}
const mjbElo = (a, b) => 1 / (1 + Math.pow(10, (((T[b] || {}).elo || 1500) - ((T[a] || {}).elo || 1500)) / 400));
// Reset (r and every later round), Higher seed or the model-weighted shuffle, for one round or the whole stage
function mjbAct(e, k, act, r) {
  const P = { ...mjbGet(e, k) };
  if (k === "playoffs") {
    const ci = ["q", "s", "f"], from = r === "all" ? 0 : ci.indexOf(r);
    if (act === "reset") { for (const q of Object.keys(P)) if (ci.indexOf(q[0]) >= from) delete P[q]; mjbPut(e, k, P); }
    else for (const c of r === "all" ? ci : [r]) {
      mjbPut(e, k, P);
      const md = mjbPo(e), R = md && md.rounds.find(x => x.c === c);
      if (!R) break;
      for (const x of R.list) if (!x.win && x.a && x.b) P[x.sk] = mjbChoose(e, md, x, act, md.pf);
    }
    mjbPut(e, k, P);
  } else {
    const from = r === "all" ? 1 : +r;
    if (act === "reset") { for (const q of Object.keys(P)) if (+q.split("|")[0] >= from) delete P[q]; mjbPut(e, k, P); }
    else for (let rr = from; rr <= (r === "all" ? 5 : from); rr++) {
      mjbPut(e, k, P);
      const md = mjbModel(e, k), R = md && md.run.rounds[rr - 1];
      if (!R || !R.paired) break;
      for (const x of R.ms) if (x.win == null && x.a && x.b) P[x.sk] = mjbChoose(e, md, x, act, md.sf);
    }
    mjbPut(e, k, P);
  }
  mjbCommit(e, k);
  rerender();
  requestAnimationFrame(mjbAfter);
}
function mjbChoose(e, md, x, act, sf) {
  let hi = x.a, lo = x.b;   // a Swiss match lists the higher mid-stage seed first; a playoff match goes by seed
  if (md.k === "playoffs" && (md.seedOf(x.b) || 99) < (md.seedOf(x.a) || 99)) [hi, lo] = [x.b, x.a];
  if (act === "seed") return hi;
  let p = mjbProb(e, sf, hi, lo, x.bo, x.fx && x.fx.m);
  if (p == null) p = mjbElo(hi, lo);
  return Math.random() < p ? hi : lo;
}

/* ---- rendering ---- */
// the five columns: Swiss record groups (matches) and the finished records (team slots, green through, red out)
const MJ_COLS = [[["0-0"]], [["1-0"], ["0-1"]], [["2-0"], ["1-1"], ["0-2"]], [["3-0", "up"], ["2-1"], ["1-2"], ["0-3", "out"]],
  [["3-1", "up", "3-2"], ["2-2"], ["2-3", "out", "1-3"]]];
const MJ_SIZE = { "0-0": 8, "1-0": 4, "0-1": 4, "2-0": 2, "1-1": 4, "0-2": 2, "2-1": 3, "1-2": 3, "2-2": 3, "3-0": 2, "0-3": 2, "3-1": 3, "3-2": 3, "2-3": 3, "1-3": 3 };
const mjbTo = rec => { const [w, l] = rec.split("-").map(Number); return `${w + 1}-${l},${w}-${l + 1}`; };
// one match: logo v logo (the name in the tooltip), the played score in place of "vs"
function mjbX(md, x, sel) {
  const real = x.fx && x.fx.m, done = x.lock && real;
  const side = (t, i, o) => {
    if (!t) return `<span class="mj-xt ph" title="To be decided">${MJ_Q}</span>`;
    const st = x.win == null ? "" : x.win === i ? " won" : " lost", sd = md.seedOf(t), tip = `${mjFull(t)}${sd ? ` · seed ${sd}` : ""}${md.proj && md.proj[sd - 1] ? " (from your bracket)" : ""}`;
    const body = `${mjLogo(t)}<span class="mj-xn">${esc(mjName(t))}</span>`;
    return `<span class="mj-xt${st}" title="${esc(tip)}">${body}</span>`;
  };
  const sc = done ? (real.t1 === x.a ? `${real.w1}-${real.w2}` : `${real.w2}-${real.w1}`) : "vs";
  const lv = real && !real.fin && (real.w1 || real.w2 || (real.maps || []).length) ? " live" : "";
  return `<div class="mj-x${x.lock ? " real" : ""}${lv}${sel === x.key ? " sel" : ""}" data-mjx="${esc(x.key)}" role="button" tabindex="0" aria-haspopup="dialog" aria-label="${esc(`Review ${x.a ? mjFull(x.a) : "To be decided"} versus ${x.b ? mjFull(x.b) : "To be decided"}${done ? `, played ${sc}` : ", then choose the winner"}`)}">${side(x.a, x.hi, x.b)}<span class="mj-xv">${sc}</span>${side(x.b, x.lo, x.a)}</div>`;
}
const mjbSlot = t => t ? `<a class="mj-rt" href="#t-${esc(teamSlug(t))}" title="${esc(mjFull(t))}" aria-label="${esc(mjFull(t))} team profile">${mjLogo(t)}</a>` : `<span class="mj-rt ph" title="To be decided">${MJ_Q}</span>`;
function mjbCol(e, md, ci, sel, on) {
  const r = ci + 1, R = md.run.rounds[ci], open = R && R.paired && R.ms.some(x => x.win == null && x.a && x.b);
  const has = Object.keys(mjbGet(e, md.k)).some(q => +q.split("|")[0] >= r);
  const groups = MJ_COLS[ci].map(([rec, kind, rec2]) => {
    if (kind) {   // finished records: team slots
      const row = rc => `<div class="mj-rr" data-mjid="${rc}"><h4><span class="mj-rec">${rc}</span><small>${kind === "up" ? "Advance" : "Eliminated"}</small></h4><div class="mj-rs">${Array.from({ length: MJ_SIZE[rc] }, (_, i) => mjbSlot((md.fin[rc] || [])[i])).join("")}</div></div>`;
      return `<div class="mj-rb ${kind}">${row(rec)}${rec2 ? row(rec2) : ""}</div>`;
    }
    const xs = R && R.paired ? R.ms.filter(x => x.rec === rec) : [];
    const bo = xs.length ? xs[0].bo : mjpBo(md.rules, r, +rec[0], +rec[2], +rec[0], +rec[2]);
    const ph = Array.from({ length: Math.max(0, MJ_SIZE[rec] - xs.length) }, () => `<div class="mj-x ph"><span class="mj-xt ph">${MJ_Q}</span><span class="mj-xv">vs</span><span class="mj-xt ph">${MJ_Q}</span></div>`).join("");
    return `<div class="mj-gb" data-mjid="${rec}" data-mjto="${mjbTo(rec)}"><h4><span class="mj-rec">${rec}</span><small>Bo${bo}</small></h4>${xs.map(x => mjbX(md, x, sel)).join("")}${ph}</div>`;
  }).join("");
  const dis = open ? "" : " disabled";
  const ctl = `<div class="mj-cc" role="group" aria-label="Round ${r}"><button type="button" class="mj-btn" data-mjact="reset" data-mjr="${r}"${has ? "" : " disabled"} title="Clear round ${r}'s picks and every pick after it">Reset</button><i aria-hidden="true">|</i><button type="button" class="mj-btn" data-mjact="rand" data-mjr="${r}"${dis} title="Fill round ${r} at random, weighted by the model's chance for each match" aria-label="Shuffle round ${r}, weighted by the model">${MJ_SHUF}</button><i aria-hidden="true">|</i><button type="button" class="mj-btn" data-mjact="seed" data-mjr="${r}"${dis} title="Pick the higher seed in each open match of round ${r}">Higher seed</button></div>`;
  return `<div class="mj-c${on ? " on" : ""}" data-mjc="${ci}"><span class="mj-ch">Round ${r}</span>${ctl}<div class="mj-cg">${groups}</div></div>`;
}
// the round a phone shows first: the first with an open match, else the last paired
function mjbColNow(md) {
  const i = md.run.rounds.findIndex(R => R.paired && R.ms.some(x => x.win == null && x.a && x.b));
  if (i >= 0) return i;
  const j = md.run.rounds.map(R => R.paired).lastIndexOf(true);
  return j < 0 ? 0 : j;
}
const MJ_COLNAME = ["0-0", "1-0 · 0-1", "2-0 · 1-1 · 0-2", "2-1 · 1-2", "2-2"];
function mjbStage(e, st) {
  const k = `stage${st.n}`, md = mjbModel(e, k);
  if (md === undefined) return `<div class="mj-stage">${evSec(MJ_I.swiss, "Pick'Em predictor", `Stage ${st.n}`, linesSk("Loading the stage…", 8))}</div>`;
  if (!md) return mjStaleNote(MJ_I.swiss, "Pick'Em predictor", `Stage ${st.n}`);
  const ck = `${e.slug}|${k}`, sel = MJ.sel[ck] && md.byKey[MJ.sel[ck]] ? MJ.sel[ck] : null;
  if (!sel) MJ.sel[ck] = null;
  const on = MJ.col[ck] != null ? MJ.col[ck] : mjbColNow(md);
  const any = Object.keys(mjbGet(e, k)).length, open = md.run.rounds.some(R => R.paired && R.ms.some(x => x.win == null && x.a && x.b));
  const acts = `<span class="mj-ha"><button type="button" class="mj-btn" data-mjact="seed" data-mjr="all"${open ? "" : " disabled"}>Higher seeds</button><button type="button" class="mj-btn" data-mjact="rand" data-mjr="all"${open ? "" : " disabled"}>${MJ_SHUF}Shuffle all</button><button type="button" class="mj-btn" data-mjact="reset" data-mjr="all"${any ? "" : " disabled"}>Reset stage</button></span>`;
  const nproj = md.proj.filter(Boolean).length, unk = md.names.filter(x => !x).length;
  const lead = unk ? `<p class="mj-lead mj-warn">Seeds 9-16 come from Stage ${st.n - 1}: ${md.wait ? "loading it…" : `finish your <a href="#major.stage${st.n - 1}">Stage ${st.n - 1} bracket</a> to seed them here.`}</p>`
    : nproj ? `<p class="mj-lead">Seeds 9-16 are <b>your Stage ${st.n - 1} qualifiers</b>, by your final standing; the real ones replace them once they are known.</p>`
    : `<p class="mj-lead mj-lead-ph" aria-hidden="true">Seeds 9-16 come from Stage 1: finish your Stage 1 bracket to seed them here.</p>`;   // keeps the note's line: switching stages never moves the page
  const sw = `<div class="mj-rsw" role="group" aria-label="Round"><button type="button" class="mj-btn" data-mjcol="-1" aria-label="Previous round"${on ? "" : " disabled"}><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg></button><span><b>Round ${on + 1}</b><small>${MJ_COLNAME[on]}</small></span><button type="button" class="mj-btn" data-mjcol="1" aria-label="Next round"${on < 4 ? "" : " disabled"}><svg class="ico" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5l7 7-7 7"/></svg></button></div>`;
  const cols = MJ_COLS.map((_, i) => mjbCol(e, md, i, sel, i === on)).join("");
  const body = `${sw}<div class="mj-sx" data-mjk="${k}"><svg class="mj-ln" aria-hidden="true"></svg>${cols}</div>`;
  MJ.shown = sel;
  requestAnimationFrame(mjbAfter);
  return `<div class="mj-pe" data-mjk="${k}">${evSec(MJ_I.swiss, "Pick'Em predictor", `Stage ${st.n}`, body, "mj-pb", lead + acts)}</div>`;
}

