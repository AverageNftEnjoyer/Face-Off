/* ---------------- predictions (compact form from the build) ---------------- */
function decode(c) {
  if (!c) return null;
  return {
    p: c.p, band: c.b, rel: c.r, score: { p_2_0: c.s[0], p_2_1: c.s[1], p_1_2: c.s[2], p_0_2: c.s[3] },
    score5: c.s5 ? { p_3_0: c.s5[0], p_3_1: c.s5[1], p_3_2: c.s5[2], p_2_3: c.s5[3], p_1_3: c.s5[4], p_0_3: c.s5[5] } : null,
    maps: c.vm, map_p: c.vp, latent_map_p5: c.l5 || c.p5, warn: c.w,
    // Full-pool estimates stay with their format; never borrow another format's shifted chance.
    pool_by_format: Object.fromEntries(Object.entries(c.pmf || {}).map(([bo, row]) => [bo, Object.fromEntries(Object.entries(row).map(([k, x]) => [(DATA.vmaps || [])[VCODE.indexOf(k)], x]).filter(([n]) => n))])),
    map_evidence: c.mev === 1 ? Object.fromEntries(["a", "b"].map(side => [side, Object.fromEntries(Object.entries((c.me || {})[side] || {}).map(([k, x]) => [(DATA.vmaps || [])[VCODE.indexOf(k)], x]).filter(([n]) => n))])) : null,
    map_basis: c.mb || "S/A official maps",
    veto: c.v.map(x => x[0] === "D" ? { verb: "decider", map: x.slice(1) } : { side: x[0], verb: x[1] === "-" ? "bans" : "picks", map: x.slice(2) }),
    factors: DATA.factors.map((k, i) => ({ factor: k, pp: c.f[i] })), fx: c.fx || null,
    pf: c.pf || null, bf: c.bf || null, mr: c.mr || null, vd: c.vd || null, ev: c.ev || null, guard: c.g || [], dy: c.dy || null,
    ...vetoFmt(c.v1, [c.pf ? c.pf[0] : c.p], 1), ...vetoFmt(c.v5, c.p5, 5),
  };
}
// Win chance and likely range for a series length. The engine's p is a BO3
// number; the same per-map edge is worth less over one map and more over five
// (predictor.py, "Series length changes the odds").
function pFor(pred, bo) {
  if (bo === 1) return pred.pf ? { p: pred.pf[0], band: pred.bf[0] } : { p: flatQ(pred.p, 3), band: pred.band.map(x => flatQ(x, 3)) };
  if (bo === 5) {
    const five = x => scorelines(Array(5).fill(flatQ(x, 3))).slice(0, 3).reduce((s, v) => s + v, 0);
    return pred.pf ? { p: pred.pf[1], band: pred.bf[1] } : { p: five(pred.p), band: pred.band.map(five) };
  }
  return { p: pred.p, band: pred.band };
}
// BO1 / BO5 vetoes, coded by build_viewer.veto_code: two characters per step,
// kind (a/b ban, x/y permaban, A/B pick, D decider) then a DATA.vmaps index.
const VCODE = "0123456789abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ";
function vetoFmt(code, mp, n) {
  if (!code || !mp) return { [`veto${n}`]: null, [`maps${n}`]: null, [`map_p${n}`]: null };
  const steps = [];
  for (let i = 0; i < code.length; i += 2) {
    const k = code[i], map = (DATA.vmaps || [])[VCODE.indexOf(code[i + 1])];
    steps.push(k === "D" ? { verb: "decider", map }
      : { side: "aAx".includes(k) ? "A" : "B", verb: "AB".includes(k) ? "picks" : "bans", map });
  }
  return { [`veto${n}`]: steps, [`maps${n}`]: steps.filter(s => s.verb !== "bans").map(s => s.map), [`map_p${n}`]: mp };
}
// the veto, maps and map chances shown for a series format (BO3 when the format has none)
function vetoFor(pred, bo) {
  return bo === 1 && pred.veto1 ? { veto: pred.veto1, maps: pred.maps1, map_p: pred.map_p1 }
    : bo === 5 ? (pred.veto5 ? { veto: pred.veto5, maps: pred.maps5, map_p: pred.map_p5 } : null)   // null: the pool is too small for a best-of-five
    : { veto: pred.veto, maps: pred.maps, map_p: pred.map_p };
}
// A team's 90-day record on a map: as of the prediction's own day when the build kept it
// (matches, finished tournaments), else the team page's current record.
function mapRec(pred, t, mp) {
  const src = pred && pred.mr && pred.mr[t] ? pred.mr[t] : (T[t] || {}).maps || {};
  const v = src[mp];
  return v && v[1] ? v : null;
}
