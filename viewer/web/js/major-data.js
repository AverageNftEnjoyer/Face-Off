/* ===== MAJOR ===== */
/* The Major page (#major, #major.stage1 .. #major.playoffs; a stage's Pick'Em sits under its bracket): the Swiss stages, each team's
   chances from the stage simulation, the playoffs bracket and the Pick'Em simulator.
   First paint: nothing here fetches. The rounds, pairings, results and each match's own call come from the
   event already in the page (EV); the simulation (stage odds, a sample of simulated stage outcomes for the
   Pick'Em counts, the scoring rules) is one lazy file per stage, listed in DATA.major and read through mjSim
   when the page opens. A missing or failed file shows the stage without odds, never a blank page.
   Pick'Em picks live only in this browser: localStorage "fo.major.pickem" (try/catch; works without it). */
const MJ = { ev: null, round: {}, pk: null, open: null, best: {}, sel: {}, col: {}, mdl: {}, shown: null, iw: false };
const MJ_KEY = "fo.major.pickem";
const MJ_PICKS = (() => { try { const v = JSON.parse(localStorage.getItem(MJ_KEY) || "null"); return v && typeof v === "object" && !Array.isArray(v) ? v : {}; } catch (_) { return {}; } })();
const mjSave = () => { try { if (Object.keys(MJ_PICKS).length) localStorage.setItem(MJ_KEY, JSON.stringify(MJ_PICKS)); else localStorage.removeItem(MJ_KEY); } catch (_) { /* not kept: picks last this visit */ } };
// the record groups a Swiss round is played in, by the stage label's suffix (Liquipedia: "Stage 1 Round 2 High")
const MJ_GROUP = { "1": ["0-0"], "2 High": ["1-0"], "2 Low": ["0-1"], "3 High": ["2-0"], "3 Mid": ["1-1"], "3 Low": ["0-2"], "4 High": ["2-1"], "4 Low": ["1-2"], "5": ["2-2"] };
// a Swiss stage's final records, best first (16 teams: 2, 3, 3 advance; 3, 3, 2 out)
const MJ_FINAL = ["3-0", "3-1", "3-2", "2-3", "1-3", "0-3"];
const mjPct = (x, d = 0) => x == null || !isFinite(x) ? "–" : x > 0 && x < .005 && !d ? "<1%" : x < 1 && x > .995 && !d ? ">99%" : `${(x * 100).toFixed(d)}%`;

// The Major the page follows: of the Majors in the index (DATA.major.e; without it, Swiss events named a
// Major) the live one, else the next to come, else the latest played. MJ.ev holds one the visitor picked.
function mjMajors() {
  const ix = ((DATA.major || {}).e || []).map(x => EV_BY[x.s]).filter(Boolean);
  return (ix.length ? ix : EV.filter(e => e.swiss && /\bmajor\b/i.test(e.name))).sort((a, b) => b.start.localeCompare(a.start));
}
function mjEvent() {
  const all = mjMajors();
  if (MJ.ev && EV_BY[MJ.ev]) return EV_BY[MJ.ev];
  const ix = ((DATA.major || {}).e || []).map(x => EV_BY[x.s]).filter(Boolean);
  const pickOf = l => l.find(e => e.status === "live") || [...l].sort((a, b) => a.start.localeCompare(b.start)).find(e => e.status === "upcoming") || [...l].sort((a, b) => b.start.localeCompare(a.start))[0];
  return pickOf(ix.length ? ix : all) || null;
}

// The event's matches split by stage: Swiss stages ({n, rounds: [{r, groups: [{rec, bo, list}]}], teams, rec})
// and the playoffs. Records come from the finished matches in round order; Difficulty Score (Buchholz) is the
// sum of each opponent's wins minus losses in the stage (Valve's rulebook).
function mjStages(e) {
  const out = [];
  for (const m0 of e.matches) {
    const s = String(m0.stage || "").match(/^Stage (\d+) Round (\d)(?: (High|Mid|Low))?$/i);
    if (!s) continue;
    const n = +s[1], r = +s[2], key = s[3] ? `${r} ${s[3][0].toUpperCase()}${s[3].slice(1).toLowerCase()}` : String(r);
    let st = out.find(x => x.n === n);
    if (!st) out.push(st = { n, list: [] });
    st.list.push({ m: MATCH[m0.id] || Object.assign({}, m0, { ev: e.slug }), r, rec: (MJ_GROUP[key] || ["?"])[0] });
  }
  out.sort((a, b) => a.n - b.n);
  for (const st of out) {
    st.list.sort((a, b) => a.r - b.r || byTime(a.m, b.m));
    const teams = [];
    for (const x of st.list.filter(x => x.r === 1)) for (const t of [x.m.t1, x.m.t2]) if (isTeamSlot(t) && !teams.includes(t)) teams.push(t);
    for (const x of st.list) for (const t of [x.m.t1, x.m.t2]) if (isTeamSlot(t) && !teams.includes(t)) teams.push(t);
    const rec = Object.fromEntries(teams.map((t, i) => [t, { team: t, w: 0, l: 0, opp: [], seed: i + 1 }]));
    for (const x of st.list) {
      const m = x.m;
      if (!m.finished || !rec[m.t1] || !rec[m.t2] || m.w1 === m.w2) continue;
      const w = winnerOf(m), l = w === m.t1 ? m.t2 : m.t1;
      rec[w].w++; rec[l].l++; rec[w].opp.push(l); rec[l].opp.push(w);
    }
    for (const r of Object.values(rec)) r.diff = r.opp.reduce((s, o) => s + rec[o].w - rec[o].l, 0);
    st.teams = teams; st.rec = rec;
    st.rounds = [1, 2, 3, 4, 5].map(r => {
      const xs = st.list.filter(x => x.r === r), recs = [...new Set(xs.map(x => x.rec))];
      recs.sort((a, b) => (+b[0] - +b[2]) - (+a[0] - +a[2]));
      return { r, groups: recs.map(rc => { const list = xs.filter(x => x.rec === rc).map(x => x.m); return { rec: rc, list, bo: [...new Set(list.map(boOf))] }; }) };
    });
    st.done = teams.length >= 16 && Object.values(rec).every(r => r.w === 3 || r.l === 3);
    st.started = st.list.some(x => x.m.finished || isLive(x.m));
    const ds = st.list.map(x => localDay(x.m.when) || x.m.day).filter(Boolean).sort();
    st.from = ds[0] || null; st.to = ds[ds.length - 1] || null;
  }
  return out;
}
// standings: W-L, then Difficulty Score, then the stage's seed (the order the build gives the teams in)
const mjOrder = st => Object.values(st.rec).sort((a, b) => (b.w - b.l) - (a.w - a.l) || b.w - a.w || b.diff - a.diff || a.seed - b.seed);
const mjRecTxt = r => `${r.w}-${r.l}`;
// the stage in play: the first not done that has started, else the first not started, else the last
function mjCurrent(stages, e) {
  const po = e.matches.filter(m => m.kind === "playoffs");
  if (stages.length && stages.every(s => s.done) && po.length) return "playoffs";
  const s = stages.find(s => s.started && !s.done) || stages.find(s => !s.started) || stages[stages.length - 1];
  return s ? `stage${s.n}` : "";
}

/* ---- the stage files (lazy, docs/major/data-contract.md): DATA.major = {v, e: [{s: event slug, k: [[stage
   key, status]], now}]}; files major/<v>/<slug>.event.json and major/<v>/<slug>.<stage key>.json (stage keys
   "stage-1" .. "stage-3", "playoffs"; the page's routes say "stage1"). The page builds a URL only from the
   index. Each reader -> the file, null (not in the index, or it failed) or undefined (on its way). */
const mjKey = k => k === "playoffs" ? k : k.replace(/^stage(\d)$/, "stage-$1");
const mjIx = e => (((DATA.major || {}).e) || []).find(x => x.s === e.slug) || null;
// Major-only display aliases (index "a", viewer/major_data.py DISPLAY_ALIASES): the name ("n"), logo ("lg") and
// logo colour ("c") a team plays the followed Major under (GOSH for BC.Game at Singapore 2026). Display only:
// every key, link, pick and lookup keeps the team's own name; every other view keeps its own name and logo.
const mjAlias = t => { const e = mjEvent(), a = e && (mjIx(e) || {}).a; return (a && a[t]) || null; };
const mjName = t => (mjAlias(t) || {}).n || shortName(t);          // the short name the Major shows
const mjFull = t => (mjAlias(t) || {}).n || t;                     // tooltips and labels: the full name
function mjLogo(t, cls = "") {
  const a = mjAlias(t);
  if (!a || !a.lg) return logo(t, cls);
  return `<img class="logo ${cls}" src="${a.lg}" alt=""${/\b(xl|lg)\b/.test(cls) ? ` decoding="sync"` : ` loading="lazy"`}>`;
}
const mjColor = t => (mjAlias(t) || {}).c || (T[t]?.color || [])[0];
const MJ_SHOW = { name: mjName, full: mjFull, logo: mjLogo, color: mjColor };   // shared cards (hoFxCard) shown in the Major
// the stage files (a lazyStore, lazy-data.js); a file that did not come is kept in MJ.fail: gone with an older build,
// the views say so once STALE.on
const MJF = lazyStore({ done: (url, f, asked) => {
  if (!f) (MJ.fail || (MJ.fail = {}))[url] = 1;
  if (asked && /^#major(\.|$)/.test(location.hash)) rerender();
} });
// quiet: a warm-up fetch that redraws only if a view asked for the file before it arrived
function mjFile(url, quiet) { return MJF.read(url, url, quiet); }
function mjStageFile(e, stage, quiet) {
  const ix = mjIx(e), k = mjKey(stage);
  if (!ix || !DATA.major.v || !(ix.k || []).some(x => x[0] === k)) return null;
  return mjFile(`major/${DATA.major.v}/${e.slug}.${k}.json`, quiet);
}
function mjEventFile(e) {
  const ix = mjIx(e);
  return ix && DATA.major.v ? mjFile(`major/${DATA.major.v}/${e.slug}.event.json`) : null;
}
// Valve's Pick'Em rules: the stage simulation's own (model/swiss.py stage_file: slots {key, n, hits}, threshold),
// else the event file's (data-contract 5: slots {k, n, hit}, challenge), else the Budapest / Cologne format.
// Either spelling becomes {k, n, hit, label}; the picks are stored under the same keys the file's sets use.
const MJ_RULES0 = { slots: [{ key: "3-0", n: 2, hits: ["3-0"] }, { key: "adv", n: 6, hits: ["3-1", "3-2"] }, { key: "0-3", n: 2, hits: ["0-3"] }], threshold: 5 };
const MJ_SLOTNAME = { "30": "3-0", "3-0": "3-0", adv: "Advances", "03": "0-3", "0-3": "0-3" };
const MJ_SLOTALT = { "30": "3-0", "3-0": "30", "03": "0-3", "0-3": "03" };
function mjRules(e, sim) {
  const ef = mjEventFile(e), pk = ef && ef.pickem;
  const src = sim && sim.pickem && Array.isArray(sim.pickem.slots) ? sim.pickem : pk && pk.swiss && Array.isArray(pk.swiss.slots) ? pk.swiss : MJ_RULES0;
  const slots = src.slots.map(x => { const k = String(x.key || x.k), hit = x.hits || x.hit || []; return { k, n: +x.n || 0, hit, label: x.label || MJ_SLOTNAME[k] || k }; });
  return { slots, need: +(src.threshold || src.challenge) || 5, coin: (pk && pk.coin) || null, verified: !!(pk && pk.verified), playoffs: (pk && pk.playoffs) || null };
}
// the stage's simulation as the page uses it: undefined while its file loads, null when there is none
function mjSim(e, stage) {
  const f = mjStageFile(e, stage);
  if (f === undefined) return undefined;
  if (!f || !f.sim) return null;
  return mjNorm(e, f);
}
// the sample's classes (model/swiss.py CLASSES): 0 = 3-0, 1 = 3-1 or 3-2, 2 = 2-3 or 1-3, 3 = 0-3
const MJ_CLASS = { "3-0": 0, "3-1": 1, "3-2": 1, "2-3": 2, "1-3": 2, "0-3": 3 };
// The file as the page uses it (cached on it): per team the chance of each final record, the sample of
// simulated finishes (one class per team per run), the Pick'Em rules, each team's rounds and the build's sets.
// Takes the simulator's stage_file shape (teams [{team, rec: [6 in MJ_FINAL order], adv, po}], sample
// {n, bits: 2, b64}, rounds {r: {team: {play, win, opp}}}) and the contract's ({team: {rec: {}, adv}}).
function mjNorm(e, f) {
  const sim = f.sim;
  if (sim._n && sim._n.ready) return sim._n;   // re-read once the event file (the rules' coin levels) is in
  const tl = Array.isArray(sim.teams) ? sim.teams : Object.entries(sim.teams || {}).map(([team, x]) => ({ team, ...x }));
  const teams = tl.map(x => x.team).filter(Boolean);
  const p = {}, po = {};
  for (const x of tl) {
    p[x.team] = Object.fromEntries(MJ_FINAL.map((k, i) => [k, +(Array.isArray(x.rec) ? x.rec[i] : (x.rec || {})[k]) || 0]));
    if (Array.isArray(x.po)) po[x.team] = x.po;
  }
  const code = mjDecode(sim.sample || {}, teams.length);
  const S = code ? code.length / teams.length : 0;
  const pk = sim.pickem || {};
  const set = b => b && (b.picks || b);
  const best = { exp: set(pk.best_expected || pk.best_ev), coin: set(pk.best_threshold || pk.best_p5) };
  return sim._n = { teams, recs: MJ_FINAL, p, po, S, code, rules: mjRules(e, sim), rounds: sim.rounds || {}, first: sim.first_round || 1,
    as_of: f.as_of || null, runs: sim.n || S, best, file: f, ready: mjEventFile(e) !== undefined };
}
// the sample -> Uint8Array of classes, run-major (run j, team i at j * n + i), or null. 2 bits a team:
// team t in byte t >> 2 of its run, bits 2 (t & 3) (swiss.pack_classes), base64.
function mjDecode(sm, n) {
  const b64 = sm.b64 || sm.enc;
  if (!n || typeof b64 !== "string" || (sm.bits && sm.bits !== 2)) return null;
  let raw;
  try { raw = atob(b64); } catch (_) { return null; }
  const nb = (n + 3) >> 2, runs = Math.floor(raw.length / nb);
  if (!runs) return null;
  const out = new Uint8Array(runs * n);
  for (let j = 0; j < runs; j++) for (let t = 0; t < n; t++) out[j * n + t] = (raw.charCodeAt(j * nb + (t >> 2)) >> (2 * (t & 3))) & 3;
  return out;
}
// a slot kind's hit chance for one team (the full simulation's marginals)
const mjHitP = (sim, t, slot) => slot.hit.reduce((s, r) => s + ((sim.p[t] || {})[r] || 0), 0);

/* ---- Pick'Em maths: everything in the browser from the sample of simulated stage outcomes ---- */
// hits[slot][team index] = Uint8Array over runs: 1 when that team's simulated class counts for that slot
function mjHits(sim) {
  if (sim._h) return sim._h;
  const n = sim.teams.length;
  return sim._h = sim.rules.slots.map(sl => {
    const ok = new Set(sl.hit.map(r => MJ_CLASS[r]));
    return sim.teams.map((t, i) => {
      const a = new Uint8Array(sim.S);
      for (let j = 0; j < sim.S; j++) a[j] = ok.has(sim.code[j * n + i]) ? 1 : 0;
      return a;
    });
  });
}
// a set of picks {slot k: [team, ...]} -> the distribution of correct picks over the runs, expected correct
// (from the full simulation's marginals), and the chance of at least `need`
function mjScore(sim, picks) {
  const H = mjHits(sim), idx = t => sim.teams.indexOf(t);
  const cnt = new Uint8Array(sim.S);
  let exp = 0, total = 0;
  sim.rules.slots.forEach((sl, s) => (picks[sl.k] || []).forEach(t => {
    const i = idx(t); if (i < 0) return;
    total++; exp += mjHitP(sim, t, sl);
    const a = H[s][i]; for (let j = 0; j < sim.S; j++) cnt[j] += a[j];
  }));
  const max = sim.rules.slots.reduce((s, x) => s + x.n, 0), dist = new Array(max + 1).fill(0);
  for (let j = 0; j < sim.S; j++) dist[cnt[j]]++;
  const d = sim.S ? dist.map(x => x / sim.S) : dist;
  const atLeast = k => d.slice(k).reduce((s, x) => s + x, 0);
  return { exp, dist: d, atLeast, total, max, need: sim.rules.need || 5 };
}
// The model's sets. (a) most expected correct: every 3-0 pair x every 0-3 pair, the advance slots filled
// with the best of the rest (exact: expectation adds up). (b) best chance of `need`+: start from (a) and
// swap teams in and out (and between slots) while the counted chance over the runs goes up.
function mjBestExp(sim) {
  const sl = sim.rules.slots, T0 = sim.teams;
  const pk = Object.fromEntries(sl.map(s => [s.k, []]));
  // greedy over slots is not exact when slots compete for a team; the stage has three slot kinds, so try
  // each order of filling them and keep the best total (3! = 6 orders, each a sort)
  const perms = a => a.length <= 1 ? [a] : a.flatMap((x, i) => perms([...a.slice(0, i), ...a.slice(i + 1)]).map(r => [x, ...r]));
  let best = null, bestV = -1;
  for (const ord of perms(sl.map((_, i) => i))) {
    const used = new Set(), out = Object.fromEntries(sl.map(s => [s.k, []]));
    let v = 0;
    for (const i of ord) {
      const s = sl[i];
      const c = T0.filter(t => !used.has(t)).sort((a, b) => mjHitP(sim, b, s) - mjHitP(sim, a, s)).slice(0, s.n);
      c.forEach(t => { used.add(t); v += mjHitP(sim, t, s); });
      out[s.k] = c;
    }
    if (v > bestV) { bestV = v; best = out; }
  }
  // then a local polish: swapping two picked teams between slots, or a pick for an unpicked team
  return mjClimb(sim, best || pk, x => x.exp);
}
function mjBestCoin(sim) {
  if (!sim.S) return null;
  const need = sim.rules.need || 5;
  return mjClimb(sim, mjBestExp(sim), x => x.atLeast(need) + x.exp * 1e-6);
}
// hill climb on a set of picks: moves are (pick -> unpicked team) and (swap two picks of different slots)
function mjClimb(sim, start, val) {
  const sl = sim.rules.slots;
  let cur = Object.fromEntries(sl.map(s => [s.k, [...(start[s.k] || [])]])), cv = val(mjScore(sim, cur));
  for (let it = 0; it < 40; it++) {
    let bestM = null, bv = cv;
    const picked = new Set(sl.flatMap(s => cur[s.k]));
    const free = sim.teams.filter(t => !picked.has(t));
    const tryM = next => { const v = val(mjScore(sim, next)); if (v > bv + 1e-12) { bv = v; bestM = next; } };
    for (const s of sl) cur[s.k].forEach((t, i) => {
      for (const f of free) { const nx = { ...cur, [s.k]: cur[s.k].map((x, j) => j === i ? f : x) }; tryM(nx); }
      for (const s2 of sl) if (s2.k !== s.k) cur[s2.k].forEach((u, j) => {
        const nx = { ...cur, [s.k]: cur[s.k].map((x, q) => q === i ? u : x), [s2.k]: cur[s2.k].map((x, q) => q === j ? t : x) };
        tryM(nx);
      });
    });
    if (!bestM) break;
    cur = bestM; cv = bv;
  }
  return cur;
}
// the visitor's picks for one stage: {k: [team]}; a team in only one slot, slots capped at their size
function mjPicks(e, stage, sim) {
  const key = `${e.slug}|${stage}`, raw = MJ_PICKS[key] || {}, seen = new Set();
  const out = {};
  // a slot's picks under either spelling of its key ("30" / "3-0"): the bracket writes the rules it has loaded
  for (const s of sim.rules.slots) out[s.k] = (Array.isArray(raw[s.k]) ? raw[s.k] : Array.isArray(raw[MJ_SLOTALT[s.k]]) ? raw[MJ_SLOTALT[s.k]] : []).filter(t => sim.teams.includes(t) && !seen.has(t) && seen.add(t)).slice(0, s.n);
  return out;
}
function mjSetPicks(e, stage, picks) {
  const key = `${e.slug}|${stage}`;
  if (picks && Object.values(picks).some(a => a.length)) MJ_PICKS[key] = picks; else delete MJ_PICKS[key];
  mjSave();
}

