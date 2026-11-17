/* ---------------- series math (mirrors predictor.series_scorelines / flat_map_prob) ---------------- */
function scorelines(pm) {
  const need = (pm.length + 1) / 2, a = Array(need).fill(0), b = Array(need).fill(0);
  let st = new Map([["0,0", 1]]);
  for (const p of pm) {
    const nx = new Map();
    for (const [k, v] of st) {
      const [i, j] = k.split(",").map(Number);
      for (const [ii, jj, q] of [[i + 1, j, p], [i, j + 1, 1 - p]]) {
        if (ii === need) a[jj] += v * q;
        else if (jj === need) b[ii] += v * q;
        else nx.set(ii + "," + jj, (nx.get(ii + "," + jj) || 0) + v * q);
      }
    }
    st = nx;
  }
  return a.concat(b.reverse());
}
function flatQ(p, n) {
  const need = (n + 1) / 2;
  let lo = 0, hi = 1;
  for (let k = 0; k < 100; k++) {
    const mid = (lo + hi) / 2;
    if (scorelines(Array(n).fill(mid)).slice(0, need).reduce((x, y) => x + y, 0) < p) lo = mid; else hi = mid;
  }
  return (lo + hi) / 2;
}
// Maps are not independent (predictor.correlated_scorelines): with DATA.sn (the shared match-day
// shock's quantile nodes) the map logits get one shift, solved so the series P(A) is p, then each
// node's scorelines are averaged. Without DATA.sn it is plain scorelines(pm).
function corrScorelines(pm, p) {
  const zs = DATA.sn;
  if (!zs || !zs.length) return scorelines(pm);
  const need = (pm.length + 1) / 2, lg = x => { const q = Math.min(Math.max(x, 1e-12), 1 - 1e-12); return Math.log(q / (1 - q)); };
  const base = pm.map(lg), sg = x => 1 / (1 + Math.exp(-x));
  const mix = c => { const out = Array(pm.length + 1).fill(0); for (const z of zs) scorelines(base.map(L => sg(L + c + z))).forEach((v, i) => { out[i] += v / zs.length; }); return out; };
  let lo = -40, hi = 40;
  for (let k = 0; k < 60; k++) { const mid = (lo + hi) / 2; if (mix(mid).slice(0, need).reduce((x, y) => x + y, 0) < p) lo = mid; else hi = mid; }
  return mix((lo + hi) / 2);
}
// [{a, b, p}] final scores from team A's view, A's wins first
function scoreSet(pred, bo) {
  let s;
  if (bo === 3) s = [pred.score.p_2_0, pred.score.p_2_1, pred.score.p_1_2, pred.score.p_0_2];
  else if (bo === 1) { const p1 = pFor(pred, 1).p; s = [p1, 1 - p1]; }
  else if (bo === 5 && pred.score5) s = ["p_3_0", "p_3_1", "p_3_2", "p_2_3", "p_1_3", "p_0_3"].map(k => pred.score5[k]);
  else if (bo === 5 && pred.map_p5) {
    // The joint model takes latent slot parameters, not the already integrated
    // v4 map marginals. Preserve the calibrated BO5 series total after rounding.
    const p5 = pFor(pred, 5).p, r = corrScorelines(pred.latent_map_p5 || pred.map_p5, p5), wa = r[0] + r[1] + r[2];
    s = r.map((x, i) => i < 3 ? x * p5 / wa : x * (1 - p5) / (1 - wa));
  }
  else { const p = pFor(pred, bo).p; s = corrScorelines(Array(bo).fill(flatQ(p, bo)), p); }   // the engine's split (DATA.sn)
  const need = (bo + 1) / 2;
  return s.map((p, i) => i < need ? { a: need, b: i, p } : { a: 2 * need - 1 - i, b: need, p });
}
const winOf = x => x.a > x.b;
const scoreFrom = (x, forA) => forA ? `${x.a}-${x.b}` : `${x.b}-${x.a}`;

